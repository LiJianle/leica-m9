#!/usr/bin/env python3
"""Step 77: 动态范围优化「标准」and「增强」at 65 % of step 75 (the owner, 2026-12-18, on photo 7 of the public sample
page: 「感觉现在标准和增强的效果还是稍微强了一点 主要看 7 的时候，还会改变挺多颜色的比如树的颜色感觉都不饱和了灰了」,
70 % and 50 % candidates shown -> 「65% 吧」).

Why grey: the tone table works on red, green and blue one by one; lifting a dark pixel lifts its small channels
relatively more, so the shadows lose saturation. Photo 7 shadows (Y 12..90): stock 55.6 %, step 75 标准 49.5 %,
增强 46.8 %. Only the strength changes here: lift, toe and 增强's extra lift x 0.65. Same levels, same codes
(标准 20..24, 增强 40..44, slot 1 = 标准 level 2, slot 0 = 增强 level 4), no code change.

    python3 tools/tone77.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tone42
import tone50
import tone75
import tonemod

F = 0.65
LUTS_IN, LUTS_OUT = 'LUTS-t76', 'LUTS-t77'
STEP_NAME = '第 77 步：动态范围优化标准 / 增强整体减到 65 %（暗部颜色不那么灰）'


def level_params(i):
    lift, dark, toe = tone75.level_params(i % 5)
    lift, toe = lift * F, toe * F
    if i >= 5:
        lift += F * (3.5 + 1.5 * (i % 5) / 4)
    return lift, dark, toe


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read()
    new = tone75.make_luts(src, level_params)
    h1 = struct.unpack_from('<I', src, 4)[0]
    slots = {s + b for s in [1, 0] + [20 + 20 * (i // 5) + i % 5 for i in range(10)] for b in (0, 5, 10, 15)}
    ch = {(i - h1) // 2048 for i in range(len(src)) if new[i] != src[i]}
    assert ch <= slots, sorted(ch - slots)
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), LUTS_OUT), 'wb').write(new)
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT; m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    t = tonemod.table(open(tone42.STOCK, 'rb').read(), 2); pts = [int(2047 * 2 ** -s) for s in (10, 8, 7, 6, 5, 4, 1)]
    print('原厂    ', [t[p] for p in pts])
    for i in range(10):
        print(('标准' if i < 5 else '增强'), i % 5, [tone50.curve(t, *level_params(i))[p] for p in pts])
    print(f'{len(ch)} tables changed; wrote {out_mod}, {LUTS_OUT}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
