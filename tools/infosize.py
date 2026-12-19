#!/usr/bin/env python3
"""Step 63 (the owner, 2026-12-18): 「这里所有卡片的文字大小都要统一一下」.

INFO page, values of the three bottom cards: they used the large font when the text fitted and the small one otherwise (800T and
无编码 large, A 1/125s small). Long values (A 1/4000s, lens names) never fit in the large font, so all use the small one now, also
the card being changed. Four constants: start font of ifit and iwrap (tools/menupatch.py), pen height in iwrap, wheel (tools/infocells.py).

    python3 tools/infosize.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import menupatch
from infocells import call_target
from infopatch import FONT1, FONT2
from pixopts import built_image, put
from playjpg import bits

BASE = 0x20000
STEP_NAME = '第 63 步：INFO 页下面三张卡片的文字大小统一'


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); pen = menupatch.pen
    # ic_cell (tools/infocells.py): R2 = 82; CALL iwrap; CALL ifit. An older copy of both is still in the image, unused
    pat = bits(lambda c: c.li('R2', 82)); g = []; i = img.find(pat)
    while i >= 0:
        x = i + BASE + len(pat)
        if img[x + 1 - BASE] == 0xe3 and img[x + 5 - BASE] == 0xe3: g.append((call_target(img, x), call_target(img, x + 4)))
        i = img.find(pat, i + 1)
    assert len(g) == 1, g; iwrap, ifit = g[0]; print('iwrap', hex(iwrap), 'ifit', hex(ifit)); assert ifit < iwrap < ifit + 0x100

    def live(pat):
        h = []; i = img.find(pat)
        while i >= 0: h.append(i + BASE); i = img.find(pat, i + 1)
        u = [x for x in h if ifit <= x < iwrap + 0x100] if len(h) > 1 else h; assert len(u) == 1, [hex(x) for x in h]; return u[0]

    def swap(what, f, a, b):
        """f(asm, font): the code with the large and the small font"""
        old, new = bits(lambda c: f(c, a)), bits(lambda c: f(c, b)); assert len(old) == len(new) and old != new
        x = live(old); put(m, x, old, new, '第 63 步：' + what); print(what, hex(x))
    swap('卡片一行文字（ifit）', lambda c, f: (c.li('R0', 0), c.stb('P4', 0, 'R0'), c.li('R6', f)), FONT2, FONT1)
    swap('镜头卡片（iwrap）：量宽度', lambda c, f: (c.li('R0', 0), c.stb('P4', 0, 'R0'), c.mov('R0', 'FP'), c.add7('R0', -0x30), c.li('R1', f)), FONT2, FONT1)
    old = lambda f: bits(lambda c: (c.mov('R0', 'FP'), c.add7('R0', -0x30), c.ld32('R1', 'FP', -0x34), c.li('R2', pen(172, 30, f)), c.li('R3', f)))
    assert len(old(FONT1)) == len(old(FONT2)); x = live(old(FONT2)); put(m, x, old(FONT2), old(FONT1), '第 63 步：镜头卡片（iwrap）：画'); print('iwrap draw', hex(x))
    swap('正在修改的卡片（滚轮中间一行）', lambda c, f: (c.li('R2', 172), c.li('R3', f)), FONT2, FONT1)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
