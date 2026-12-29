#!/usr/bin/env python3
"""Run both BF547 images through the JPEG coefficient paths and DNG matrix loop.

python3 tools/jpegdngtest.py mods/m9-plus/mod-menu143.json mods/m9-plus/mod-jpegdng.json
"""
import json
import random
import re
import struct
import sys
import tempfile
from pathlib import Path

import codecheck
import deadcode
from bfasm import Asm
from jpegdng import changes
from pixopts import BASE, built_image
from remeter91test import Sim

PC, BUF, CTX, RESULT = 0x190000, 0x220000, 0x210000, 0x230000


def word(n):
    return struct.pack('<I', n & 0xffffffff)


def entries(img, spans):
    """Include short L1 jumps, both LSETUP endpoints and the relocated L1 addresses."""
    def original(x):
        offset = x - deadcode.L1_DST
        if 0 <= offset < deadcode.L1_END - deadcode.L1_SRC:
            return deadcode.L1_SRC + offset
        return x

    def check(src, dst):
        src, dst = original(src), original(dst)
        for lo, hi in spans:
            if lo <= dst < hi and not lo <= src < hi:
                # Existing B1 > 1 branch still enters at the very first instruction.
                assert (src, dst) == (0x5801c, 0x58020), (hex(src), hex(dst))

    for line in codecheck.listing(img).splitlines():
        m = deadcode.LINE.match(line)
        if not m:
            continue
        src, text = int(m[1], 16), m[3]
        if re.search(r'CALL|JUMP|LSETUP', text):
            for dst in re.findall(r'0x0x([0-9a-f]+)', text):
                check(src, int(dst, 16))
        for ref in deadcode.ANNOT.finditer(text):
            check(src, int(ref[1], 16))
    for src, dst in codecheck.l1_calls(img) + deadcode.l1_refs(img):
        check(src, dst)
    for i in range(0, len(img)-3, 2):
        check(BASE+i, struct.unpack_from('<I', img, i)[0])


def wrapper():
    a = Asm(PC)
    a.push(4, 3)
    a.link(40)
    return a


def stop(addr, value):
    a = Asm(addr)
    a.li('R0', value)
    a.rts()
    return a.assemble()


def dc(sims, n, end, bits):
    mem = {BUF: word(0x1234)+word(bits), BUF+36: word(end), CTX+0x1ec: word(0),
           0x2631c: stop(0x2631c, 1), 0x26344: stop(0x26344, 2), 0x2625e: stop(0x2625e, 3)}
    a = wrapper()
    a.li('R4', 64)
    a.li('R5', n)
    a.li('R0', BUF)
    a.st32('FP', -12, 'R0')
    a.li('R0', CTX)
    a.st32('FP', -16, 'R0')
    a.call(0x26218)
    a.unlink()
    a.pop(4, 3)
    a.rts()
    mem[PC] = a.assemble()
    for sim in sims:
        ret, d = sim.run(PC, {}, mem)
        assert ret == (1 if n >= 64 or (end and bits < 8) else 2 if bits < 8 else 3)
        assert d[CTX+0x1ec:CTX+0x1f0] == word(int(n < 64 and end and bits < 8))
        assert d[BUF:BUF+8] == mem[BUF]


def ac(sims, width, bits):
    run = 15-width
    a = wrapper()
    a.li('R5', 11)
    a.li('R6', width)
    a.li('R7', run)
    a.li('R0', BUF)
    a.st32('FP', -12, 'R0')
    a.li('R0', 0x24680)
    a.st32('FP', -8, 'R0')
    a.cmp('R6', '==', 0)
    a.jump_l(0x262aa)
    mem = {PC: a.assemble(), BUF: word(0x57a5)+word(bits)}
    for label, addr in enumerate((0x26218, 0x26334, 0x262e0), 1):
        target = 0x191000 + 128*label
        a = Asm(addr)
        a.jump_l(target)
        mem[addr] = a.assemble()
        a = Asm(target)
        a.li('P1', RESULT)
        for i, reg in enumerate(('R0','R1','R2','R5','R6','R7')):
            a.st32('P1', 4*i, reg)
        a.li('R0', label)
        a.unlink()
        a.pop(4, 3)
        a.rts()
        mem[target] = a.assemble()
    results = []
    for sim in sims:
        ret, d = sim.run(PC, {}, mem)
        regs = struct.unpack_from('<6I', d, RESULT)
        assert ret == (1 if not width else 2 if bits < width else 3)
        if ret == 2:
            assert regs == (BUF, width, 0x24680, 11+run, width, run)
        results.append((regs, d[BUF:BUF+8]))
    assert results[0] == results[1], (width, bits)


def dng(sims, n):
    rng = random.Random(n)
    arr = [rng.randint(-40000, 65535) for _ in range(3*max(n, 1))]
    mat = [rng.randint(-130000, 130000) for _ in range(9)]
    guard = b'\xa5'*16
    mem = {CTX: b''.join(map(word, mat)), BUF-16: guard+b''.join(map(word, arr))+guard}
    a = wrapper()
    a.li('R5', BUF)
    a.li('R6', 2047)
    a.li('R7', 0)
    a.li('P0', CTX)
    a.li('P1', BUF)
    a.li('R0', n)
    a.data(bytes.fromhex('08360000'))  # B1 = R0; NOP
    a.li('R0', 0x32)
    a.data(bytes.fromhex('103e8631'))  # SYSCFG = R0; R0 = CYCLES
    a.st32('FP', -4, 'R0')
    a.jump_l(0x58018)
    mem[PC] = a.assemble()
    for addr, value in ((0x58098, 1), (0x58c62, 0)):
        a = Asm(addr)
        a.data(bytes.fromhex('8631'))
        a.ld32('R1', 'FP', -4)
        a.sub('R0', 'R0', 'R1')
        a.li('P0', RESULT)
        a.st32('P0', 0, 'R0')
        a.li('R0', value)
        a.unlink()
        a.pop(4, 3)
        a.rts()
        mem[addr] = a.assemble()
    expected = bytearray(mem[BUF-16])
    for i in range(1, n):
        for k in range(3):
            v = sum(arr[3*i+j]*mat[3*k+j] for j in range(3))
            signed, = struct.unpack('<i', word(v))
            struct.pack_into('<H', expected, 16+6*i+2*k, max(0, min(2047, signed >> 16)))
    counts = []
    for sim in sims:
        ret, d = sim.run(PC, {}, mem)
        assert ret == int(n > 1) and d[BUF-16:BUF-16+len(expected)] == expected, n
        counts.append(struct.unpack_from('<I', d, RESULT)[0])
    return counts


def main(old, new):
    images = [built_image(json.loads(Path(p).read_text())) for p in (old, new)]
    expected = bytearray(images[0])
    spans = []
    for addr, orig, code, _ in changes(images[0]):
        end = addr + len(bytes.fromhex(code))
        spans.append((addr, end))
        assert expected[addr-BASE:end-BASE] == bytes.fromhex(orig)
        expected[addr-BASE:end-BASE] = bytes.fromhex(code)
    assert expected == images[1]
    for img in images:
        entries(img, spans)
    print('Entry checks OK')
    with tempfile.TemporaryDirectory() as tmp:
        sims = [Sim(img, {}, tmp) for img in images]
        for n in (0, 1, 2, 3, 117, 118, 119, 320):
            a, b = dng(sims, n)
            print(f'DNG n={n}: {a} -> {b} ({100*(b/a-1):+.2f}%)')
        for n in (63, 64, 71):
            for end in (0, 1):
                for bits in (0, 7, 8, 31):
                    dc(sims, n, end, bits)
        print('DC 24/24')
        count = 0
        for width in range(16):
            for bits in sorted({max(0, width-1), width, width+1, 31}):
                ac(sims, width, bits)
                count += 1
        print(f'AC {count}/{count}')


if __name__ == '__main__':
    main(*sys.argv[1:])
