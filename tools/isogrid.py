#!/usr/bin/env python3
"""Step 34: the option grid page (ISO) centred (owner, 2026-12-13: 「iso 页面的按钮都居中一点 整体居中
现在上面空了一行」).

Before: the cells started 38 px below the top of the page (room for a title that our page does not
draw), so there was an empty band on top and 4 px below; the text sat at the left of each cell.
Now:
  - the block of cells is centred vertically in the page: top = (page height - (rows x pitch - 2)) / 2
    (never < 0). Rows and pitch as before (3 columns, 40 px pitch up to 5 rows, else 202 / rows).
  - the text is centred in the cell (text rect x + 4 .. x + 97 of the 101 px cell), flags 7 (v-centre,
    left) -> 0xf (centred both). The saved-value dot moves from x + 91 to x + 95, so the widest label
    (AUTO ISO, 84 px) touches neither the red bar nor the dot.
Columns were already centred (4 px left, 5 px right).

Same-length changes in the step-4 cell code (tools/menupatch.py fl_grid), so nothing else moves:
  - `R0 = [P4 + 0x18]` (page top) -> `CALL og_top` = page top + centring offset - 38 (the following
    `R1 += 38` stays). og_top is in the free end of the dead code 0xd65d0-0xd68f0 (after step 33).
  - `R1 += 10` -> `R1 += 4`, `R6 = 101` -> `R6 = 97` (text rect), `P1 = 7` -> `P1 = 0xf`; dot `R1 = 91` -> 95.

    python3 tools/isogrid.py mods/m9-plus/mod-menu33.json mods/m9-plus/mod-menu34.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put

BASE = 0x20000
REG = (0xd6810, 0xd68f0)
UDIV = 0xb4a4c


def seq(emit):
    a = Asm(0x100000); emit(a); return a.assemble()


def find(img, b):
    i = img.find(b, 0)
    assert i >= 0 and img.find(b, i + 1) < 0, f'pattern {b.hex()} found {img.count(b)} times'
    return i + BASE


def emit_top(a):
    # R0 = [P4+0x18] + top - 38 ; keeps R1 (pitch x row), R4-R7, P3-P5
    a.label('og_top')
    a.link(8)
    a.st32('FP', -4, 'R1')
    a.ld32('R0', 'P4', 0x4c); a.add7('R0', 2); a.li('R1', 3); a.call(UDIV)    # rows
    a.mul('R0', 'R6'); a.add7('R0', -2)                                        # block height
    a.ld32('R1', 'P4', 0x20); a.ld32('R2', 'P4', 0x18); a.sub('R1', 'R1', 'R2')
    a.sub('R1', 'R1', 'R0'); a.asr('R1', 1)                                    # top
    a.li('R0', 0); a.cmp('R1', '<', 'R0'); a.if_cc('ot_pos', neg=True)
    a.mov('R1', 'R0')
    a.label('ot_pos')
    a.add('R0', 'R2', 'R1'); a.add7('R0', -38)
    a.ld32('R1', 'FP', -4)
    a.unlink(); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    # y of a cell: R1 = R6 * R7 ; R0 = [P4+0x18] ; R1 += R0 ; R1 += 38 ; [FP-8] = R1
    def y_seq(a):
        a.mov('R1', 'R6'); a.mul('R1', 'R7'); a.ld32('R0', 'P4', 0x18); a.add('R1', 'R1', 'R0'); a.add7('R1', 38)
        a.st32('FP', -8, 'R1')
    ys = find(img, seq(y_seq))
    y_site = ys + len(seq(lambda a: (a.mov('R1', 'R6'), a.mul('R1', 'R7'))))
    # text: R1 = [FP-4] ; R1 += 10 ; ... R6 = 101 ; P0 = R6 ; P2 += P0 ; P0 = FONT1 ; P1 = 7
    def t_seq(a, dx=10, w=101):
        a.ld32('R1', 'FP', -4); a.add7('R1', dx); a.ld32('R2', 'FP', -8); a.ld32('R3', 'FP', -0xc); a.add('R3', 'R3', 'R2')
        a.ld32('P2', 'FP', -4); a.li('R6', w); a.mov('P0', 'R6'); a.add('P2', 'P2', 'P0')
    old_t = seq(t_seq); ts = find(img, old_t)
    new_t = seq(lambda a: t_seq(a, 4, 97))
    assert len(old_t) == len(new_t)
    p1 = ts + len(old_t)
    # next: P0 = FONT1 (2 or 8 bytes) then P1 = 7 (2 bytes)
    p7 = seq(lambda a: a.li('P1', 7))
    k = [o for o in (2, 8) if img[p1 + o - BASE:p1 + o + 2 - BASE] == p7]
    assert len(k) == 1, 'P1 = 7 not where expected'
    pf = p1 + k[0]
    # new code
    a = Asm(REG[0]); emit_top(a); code = a.assemble(); a.verify()
    assert REG[0] + len(code) <= REG[1]
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= REG[0] or a0 >= REG[1], f'{p["addr"]} overlaps {REG[0]:#x}'
    m['patches'].append({"file": "BF547", "addr": hex(REG[0]), "orig": stock[REG[0] - BASE:REG[0] - BASE + len(code)].hex(),
                         "new": code.hex(), "note": f"第 34 步：ISO 网格页上下居中（{len(code)} 字节，没人调用的原厂代码）"})
    c = Asm(y_site); c.call(a.labels['og_top']); nb = c.assemble(); c.verify()
    put(m, y_site, img[y_site - BASE:y_site - BASE + 4], nb, '第 34 步：网格格子 y 改由 og_top 算（整体上下居中）')
    put(m, ts, old_t, new_t, '第 34 步：网格格子文字区 x+4..x+97')
    # saved-value dot: R0 = [FP-4] ; R1 = 91 ; R0 += R1  ->  95 (clear of the widest label, AUTO ISO)
    def d_seq(a, dx=91):
        a.ld32('R0', 'FP', -4); a.li('R1', dx); a.add('R0', 'R0', 'R1'); a.ld32('R1', 'FP', -0xc); a.lsr('R1', 1)
    ds = find(img, seq(d_seq))
    put(m, ds, seq(d_seq), seq(lambda a: d_seq(a, 95)), '第 34 步：网格格子当前值圆点右移 4 像素')
    put(m, pf, seq(lambda a: a.li('P1', 7)), seq(lambda a: a.li('P1', 0xf)), '第 34 步：网格格子文字居中')
    m['name'] += '；第 34 步：ISO 网格页整体上下居中、格子文字居中'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'y site {y_site:#x}, text {ts:#x}, flags {pf:#x}; og_top {REG[0]:#x} + {len(code)}; {len(a.listing)} instructions verified')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
