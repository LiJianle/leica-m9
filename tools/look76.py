#!/usr/bin/env python3
"""Step 76: the 5207 look half a stop brighter (the owner, 2026-12-18: 「5207 比原厂暗了点 提半档曝光吧」).

Same way as step 72 (tools/look72.py, 5207+ half a stop darker), the other direction: only the look's two tone tables
(LUTS 68 and 69: look value 5, family 0 / 1) change, in scene values through the highlight fold. White stays white.

    python3 tools/look76.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import look72

LUTS_IN, LUTS_OUT = 'LUTS-t75', 'LUTS-t76'
TABLES = (68, 69)
STOPS = .5
STEP_NAME = '第 76 步：胶片风格 5207 亮半档（只改它的两张色调表，曝光和 DNG 不变）'


def make_luts(src):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]
    for i in TABLES:
        old = bytes(src[h1 + 2048 * i:h1 + 2048 * (i + 1)]); new = look72.shift(old, STOPS)
        assert all(a >= b for a, b in zip(new, old)) and new[0] == old[0], i                 # brighter or equal, black kept
        assert all(b >= a for a, b in zip(new, new[1:])), i
        d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = new
    ch = [i for i in range(len(src)) if d[i] != src[i]]
    assert all(h1 + 2048 * TABLES[0] <= i < h1 + 2048 * (TABLES[-1] + 1) for i in ch)
    return bytes(d)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read(); new = make_luts(src)
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), LUTS_OUT), 'wb').write(new)
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT; m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    h1 = struct.unpack_from('<I', src, 4)[0]
    for i in TABLES:
        a = src[h1 + 2048 * i:h1 + 2048 * (i + 1)]; b = new[h1 + 2048 * i:h1 + 2048 * (i + 1)]
        print(i, 'stops -8..0:', [(a[int(2047 * 2 ** -s)], b[int(2047 * 2 ** -s)]) for s in (8, 6, 4, 3, 2, 1, .5, 0)])
    print('wrote', out_mod, LUTS_OUT)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
