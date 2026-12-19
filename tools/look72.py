#!/usr/bin/env python3
"""Step 72: the 5207+ look half a stop darker (the owner, 2026-12-18: 「5207+ 感觉可以降低半档曝光 现在普遍有点亮」).

Only the look's two tone tables change (LUTS tables 60 and 61: look value 1, family 0 / 1). Their input is the data after the
highlight fold of step 51/59 (tools/hlrec.py), so the shift is done in scene values:
    u -> x = unfold(u) (tools/looklat.py) -> x / sqrt(2) -> u' = knee(x / sqrt(2)) -> new[u] = old[u']   (linear interpolation)
Exposure itself, the metering, the DNG, the matrices, grain, date print and the other looks stay as they are; the small
picture (tools/thumbpair.py) reads the same tables, so it follows.

    python3 tools/look72.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hlrec
import looklat

LUTS_IN, LUTS_OUT = 'LUTS-t71', 'LUTS-t72'
TABLES = (60, 61)
STOPS = -.5
STEP_NAME = '第 72 步：仿色 5207+ 暗半档（只改它的两张色调表，曝光和 DNG 不变）'


def shift(t, stops=STOPS):
    t = np.frombuffer(bytes(t), np.uint8).astype(float); n = len(t) - 1
    x = looklat.unfold(np.arange(n + 1) / n) * 2 ** stops
    u = hlrec.knee(np.rint(x * 0x3fff).astype(np.int64)) / 0x3fff
    out = np.interp(u * n, np.arange(n + 1), t)
    r = np.maximum.accumulate(np.clip(np.rint(out), 0, 255)).astype(np.uint8); r[0] = t[0]
    return r.tobytes()


def make_luts(src):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]
    for i in TABLES:
        old = bytes(src[h1 + 2048 * i:h1 + 2048 * (i + 1)]); new = shift(old)
        assert all(a <= b for a, b in zip(new, old)) and new[-1] <= old[-1], i          # darker or equal everywhere
        d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = new
    assert len(d) == len(src)
    ch = [i for i in range(len(src)) if d[i] != src[i]]
    assert all(h1 + 2048 * TABLES[0] <= i < h1 + 2048 * (TABLES[-1] + 1) for i in ch)
    return bytes(d)


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read()
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), LUTS_OUT), 'wb').write(make_luts(src))
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    h1 = struct.unpack_from('<I', src, 4)[0]; new = open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), LUTS_OUT), 'rb').read()
    for i in TABLES:
        a = src[h1 + 2048 * i:h1 + 2048 * (i + 1)]; b = new[h1 + 2048 * i:h1 + 2048 * (i + 1)]
        print(i, 'stops -8..0:', [(a[int(2047 * 2 ** -s)], b[int(2047 * 2 ** -s)]) for s in (8, 6, 4, 3, 2, 1, .5, 0)])
    print('wrote', out_mod, LUTS_OUT)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
