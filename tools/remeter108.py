#!/usr/bin/env python3
"""Step 108 (the owner, 2026-12-22, on the pictures of 二次测光: 「感觉有些都过曝了」): brightening is held back.

Step 101 brightened until the brightest 2 % of the metering cells reached 53 % of white, at most 2 EV. 53 % is already 227 of
255 in the finished picture, and a cell is an average, so lamps, water and clouds inside it went to white.
Now: the brightest 2 % stay below 28 % of white (183 of 255), at most 1.2 EV (307 / 256; first 1 EV, the owner: 「最多变化到
1.2 档吧」). Darkening is unchanged.
Owner's 459 shots: brightened by more than 0.3 EV 77 -> 22. On the 36 different scenes that step 101 brightened most, the
burnt-out area (>= 245) grows by 0.03 % of the picture on average, 0.27 % at most.

Two constants in rm_rule (step 101), same length.

    python3 tools/remeter108.py BASE.json OUT.json          test: tools/remeter91test.py OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import remeter101 as S
import remeter91model as RM
from bfasm import Asm
from pixopts import built_image, put

BASE = 0x20000
STEP_NAME = '第 108 步：二次测光提亮收敛（亮部留到白的 28 %，最多 1.2 档）'


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m))
    p, = [p for p in m['patches'] if p.get('note', '').startswith('第 101 步：rm_rule（')]; lo = int(p['addr'], 16)
    log, = {int(q['addr'], 16) for q in m['patches'] if '第 91 步：rm_log（' in q.get('note', '')}

    def asm():
        a = Asm(lo); S.rule({'rm_log': log})(a); c = a.assemble(); a.verify(); return c
    old = asm(); assert old == bytes.fromhex(p['new']), 'rm_rule is not step 101 as built'
    RM.tune108(); new = asm(); assert len(new) == len(old) and sum(x != y for x, y in zip(old, new)) <= 4
    put(m, lo, old, new, '第 108 步：亮部上限 53 % → 28 %，最多提亮 2 档 → 1.2 档')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(f'rm_rule {lo:#x}, {len(new)} bytes')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
