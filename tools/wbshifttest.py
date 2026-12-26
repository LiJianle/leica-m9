#!/usr/bin/env python3
"""Run wbs_gain (tools/wbshift.py) in the GDB Blackfin simulator and compare it bit for bit with
wbshift.model() for random gains and every shift; also checks the callee-saved registers, SP, the
displaced load (R0 = B[P3 + 0x4204]) and that only sb+0xf..0x14 change.

    python3 tools/wbshifttest.py [N] [MOD.json]      with a build: the code the build calls at 0xb01cc; without: fresh from tools/wbshift.py
"""
import json, os, random, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import wbshift
from awbtest import SIM, OBJCOPY, BF547, FIS, PROM, LO, HI
from awbpatch import UDIV
from infocells import call_target
from pixopts import built_image

SB, OBJ, CAP, CASES, STACK = 0xe0000, 0xe1000, 0xe0300, 0xe8000, 0xfe000
SITE, HARN = 0xb01cc, 0xf4000                  # Leica's code calls wbs_gain here; where the test program goes when a whole build is loaded
SAVED = ['R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5', 'FP']


def build(cases, mod=None):
    """cases: list of (gR, gG, gB, a, g); results at CASES + 16*i: gains (3 u16), R0 (u32)"""
    fw = open(BF547, 'rb').read(); gain = val = None
    if mod:                                    # the build's own code, and the address of its two shift values (the constant it loads into P4)
        fw = bytes(built_image(json.load(open(mod)))); gain = call_target(fw, SITE); h = struct.unpack_from('<16H', fw, gain - LO)
        half = {x: h[i + 1] for i, x in enumerate(h[:-1]) if x in (0xe10c, 0xe14c)}; val = half[0xe14c] << 16 | half[0xe10c]
    call = lambda: a.call(gain or 'wbs_gain'); addr = lambda: a.li('P2', val) if mod else a.la('P2', 'wbs_val')
    a = Asm(HARN if mod else LO)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.add7('SP', -0x20)
    a.li('R7', len(cases)); a.li('P4', CASES)
    a.label('loop')
    # copy gains into sb, the shift into wbs_val
    a.li('P1', SB); a.ldw('R0', 'P4', 0); a.stb('P1', 0xf, 'R0'); a.lsr('R0', 8); a.stb('P1', 0x10, 'R0')
    a.ldw('R0', 'P4', 2); a.stb('P1', 0x11, 'R0'); a.lsr('R0', 8); a.stb('P1', 0x12, 'R0')
    a.ldw('R0', 'P4', 4); a.stb('P1', 0x13, 'R0'); a.lsr('R0', 8); a.stb('P1', 0x14, 'R0')
    addr(); a.ldw('R0', 'P4', 6, signed=True); a.st32('P2', 0, 'R0'); a.ldw('R0', 'P4', 8, signed=True); a.st32('P2', 4, 'R0')
    a.st32('SP', 0x10, 'R7'); a.mov('R0', 'P4'); a.st32('SP', 0x14, 'R0')
    for i, r in enumerate(SAVED[:-1]):
        a.li(r, 0x5a5a0000 + i)
    a.li('R4', SB); a.li('P3', OBJ)
    a.mov('R0', 'SP'); a.li('P0', CAP); a.st32('P0', 0, 'R0')
    call()
    a.li('P0', CAP); a.st32('P0', 4, 'R0')
    a.mov('R0', 'SP'); a.st32('P0', 8, 'R0')
    a.li('R1', SB); a.cmp('R4', '==', 'R1'); a.li('R0', 1); a.if_cc('r4ok'); a.li('R0', 0); a.label('r4ok'); a.st32('P0', 0xc, 'R0')
    for i, r in enumerate(SAVED[1:-1]):
        a.mov('R0', r); a.st32('P0', 0x10 + 4 * i, 'R0')
    a.ld32('R7', 'SP', 0x10); a.ld32('P4', 'SP', 0x14)
    a.li('P1', SB)
    for k, off in enumerate((0xf, 0x11, 0x13)):
        a.ldb('R0', 'P1', off); a.ldb('R1', 'P1', off + 1); a.shl('R1', 8); a.or_('R0', 'R0', 'R1'); a.stw('P4', 0x10 + 2 * k, 'R0')
    a.li('P0', CAP); a.ld32('R0', 'P0', 4); a.st32('P4', 0x18, 'R0')
    a.ld32('R0', 'P0', 0); a.ld32('R1', 'P0', 8); a.sub('R0', 'R0', 'R1'); a.st32('P4', 0x1c, 'R0')
    a.ld32('R0', 'P0', 0xc); a.st32('P4', 0x20, 'R0')
    for i in range(len(SAVED) - 2):
        a.ld32('R0', 'P0', 0x10 + 4 * i); a.st32('P4', 0x24 + 4 * i, 'R0')
    a.add7('P4', 0x3c); a.add7('P4', 0x4)
    a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('loop', neg=True)
    a.li('P0', CAP); a.li('R0', 0x600d); a.st32('P0', 0x40, 'R0')
    a.label('halt'); a.jump_s('halt')
    if not mod: wbshift.emit_gain(a); a.align(4); a.label('wbs_val'); a.data(bytes(8))
    code = a.assemble(); a.verify(); img = bytearray(HI - LO)
    if mod: img[:] = fw[:HI - LO].ljust(HI - LO, b'\0'); assert HARN + len(code) < STACK - 0x400 and CASES + 0x40 * len(cases) <= HARN; img[HARN - LO:HARN - LO + len(code)] = code
    else: img[:len(code)] = code; img[UDIV - LO:UDIV - LO + 0x1e] = fw[UDIV - LO:UDIV - LO + 0x1e]
    img[OBJ + 0x4204 - LO] = 0x9c
    for i, c in enumerate(cases):
        img[CASES - LO + 0x40 * i:CASES - LO + 0x40 * i + 10] = struct.pack('<3H2h', *c)
    return img


def main():
    av = sys.argv[1:]; mod = next((x for x in av if x.endswith('.json')), None); n = int(([x for x in av if x.isdigit()] or [200])[0])
    rng = random.Random(1)
    cases = [(0x4000, 0x4000, 0x4000, a, g) for a in range(-9, 10) for g in range(-9, 10)]
    cases += [(0x8460, 0x4000, 0x5999, 0, 0), (0, 0, 0, 3, 3), (0xffff, 0x4000, 0xffff, 9, -9), (0xffff, 0x4000, 0x4000, -9, 9)]
    for _ in range(n):
        cases.append((rng.randint(0x4000, 0xffff), rng.choice([0x4000, rng.randint(0x4000, 0x6000)]), rng.randint(0x4000, 0xffff),
                      rng.randint(-9, 9), rng.randint(-9, 9)))
    img = build(cases, mod)
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN if mod else LO:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='20000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
        subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=300, env=env)
        d = open(dump, 'rb').read()
    assert struct.unpack_from('<I', d, CAP + 0x40)[0] == 0x600d, 'harness did not finish'
    bad = 0
    for i, c in enumerate(cases):
        base = CASES + 0x40 * i
        got = struct.unpack_from('<3H', d, base + 0x10)
        r0, dsp, r4ok = struct.unpack_from('<3I', d, base + 0x18)
        regs = struct.unpack_from('<6I', d, base + 0x24)
        want = wbshift.model(c[:3], c[3], c[4])
        ok = got == want and r0 == 0x9c and dsp == 0 and r4ok == 1 and regs == (0x5a5a0001, 0x5a5a0002, 0x5a5a0003, OBJ, 0x5a5a0005, 0x5a5a0006)
        if not ok:
            bad += 1
            if bad < 6:
                print('MISMATCH', c, got, want, hex(r0), dsp, r4ok, [hex(x) for x in regs])
    print(f'{len(cases)} cases, {bad} mismatches')
    print('examples (daylight-like 2.07/1/1.40):', [(a, g, wbshift.model((0x8460, 0x4000, 0x5999), a, g)) for a, g in ((0, 0), (3, 0), (-3, 0), (0, 3), (0, -3), (9, 9))])
    return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
