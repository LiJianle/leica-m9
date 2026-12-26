#!/usr/bin/env python3
"""\\PIXMAP.BIN and \\CMODE.BIN survive card changes and failing writes; C 档 after 速写 (step 115). Fails on build 114.

    python3 tools/safe115test.py MOD.json [--only swap|snap|csave|csave2|detect|detect2]

  swap    坏点屏蔽 on; a card without a table, formatting, on with an empty card and no table in memory, the first card again
  snap    the switch goes to C while 速写 is the active profile: the C profile comes when 速写 is left
  csave   存为 C 档, the write fails: the notice says so, the old profile stays in memory and on the card
  csave2  the same, and writing the old one back fails too: the card gets it when it is put in the next time
  detect  检测坏点, the write fails: the old table stays in use and on the card;  detect2  the same without a fault: the new one

A failing write: a copy of the build for the emulator in which the first writes of one of the two files return 0 (never put on
a card). The camera's memory is read with the simulator's peek."""
import argparse, json, os, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np

import ckeeptest as K
import m9tiff
import pixdetect as PD
from bfasm import Asm
from captest import card_files
from captest import DARK, SEL, Cam as Shooter
from emudrive import Emu, TestFail, make_flash
from freespace import free
from pixopts import ROOT, built_image
from uitest import Part

BASE, FWRITE, PIX_ON = 0x20000, 0xa96c8, 0x2c008
UT_PTR = PD.build_regions(open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read())[0]['C'].labels['ut_ptr']
W, H = PD.W_DNG, PD.H_DNG


def table(pts): p = sorted(pts, key=lambda q: (q[1], q[0])); return struct.pack('<II', 0x314d5055, len(p)) + b''.join(struct.pack('<HH', *q) for q in p)


OLD = table([(200 + 250 * i, 100 + 160 * i) for i in range(20)])
HOT = [(300 + 401 * i % 4900, 200 + 97 * i) for i in range(33)]                      # DNG positions of the bright dots in the three pictures
NEW = table([(x + PD.DNG_TO_SENSOR[0], y + PD.DNG_TO_SENSOR[1]) for x, y in HOT])


def dng():
    """a lens-cap picture of 8 bits per pixel, as small as detection accepts it"""
    ent = lambda t, ty, n, v: struct.pack('<HHI', t, ty, n) + (struct.pack('<HH', v, 0) if ty == 3 and n == 1 else struct.pack('<I', v))
    sub = [(0x100, 4, 1, W), (0x101, 4, 1, H), (0x102, 3, 1, 8), (0x103, 3, 1, 1), (0x111, 4, 1, 4096), (0xc618, 3, 256, 1024), (0xc61a, 4, 1, 0), (0xc61d, 4, 1, 16383)]
    b = bytearray(4096); b[:8] = struct.pack('<HHI', 0x4949, 42, 8); b[8:26] = struct.pack('<H', 1) + ent(0x14a, 4, 1, 64) + bytes(4)
    s = struct.pack('<H', len(sub)) + b''.join(ent(*e) for e in sub) + bytes(4); b[64:64 + len(s)] = s; b[1024:1536] = struct.pack('<256H', *(8 * i for i in range(256)))
    p = np.full((H, W), 6, np.uint8)
    for x, y in HOT: p[y, x] = 120
    return bytes(b) + p.tobytes()


def scene(path, more=()):
    """what the simulator photographs when the lens cap is on (emu/m9cap.c): a public M9 DNG with a dark frame and the bright dots as raw data; more: (x, y, raw value) of other dots"""
    b = bytearray(open(os.path.join(SEL, DARK), 'rb').read()); raw = next(t for _, t in m9tiff.ifds(bytes(b))[0] if t.get(0x100) == W); o = raw[0x111]; o = o[0] if isinstance(o, (list, tuple)) else o
    p = np.random.default_rng(1).integers(5, 8, (raw[0x101], W), np.uint8)
    for x, y in HOT: p[y, x] = 120
    for x, y, z in more: p[y, x] = z
    b[o:o + p.size] = p.tobytes(); open(path, 'wb').write(b)


def card(img, files):
    """an SD card image with these files"""
    subprocess.run([sys.executable, os.path.join(ROOT, 'emu', 'mksd.py'), img], check=True, stdout=subprocess.DEVNULL)
    if not files: return
    mp = tempfile.mkdtemp(prefix='m9mnt-'); r = subprocess.run(['hdiutil', 'attach', '-imagekey', 'diskimage-class=CRawDiskImage', '-nobrowse', '-mountpoint', mp, img], capture_output=True, text=True, check=True).stdout
    try:
        for n, b in files.items(): os.makedirs(os.path.dirname(os.path.join(mp, n)), exist_ok=True); open(os.path.join(mp, n), 'wb').write(b)
    finally: subprocess.run(['diskutil', 'eject', r.split()[0]], check=True, stdout=subprocess.DEVNULL); os.rmdir(mp)


def failing(m, mod, magic, n, FWRITE=FWRITE):
    """in the copy `m`: the first n writes whose data begin with `magic` return 0; -> address of the counter"""
    img = built_image(m); lo = next(a for a, b in free(mod, 64) if b - a >= 100); left = 0x9ffff
    for _ in range(2):                                              # the second time with the address of the counter
        a = Asm(lo); a.li('R3', 3); a.and_('R3', 'R3', 'R1'); a.cmp('R3', '==', 0); a.if_cc('go', neg=True); a.mov('P1', 'R1'); a.cmp('P1', '==', 0); a.if_cc('go')
        a.push(7); a.ld32('R3', 'P1', 0); a.li('R7', struct.unpack('<I', magic)[0]); a.cmp('R3', '==', 'R7'); a.pop(7); a.if_cc('go', neg=True)
        a.lo('P0', left); a.hi('P0', left >> 16); a.ld32('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_cc('go'); a.add7('R3', -1); a.st32('P0', 0, 'R3'); a.li('R0', 0); a.rts()
        a.label('go'); a.push(5); a.link(0xc); a.jump_l(FWRITE + 6); a.align(4); a.label('left'); a.data(struct.pack('<I', n)); code = a.assemble(); left = a.addr('left')
    assert len(code) <= 100; at = lambda x, k: img[x - BASE:x - BASE + k]; j = Asm(FWRITE); j.jump_l(lo); e = Asm(FWRITE); e.push(5); e.link(0xc); assert at(FWRITE, 6) == e.assemble()
    m['patches'] += [dict(file='BF547', addr=hex(x), orig=bytes(at(x, len(b))).hex(), new=b.hex(), note='EMULATOR ONLY') for x, b in ((lo, code), (FWRITE, j.assemble()))]; return left


class Cam(K.Cam):
    """one camera folder; `files` on the card; word = the stored m9-plus settings (bit 4: 坏点屏蔽)"""
    def __init__(self, st, upd, d, files, word=0xa5000002):
        self.st, self.d, self.bad, self.cover = st, d, [], None; make_flash(upd, d); self.nv = os.path.join(d, 'nvram.bin'); st.store(self.nv, word); self.sd = os.path.join(d, 'sd.img'); card(self.sd, files)

    def swap(self, files):
        """another card: the same file for the simulator, which keeps it open"""
        t = self.sd + '.new'; card(t, files); n = os.path.getsize(t)
        with open(t, 'rb') as a, open(self.sd, 'r+b') as b:
            b.truncate(0); b.truncate(n); o = 0
            while True:
                try: o = os.lseek(a.fileno(), o, os.SEEK_DATA)
                except OSError: break
                e = os.lseek(a.fileno(), o, os.SEEK_HOLE); a.seek(o); b.seek(o)
                while o < e: d = a.read(min(1 << 20, e - o)); b.write(d); o += len(d)
        os.remove(t)

    def change(self, e, files=None, look=lambda: None):
        """as by hand, switched on: bottom plate off, card out, this card (None: the same one) in, plate on. The plate makes the camera read the card"""
        e.ctl(op='plate', on=False); e.sleep(500); e.ctl(op='card', **{'in': False}); e.sleep(1000); look(); files is None or self.swap(files); e.ctl(op='card', **{'in': True}); e.sleep(500)
        e.ctl(op='plate', on=True); e.sleep(4000); e.settle(); e.half()

    def file(self, name): return card_files(self.sd).get(name)

    def pix(self, e):
        """(坏点屏蔽 on, points of the table in memory)"""
        x, y = self.st.at(PIX_ON), self.st.at(UT_PTR); p = self.peek(e, [x, y]); l = p[y]; return p[x], self.peek(e, [l + 4])[l + 4]

    def pix_is(self, e, want, what): g = self.pix(e); self.ok(g == want, f'{what}: switch {g[0]}, {g[1]} points' + ('' if g == want else f', expected {want[0]}, {want[1]}'))

    def file_is(self, name, want, what):
        g = self.file(name)
        if name == 'CMODE.BIN' and g and want and len(g) == 2 * len(want) and not any(g[len(want):]): g = g[:len(want)]        # step 118: a second, empty record
        self.ok(g == want, f'{what}: {name} ' + ('as expected' if g == want else 'is missing' if g is None else f'is wrong ({len(g)} bytes)'))


def profile(st): return struct.pack('<III', 0x39384d43, 1, K.WORD_C) + b''.join(struct.pack('<I', st.B.get(4 * i, 0)) for i in range(43))


def row(p, what): f = p.shot(what, p.main_row(-2)); p.leave(); return f


def swap(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); c.pix_is(e, (1, 20), 'card with a table'); on = row(p, 'on')
        c.change(e, {}); c.pix_is(e, (1, 20), 'card without a table'); c.file_is('PIXMAP.BIN', OLD, 'card without a table'); c.ok(np.array_equal(row(p, 'empty-card'), on), 'card without a table: the row says the same')
        p.main_row(-7); e.tap('set'); e.wheel(1); e.tap('set'); e.sleep(6000); e.settle(); p.leave(); c.pix_is(e, (1, 20), 'formatted'); c.file_is('PIXMAP.BIN', OLD, 'formatted'); e.off()
    c.swap({})
    with Emu(None, c.d, cover=c.cover and c.cover + '2') as e:
        p = P(e); e.on(); p.ready(); c.pix_is(e, (1, 0), 'on with an empty card'); c.file_is('PIXMAP.BIN', None, 'no table in memory: nothing is written'); off = row(p, 'no-table'); c.ok(not np.array_equal(off, on), 'no table: the row says something else')
        p.main_row(-2); f = p.shot('no-table-open', e.tap('set')); e.wheel(1); p.shot('no-table-turn', e.frame()); e.tap('menu'); p.leave(); c.pix_is(e, (1, 0), 'row opened and left')
        c.change(e, {'PIXMAP.BIN': OLD}); c.pix_is(e, (1, 20), 'the first card again'); c.ok(np.array_equal(row(p, 'again'), on), 'the first card again: the row says On'); e.off()
    with Emu(None, c.d) as e: p = P(e); e.on(); p.ready(); c.pix_is(e, (1, 20), 'switched off and on')


def snap(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready()
        def choose(n, what): e.tap('set'); e.wheel(-1); p.shot(what + '-row', e.frame()); e.tap('set'); p.shot(what, e.wheel(n) if n else e.frame()); e.tap('set'); p.close(); return c.active(e)[1]
        c.ok(choose(0, 'enter') == 1, 'the 速写 profile is active'); q = c.now(e); e.switch('C'); e.half(); e.tap('set'); e.sleep(1500); c.same(c.now(e), q, 'switch to C: 速写 goes on'); p.close()
        a = choose(1, 'leave'); e.half(); c.ok(a != 1, '速写 left'); c.same(c.now(e), c.st.B, 'then: the C settings'); e.switch('S'); e.half(); c.same(c.now(e), c.st.A, 'S: as before 速写')
        e.switch('C'); e.half(); c.same(c.now(e), c.st.B, 'C again')


def save(e, p, what): p.quick(); e.wheel(e.qk('saveC')); f = p.shot(what, e.own(5)); e.sleep(3500); p.leave(); return f


def csave(c, P, n=1):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); B = profile(c.st); f = save(e, p, 'failed'); c.ok(c.peek(e, [c.left])[c.left] == 0, f'{n} write(s) failed'); c.same(c.now(e), c.st.A, 'S goes on')
        if n == 1: c.file_is('CMODE.BIN', B, 'on the card: the old profile')
        else: c.change(e, look=lambda: c.file_is('CMODE.BIN', None, 'the old one was not written either')); c.file_is('CMODE.BIN', B, 'card out and in: the old profile is written')
        e.switch('C'); e.half(); c.same(c.now(e), c.st.B, 'C: the old profile'); e.switch('S'); e.half(); c.same(c.now(e), c.st.A, 'S')
        g = save(e, p, 'saved'); c.ok(not np.array_equal(f, g), 'the notice of the failed one is another one'); e.switch('C'); e.half(); c.same(c.now(e), c.st.A, 'saved without a fault: C has the S settings')
        x = c.file('CMODE.BIN'); c.ok(x is not None and x != B and x[:8] == B[:8], 'the new profile is on the card')


def two_buttons(f): return all((f[195:236, a:b].astype(int).max(2) > 60).sum() > 300 for a, b in ((5, 155), (165, 315)))       # a box with its two buttons


def detect(c, P):
    auto = c.auto; s = os.path.join(c.d, 'cap.dng')                 # from step 122 on the camera takes the pictures itself
    if auto: scene(s)
    with (Shooter(None, c.d, s, speed=4, cover=c.cover) if auto else Emu(None, c.d, cover=c.cover)) as e:
        p = P(e); e.on(); p.ready(); c.pix_is(e, (1, 20), 'at start')
        def run(what):
            p.main_row(-2); e.tap('set'); e.wheel(1); p.shot(what + '-choose', e.frame()); g = e.tap('set').copy(); e.ctl(op='dial', pos=9) if auto else e.tap('right'); p.shot(what + '-guide', e.frame()); b = e.tap('set', change=4000, quiet=1500); p.shot(what + '-busy', b); t = time.time()
            while np.array_equal(e.frame(), b) if not auto else not (two_buttons(e.frame()) and two_buttons(e.settle(quiet=600))):
                if time.time() - t > 500 or e.crashed(): raise TestFail('no result of the detection')
                time.sleep(.2)
            f = p.shot(what + '-result', e.settle(quiet=1000)).copy(); c.ok(np.any(f[190:]) and not np.array_equal(g[190:], f[190:]), what + ': guide and result have their own button texts (both say No / Yes when they are not written)'); e.tap('set'); p.leave(); p.close(); return f
        run('failed' if c.left else 'good')
        if c.left: c.ok(c.peek(e, [c.left])[c.left] == 0, 'the write failed'); c.pix_is(e, (1, 20), 'detection failed'); c.file_is('PIXMAP.BIN', OLD, 'on the card: the old table')
        else: c.pix_is(e, (1, len(HOT)), 'detection without a fault'); c.file_is('PIXMAP.BIN', NEW, 'on the card: the new table')


CASES = dict(swap=swap, snap=snap, csave=csave, csave2=lambda c, P: csave(c, P, 2), detect=detect, detect2=detect)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=CASES); ap.add_argument('--cover'); a = ap.parse_args()
    if not a.only:
        P = [subprocess.Popen([sys.executable, __file__, a.mod, '--only', k] + (['--cover', a.cover] if a.cover else []), stdout=subprocess.PIPE, text=True) for k in CASES]
        for p in P: print(p.communicate()[0], end='')
        n = sum(p.returncode != 0 for p in P); print('safe115test:', f'{n} BAD' if n else 'OK'); sys.exit(n)
    m = json.load(open(a.mod)); st = K.Settings(built_image(m)); t = time.time(); out = os.path.join(ROOT, 'work', 'tests', 'safe115', os.path.basename(a.mod)[:-5]); os.makedirs(out, exist_ok=True); left = None
    files = {'PIXMAP.BIN': OLD, **({f'DCIM/100LEICA/L100000{k}.DNG': dng() for k in (1, 2, 3)} if a.only != 'swap' else {})} if a.only in ('swap', 'detect', 'detect2') else {'CMODE.BIN': profile(st)}
    if a.only in ('csave', 'csave2', 'detect'): left = failing(m, a.mod, b'UPM1' if a.only == 'detect' else b'CM89', 2 if a.only == 'csave2' else 1, st.at(FWRITE))
    with tempfile.TemporaryDirectory(prefix='m9sf-') as d:
        c = Cam(st, K.emu_build(a.mod, m, d), os.path.join(d, 'cam'), files, 0xa5000012 if a.only in ('swap', 'detect', 'detect2') else 0xa5000002); c.left = left; c.auto = '第 122 步' in m['name']; c.cover = a.cover and f'{a.cover}.{a.only}'
        try: CASES[a.only](c, lambda e: Part(e, a.only, out))
        except Exception as x: c.ok(False, f'{type(x).__name__}: {x}')
    print(f'{a.only}: ' + (f'{len(c.bad)} WRONG' if c.bad else 'OK') + f' ({time.time() - t:.0f} s)'); sys.exit(1 if c.bad else 0)


if __name__ == '__main__': main()
