#!/usr/bin/env python3
"""Step 62 check in the GDB Blackfin simulator: the red halo of the look 800T.

small   a whole small picture (214 lines of raw values with lamps) through Leica's code and the built mod: settings, tables,
        0xafa24 per line, hs_end. Must equal the same picture without memory for the halo (= no halo) + model_small;
        the map behind it = model_map. Other looks, DNG, no look: no halo, nothing written behind the picture.
jpeg    Leica's JPEG encoder (tools/jpegencodetest.py) with a map: the file must be the same as the one made from
        lookfix.model_jpeg + look800.model_jpeg (+ date, grain), several sizes; missing mark, time-out, other looks: no halo.

    python3 tools/look800test.py [mod.json] [--full]        (mod-menu64.json and later: tools/halo.py, the soft halo)
"""
import json
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
import jpegencodetest as je
import look800 as l8
import lookfix as lf
import lookfixtest as lt
import thumbpairtest as tt
from awbtest import FIS, OBJCOPY, PROM, SIM
from bfasm import Asm
from infocells import call_target
from pixopts import ROOT, built_image

HEAP, SLOT, RAWS = 0x2800000, 3, 0x2000000


def field(seed, lamps=40):
    """raw values 320 x 214 with burnt-out lamps of several sizes, some at the edges"""
    r = np.random.default_rng(seed); v = r.integers(0, 9000, (l8.H, l8.W, 3)); yy, xx = np.mgrid[:l8.H, :l8.W]
    for i in range(lamps):
        y, x, s = (r.integers(0, l8.H), r.integers(0, l8.W), r.choice([.6, 1.5, 4])) if i > 3 else ((0, l8.H - 1)[i & 1], (0, l8.W - 1)[i >> 1], 2)
        if i > lamps - 8: x = i % 3                                # some at the left edge
        m = (yy - y) ** 2 + (xx - x) ** 2 <= s * s; v[m] = r.choice([65535, 60000, 48000, 30000]) if i % 4 else [65535, 65535, 30000]
    return v


def thumb(mod, raw, look, jpg, heap=HEAP, tone=1, extra=(), iso=0, cs=2):                       # cs 2: not a colour space of the camera (0 / 1); takes the tone table of PULL 80
    luts = open(os.path.join(ROOT, 'mods', 'm9-plus', mod['replace']['LUTS/PROCESS/LUTS']), 'rb').read(); h1, h2 = struct.unpack_from('<II', luts, 4)
    b = built_image(mod); img = bytearray(tt.HI - tt.LO); img[:len(b)] = b; put = lambda x, v: img.__setitem__(slice(x - tt.LO, x - tt.LO + len(v)), v)
    site = call_target(built_image(json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu47.json')))), 0x370a6); w = struct.unpack_from('<4H', b, site - tt.LO)
    SET = w[1] | w[3] << 16 if w[0] == 0xe108 else w[3] | w[1] << 16
    for x in (0x91070, 0x372d0, l8.LASTLINES): put(x, bytes.fromhex('1000'))
    def stub(x, f): a = Asm(x); f(a); put(x, a.assemble())
    stub(l8.MALLOC, lambda a: (a.li('P0', tt.CAP), a.ld32('R1', 'P0', 24), a.add7('R1', 1), a.st32('P0', 24, 'R1'), a.st32('P0', 28, 'R0'), a.li('R0', heap), a.rts()))
    base = l8.SLOT0 + SLOT * l8.SLOTLEN
    a = Asm(tt.HARN); a.li('P0', tt.STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x40)
    a.li('P0', 0xe2fb8); a.li('R0', tt.OBJ); a.st32('P0', 0, 'R0'); a.li('P0', SET); a.li('R0', look); a.st32('P0', 0, 'R0')
    a.li('P4', tt.REC)
    for v, off in ((2, 0x440), (2, 0x44c), (cs, 0x448), (iso, 0x40), (1, 0xc) if not jpg else (1, 0xc), (SLOT, 0x35c)): a.li('R0', v); a.st32('P4', off, 'R0')
    a.li('R0', jpg); a.st32('P4', 0xc, 'R0')
    for rep in (0, 1):                                              # two shots: the second must not take more memory
        a.li('R0', tt.REC); a.li('R1', tt.PARAM); a.call(0x37070); a.li('R0', SLOT); a.li('P4', tt.REC); a.st32('P4', 0x35c, 'R0')
        for r in tt.KEEP: a.li(r, tt.MARK[r])
        a.li('R0', tt.TP); a.li('R1', 0); a.li('R2', 0); a.call(0xb0004)
        a.li('R7', l8.H // 2); a.li('P5', RAWS); a.li('P3', base)
        a.label(f'l{rep}')
        a.li('P0', tt.BUF); a.li('P2', l8.W * 6 // 2); a.label(f'c{rep}'); a.ld32('R0', 'P5', 0); a.st32('P0', 0, 'R0'); a.add7('P0', 4); a.add7('P5', 4); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc(f'c{rep}', neg=True)
        for line in (0, 1): a.li('R0', tt.TP); a.li('R1', line); a.call(0xafa24)
        for o in (0, 1920):
            a.li('P0', tt.BUF + o); a.li('P2', 240); a.label(f'd{rep}{o}'); a.ld32('R0', 'P0', 0); a.st32('P3', 0, 'R0'); a.add7('P0', 4); a.add7('P3', 4); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc(f'd{rep}{o}', neg=True)
        a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_far(f'l{rep}', neg=True)
        a.li('P0', base + 213 * 960); a.li('P2', 480); a.label(f'e{rep}'); a.ld32('R0', 'P0', 0); a.li('R1', 960); a.mov('P1', 'P0'); a.mov('R2', 'P0'); a.add('R2', 'R2', 'R1'); a.mov('P1', 'R2'); a.st32('P1', 0, 'R0'); a.add7('P0', 4); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc(f'e{rep}', neg=True)
        for r in tt.KEEP: a.li(r, tt.MARK[r])
        a.li('R0', tt.TP)
        a._emit(2, lambda pc: [0x3186], 'R0 = CYCLES;'); a.li('P0', tt.CAP); a.st32('P0', 32, 'R0'); a.li('R0', tt.TP); a.call(call_target(b, l8.END_SITE))
        a._emit(2, lambda pc: [0x3186], 'R0 = CYCLES;'); a.li('P0', tt.CAP); a.st32('P0', 36, 'R0')
        for r in tt.KEEP: a.mov('R0', r); a.li('R1', tt.MARK[r]); a.cmp('R0', '==', 'R1'); a.if_cc(f'k{rep}{r}'); a.li('P0', tt.CAP); a.ld32('R1', 'P0', 12); a.add7('R1', 1); a.st32('P0', 12, 'R1'); a.label(f'k{rep}{r}')
        a.mov('R0', 'SP'); a.li('R1', tt.STACK - 0x40); a.cmp('R0', '==', 'R1'); a.if_cc(f's{rep}'); a.li('P0', tt.CAP); a.st32('P0', 16, 'R1'); a.label(f's{rep}')
    a.li('P0', tt.CAP); a.li('R0', 0x600d); a.st32('P0', 20, 'R0'); a.label('halt'); a.jump_s('halt'); c = a.assemble(); a.verify(); assert len(c) < 0x2000; put(tt.HARN, c)
    c2 = Asm(tt.HARN + 0x3000); c2.li('R0', 0x32); c2._emit(2, lambda pc: [0x3e10], 'SYSCFG = R0;'); c2.jump_l(tt.HARN); put(tt.HARN + 0x3000, c2.assemble())
    put(tt.TBL, luts); put(tt.OBJ + 0x5d7d, b'\1'); put(tt.OBJ + 0x5f2c, b''.join(struct.pack('<I', tt.TBL + h1 + 2048 * i) for i in range(20)))
    put(tt.OBJ + 0x5da0, b''.join(struct.pack('<9i', *struct.unpack_from('<9h', luts, h2 + 36 * i)) for i in range(11)))
    put(tt.TP + 0x4200, struct.pack('<I', tt.REC)); put(tt.TP + 0x4208, struct.pack('<I', tt.BUF)); put(tt.BUF + 0x2580, b'\x40' * (tt.W * 3)); put(0x27e00, struct.pack('<I', tone))
    for x, v in extra: put(x, v)                               # tools/local104test.py: metering grid
    with tempfile.TemporaryDirectory() as tmp:
        f = lambda n: os.path.join(tmp, n); open(f('i'), 'wb').write(img); open(f('r'), 'wb').write(raw.astype('<u2').tobytes() * 2); open(f('x'), 'wb').write(b'\xa5' * l8.SLOTLEN * 3)
        sec = ['--add-section', f'.raws={f("r")}', '--set-section-flags', '.raws=alloc,load,contents', '--change-section-address', f'.raws={RAWS:#x}', '--add-section', f'.slot={f("x")}', '--set-section-flags', '.slot=alloc,load,contents', '--change-section-address', f'.slot={base - l8.SLOTLEN:#x}']
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={tt.LO:#x}', '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{tt.HARN + 0x3000:#x}', *sec, f('i'), f('e')], check=True)
        env = dict(os.environ, M9_MAX_INSNS='900000000', M9_DUMP=f('d'), M9_FIS=FIS, M9_PROM=PROM, M9_BODY=f('b'), M9_NVRAM=f('n'), M9_RTC=f('t'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', f('e')], capture_output=True, timeout=1200, env=env); D = open(f('d'), 'rb').read()
    c = struct.unpack_from('<10I', D, tt.CAP); assert c[5] == 0x600d, ('not finished', c, r.stderr[-300:]); assert c[3] == 0 and c[4] == 0, ('registers / stack', c)
    s = D[base:base + l8.SLOTLEN]; tail_used = s[l8.MARK:l8.MARK + 4] == struct.pack('<I', l8.MAGIC); assert D[base - l8.SLOTLEN:base] == b'\xa5' * l8.SLOTLEN and D[base + l8.SLOTLEN:base + 2 * l8.SLOTLEN] == b'\xa5' * l8.SLOTLEN, 'another shot was touched'
    tail = getattr(l8, 'SCRATCH', l8.MARK + 4) if c[6] or tail_used else l8.MARK + 4; assert s[tail:] == b'\xa5' * (l8.SLOTLEN - tail); assert c[6] == 0 or c[7] == l8.N
    return np.frombuffer(s, np.uint8, 216 * 320 * 3).reshape(216, 320, 3), s[l8.FIELD:l8.MARK + 4], c[6], c[9] - c[8] & 0xffffffff


def test_small(mod):
    raw = field(62); none = bytes(b'\xa5') * (l8.MARK + 4 - l8.FIELD); mp = l8.model_map(l8.lamp(raw))
    for tone in (0, 1):
        p0, rest, calls, _ = thumb(mod, raw, l8.VAL, 1, heap=0, tone=tone); assert rest == none and calls == 2, 'no memory: no halo'
        p, rest, calls, cyc = thumb(mod, raw, l8.VAL, 1, tone=tone); assert calls == 1 and struct.unpack_from('<I', rest, l8.MARK - l8.FIELD)[0] == l8.MAGIC
        got = np.frombuffer(rest, '<u2', l8.HW * l8.HROWS).reshape(l8.HROWS, l8.HW)[3:-3, 4:-4]; assert np.array_equal(got, mp[..., 0] | mp[..., 1] << 8), 'map'
        want = np.concatenate([l8.model_small(p0[:214], mp)] + [l8.model_small(p0[213:214], mp[213:])] * 2); assert np.array_equal(p, want), ('picture', np.abs(p.astype(int) - want).max())
        print(f'small picture, 暗部高光细节 {tone}: as the model; {(mp[..., 0] > 0).mean():.0%} of the cells lit, red up to +{(p.astype(int) - p0)[..., 0].max()}, {cyc / 1e6:.1f} M cycles')
    black = raw // 8; p0, *_ = thumb(mod, black, l8.VAL, 1, heap=0); p, rest, _, cyc = thumb(mod, black, l8.VAL, 1); assert np.array_equal(p, p0); print(f'no lamps: unchanged, {cyc / 1e6:.1f} M cycles')
    # reference: the build before this one changed the small picture (env L8_REF, default build 61, as step 62 was tested)
    ref = json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', os.environ.get('L8_REF', 'mod-menu61.json'))))
    for look, jpg in [(v, 1) for v in (0, 1, 3, 4, 5) if v != int(os.environ.get('L8_SKIP', -1))] + [(l8.VAL, 0)]:
        p, rest, calls, _ = thumb(mod, raw, look, jpg); q, rest2, _, _ = thumb(ref, raw, look, jpg); assert np.array_equal(p, q) and rest == none == rest2 and calls == 0, (look, jpg)
    print('other looks, no look, DNG: as build 61, no memory taken')


def map_bytes(mp):
    f = np.zeros((l8.HROWS, l8.HW), '<u2'); f[3:-3, 4:-4] = mp[..., 0] | mp[..., 1] << 8; return f.tobytes() + struct.pack('<I', l8.MAGIC)


def test_jpeg(mod, full):
    b = built_image(mod); mset = je.fm_set(b); luts = open(os.path.join(ROOT, 'mods', 'm9-plus', mod['replace']['LUTS/PROCESS/LUTS']), 'rb').read(); bad = 0; BUF = 0x400000                # between the strip buffers and the output of tools/jpegencodetest.py
    mp = l8.model_map(l8.lamp(field(7)))
    def pre(v): a = Asm(l8.PREVIEW); a.li('R0', v); a.rts(); return (l8.PREVIEW, a.assemble())
    sizes = [(5216, 64), (3840, 320), (2592, 320), (1728, 1152), (1280, 848)] + ([(5216, 3472)] if full else [])
    if '--only' in sys.argv: sizes = sizes[-1:]
    if '--size' in sys.argv: w = int(sys.argv[sys.argv.index('--size') + 1]); sizes = [x for x in sizes if x[0] == w]
    for W, H in sizes:
        P = lt.noise(H, W, W)
        if H > 2000: P = tuple(((p.astype(int) - 128) // 8 + 128 + np.arange(H)[:, None] * 60 // H).astype(np.uint8) for p in P)      # less noise: the file must stay below the picture in memory
        tab = lf.fix_table(l8.VAL - 1); base = lf.model_jpeg(*P, tab)
        for cs, g, dt, mode in ((0, 0, 0, 'halo'), (1, 2, 1, 'halo')) + (((0, 0, 0, 'no mark'), (0, 0, 0, 'time-out'), (0, 0, 0, 'other look')) if W == 1280 else ()):
            lk = 4 if mode == 'other look' else l8.VAL; con, sat = lf.con_byte(lk, cs, 7), lf.sat_byte(lk, cs); assert mode == 'other look' or sat == l8.SAT
            mb = map_bytes(mp); mb = mb[:-4] + bytes(4) if mode == 'no mark' else mb
            ex = lt.setup(luts, con, sat, cs) + [(BUF + l8.FIELD, mb), pre(0 if mode == 'time-out' else BUF)]
            j, _ = je.encode(b, mset, *P, look=3, grain=g, date=dt, extra=ex); n = je.encode.count
            w = list(base if lk == l8.VAL else lf.model_jpeg(*P, lf.fix_table(lk - 1)))
            if mode == 'halo': w = list(l8.model_jpeg(*w, mp, W))
            plain = np.abs(w[2].astype(int) - base[2]).mean()
            st = fx.model_stamp(W, H, fx.date_text(je.STAMP, dt)) if dt else None
            if st: w = list(fx.model_date(*w, st, 0))
            if g: w = list(fx.model_grain(*w, g, fx.to_hash(je.STAMP, 1), None, 0))
            want, _ = je.encode(b, mset, *w, extra=lt.setup(luts, 2, 2) + [pre(0)]); assert je.OUT + len(want) < lt.LUTS, 'the output runs into the tables'; same = j == want; bad += not same
            off, _ = je.encode(b, mset, *P, look=3, grain=g, date=dt, extra=ex[:-1] + [pre(0)]); cost = (n - je.encode.count & 0xffffffff) / (W * H / 128)
            print(f'JPG {W} x {H} cs {cs} grain {g} date {dt} {mode}: {"the same file as the model" if same else "DIFFERS"}; mean change Cr {plain:.1f}; halo {cost:.0f} cycles per 16 x 8', flush=True)
    return bad


def main():
    av = [x for x in sys.argv[1:] if x.endswith('.json')]; mod = json.load(open(av[0] if av else os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu62.json')))
    if '第 64 步' in mod['name']: import halo; halo.activate()
    else: l8.activate()
    if '第 81 步' in mod['name']: import look81; look81.activate()
    if '800T 红晕暗调自适应' in mod['name']: import haloadapt94; l8.model_map = haloadapt94.model_map94      # PR #7
    if '--jpeg' not in sys.argv: test_small(mod)            # the small picture is compared with build 61: only for builds up to 70
    bad = test_jpeg(mod, '--full' in sys.argv); print('all OK' if not bad else f'{bad} BAD'); return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
