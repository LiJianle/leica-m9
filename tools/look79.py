#!/usr/bin/env python3
"""Step 79: the 5207 look 0.2 EV darker again (the owner, 2026-12-18: 「5207 的曝光再降低一点点」; step 76 had made it
0.5 EV brighter, so it is now +0.3 EV against step 75), and 800T 0.3 EV brighter (「800t 的曝光增强一点点 很少」, then 「800t 再亮一点点」).

Same shift as tools/look72.py / look76.py (scene values through the highlight fold), but the fold is step 78's KNEE78 now
(the look tables were remapped to it in tools/hlknee78.py). Only LUTS 68, 69 (5207) and 62, 63 (800T) change; the 800T halo is separate and unchanged.

    python3 tools/look79.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hlrec
import look72

LUTS_IN, LUTS_OUT = 'LUTS-t78', 'LUTS-t79'
STOPS = {68: -.2, 69: -.2, 62: .3, 63: .3}
TABLES = tuple(STOPS)
STEP_NAME = '第 79 步：胶片风格 5207 再暗 0.2 档（比第 75 步亮 0.3 档），800T 亮 0.3 档'


def shift(t, stops):
    old = (hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2); hlrec.set_knee(hlrec.KNEE78)
    try:
        return bytes(look72.shift(t, stops))
    finally:
        hlrec.set_knee(old)


def make_luts(src):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]
    for i in TABLES:
        old = bytes(src[h1 + 2048 * i:h1 + 2048 * (i + 1)]); new = shift(old, STOPS[i])
        assert all((a <= b) if STOPS[i] < 0 else (a >= b) for a, b in zip(new, old)) and new[0] == old[0], i
        assert all(b >= a for a, b in zip(new, new[1:])), i
        d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = new
    ch = {(i - h1) // 2048 for i in range(len(src)) if d[i] != src[i]}
    assert ch <= set(TABLES) and all(i >= h1 for i in range(len(src)) if d[i] != src[i])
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
