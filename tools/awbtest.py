#!/usr/bin/env python3
"""Run the AWB refinement code (tools/awbpatch.py) in the GDB Blackfin simulator and compare it,
bit for bit, with the Python reference awbpatch.model() on synthetic 30x20 grids.

    python3 tools/awbtest.py [N]        # N random scenes (default 300) plus fixed edge cases

The test image holds: a harness at 0x20000, the AWB code, the firmware's own __udivsi3 copied to
0xb4a4c, and a stub at 0xaba68 standing in for the stock estimator (it stores given stock gains into
sb and records the arguments it was passed, so the pass-through is checked too).
"""
import os
import random
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import awbpatch

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SIM = os.path.join(ROOT, 'emu/build-sim/sim/bfin/run')
OBJCOPY = os.environ.get('OBJCOPY', '/opt/homebrew/opt/binutils/bin/objcopy')
BF547 = os.path.join(ROOT, 'work/unpacked/BF547')
FIS = os.path.join(ROOT, 'emu/work/t3/fis.bin')
PROM = os.path.join(ROOT, 'emu/work/t3/prom.bin')
os.environ.setdefault('M9_STOP_AT_HALT', '1')               # every test that uses SIM: stop at the final "halt: jump halt"
LO, HI = 0x20000, 0x100000
SB, CALIB, STOCKG, CAP, GRID, WORK, TUNING, STACK = 0xe0000, 0xe0100, 0xe0200, 0xe0300, 0xe1000, 0xe8000, 0xea000, 0xfe000
SAVED = ['R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5', 'FP']
MARK = {r: 0x5a5a0000 + 0x111 * (i + 1) for i, r in enumerate(SAVED)}


def build_image(flag_off=0):
    a = Asm(LO)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.add7('SP', -0x20)
    a.li('R3', TUNING); a.st32('SP', 0xc, 'R3'); a.li('R3', WORK); a.st32('SP', 0x10, 'R3')
    # callee-saved registers get marker values; they must come back unchanged (Blackfin C ABI)
    for r in SAVED:
        a.li(r, MARK[r])
    a.mov('P0', 'SP'); a.mov('R3', 'P0'); a.li('P0', CAP); a.st32('P0', 0x3c, 'R3')   # SP before
    a.li('R0', SB); a.li('R1', CALIB); a.li('R2', GRID)
    a.call('awb')
    a.li('P0', CAP); a.st32('P0', 0x10, 'R0')                 # return value
    for i, r in enumerate(SAVED):
        if r.startswith('R'):
            a.st32('P0', 0x18 + 4 * i, r)
        else:
            a.mov('R3', r); a.st32('P0', 0x18 + 4 * i, 'R3')
    a.mov('R3', 'SP'); a.st32('P0', 0x38, 'R3')               # SP after
    a.li('R0', 0x600d); a.st32('P0', 0x14, 'R0')              # done marker
    a.label('halt'); a.jump_s('halt')                        # the instruction cap stops the run
    awbpatch.emit(a)
    a.align(4)
    a.label('awb_on'); a.data(struct.pack('<I', 0 if flag_off else 1))
    code = a.assemble()
    a.verify()

    # stub for the stock estimator at 0xaba68: copy 6 stock-gain bytes into sb+0xf, record R1, R2
    # and the two stack args, return 0x1234
    s = Asm(awbpatch.AWB_STOCK)
    s.li('P0', CAP); s.st32('P0', 0, 'R1'); s.st32('P0', 4, 'R2')
    s.ld32('R3', 'SP', 0xc); s.st32('P0', 8, 'R3'); s.ld32('R3', 'SP', 0x10); s.st32('P0', 0xc, 'R3')
    s.li('P1', STOCKG); s.mov('P2', 'R0')
    for i in range(6):
        s.ldb('R3', 'P1', i); s.stb('P2', 0xf + i, 'R3')
    s.li('R0', 0x1234); s.rts()
    stub = s.assemble(); s.verify()

    img = bytearray(HI - LO)
    img[0:len(code)] = code
    img[awbpatch.AWB_STOCK - LO:awbpatch.AWB_STOCK - LO + len(stub)] = stub
    fw = open(BF547, 'rb').read()
    ud = fw[awbpatch.UDIV - 0x20000:awbpatch.UDIV - 0x20000 + 0x1e]
    img[awbpatch.UDIV - LO:awbpatch.UDIV - LO + len(ud)] = ud
    return img


def run(img, sb_mode, iso, stock, grid, tmp):
    im = bytearray(img)
    sb = bytearray(0x40)
    sb[9] = iso; sb[0x19] = sb_mode
    sb[0xf:0x15] = b'\xee' * 6                                     # must be overwritten by the stub
    im[SB - LO:SB - LO + 0x40] = sb
    im[STOCKG - LO:STOCKG - LO + 6] = struct.pack('<3H', *stock)
    im[GRID - LO:GRID - LO + 6 * len(grid)] = b''.join(struct.pack('<3H', *c) for c in grid)
    raw, elf = os.path.join(tmp, 'img.bin'), os.path.join(tmp, 'img.elf')
    open(raw, 'wb').write(im)
    subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address',
                    f'.data={LO:#x}', '--rename-section', '.data=.text,alloc,load,code,contents',
                    '--set-start', f'{LO:#x}', raw, elf], check=True)
    dump = os.path.join(tmp, 'ddr.bin')
    if os.path.exists(dump):
        os.remove(dump)
    env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
               M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'),
               M9_RTC=os.path.join(tmp, 'rtc.txt'))
    r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=120, env=env)
    if not os.path.exists(dump):
        raise SystemExit(f'no dump; rc {r.returncode}: {r.stderr[-600:]!r}')
    with open(dump, 'rb') as f:
        f.seek(SB + 0xf); gains = struct.unpack('<3H', f.read(6))
        f.seek(CAP); r1, r2, a4, a5, ret, done = struct.unpack('<6I', f.read(24))
        saved = struct.unpack('<8I', f.read(32)); sp_after, sp_before = struct.unpack('<2I', f.read(8))
        f.seek(GRID); grid_after = f.read(6 * len(grid))
    assert done == 0x600d, 'harness did not finish'
    assert saved == tuple(MARK[r] for r in SAVED), 'callee-saved register changed: ' + str([hex(v) for v in saved])
    assert sp_after == sp_before, ('SP changed', hex(sp_before), hex(sp_after))
    assert grid_after == bytes(im[GRID - LO:GRID - LO + 6 * len(grid)]), 'grid was modified'
    assert (r1, r2, a4, a5, ret) == (CALIB, GRID, TUNING, WORK, 0x1234), (hex(r1), hex(r2), hex(a4), hex(a5), hex(ret))
    return gains


def scene(rng):
    """random grid: an illuminant, some grey surfaces, coloured surfaces, dark and clipped cells"""
    ill = (rng.uniform(0.35, 0.75), 1.0, rng.uniform(0.3, 0.8))       # sensor R/G, B/G of white
    bright = rng.uniform(800, 9000)
    grey_frac = rng.choice([0.0, 0.02, 0.1, 0.3, 0.6, 0.9])
    grid = []
    for _ in range(600):
        lv = bright * rng.uniform(0.02, 1.8)
        if rng.random() < grey_frac:
            refl = [1 + rng.gauss(0, 0.04) for _ in range(3)]
        else:
            refl = [rng.uniform(0.1, 1.6) for _ in range(3)]
        c = [int(min(max(lv * ill[i] * refl[i] + rng.gauss(0, 20), 0), 0x3fff)) for i in range(3)]
        grid.append(tuple(c))
    # stock estimate near the true illuminant, with some error
    def gq(x): return max(0x4000, min(0xffff, int(0x4000 * x)))
    er, eb = rng.uniform(0.85, 1.15), rng.uniform(0.85, 1.15)
    gr, gb = er / ill[0], eb / ill[2]
    m = min(gr, gb)
    if m < 1:
        stock = (gq(gr / m), gq(1 / m), gq(gb / m))
    else:
        stock = (gq(gr), 0x4000, gq(gb))
    return stock, grid


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    rng = random.Random(20261210)
    img_on, img_off = build_image(0), build_image(1)
    cases = []
    flat = [(2000, 4000, 3000)] * 600
    cases.append(('all grey', 0, 5, (0x8000, 0x4000, 0x6000), flat))
    cases.append(('no valid cells', 0, 5, (0x8000, 0x4000, 0x6000), [(50, 60, 70)] * 600))
    cases.append(('all clipped', 0, 5, (0x8000, 0x4000, 0x6000), [(16383, 16383, 16383)] * 600))
    cases.append(('high ISO thr', 0, 16, (0x8000, 0x4000, 0x6000), [(450, 900, 600)] * 600))
    cases.append(('sG > 1', 0, 5, (0x4000, 0x5000, 0x9000), flat))
    cases.append(('max gains', 0, 5, (0xffff, 0x4000, 0xffff), [(1000, 4000, 1000)] * 600))
    cases.append(('preset mode', 1, 5, (0x8000, 0x4000, 0x6000), flat))
    cases.append(('manual mode', 2, 5, (0x8000, 0x4000, 0x6000), flat))
    for i in range(n):
        st, g = scene(rng)
        cases.append((f'random {i}', 0, rng.choice([3, 8, 12, 16]), st, g))
    bad = changed = 0
    big = 0.0
    with tempfile.TemporaryDirectory() as tmp:
        for name, mode, iso, stock, grid in cases:
            got = run(img_on, mode, iso, stock, grid, tmp)
            want = awbpatch.model(stock, iso, grid) if mode == 0 else stock
            if got != want:
                bad += 1
                print(f'MISMATCH {name}: sim {got} model {want} stock {stock}')
            if got != tuple(stock):
                changed += 1
                for s_, g_ in zip(stock, got):
                    big = max(big, abs(g_ / s_ - 1))
            off = run(img_off, mode, iso, stock, grid, tmp)
            if off != tuple(stock):
                bad += 1
                print(f'SWITCH OFF NOT STOCK {name}: {off} vs {stock}')
    print(f'{len(cases)} cases, {bad} mismatches; refinement changed {changed} cases, largest single-gain change {big:.1%}')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
