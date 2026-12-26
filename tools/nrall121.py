#!/usr/bin/env python3
"""Step 121 (the owner, 2026-12-24: 「有发现的 bug 都修了」): 锐度 中高 is Leica's again, 高 ISO 降噪 works at every 锐度.

Step 9 / 12 kept the values of 高 ISO 降噪 in the table row of 锐度 中高 (LUTS A 0x20c, B 0x310, mode 0x5f8) and sent 中高 when
the switch was on and 锐度 was 标准. So 中高 gave the sharpening of 标准 with our noise reduction, switch on or off, and the
switch did nothing at the other three. The image chips' `Set` had no other table row to offer.

Now the row is the factory's, the camera sends the 锐度 that is set plus 0x10 for the switch (nr_hook, 0x2bd5e), and `Set`
(four copies: two chips, two cores) knows that bit: from ISO 400 on A = 0 / B = 4 instead of the table's values, as chosen in
step 12; the sharpening is always the one of the row. The second place in `Set` (small JPGs at ISO 2000 / 2500 take the values
of ISO 1600) leaves A / B alone when the bit is set. A = 0 / B = 4 with every sharpening mode needs a border of 4 + 8 + 2 = 14
of the 16 pixels, less than the factory's own ISO 2500 (16).
With 锐度 标准 (the factory setting) no picture changes by one bit, switch on or off.

    python3 tools/nrall121.py mods/m9-plus/mod-menu120.json mods/m9-plus/mod-menu121.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
from contrast120 import stock_luts
from pixopts import ROOT, built_image
from swprof118 import Asm, put

BASE = 0x20000
STEP_NAME = '第 121 步：锐度「中高」恢复原厂，高 ISO 降噪在每一档锐度都有效'
SET1, SET1_END, SET2, SET2_CALL, SET2_BACK = 0xfeb16a24, 0xfeb16a6a, 0xfeb16ec4, 0xfeb16eee, 0xfeb16ef2          # bf0 core A
HOOK, NR_ON, FLAG_BIT, FIRST_ISO, A_NR, B_NR = 0x2bd5e, 0x2bd80, 4, 4, 0, 4
ROWS = (0x20c, 0x310, 0x5f8)                               # A, B, sharpening mode: u32 [5 锐度][13 ISO]


def ops(a):
    raw = lambda w, t: a._emit(2, lambda pc: [w], t)
    return raw, lambda d, p, off: a.ld32(d, p, off)


def set1(a):
    """P5 = L2 block: [+0x78] ISO index, [+0x65c] 锐度 (+ 0x10) -> [+0x238] A, [+0x23c] B, [+0x658] mode, W[+0x264]; R0-R3, P0-P3 free"""
    raw, ld = ops(a)
    ld('P3', 'P5', 0x78); ld('R0', 'P5', 0x65c)
    raw(0x4920, 'CC = BITTST (R0, 0x4);'); raw(0x4c20, 'BITCLR (R0, 0x4);')
    a.li('R1', 52); a.mul('R1', 'R0'); a.mov('P0', 'R1'); raw(0x5e18, 'P0 = P0 + (P3 << 0x2);') ; raw(0x5a05, 'P0 = P5 + P0;')
    ld('R2', 'P0', 0x274); ld('R1', 'P0', 0x378); ld('R0', 'P0', 0x674); a.st32('P5', 0x658, 'R0')
    a.if_cc('s', neg=True); raw(0x0d5b, 'CC = P3 <= 0x3;'); a.if_cc('s')
    a.li('R2', A_NR); a.li('R1', B_NR)
    a.label('s'); a.st32('P5', 0x238, 'R2'); a.st32('P5', 0x23c, 'R1')
    raw(0x5e5d, 'P1 = P5 + (P3 << 0x2);'); ld('R0', 'P1', 0x4e4); a.stw('P5', 0x264, 'R0')


def set2(a, back):
    """ISO 2000 / 2500 of a small JPG: A / B of ISO 1600 (column 10); R0 = R6, R1 = R7 for the call that follows"""
    raw, ld = ops(a)
    ld('R0', 'P5', 0x65c); raw(0x4920, 'CC = BITTST (R0, 0x4);'); a.if_cc(back)
    a.li('R2', 52); a.mul('R2', 'R0'); a.mov('P0', 'R2'); raw(0x5a05, 'P0 = P5 + P0;')
    ld('R2', 'P0', 0x274 + 40); a.st32('P5', 0x238, 'R2'); ld('R2', 'P0', 0x378 + 40); a.st32('P5', 0x23c, 'R2')
    a.mov('R0', 'R6'); a.mov('R1', 'R7')


def fill(lo, hi, f):
    a = Asm(lo); f(a); n = len(a.assemble()); assert n <= hi - lo, (hex(lo), n, hi - lo)
    for _ in range((hi - lo - n) // 2): a.nop()
    c = a.assemble(); a.verify(); assert len(c) == hi - lo; return c


def codes():
    """[(first, new)] for bf0 core A; the code is position independent"""
    def two(a): set2(a, 'out'); a.labels['out'] = SET2_BACK
    return [(SET1, fill(SET1, SET1_END, set1)), (SET2, fill(SET2, SET2_CALL, two))]


def l2(name):
    d = open(os.path.join(ROOT, 'work', 'unpacked', 'BF561', name), 'rb').read(); r = []
    for o, ad, c, fl, x in bf561.blocks(name):
        if x is not None and not fl & 0x10 and 0xfeb00000 <= ad < 0xfeb20000: r.append((o + 10, ad, x))
    return d, r


def nr_hook(a, new=True):
    a.push(7, 3); a.ldb('R0', 'P5', 0x444, signed=True); a.li('P3', NR_ON); a.ld32('R7', 'P3', 0); a.cmp('R7', '==', 0); a.if_cc('d')
    if new: a._emit(2, lambda pc: [0x4a20], 'BITSET (R0, 0x4);'); a.nop(); a.nop(); a.nop()
    else: a.li('R7', 2); a.cmp('R0', '==', 'R7'); a.if_cc('d', neg=True); a.li('R0', 3)
    a.label('d'); a.pop(7, 3); a.rts()


def tables(old):
    st = stock_luts(); new = bytearray(old)
    for o in ROWS:
        for r in range(5): assert (old[o + 52 * r:o + 52 * r + 52] == st[o + 52 * r:o + 52 * r + 52]) == (r != 3)
        new[o + 156:o + 208] = st[o + 156:o + 208]
    assert struct.unpack_from('<13I', old, ROWS[0] + 156) == (A_NR,) * 13 and struct.unpack_from('<13I', old, ROWS[1] + 156)[FIRST_ISO:] == (B_NR,) * 9
    assert old[ROWS[2] + 156:ROWS[2] + 208] == st[ROWS[2] + 104:ROWS[2] + 156]; return bytes(new)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); d = os.path.dirname(os.path.abspath(out_mod))
    asm = lambda f: (lambda a: (f(a), a.assemble(), a.verify())[1])(Asm(HOOK)); old, new = asm(lambda a: nr_hook(a, False)), asm(nr_hook); assert len(old) == len(new) == NR_ON - HOOK - 0 or len(old) <= NR_ON - HOOK
    put(m, HOOK, old, new, '第 121 步：nr_hook：发给图像芯片的锐度不变，降噪开着时加 0x10')
    for name in ('bf0', 'bf1'):
        f, bl = l2(name); taken = [(int(p['offset'], 16), len(p['new']) // 2) for p in m['patches'] if p['file'] == f'BF561/{name}']
        o0, a0, x0 = next(b for b in l2('bf0')[1] if b[1] <= SET1 < b[1] + len(b[2]))
        for lo, c in codes():
            was = x0[lo - a0:lo - a0 + len(c)]; hits = [i for i in range(0, len(f) - len(was), 1) if f[i] == was[0] and f.startswith(was, i)]; assert len(hits) == 2, (name, hex(lo), hits)
            for h, core in zip(hits, 'AB'):
                assert any(o <= h and h + len(was) <= o + len(x) for o, _, x in bl) and not any(o < h + len(was) and h < o + n for o, n in taken)
                m['patches'].append({'file': f'BF561/{name}', 'offset': hex(h), 'orig': was.hex(), 'new': c.hex(), 'note': f'第 121 步：Set（{name} 核 {core}）：' + ('按锐度和 ISO 选降噪、锐化；锐度带 0x10 时 ISO 400 起降噪 A = 0 / B = 4' if lo == SET1 else '小尺寸 JPG 在 ISO 2000 / 2500：带 0x10 时降噪不再改')})
                print(name, core, hex(h), len(c), 'bytes')
    luts = tables(open(os.path.join(d, m['replace']['LUTS/PROCESS/LUTS']), 'rb').read()); open(os.path.join(d, 'LUTS-t121'), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = 'LUTS-t121'
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
