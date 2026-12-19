#!/usr/bin/env python3
"""Step 66 (the owner, 2026-12-18: 方案 1 「只修对齐」 of five sketches): INFO page, only the alignment.

- the three bottom cards end where the two upper ones end (x 4-105, 109-211, 215-316; they ended at 312); same on the page INFO 页自定义
- text starts 12 px inside every card (it was 10); the labels of the upper cards are as far from the top as those of the lower ones
- 张 stands on the bottom line of the digits (it hung 2 px lower) and keeps clear of the card's edge with four digits
- 「只看」 is gone from the page INFO 页自定义 (the owner, the same day)
- the card bar is as long as the battery bar (64 ticks instead of 57)
Constants in info_draw (tools/menupatch.py), ic_cell and ic_pop (tools/infocells.py); ig_x, ig_w are new.

    python3 tools/infoalign.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from filmfx import FAsm
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE, REG = 0x20000, (0xd40a4, 0xd4178)                   # rtc_ctor_copy (tools/deadcode.py: no caller, no pointer, never executed)
DRAW = (0x2a380, 0x2a96c)                                 # info_draw
CELL, POP = (0xd4d30, 0xd4ea0), (0xca8a0, 0xca9c0)        # ic_cell, ic_pop
STEP_NAME = '第 66 步：INFO 页对齐'


def bits(f): a = FAsm(0x80000); f(a); return a.assemble()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); n = [0]

    def sub(rng, old, new, count, note, pick=None):
        """replace the code old by new (padded with NOPs) everywhere in rng, exactly count times (pick: only these of them)"""
        o, w = bits(old), bits(new); assert len(w) <= len(o) and o != w; w += bytes(len(o) - len(w)); hits = []; i = img.find(o, rng[0] - BASE, rng[1] - BASE)
        while i >= 0: hits.append(i + BASE); i = img.find(o, i + len(o), rng[1] - BASE)
        assert len(hits) == count, (note, [hex(x) for x in hits])
        for x in hits if pick is None else [hits[k] for k in pick]: put(m, x, o, w, '第 66 步：' + note); n[0] += 1
    li = lambda r, v: lambda a: a.li(r, v)

    # helpers
    a = Asm(REG[0])
    a.label('ig_x'); a.li('R1', 211); a.mul('R0', 'R1'); a.lsr('R0', 1); a.add7('R0', 4); a.mov('R5', 'R0'); a.rts()                # R0 card 0-2 -> R0 = R5 = x
    a.label('ig_w'); a.li('R2', 109); a.cmp('R5', '==', 'R2'); a.li('R3', 102); a.li('R2', 101); a.movcc('R2', 'R3'); a.rts()      # R5 x -> R2 width (R3 used)
    c = a.assemble(); a.verify(); spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert REG[0] + len(c) <= REG[1] and all(q <= REG[0] or p >= REG[1] for p, q in spans) and at(img, *(REG[0], REG[1] - REG[0])) == at(stock, REG[0], REG[1] - REG[0])
    for x in range(BASE, 0xe3000, 2):
        if img[x + 1 - BASE] in (0xe2, 0xe3): assert not REG[0] <= call_target(img, x) < REG[1], hex(x)
    m['patches'].append({'file': 'BF547', 'addr': hex(REG[0]), 'orig': at(stock, REG[0], len(c)).hex(), 'new': c.hex(), 'note': f'第 66 步：ig_x、ig_w（{len(c)} 字节，没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）'})
    X, W = a.labels['ig_x'], a.labels['ig_w']

    def call_at(x, old, new, note):
        o = bits(old); assert at(img, x, len(o)) == o, note; t = Asm(x); new(t); b = t.assemble(); t.verify(); put(m, x, o, b + bytes(len(o) - len(b)), '第 66 步：' + note); n[0] += 1

    def find(rng, old):
        o = bits(old); i = img.find(o, rng[0] - BASE, rng[1] - BASE); assert i >= 0 and img.find(o, i + 1, rng[1] - BASE) < 0; return i + BASE

    # info_draw: the lower cards, then labels and values (first card: x is a short constant)
    rect = lambda x, w: lambda a: (a.li('R0', x), a.li('R1', 128), a.li('R2', w))
    for x, nx, w in ((4, 4, 101), (108, 109, 102), (212, 215, 101)): sub(DRAW, rect(x, 100), rect(nx, w), 1, '下面的卡片')
    sub(DRAW, lambda a: (a.li('R1', 14), a.li('R2', 8)), lambda a: (a.li('R1', 16), a.li('R2', 10)), 1, '「电池」')
    sub(DRAW, lambda a: (a.li('R1', 172), a.li('R2', 8)), lambda a: (a.li('R1', 174), a.li('R2', 10)), 1, '「可拍」')
    sub(DRAW, lambda a: (a.li('R1', 14), a.li('R2', 134)), lambda a: (a.li('R1', 16), a.li('R2', 134)), 1, '左边卡片的标题')
    sub(DRAW, li('R1', 118), li('R1', 121), 2, '中间卡片的文字'); sub(DRAW, li('R1', 222), li('R1', 227), 2, '右边卡片的文字')
    sub(DRAW, lambda a: (a.li('R1', 14), a.li('R2', 82)), lambda a: (a.li('R1', 16), a.li('R2', 82)), 1, '左边卡片的值')
    # digits one down, units on their bottom line (% is a Latin glyph, 张 hangs 2 px lower)
    sub(DRAW, li('R2', 40), li('R2', 41), 2, '大数字'); sub(DRAW, li('R2', 53), li('R2', 54), 1, '大数字（五位）')
    sub(DRAW, lambda a: (a.li('R2', 62), a.li('R3', 3)), lambda a: (a.li('R2', 63), a.li('R3', 3)), 2, '「%」', [0]); sub(DRAW, lambda a: (a.li('R2', 62), a.li('R3', 3)), lambda a: (a.li('R2', 61), a.li('R3', 3)), 2, '「张」', [1])
    sub(DRAW, lambda a: (a.mov('R1', 'R0'), a.add7('R1', 2)), lambda a: (a.mov('R1', 'R0'), a.add7('R1', 0)), 2, '「张」离右边远一点', [1])
    # battery cells
    for k in range(10): sub(DRAW, lambda a: (a.li('R0', 14 + 13 * k), a.li('R1', 100)), lambda a: (a.li('R0', 16 + 13 * k), a.li('R1', 100)), 1, '电量格')
    sub(DRAW, lambda a: (a.add7('R0', 12), a.li('R1', 96)), lambda a: (a.add7('R0', 14), a.li('R1', 96)), 1, '电量指针')
    # card bar: 64 ticks from x 174
    sub(DRAW, lambda a: (a.li('R1', 57), a.mul('R0', 'R1')), lambda a: a.shl('R0', 6), 1, '刻度 64 条')
    x = find(DRAW, lambda a: (a.li('R1', 57), a.cmp('R1', '<u', 'R0'))); assert at(img, x + 6, 2) == bits(lambda a: a.mov('R0', 'R1'))
    o = at(img, x, 8); nb = bits(lambda a: (a.li('R1', 1), a.shl('R1', 6), a.min_('R0', 'R0', 'R1'))); assert len(nb) == 8; put(m, x, o, nb, '第 66 步：最多 64 条'); n[0] += 1
    sub(DRAW, lambda a: (a.li('R0', 57), a.cmp('R7', '<', 'R0')), lambda a: (a.li('R0', 63), a.cmp('R7', '<=', 'R0')), 1, '画 64 条')
    sub(DRAW, lambda a: (a.shl('R0', 1), a.li('R1', 172)), lambda a: (a.shl('R0', 1), a.li('R1', 174)), 1, '刻度起点'); sub(DRAW, lambda a: (a.shl('R0', 1), a.li('R1', 171)), lambda a: (a.shl('R0', 1), a.li('R1', 173)), 1, '刻度指针')

    # ic_cell, ic_pop: place, width, text
    old = lambda a: (a.li('R1', 104), a.mul('R0', 'R1'), a.add7('R0', 4), a.mov('R5', 'R0')); call_at(find(CELL, old), old, lambda a: a.call(X), '选中 / 自选的卡片：位置')
    old2 = lambda a: (a.li('R0', 104), a.mul('R0', 'R7'), a.add7('R0', 4), a.mov('R5', 'R0')); call_at(find(POP, old2), old2, lambda a: (a.mov('R0', 'R7'), a.call(X)), '自定义页的卡片：位置')
    for r in (CELL, POP): call_at(find(r, li('R2', 100)), li('R2', 100), lambda a: a.call(W), '卡片宽度')
    txt = lambda k: lambda a: (a.mov('R1', 'R5'), a.add7('R1', k)); sub(CELL, txt(10), txt(12), 5, '卡片里的文字'); sub(POP, txt(10), txt(12), 3, '自定义页的文字')
    for r in (CELL, POP): sub(r, li('R0', 86), li('R0', 88), 1, '选中的红点跟着文字右移 2')
    # the owner: 「去掉 只看」: CC is always true, so the line is never drawn
    sub(POP, lambda a: a.cmp('R0', '<', 2), lambda a: a.cmp('R0', '==', 'R0'), 1, '自定义页不写「只看」')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(n[0], 'places;', len(c), 'of', REG[1] - REG[0], 'bytes')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
