#!/usr/bin/env python3
"""Step 86a: the INFO card's current value keeps its size and place when the card is selected (the owner, 2026-12-19:
「现在 info 页文字放大的时候和原先的位置不一样了 我想要没选中和选中的时候 当前的设置项文字大小和位置不变」).

Step 83 drew the selected card's current value at pen 179 in FONT2; the unselected card draws it at pen 172 in FONT1
(glyphs ~180..196). Now the current line is again pen 172 / FONT1 (as before step 83, identical to the unselected
card), and the previous / next lines sit evenly around it: previous pen 154 -> 151 (~159..175), next 203 -> 194
(~201..217): ~5 px between the lines, ~7 px under the title. ic_fit stays (FONT1 is its smallest font anyway).

    python3 tools/infowheel86.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import infowheel83 as w83
from infopatch import FONT1, FONT2
from pixopts import built_image, put
from playjpg import bits

STEP_NAME = '第 86 步：INFO 卡片选中时当前值的字号和位置不变（同没选中），上下两行均匀排在两边'
PREV, MID, NEXT = 151, 172, 194


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m))
    mid_old = bits(lambda c: (c.li('R2', w83.MID_NEW), c.li('R3', FONT2))); mid_new = bits(lambda c: (c.li('R2', MID), c.li('R3', FONT1)))
    hm = w83.hits(img, mid_old); assert len(hm) == 1, [hex(x) for x in hm]; mid = hm[0]
    p = [x for x in w83.hits(img, w83.side(w83.PREV_NEW)) if mid - 0x80 < x < mid]
    n = [x for x in w83.hits(img, w83.side(w83.NEXT_NEW)) if mid - 0x80 < x < mid]
    assert len(p) == 1 and len(n) == 1 and p[0] < n[0], (p, n)
    put(m, p[0], w83.side(w83.PREV_NEW), w83.side(PREV), '第 86 步：INFO 卡片滚轮上一行 154 → 151')
    put(m, n[0], w83.side(w83.NEXT_NEW), w83.side(NEXT), '第 86 步：INFO 卡片滚轮下一行 203 → 194')
    put(m, mid, mid_old, mid_new, '第 86 步：INFO 卡片滚轮中间一行回到 172 / FONT1（和没选中时一样）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'prev {p[0]:#x} -> {PREV}, next {n[0]:#x} -> {NEXT}, mid {mid:#x} -> {MID} FONT1')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
