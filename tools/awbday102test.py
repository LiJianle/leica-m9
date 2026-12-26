#!/usr/bin/env python3
"""Step 102: the whole AWB (Leica's estimator + steps 11, 33, 102, 105, 107, 109) of a built image in the GDB Blackfin simulator, on many
metering grids in one run, against the Python models, bit for bit:
- every grid runs twice, through Leica's own function (stock gains) and through `awb`, with the switch on;
- grids: the ones the camera stored for the owner's shots and the 9 public photos (work/refset/fpga459.npz, public DNGs),
  each with its own settings and with other brightnesses, plus synthetic scenes (tools/awbtest.py), flat and black ones;
- switch off, and preset / manual white balance: Leica's gains, untouched;
- registers the caller keeps, and the stack, unchanged.
Counter-example: `--expect 102` on build 101 must report mismatches in daylight, `--expect 105` on build 104 and `--expect 107` on build 106, `--expect 109` on build 108 too.

    python3 tools/awbday102test.py [MOD.json] [--expect 102 | 105 | 107 | 109]
"""
import json
import os
import random
import struct
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import awbday102 as D
import awbedge
import awbpatch
import awbtest
from awbtest import FIS, OBJCOPY, PROM, SIM
from bfasm import Asm
from pixopts import ROOT, built_image

LO, HARN = 0x20000, 0x800000
TUN, CAL, WORK, STACK, CAP = 0x810000, 0x811800, 0x812000, 0x8ff000, 0x801000
SBS, GR = 0xa00000, 0xc00000
KEEP = {'R7': 0x5a5a0007, 'P3': 0x5a5a0013, 'P4': 0x5a5a0014, 'P5': 0x5a5a0015}


def switch_addr(img, awb):
    p = Asm(awb); awbpatch.emit(p, edge=True); p.label('awb_edge'); p.align(4); p.label('awb_on'); c = p.assemble(); w = p.labels['awb_on']
    for i in range(0, len(c) - 8, 2):
        if struct.unpack_from('<H', c, i + 2)[0] == w & 0xffff and struct.unpack_from('<H', c, i + 6)[0] == w >> 16 and c[i:i + 2] == img[awb - LO + i:awb - LO + i + 2]:
            g = lambda k: struct.unpack_from('<H', img, awb - LO + i + k)[0]
            return g(2) | g(6) << 16
    raise SystemExit('awb_on not found')


def run(img, entry, sbs, grids, cal, on, sw):
    n = len(grids); end = GR + 3600 * n; im = bytearray(end - LO); im[:len(img)] = img
    im[sw - LO:sw - LO + 4] = struct.pack('<I', on); im[CAL - LO:CAL - LO + 16] = cal
    for i, (s, g) in enumerate(zip(sbs, grids)):
        im[SBS + 64 * i - LO:SBS + 64 * i - LO + len(s)] = s; im[GR + 3600 * i - LO:GR + 3600 * (i + 1) - LO] = np.asarray(g).astype('<u2').tobytes()
    a = Asm(HARN); a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x20)
    a.li('R0', TUN); a.call(0xabd78); a.li('R4', n); a.li('R5', SBS); a.li('R6', GR)
    for r, v in KEEP.items():
        a.li(r, v)
    a.label('l'); a.li('R3', TUN); a.st32('SP', 0xc, 'R3'); a.li('R3', WORK); a.st32('SP', 0x10, 'R3')
    a.mov('R0', 'R5'); a.li('R1', CAL); a.mov('R2', 'R6'); a.call(entry)
    a.li('R0', 64); a.add('R5', 'R5', 'R0'); a.li('R0', 3600); a.add('R6', 'R6', 'R0'); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('l', neg=True)
    a.li('P0', CAP)
    for i, r in enumerate(['SP', 'FP'] + list(KEEP)):
        a.mov('R0', r); a.st32('P0', 4 + 4 * i, 'R0')
    a.li('R0', 0x600d); a.st32('P0', 0, 'R0'); a.label('halt'); a.jump_s('halt'); c = a.assemble(); im[HARN - LO:HARN - LO + len(c)] = c
    with tempfile.TemporaryDirectory() as t:
        f = lambda x: os.path.join(t, x); open(f('i.bin'), 'wb').write(im)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}', '--rename-section',
                        '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', f('i.bin'), f('i.elf')], check=True)
        env = dict(os.environ, M9_STOP_AT_HALT='1', M9_MAX_INSNS='4000000000', M9_DUMP=f('d.bin'), M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=f('b'), M9_NVRAM=f('n'), M9_RTC=f('r'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', f('i.elf')], capture_output=True, timeout=300, env=env)
        d = open(f('d.bin'), 'rb').read()
    v = struct.unpack_from('<7I', d, CAP); assert v[0] == 0x600d, r.stderr[-300:]
    assert v[1:] == (STACK - 0x20, STACK) + tuple(KEEP.values()), [hex(x) for x in v]
    return [struct.unpack_from('<3H', d, SBS + 64 * i + 0xf) for i in range(n)]


def cases(rng):
    sbs, gs = [], []
    def add(sb, g, bv=None):
        s = bytearray(sb)
        if bv is not None:
            struct.pack_into('<h', s, 0x21, bv)
        sbs.append(bytes(s)); gs.append(np.clip(np.asarray(g).reshape(600, 3), 0, 16383).astype(int))
    p = os.path.join(ROOT, 'work', 'refset', 'fpga459.npz'); cal = struct.pack('<8H', 1732, 3382, 4061, 4090, 1402, 1298, 2308, 2344)
    if not os.path.exists(p): print('NOTE: work/refset/fpga459.npz is missing: the 659 cases from real photos are left out')
    else:
        z = np.load(p)
        for i in range(459):
            sb = bytearray(z['SB'][i].astype(np.uint8).tobytes()); sb[0x19] = 0; add(sb, z['W'][i])
        for i in rng.sample(range(459), 200):
            sb = bytearray(z['SB'][i].astype(np.uint8).tobytes()); sb[0x19] = 0; add(sb, z['W'][i], rng.choice([767, 768, 1100, 1152, 1279, 1280, 1400, 1535, 1536, 2500, -300, 32767, -32768]))
    for i in range(120):
        st, g = awbtest.scene(rng); sb = bytearray(37); sb[9] = rng.choice([3, 8, 12, 16]); add(sb, g, rng.randint(-600, 2600))
    for g in ([(0, 0, 0)] * 600, [(16383,) * 3] * 600, [(2000, 4000, 3000)] * 600, [(9000, 3000, 300)] * 600, [(300, 3000, 9000)] * 600):
        for bv in (0, 1000, 1400, 2000):
            sb = bytearray(37); sb[9] = 4; add(sb, g, bv)
    return sbs, gs, cal


def main():
    mod = next((x for x in sys.argv[1:] if x.endswith('.json')), os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu102.json'))
    m = json.load(open(mod)); img = bytes(built_image(m)); awb = D.awb_addr(img); sw = switch_addr(img, awb)
    new = '第 102 步' in m['name'] or '--expect' in sys.argv; cap = '第 109 步' in m['name'] or '109' in sys.argv; warm = cap or '第 107 步' in m['name'] or '107' in sys.argv; floor = D.FLOOR105 if warm or '第 105 步' in m['name'] or '105' in sys.argv else D.FLOOR; rng = random.Random(102)
    sbs, gs, cal = cases(rng); st = run(img, awbpatch.AWB_STOCK, sbs, gs, cal, 1, sw); got = run(img, awb, sbs, gs, cal, 1, sw)
    bad = lim = 0
    for s, g, a, b in zip(sbs, gs, st, got):
        G = [tuple(int(v) for v in c) for c in g]; bv = struct.unpack_from('<h', s, 0x21)[0]
        old = awbedge.model(a, s[9], G); want = D.model(a, s[9], G, bv, floor, warm, cap) if new else old
        lim += want != old
        if b != tuple(want):
            bad += 1
            if bad < 4:
                print('MISMATCH bv', bv, 'stock', a, 'got', b, 'want', want)
    print(f'{len(gs)} grids: {bad} mismatches; the daylight limit acted on {lim}')
    k = 60; off = run(img, awb, sbs[:k], gs[:k], cal, 0, sw)
    other = []
    for i, s in enumerate(sbs[:k]):
        s = bytearray(s); s[0x19] = 1 + i % 3; other.append(bytes(s))
    st2 = run(img, awbpatch.AWB_STOCK, other, gs[:k], cal, 1, sw); got2 = run(img, awb, other, gs[:k], cal, 1, sw)
    ok = off == st[:k] and got2 == st2; print('switch off and other WB modes: ' + ('Leica\'s gains, untouched' if ok else 'CHANGED'))
    if bad or not ok:
        sys.exit(1)
    print('all OK')


if __name__ == '__main__':
    main()
