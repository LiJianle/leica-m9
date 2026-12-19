#!/usr/bin/env python3
"""Step 83c: the INFO card being changed (three values: previous / current / next) gets even spacing and a larger
current value (the owner, 2026-12-19: 「这三个选项距离上面的标题和下面的底部间距要控制好 以及中间选中的可以是稍微放大一点的字」).

Card: y 128..236, title glyphs ~136..152. Before (measured on the emulator): previous 157..172, current 180..196 (FONT1),
next 203..219: 5 px under the title, 16 px above the card's bottom.
Now: previous ~161..177 (FONT1), current ~183..204 (FONT2, falls back to FONT1 through ic_fit when too wide),
next ~210..226 (FONT1): ~9 px under the title, ~10 px above the bottom, 6 px between the lines.
Only three immediates of ic_cell's wheel (tools/infocells.py) change, and the current line's font (step 63 made it FONT1).

    python3 tools/infowheel83.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import infocells as ic
import menupatch
from infopatch import FONT1, FONT2
from pixopts import BASE, built_image, put
from playjpg import bits

STEP_NAME = '第 83 步：INFO 卡片调值时三行的上下间距统一，中间一行字大一号'
PREV, NEXT = 154 - menupatch.pen(0, 30, FONT1), 200 - menupatch.pen(0, 30, FONT1)      # as step 31 made them
PREV_NEW, MID_NEW, NEXT_NEW = 154, 179, 203


def side(top):
    return bits(lambda c: (c.li('R2', top), c.li('R3', FONT1), c.li('P0', ic.VAL_W), c.li('R4', ic.DIM2)))


def hits(img, pat):
    h = []; i = img.find(pat)
    while i >= 0:
        h.append(i + BASE); i = img.find(pat, i + 1)
    return h


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m))
    mid_old = bits(lambda c: (c.li('R2', 172), c.li('R3', FONT1))); mid_new = bits(lambda c: (c.li('R2', MID_NEW), c.li('R3', FONT2)))
    hm = hits(img, mid_old); assert len(hm) == 1, [hex(x) for x in hm]; mid = hm[0]       # the live wheel (step 63 changed only it)
    p = [x for x in hits(img, side(PREV)) if mid - 0x80 < x < mid]; n = [x for x in hits(img, side(NEXT)) if mid - 0x80 < x < mid]
    assert len(p) == 1 and len(n) == 1 and p[0] < n[0], (p, n)
    put(m, p[0], side(PREV), side(PREV_NEW), '第 83 步：INFO 卡片滚轮上一行下移（标题下留约 9 像素）')
    put(m, n[0], side(NEXT), side(NEXT_NEW), '第 83 步：INFO 卡片滚轮下一行下移（底下留约 10 像素）')
    put(m, mid, mid_old, mid_new, '第 83 步：INFO 卡片滚轮中间一行用大一号字（FONT2，放不下时 ic_fit 退回 FONT1）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'prev {p[0]:#x} {PREV} -> {PREV_NEW}, next {n[0]:#x} {NEXT} -> {NEXT_NEW}, mid {mid:#x} 172 FONT1 -> {MID_NEW} FONT2')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
