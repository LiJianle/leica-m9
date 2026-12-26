#!/usr/bin/env python3
"""Step 99 check in the GDB Blackfin simulator: the new Process_WB (slot + code after pix_wrap, tools/hlfast99.py)
against step 78's (hlrec.wb_code with KNEE78, what build 98 holds), both run as Leica's code would call them.

Every case: the whole buffer (with 64 guard bytes each side) and the callee-saved registers / SP must be identical
between the two; with raw values below 0x8000 and black / gains in range also identical to the Python model.
Data: random, values on and around every threshold (T_RAW, K1 + black, the raw value where R or B passes K1),
below black, and 0x8000..0xffff; gains 0..0xffff, 0x10000 and negative (no fast path); blacks 0..0x3fff and
outside; every slot path (green 1.0, general, no gain 1.0); borders and odd sizes.
The code is made fresh by tools/hlfast99.py and compared with the bytes of the build (HL_MOD, builds 99-111; later: build 111).
From build 112 on the slot holds step 112's code, which tools/remjpg112test.py compares with build 111, so together:
Leica = step 51 / 78 (hlrectest) = step 99 (here) = build N (remjpg112test) wherever the picture is not to change.

    python3 tools/hlfast99test.py
"""
import json
import os
import struct
import sys
import tempfile
from multiprocessing import Pool

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
import hlfast99 as F
import hlrec
import hlrectest as T

hlrec.set_knee(hlrec.KNEE78)
WB = hlrec.WB_ADDR[0]
STOCK = next(d[WB - a:][:hlrec.WB_SIZE] for o, a, c, fl, d in bf561.blocks('bf0') if d is not None and a <= WB < a + c)
OLD, _, _ = hlrec.wb_code(STOCK)
NEW = {wb: (F.slot_code(STOCK, wb)[0], F.x_code(wb)[0]) for wb in hlrec.WB_ADDR}


def run_one(args):
    which, wb, d, w, h, gains, border, blk = args
    img = bytearray(T.image(OLD if which == 'old' else NEW[wb][0], d, w, h, gains, border, blk))
    if which == 'new':
        x = NEW[wb][1]; at = T.FN + F.x_addr(wb) - wb - T.LO
        assert at > 0x400 and not any(img[at:at + len(x)])
        img[at:at + len(x)] = x
    with tempfile.TemporaryDirectory() as tmp:
        buf, cap = T.run(bytes(img), tmp, [(T.BUF - 64, 2 * w * h + 128), (T.CAP, 8 + 4 * len(T.SAVED))])
    v = struct.unpack(f'<{2 + len(T.SAVED)}I', cap)
    assert v[0] == 0x600d, ('did not finish', which, gains, blk, w, h)
    assert v[1] == T.STACK and list(v[2:]) == [x for _, x in T.SAVED], (which, [hex(x) for x in v])
    return buf


def thresholds(g, blk):
    K1 = hlrec.K1; k1 = min(K1, 0x3fff - blk)
    r = np.arange(0, 0x7fff); ok = (((r - blk) * g) >> 14) <= k1
    return int(min(ok.sum(), hlrec.T_RAW)), min(K1 + blk + 1, hlrec.T_RAW)


def data(rng, w, h, kind, gains, blk):
    if kind == 0:
        return rng.integers(0, 0x4000, (h, w))
    if kind == 1:                                            # dark: mostly fast
        return rng.integers(0, 3000, (h, w))
    if kind == 2:                                            # values on the thresholds
        pts = [hlrec.T_RAW, blk, 0, 0x3fff, 0x7fff]
        if 0 <= blk <= 0x3fff and all(0 <= g <= 0xffff for g in gains):
            tr, tg = thresholds(gains[0], blk); tb, _ = thresholds(gains[2], blk); pts += [tr, tb, tg]
        pts += [hlrec.K1 + blk]
        v = np.array([p + e for p in pts for e in range(-3, 4)]); v = v[(v >= 0) & (v <= 0xffff)]
        return rng.choice(v, (h, w))
    if kind == 3:                                            # below black
        return rng.integers(0, max(blk, 1) + 50, (h, w))
    if kind == 4:                                            # anything 16 bit
        return rng.integers(0, 0x10000, (h, w))
    if kind == 5:                                            # bright, near clipping
        return rng.integers(0x2800, 0x4000, (h, w))
    return np.where(rng.random((h, w)) < .1, rng.integers(0x8000, 0x10000, (h, w)), rng.integers(0, 0x4000, (h, w)))


def main():
    import remjpg112test as R
    k = int(os.environ.get('HL_MOD', 111)); k = k if 99 <= k <= 111 else 111
    m = json.load(open(os.path.join(T.ROOT, 'mods', 'm9-plus', f'mod-menu{k}.json')))
    for name in ('bf0', 'bf1'):
        for wb in hlrec.WB_ADDR:
            slot, var0 = R.chip_bytes(m, name, wb); s, x = NEW[wb]; at = F.x_addr(wb) - F.VAR0[wb]
            assert slot == s and var0[at:at + len(x)] == x, f'{name} {wb:#x}: build {k} holds other code than tools/hlfast99.py makes'
    print(f'the code tested is the code of build {k} (all four copies)'); rng = np.random.default_rng(99)
    cases = []
    gsets = [(0x8ccc, 0x4001, 0x6000), (0x5000, 0x4001, 0xa000), (0xffff, 0x4001, 0x4100), (0x4100, 0x4001, 0xffff),
             (0x9a00, 0x4001, 0x5800), (0x3000, 0x4001, 0x2000), (0, 0x4001, 0x6000), (0x6000, 0x4001, 1), (0x4001, 0x4001, 0x3fff),
             (0x10000, 0x4001, 0x6000), (0x6000, 0x4001, 0xfffffff0), (0x8000, 0x4001, 0x8000)]
    gsets += [(int(rng.integers(1, 0x10000)), 0x4001, int(rng.integers(1, 0x10000))) for _ in range(8)]
    blks = [0, 1, 44, 205, 624, 2000, 6000, 0x3fff, 0x4000, 0xffff, 0xfffffffb]
    sizes = [(64, 40, 0), (66, 38, 2), (38, 22, 3), (20, 4, 2), (8, 6, 4), (6, 8, 3)]
    n = 0
    for gi, g in enumerate(gsets):
        for bi, blk in enumerate(blks):
            for kind in range(7):
                w, h, border = sizes[(gi + bi + kind) % len(sizes)]
                wb = hlrec.WB_ADDR[(gi + kind) % 2]
                cases.append((wb, data(rng, w, h, kind, g, blk if blk < 0x80000000 else 0), w, h, g, border, blk))
    for g in [(0x8ccc, 0x4000, 0x6000), (0x4000, 0x5000, 0x9000), (0x7000, 0x5000, 0x6000), (0x4000, 0x4000, 0x4000)]:   # other paths
        for kind in (0, 4):
            cases.append((WB, data(rng, 66, 38, kind, g, 44), 66, 38, g, 2, 44))
    jobs = [(which, wb, d, w, h, g, border, blk) for wb, d, w, h, g, border, blk in cases for which in ('old', 'new')]
    with Pool(4) as p:
        out = p.map(run_one, jobs, chunksize=4)
    nm = 0
    for i, (wb, d, w, h, g, border, blk) in enumerate(cases):
        old, new = out[2 * i], out[2 * i + 1]
        assert old == new, ('differs from step 78', [hex(x) for x in g], blk, w, h, border)
        if g[1] == 0x4001 and g[0] != 0x4000 and g[2] != 0x4000 and blk <= 0x3fff and all(x <= 0xffff for x in g) and d.max() < 0x8000:
            m = T.model(d, w, h, g, border, blk)
            got = np.frombuffer(new[64:-64], '<u2').reshape(h, w)
            assert np.array_equal(got, m), ('model differs', g, blk, w, h, border, int((got != m).sum()))
            nm += 1
        n += 1
    print(f'{n} cases: buffer, guards, saved registers and SP identical to step 78; {nm} of them also equal to the model')
    for wb in hlrec.WB_ADDR:
        s, hl, n1 = F.slot_code(STOCK, wb); x, n2 = F.x_code(wb)
        print(f'core {wb:#x}: slot = step 78 for the first {hl} bytes; new code {len(x)} bytes at {F.x_addr(wb):#x}, {n1} + {n2} instructions checked by objdump')
    print('all OK')


if __name__ == '__main__':
    main()
