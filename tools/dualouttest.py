#!/usr/bin/env python3
"""Check that a LUTS file still gives the stock dual-output correction table (the right half of the CCD).

Per shot the BF547 builds the 2048-word correction table for FPGA register 0x0f from the factory data DULOUTP:
0x62598 copies 0x4000 bytes from LUTS + hdr[12] (the spline weights) and parses DULOUTP, 0x62184 evaluates the
splines. Step 45 first overwrote these weights: the right half of every picture, DNG included, was noise.

Runs Leica's own two functions in the GDB Blackfin simulator with made-up DULOUTP data (the real data is in the
camera only), once with the stock LUTS and once with each file given, and compares the tables word by word.

    python3 tools/dualouttest.py mods/m9-plus/LUTS-t44 mods/m9-plus/LUTS-t46
"""
import math
import os
import random
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from awbtest import SIM, OBJCOPY, BF547, FIS, PROM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCK = os.path.join(ROOT, 'work', 'unpacked', 'LUTS', 'PROCESS', 'LUTS')
LO, HI = 0x20000, 0x400000
CODE, CAP, STACK, DUL, OBJ, OUT, LUTS = 0x1f0000, 0x1f8000, 0x1fe000, 0x200000, 0x210000, 0x220000, 0x280000
PARSE, EVAL = 0x62598, 0x62184
NISO, STEP = 17, 0x544


def duloutp(segs, rng):
    """segs = [(step, intervals)], coarse first, the last one for the darkest values; intervals + 3 control points each (Q10)"""
    d = bytearray(0x5a00)
    struct.pack_into('<I', d, 0, 0x20000)
    for i in range(NISO):
        w = [len(segs)]
        amp, ph = rng.uniform(40, 300), rng.uniform(0, 6)
        for step, n in segs:
            w += [step, n] + [round(1024 * amp * math.sin(ph + (k - 1) * step / 700)) for k in range(n + 3)]
        assert len(w) <= 64
        struct.pack_into(f'<{len(w)}i', d, STEP * i + 0x10, *w)
        d[STEP * i + 0x110] = d[STEP * i + 0x548] = 1
    struct.pack_into('<8i', d, 0x598c, 0, 900, 10, 1024, 60, 1024, 90, 1100)      # temperature factors: 1.0 at 11..60
    return bytes(d)


def run(luts, dul, iso, temp, fw, tmp):
    a = Asm(CODE)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x20)
    a.li('R0', DUL); a.li('R1', LUTS); a.li('R2', OBJ); a.call(PARSE)
    a.li('P0', CAP); a.st32('P0', 0, 'R0')
    a.li('R0', OUT); a.st32('SP', 0xc, 'R0'); a.li('R0', CAP + 8); a.st32('SP', 0x10, 'R0')
    a.li('R0', OBJ); a.li('R1', iso); a.li('R2', temp); a.call(EVAL)
    a.li('P0', CAP); a.li('R0', 0x600d); a.st32('P0', 4, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    img = bytearray(HI - LO)
    for addr, b in ((0x20000, fw), (CODE, code), (DUL, dul), (LUTS, luts)):
        assert addr == 0x20000 or not any(img[addr - LO:addr - LO + len(b)])
        img[addr - LO:addr - LO + len(b)] = b
    raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
    open(raw, 'wb').write(img)
    if os.path.exists(dump):
        os.remove(dump)
    subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                    '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', hex(CODE), raw, elf], check=True)
    env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
               M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
    subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                   capture_output=True, timeout=120, env=env)
    d = open(dump, 'rb').read()
    rc, done, flag = struct.unpack_from('<3I', d, CAP)
    assert done == 0x600d, 'harness did not finish'
    return rc, flag & 0xffff, struct.unpack_from('<2048h', d, OUT)


# layouts Leica's parser accepts (return code 0); together they use all 5 weight groups (the last step counts x16)
CONFIGS = [[(64, 16), (32, 8), (16, 4)], [(64, 16), (32, 8), (32, 2)], [(128, 8), (32, 8), (16, 4)],
           [(128, 8), (32, 8), (4, 16)], [(128, 8), (32, 8), (2, 32)]]


def main(files):
    if not files: raise SystemExit('usage: python3 tools/dualouttest.py LUTS-file ...')
    fw = open(BF547, 'rb').read()
    stock = open(STOCK, 'rb').read()
    bad = 0
    with tempfile.TemporaryDirectory() as tmp:
        ref = []
        rng = random.Random(46)
        for segs in CONFIGS:
            dul = duloutp(segs, rng)
            for iso in (0, 5, 16):
                for temp in (30, 75):
                    r = run(stock, dul, iso, temp, fw, tmp)
                    assert r[:2] == (0, 1) and len(set(r[2])) > 50 and max(map(abs, r[2])) < 400, (segs, r[0], r[1])
                    ref.append((dul, iso, temp, r))
        print(len(ref), 'stock tables, values', min(min(r[3][2]) for r in ref), '..', max(max(r[3][2]) for r in ref))
        for f in files:
            luts = open(f, 'rb').read()
            worst, n = 0, 0
            for dul, iso, temp, r in ref:
                g = run(luts, dul, iso, temp, fw, tmp)
                e = [a - b for a, b in zip(g[2], r[2])]
                n += g != r; worst = max(worst, max(map(abs, e)))
            bad += n > 0
            print(f'{"BAD" if n else "ok "} {f}: {n} of {len(ref)} tables differ from stock, largest error {worst}')
    return bad


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]) > 0)
