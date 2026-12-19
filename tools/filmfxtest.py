#!/usr/bin/env python3
"""Run the grain + date stamp code (tools/filmfx.py) in the GDB Blackfin simulator and compare every byte with
the models: noise tiles, strength tables, light planes, and the MCUs the JPEG encoder gets.
The stock encoder functions are stand-ins (set-up and start return, "next MCU" walks through a test picture).

    python3 tools/filmfxtest.py [--quick]
"""
import os
import random
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
from bfasm import Asm
from awbtest import SIM, OBJCOPY, FIS, PROM

LO, HI = 0x20000, 0x1f00000
CODE, OBJ, INFO, CAP, STACK = 0x200000, 0x100000, 0x110360, 0x130000, 0x1fe000
LGRAIN, LDATE, MCUS = 0x120000, 0x120004, 0x1900000
SAVED = ['R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5']
MARK = {r: 0x5a5a0000 + i for i, r in enumerate(SAVED)}


def build():
    a = fx.FAsm(CODE)
    for c in fx.CHUNKS:
        a.align(4); c(a, {'grain': LGRAIN, 'date': LDATE})
    code = a.assemble(); a.verify()
    return a, code


def stubs():
    s = Asm(fx.STOCK_SETUP); s.li('P0', CAP); s.st32('P0', 0x20, 'R0'); s.st32('P0', 0x24, 'R1'); s.st32('P0', 0x28, 'R2')
    s.ld32('R0', 'SP', 0xc); s.st32('P0', 0x2c, 'R0'); s.li('R0', 7); s.rts()
    t = Asm(fx.STOCK_START); t.li('R0', 1); t.rts()
    g = Asm(fx.STOCK_GET); g.li('P0', CAP); g.ld32('R0', 'P0', 0x30); g.li('R1', 256); g.add('R1', 'R1', 'R0'); g.st32('P0', 0x30, 'R1'); g.rts()
    return [(x.org, x.assemble()) for x in (s, t, g)]


def harness(lab, n, my0):
    a = Asm(0xf0000)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x20)
    for r in SAVED:
        a.li(r, MARK[r])
    a.li('R0', 0x1234567); a.st32('SP', 0xc, 'R0')
    a.li('R0', OBJ); a.li('R1', INFO); a.li('R2', 0x7654321); a.call(lab['fx_open'])
    a.li('P0', CAP); a.st32('P0', 0x34, 'R0')
    a.li('R0', OBJ); a.call(lab['fx_start'])
    a.li('P0', lab['fx_v'] + fx.V['my']); a.li('R0', my0); a.st32('P0', 0, 'R0')
    a.li('R0', n); a.li('P0', CAP); a.st32('P0', 0x38, 'R0')
    a.label('lp')
    a.li('R0', OBJ); a.call(lab['fx_get'])
    a.li('P0', CAP); a.ld32('R0', 'P0', 0x38); a.add7('R0', -1); a.st32('P0', 0x38, 'R0'); a.cmp('R0', '==', 0); a.if_cc('lp', neg=True)
    for i, r in enumerate(SAVED):
        a.mov('R0', r); a.st32('P0', 4 * i, 'R0')
    a.mov('R0', 'SP'); a.st32('P0', 0x1c, 'R0')
    a.li('R0', 0x600d); a.st32('P0', 0x40, 'R0')
    a.label('halt'); a.jump_s('halt')
    c = a.assemble(); a.verify()
    return c


def to_mcu(Y, Cb, Cr):
    h, w = Y.shape
    y = Y.reshape(h // 8, 8, w // 16, 2, 8).transpose(0, 2, 3, 1, 4).reshape(h // 8, w // 16, 128)
    c = [P.reshape(h // 8, 8, w // 16, 8).transpose(0, 2, 1, 3).reshape(h // 8, w // 16, 64) for P in (Cb, Cr)]
    return np.concatenate([y] + c, 2)


def picture(h, w, seed):
    rng = np.random.default_rng(seed); yy, xx = np.mgrid[0:h, 0:w]
    Y = np.clip(xx * 255 / w + rng.normal(0, 6, (h, w)), 0, 255)
    cy, cx = np.mgrid[0:h, 0:w // 2]
    Cb = np.clip(128 + 120 * np.sin(cx / 37.) * np.cos(cy / 29.), 0, 255); Cr = np.clip(128 + 120 * np.cos(cx / 53.), 0, 255)
    return [v.astype(np.uint8) for v in (Y, Cb, Cr)]


def run(lab, code, case, insns=400_000_000):
    W, H, stamp, grain, date, mono, r0, r1, count = (case[k] for k in 'W H stamp grain date mono r0 r1 count'.split())
    mw = (W + 15) // 16; pic = picture((r1 - r0) * 8, mw * 16, case['seed'])
    img = bytearray(HI - LO)
    def put(addr, b): img[addr - LO:addr - LO + len(b)] = b
    put(CODE, code)
    for o, b in stubs(): put(o, b)
    put(fx.NA, random.Random(5).randbytes(fx.FX_END - fx.NA))            # the memory is not empty at power on
    n = mw * (r1 - r0)
    put(0xf0000, harness(lab, n, r0))
    # hand-filled for this test of the step 45 code; Leica's encoder stores 2 * mw here (tools/jpegencodetest.py uses it)
    put(OBJ + 0x84, struct.pack('<I', mw)); put(INFO + 4, struct.pack('<2I', W, H)); put(INFO + 0x1c, stamp.encode() + b'\0')
    img[INFO + 0xec - LO] = 5 if mono else 2
    put(LGRAIN, struct.pack('<2I', grain, date)); put(CAP + 0x30, struct.pack('<I', MCUS))
    put(lab['fx_v'] + fx.V['count'], struct.pack('<I', count))
    data = to_mcu(*pic); put(MCUS, data.tobytes())
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', '0xf0000', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS=str(insns), M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM, M9_BODY=os.path.join(tmp, 'b'),
                   M9_NVRAM=os.path.join(tmp, 'n'), M9_RTC=os.path.join(tmp, 'r'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf], capture_output=True, timeout=900, env=env)
        d = open(dump, 'rb').read()
    assert struct.unpack_from('<I', d, CAP + 0x40)[0] == 0x600d, f'did not finish {r.stderr[-300:]!r}'
    assert struct.unpack_from('<7I', d, CAP) == tuple(MARK[r] for r in SAVED)
    assert struct.unpack_from('<I', d, CAP + 0x1c)[0] == STACK - 0x20
    assert struct.unpack_from('<4I', d, CAP + 0x20) == (OBJ, INFO, 0x7654321, 0x1234567) and struct.unpack_from('<I', d, CAP + 0x34)[0] == 7
    # models
    out = np.frombuffer(d, np.uint8, n * 256, MCUS).reshape(r1 - r0, mw, 256)
    full = [np.zeros((r1 * 8, mw * 16 // k), np.uint8) for k in (1, 2, 2)]
    for f, p in zip(full, pic): f[r0 * 8:] = p
    if date:
        st = fx.model_stamp(W, H, fx.date_text(stamp, date))
        if st is not None:
            pad = [np.pad(f, ((0, max(0, st[0]['y0'] + st[0]['rh'] - f.shape[0])), (0, 0))) for f in full]
            m = st[0]['rw'] * st[0]['rh']
            for nm, base, p in zip('RGB', (fx.PR, fx.PG, fx.PC), st[1:]):
                g = np.frombuffer(d, np.uint8, m, base).reshape(p.shape)
                assert (g == p).all(), (nm, 'plane differs', int((g != p).sum()), np.argwhere(g != p)[:3].tolist())
            full = [p[:f.shape[0]] for p, f in zip(fx.model_date(*pad, st, mono), full)]
    if grain:
        t = fx.model_tiles(grain)
        for nm, base, v in zip('AB', (fx.NA, fx.NB), t):
            g = np.frombuffer(d, '<i2', v.size, base).reshape(v.shape); assert (g == v).all(), (nm, 'tile differs', int((g != v).sum()))
        S, C = fx.model_strength(grain)
        for base, v in ((fx.SY, S), (fx.SC, C)):
            g = np.frombuffer(d, '<u4', 256, base); assert (g == v * 65537).all(), ('strength', np.argwhere(g != v * 65537)[:3].tolist(), g[:4], v[:4])
        full = fx.model_grain(*full, grain, fx.to_hash(stamp, count + 1), t, mono)
    want = to_mcu(*[f[r0 * 8:] for f in full])
    bad = int((want != out).sum())
    ch = int((want != data).sum())
    assert bad == 0, ('MCU bytes differ', bad, np.argwhere(want != out)[:5].tolist())
    return ch, n


def main():
    a, code = build(); lab = a.labels
    print('code', len(code), 'bytes')
    S = '2026:12:16 14:32:05'
    base = dict(W=640, H=640, stamp=S, grain=0, date=0, mono=0, r0=0, r1=80, count=0, seed=1)
    cases = [dict(base), dict(base, grain=1), dict(base, grain=2, count=7), dict(base, grain=3, count=99, seed=2), dict(base, date=1), dict(base, date=3, grain=2),
             dict(base, W=1728, H=1152, date=2, r0=120, r1=144), dict(base, W=1728, H=1152, date=1, grain=1, mono=1, r0=120, r1=144),
             dict(base, W=200, H=200, date=4, r1=25)]
    for k, s in ((1, "1907:03:08 04:59:11"), (2, "2078:11:30 00:00:00"), (3, S), (4, "2026:10:09 23:57:48")):
        cases.append(dict(base, W=5216, H=3472, stamp=s, date=k, grain=k % 4, r0=386, r1=414, seed=k))
    if '--quick' in sys.argv: cases = cases[:6]
    for c in cases:
        t = time.time(); ch, n = run(lab, code, c)
        print(f"ok {c['W']}x{c['H']} grain {c['grain']} date {c['date']} mono {c['mono']}: {n} MCUs, {ch} bytes changed, {time.time() - t:.0f} s")
    print('all the same as the models')


if __name__ == '__main__':
    main()
