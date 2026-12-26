#!/usr/bin/env python3
"""C 档 <-> S: every setting of the camera is right in every order of events (step 114).

    python3 tools/ckeeptest.py MOD.json [--only keep|reset|flip]     fails on build 113 (keep, reset)

The settings store (the controller's memory, nvram.bin) and \\CMODE.BIN are written by this test, so that every per-profile
setting differs between S (A), the C profile (B) and, where its range allows it, the factory value.
  flip   S -> C -> S, a change at C, S again; switched off at C, on at S
  keep   a change at C, the camera stores its settings by itself, battery out, on at S: S as before. The stock program waits
         10 minutes before it stores; the test runs a copy of the build that waits 10 s (never written to a card)
  reset  MENU 重设 with the switch at C: S has the factory values too, the saved C profile stays
"""
import argparse, json, os, re, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modpath
from emudrive import Emu, TestFail, make_flash
from pixopts import ROOT, built_image
from uitest import Part

BASE, N, ACTIVE = 0x20000, 52, 0x488
WAIT = (0x77a62, bytes.fromhex('80e160ea'), bytes.fromhex('80e1e803'))   # R0 = 60000 -> 1000 ticks
OFF = {i: 4 * i for i in range(13)}; OFF.update({13: 0x38, 14: 0x3c, 42: 0xa4, 46: 0xa8, 47: 0x34}); OFF.update({i: 4 * i + 4 for i in range(15, 31)}); OFF.update({i: 4 * i for i in range(32, 41)})
OURS = dict(awb=0x27dfc, dr=0x27e00, nr=0x2bd80, q99=0x2c070, wbs_a=0x2bc84, wbs_g=0x2bc88, look=0xc0a6c, grain=0xc0a70, date=0xc0a74, meter=0x4a9ac)            # meter: 二次测光 / 曝光矫正 (step 91, rm_on)
WORD_C = 0x5b000000 | 1 | 2 | 0x40 | 0x80 | 3 << 8 | (-2 & 31) << 16 | 4 << 13 | 1 << 21 | 4 | 0x10
NAMES = b''.join(f'Profile {k}'.encode().ljust(11, b'\0') for k in range(1, 5))


def crc(b):
    c = 0
    for x in b:
        c ^= x
        for _ in range(8): c = c >> 1 ^ (0xEDB88320 if c & 1 else 0)
    return c


class Settings:
    def __init__(self, img, at=lambda a: a):
        self.at = at; self.ours = {k: at(v) for k, v in OURS.items()}; self.wait = at(WAIT[0])
        T = [struct.unpack_from('<IIII', img, at(0x103ee4) + 24 * i - BASE) for i in range(N)]; R = [struct.unpack_from('<3i', img, at(0xe9bcc) + 12 * i - BASE) for i in range(N)]
        self.tag = [t[0] for t in T]; self.per = [i for i in range(N) if t_per(T[i])]; self.A, self.B, self.ok = {}, {}, {}
        assert set(self.per) == set(OFF)
        for i in self.per:
            o = OFF[i]; lo, hi = R[i][1:]; hi = min(hi, lo + 40)
            if o == 0x80: lo, hi = 0, 0x11
            if o == 0x9c: lo, hi = 3, 7
            v = list(range(lo, hi + 1)); self.ok[o] = v[0]; self.A[o] = v[len(v) // 3]; self.B[o] = v[-1]
        for o in (0x90, 0x94, 0x98): self.A[o], self.B[o] = 16384 + o, 20000 + o
        self.A[0x58], self.B[0x58] = 300, 0                          # auto power off: 5 min / never

    def store(self, f, word=0xa5000002):
        """a settings record: slot 0 = A and active, the profiles = lowest values"""
        r = []
        for i in range(N):
            if i in OFF: r += [(s << 12 | self.tag[i], struct.pack('<I', (self.A if s == 0 else self.ok)[OFF[i]])) for s in range(6)]
            elif self.tag[i] in FIXED: r.append((self.tag[i], FIXED[self.tag[i]]))
        r += [(0xf902, bytes.fromhex('070605c5')), (0xf901, struct.pack('<I', word))]
        b = b''.join(struct.pack('<HH', t, len(v)) + v + bytes(-len(v) % 4) for t, v in r); n = 16 + len(b); h = struct.pack('<III', n, 0x23000, len(r)) + b
        d = struct.pack('<I', crc((h + bytes(4))[:n])) + h + bytes(4); assert len(d) <= 0x900; open(f, 'wb').write(d.ljust(0x900, b'\0'))

    def stored(self, f):
        """{offset: value} of slot 0 in the store, the active slot"""
        d = open(f, 'rb').read(); o = 16; D = {}
        for _ in range(struct.unpack_from('<I', d, 12)[0]):
            t, l = struct.unpack_from('<HH', d, o); D[t] = d[o + 4:o + 4 + l]; o += 4 + (l + 3 & ~3)
        return {OFF[i]: struct.unpack('<I', D[self.tag[i]])[0] for i in OFF}, struct.unpack('<I', D[0x12b])[0]


def t_per(t): return t[2] >> 16 & 255


FIXED = {0x11d: bytes(4), 0x12a: bytes(4), 0x12b: bytes(4), 0x12c: bytes(4), 0x12d: struct.pack('<I', 6), 0x12e: bytes(22) + NAMES[:-2] + bytes(2), 0x131: bytes(2), 0x132: b'LEICA\0', 0x133: bytes(4), 0x134: bytes(4)}


class Cam:
    """one camera folder with A as the S settings and B on the card as the C profile"""
    def __init__(self, st, upd, d):
        self.st, self.d, self.bad, self.cover = st, d, [], None; make_flash(upd, d); self.nv = os.path.join(d, 'nvram.bin'); st.store(self.nv); img = os.path.join(d, 'sd.img')
        subprocess.run([sys.executable, os.path.join(ROOT, 'emu', 'mksd.py'), img], check=True, stdout=subprocess.DEVNULL)
        mp = tempfile.mkdtemp(prefix='m9mnt-'); r = subprocess.run(['hdiutil', 'attach', '-imagekey', 'diskimage-class=CRawDiskImage', '-nobrowse', '-mountpoint', mp, img], capture_output=True, text=True, check=True).stdout
        try: open(os.path.join(mp, 'CMODE.BIN'), 'wb').write(struct.pack('<III', 0x39384d43, 1, WORD_C) + b''.join(struct.pack('<I', st.B.get(4 * i, 0)) for i in range(43)))
        finally: subprocess.run(['diskutil', 'eject', r.split()[0]], check=True, stdout=subprocess.DEVNULL); os.rmdir(mp)

    def ok(self, c, what): print(('  ok    ' if c else '  WRONG ') + what, flush=True); c or self.bad.append(what)

    def peek(self, e, addrs):
        """{address: word} of the running camera"""
        n = len(re.findall(r'\[m9\] peek ', e.log()))
        for x in addrs: e.ctl(op='peek', addr=f'{x:x}')
        t = time.time()
        while len(g := re.findall(r'\[m9\] peek (?:0x)?([0-9a-f]+) = (?:0x)?([0-9a-f]+)', e.log())) < n + len(addrs):
            if time.time() - t > 30: raise TestFail('peek does not answer')
            time.sleep(.05)
        return {int(p, 16): int(v, 16) for p, v in g[n:]}

    def active(self, e): s = self.st.at(0xe2fc8); o = self.peek(e, [s])[s]; return o, self.peek(e, [o + ACTIVE])[o + ACTIVE]

    def now(self, e):
        """the active settings and the m9-plus words, read from the running camera"""
        o, a = self.active(e); g = self.peek(e, [o + a * 0xac + x for x in self.st.A] + list(self.st.ours.values()))
        return {**{x: g[o + a * 0xac + x] for x in self.st.A}, **{k: g[v] for k, v in self.st.ours.items()}}

    def same(self, got, want, what):
        r = [f'{k if isinstance(k, str) else f"+{k:x}"} is {got[k]:x}, not {v:x}' for k, v in want.items() if got[k] != v]
        self.ok(not r, what + (f': {len(r)} of {len(want)} settings differ ({"; ".join(r[:4])})' if r else f' ({len(want)} settings)'))

    def store_is(self, what):
        s, act = self.st.stored(self.nv); r = [f'+{o:x}' for o, v in self.st.A.items() if s[o] != v]; self.ok(not r and act == 0, what + (f': {len(r)} settings are not the S ones' if r else ''))

    def review(self, p): p.main_row(13); p.e.tap('set'); p.e.tap('set'); p.e.wheel(-1); p.e.tap('set'); p.leave()      # 自动回放: one step back


def flip(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); c.same(a, c.st.A, 'S at start')
        e.switch('C'); e.sleep(1500); b = c.now(e); c.same(b, c.st.B, 'C'); c.ok(all(a[k] != b[k] for k in ('awb', 'dr', 'look', 'grain', 'meter')), 'C: the m9-plus settings of the C profile')
        p.close(); c.review(p); x = c.now(e); c.same(x, {**b, 0x50: b[0x50] - 1}, 'a change at C changes only that')
        e.switch('S'); e.half(); c.same(c.now(e), a, 'S after that'); e.switch('C'); e.half(); c.same(c.now(e), b, 'C again: the saved profile'); e.off()
    c.store_is('switched off at C: the S settings are stored')
    with Emu(None, c.d) as e: p = P(e); e.on(); p.ready(); c.same(c.now(e), a, 'on at S')


def keep(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); e.switch('C'); e.sleep(1500); b = c.now(e); c.same(b, c.st.B, 'C'); p.close(); t = time.time(); c.review(p)
        e.sleep(12000); c.ok(os.stat(c.nv).st_mtime > t, 'the camera has stored its settings by itself'); c.store_is('stored at C: the S settings')
        c.same(c.now(e), {**b, 0x50: b[0x50] - 1}, 'C goes on unchanged'); e.pull()
    with Emu(None, c.d) as e: p = P(e); e.on(); p.ready(); c.same(c.now(e), a, 'battery out at C, on at S')


def reset(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); p.main_row(-14); e.switch('C'); e.sleep(1500); c.same(c.now(e), c.st.B, 'C'); p.shot('ask', e.tap('set')); e.tap('left'); p.shot('done', e.tap('set')); e.sleep(2500); e.settle(); p.close()
        e.switch('S'); e.half(); s = c.now(e); c.same(s, FACTORY, '重设 at C, then S: factory values'); e.switch('C'); e.half(); c.same(c.now(e), c.st.B, 'C again: the saved profile')


FACTORY = {0x0: 1, 0x4: 0, 0x8: 0, 0xc: 1, 0x10: 2, 0x14: 2, 0x18: 0, 0x20: 2, 0x24: 0xb, 0x28: 3, 0x2c: 1, 0x38: 2, 0x3c: 2, 0x50: 1, 0x54: 0, 0x58: 120, 'awb': 0, 'dr': 1, 'look': 0, 'grain': 0, 'date': 0, 'meter': 0}
CASES = dict(flip=flip, keep=keep, reset=reset)


def emu_build(mod, m, d):
    """the update file of a changed copy `m` of `mod`, for the emulator only, in the folder d"""
    mp = os.path.join(os.path.dirname(os.path.abspath(mod)), f'.emu-only-{os.getpid()}.json'); upd = os.path.join(d, os.path.basename(modpath.upd(mod)))
    try: json.dump(m, open(mp, 'w')); subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'm9fw.py'), 'build', mp, '-o', upd], check=True, stdout=subprocess.DEVNULL)
    finally: os.remove(mp)
    return upd


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=CASES); ap.add_argument('--cover'); a = ap.parse_args()
    if not a.only:
        P = [subprocess.Popen([sys.executable, __file__, a.mod, '--only', k] + (['--cover', a.cover] if a.cover else []), stdout=subprocess.PIPE, text=True) for k in CASES]
        for p in P: print(p.communicate()[0], end='')
        n = sum(p.returncode != 0 for p in P); print('ckeeptest:', f'{n} BAD' if n else 'OK'); sys.exit(n)
    m = json.load(open(a.mod)); st = Settings(built_image(m)); t = time.time(); os.makedirs(out := os.path.join(ROOT, 'work', 'tests', 'ckeep'), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='m9ck-') as d:
        if a.only == 'keep': m['patches'].append(dict(file='BF547', addr=hex(st.wait), orig=WAIT[1].hex(), new=WAIT[2].hex(), note='EMULATOR ONLY'))
        upd = emu_build(a.mod, m, d)
        c = Cam(st, upd, os.path.join(d, 'cam')); c.cover = a.cover and f'{a.cover}.{a.only}'
        try: CASES[a.only](c, lambda e: Part(e, a.only, out))
        except Exception as x: c.ok(False, f'{type(x).__name__}: {x}')
    print(f'{a.only}: ' + (f'{len(c.bad)} WRONG' if c.bad else 'OK') + f' ({time.time() - t:.0f} s)'); sys.exit(1 if c.bad else 0)


if __name__ == '__main__': main()
