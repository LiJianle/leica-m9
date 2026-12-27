#!/usr/bin/env python3
"""Step 121 (tools/nrall121.py): the part of the image chip's `Set` that chooses noise reduction and sharpening, run in the
GDB Blackfin simulator with the build's own code and tables, with nr_hook of the build in front of it.

Every 锐度 (5) x ISO (13) x 高 ISO 降噪 off / on x JPG size (code 0, 1, 4):
  switch off               A, B, mode as the factory firmware gives them (its code, its tables)
  switch on                the same, but A = 0 / B = 4 from ISO 400 on; sharpening mode untouched
  锐度 标准, switch on       also the same as build 119
Everything else in the chip's memory block stays as the factory code leaves it, and so does the border Leica's own function
(0xfeb1664e, run too) adds up. The four copies (two chips, two cores) have the same bytes.

    python3 tools/nrall121test.py MOD.json          build 119 and older ones fail
"""
import shutil
import json
import os
import struct
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
import hottest as H
import nrall121 as N
from bfasm import Asm
from pixopts import ROOT, built_image

LO, CODE, L2, ARG, CAP, STACK, REC, HOOK = 0x20000, 0x30000, 0xe1000, 0xe3000, 0xe4000, 0xfe000, 0xe5000, 0x2bd40
SEG = 0xfeb16000
ALL = [(s, i, n, r) for r in (0, 1, 4) for n in (0, 1) for s in range(5) for i in range(13)]
STOCK = os.path.join(ROOT, 'work', 'unpacked', 'BF561')


def chip(m, name):
    d = bytearray(open(os.path.join(STOCK, name), 'rb').read())
    for p in m['patches'] if m else []:
        if p['file'] == f'BF561/{name}': o, a, b = int(p['offset'], 16), bytes.fromhex(p['orig']), bytes.fromhex(p['new']); assert d[o:o + len(a)] == a; d[o:o + len(b)] = b
    return bytes(d)


def segment(d, name, core):
    """the code around `Set` of core 0 / 1"""
    base = SEG if core == 0 else SEG + (0xfeb1d2d8 if name == 'bf0' else 0xfeb1d2e0) - 0xfeb16a28
    for o, a, c, fl, x in bf561.blocks(name):
        if x is not None and not fl & 0x10 and a <= base + 0x600 and base + 0x1000 <= a + c: i = o + 10 + base - a; return bytes(0x600) + d[i + 0x600:i + 0x1000]
    raise SystemExit('Set not in one block')


def luts(m): return open(os.path.join(ROOT, 'mods', 'm9-plus', m['replace']['LUTS/PROCESS/LUTS']), 'rb').read() if m else N.stock_luts()


def run(seg, img, tab, case, tmp, k):
    """nr_hook of this program (None: the 锐度 itself), then Set from 0xfeb16a24 to 0xfeb16aa4 -> memory block"""
    s, iso, nr, res = case
    def body(a):
        if img is not None:
            a.li('P5', REC); a.call(N.HOOK - 0); a.li('P0', L2 + 0x65c); a.st32('P0', 0, 'R0')
        a.li('P5', L2); a.li('P0', STACK - 0x100); a.mov('SP', 'P0'); a.li('P0', STACK - 0x40); a.mov('FP', 'P0'); a.li('R0', ARG); a.st32('SP', 0x34, 'R0'); a.st32('SP', 0x38, 'R0'); a.li('R6', ARG + 0x200); a.li('R7', 0); a.li('R0', 0x40); a.li('R1', 0); a.li('R2', 0x40); a.li('R3', 0)
        a.jump_l(CODE + 0xa24)
        a.label('back')
    a = Asm(LO); a.li('P0', STACK); a.mov('SP', 'P0'); body(a); a.li('P0', CAP); a.li('R0', 0x600d); a.st32('P0', 0, 'R0'); a.label('h'); a.jump_s('h'); c = a.assemble(); back = a.addr('back')
    d = bytearray(0xe0000); put = lambda x, b: d.__setitem__(slice(x - LO, x - LO + len(b)), b); assert len(c) < 0x400; put(LO, c); put(CODE, seg); j = Asm(CODE + 0xaa4); j.jump_l(back); put(CODE + 0xaa4, j.assemble())
    if img is not None: put(HOOK, img[HOOK - LO:HOOK - LO + 0x44]); put(N.NR_ON, struct.pack('<I', nr)); put(REC + 0x444, bytes([s]))
    b = bytearray(0xa00); b[0x65c:0x660] = struct.pack('<I', s); b[8:12] = struct.pack('<I', res); b[0x78:0x7c] = struct.pack('<I', iso)
    b[0x4e4:0x518] = tab[0x47c:0x4b0]; b[0x274:0x378] = tab[0x20c:0x310]; b[0x378:0x47c] = tab[0x310:0x414]; b[0x674:0x778] = tab[0x5f8:0x6fc]; put(L2, bytes(b)); put(ARG, bytes(range(1, 255)) * 4)
    t = os.path.join(tmp, str(k)); os.makedirs(t, exist_ok=True); H.HI = LO + len(d); l2, arg, cap = H.run(bytes(d), t, [(L2, 0xa00), (ARG, 0x400), (CAP, 4)]); shutil.rmtree(t); assert cap == struct.pack('<I', 0x600d), (case, 'did not come back')
    return l2, arg


def main():
    mod = sys.argv[1]; m = json.load(open(mod)); old = json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu119.json'))); img, img9 = bytes(built_image(m)), bytes(built_image(old)); bad = []
    d = {n: chip(m, n) for n in ('bf0', 'bf1')}; S = [segment(d[n], n, c) for n in d for c in (0, 1)]
    for lo, n in ((N.SET1, N.SET1_END - N.SET1), (N.SET2, N.SET2_CALL - N.SET2)):
        if len({s[lo - SEG:lo - SEG + n] for s in S}) != 1: bad.append(f'the four copies differ at {lo:#x}')
    st, s9 = segment(chip(None, 'bf0'), 'bf0', 0), segment(chip(old, 'bf0'), 'bf0', 0); T, T0, T9 = luts(m), luts(None), luts(old)
    F = lambda b: struct.unpack_from('<I', b, 0x238)[0:1] + struct.unpack_from('<I', b, 0x23c) + struct.unpack_from('<I', b, 0x658)
    def one(k):
        case = ALL[k]; s, iso, nr, res = case; r = []; got = run(S[0], img, T, case, tmp, f'n{k}'); ref = run(st, None, T0, case, tmp, f's{k}'); g, w = F(got[0]), F(ref[0])
        want = (0, 4, w[2]) if nr and iso >= 4 else w
        if g != want: r.append(f'锐度 {s}, ISO index {iso}, 降噪 {nr}, size {res}: A B mode {g}, not {want}')
        x = {i & ~3 for i in range(0xa00) if got[0][i] != ref[0][i]} - {0x238, 0x23c, 0x65c} - ({i & ~3 for i in range(0x274, 0x47c)} | set(range(0x674, 0x778, 4)))
        if g == w and (x or got[1] != ref[1]): r.append(f'锐度 {s}, ISO index {iso}, 降噪 {nr}, size {res}: other memory differs {sorted(map(hex, x))}')
        if s == 2 and nr:
            q = run(s9, img9, T9, case, tmp, f'o{k}')
            if F(q[0]) != g or q[1] != got[1]: r.append(f'锐度 标准, ISO index {iso}, size {res}: not as build 119 {F(q[0])}')
        return r
    with tempfile.TemporaryDirectory(prefix='m9nr-') as tmp, ThreadPoolExecutor(4) as x:
        for r in x.map(one, range(len(ALL))): bad += r
    print(f'nrall121test: {len(ALL)} cases, ' + ('all OK' if not bad else f'{len(bad)} BAD: ' + '; '.join(bad[:4]))); sys.exit(1 if bad else 0)


if __name__ == '__main__': main()
