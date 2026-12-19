#!/usr/bin/env python3
"""BF547 patch, G2 menu restyle step 1: card look for the MENU and SET lists (layout and keys stay stock).

Built on top of the m9-plus code (tools/infopatch.py): the new code goes right after it in the
same zero gap (docs/menu-impl-notes.md section 7) and reuses its `fillr` helper.

What changes (docs/menu-restyle-plan.md step 1):
  0xfcf74 menu row erase  0x53ba0 -> row_erase: black row, dark rounded card, red left bar when
                                     selected, label (grey; white when selected; dim when disabled)
  0xfcf78 menu row draw   0x53d38 -> row_draw: the STOCK value drawing runs with the card colour as
                                     background and white text (selection flag cleared for that call,
                                     so no red frame), then the card margins/corners are cut back out
  0xfd050 option popup    0x55154 -> pop_draw: popup colours set to the G2 panel/grey, then stock draw
  0x5503a popup frame red 0xff00 -> 0xe200 (Leica-ish red; every popup)
Every new method first checks that the row/popup belongs to the MENU or SET list (uiroot + 0x22f8 /
+ 0x4638) and otherwise runs the stock method unchanged (factory Debug / Asm Setup lists).
Pointing the three slots back at the stock functions and restoring the 4 bytes = stock behaviour.

    python3 tools/menupatch.py work/unpacked/BF547 --step 1 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu1.json
    python3 tools/menupatch.py work/unpacked/BF547 --step 2 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu2.json
    python3 tools/menupatch.py work/unpacked/BF547 --step 3 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu3.json
    python3 tools/menupatch.py work/unpacked/BF547 --step 4 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu4.json
    python3 tools/menupatch.py work/unpacked/BF547 --step 5 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu5.json
    python3 tools/menupatch.py work/unpacked/BF547 --step 6 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu6.json
"""
import argparse
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import infopatch
from infopatch import BASE, GAP_END, CANVAS, DRAW_TEXT, TEXT_WIDTH, rgb

UIROOT, MENU_OFF, SET_OFF = 0x256768, 0x22f8, 0x4638
UI_TR = 0x40570
SLOTS = [  # (slot, stock function, new label, what)
    (0xfcf74, 0x53ba0, 'row_erase', '菜单行擦除（标签）'),
    (0xfcf78, 0x53d38, 'row_draw', '菜单行绘制（数值）'),
    (0xfd050, 0x55154, 'pop_draw', '选项弹窗绘制'),
]
POP_RED_SITE, POP_RED_OLD, POP_RED_NEW = 0x5503a, bytes.fromhex('82e100ff'), bytes.fromhex('82e100e2')

BLACK, WHITE = rgb('#000000'), rgb('#ffffff')
CARD, ROW, SUB, DIMTXT, RED = rgb('#1c1c1f'), rgb('#2e2e33'), rgb('#8e8e94'), rgb('#4a4a50'), rgb('#e20613')
FONT1, FONT2 = 3, 2


def FONT_DESC(idx):
    """offset of a font descriptor in the canvas object (font_get_desc 0x88cc4: canvas + 0x10 + idx * 0x14)"""
    return 0x10 + idx * 0x14


# ---- step 2 (grid) ----------------------------------------------------------------------------
SLOTS2 = [  # (slot, stock function, new label, what)
    (0xfcfb8, 0x545d4, 'grid_layout', '菜单列表布局'),
    (0xfcfc4, 0x54500, 'grid_key', '菜单列表按键'),
    (0xfcf74, 0x53ba0, 'card_erase', '菜单行擦除（卡片 + 标签）'),
    (0xfcf78, 0x53d38, 'card_draw', '菜单行绘制（数值）'),
    (0xfd050, 0x55154, 'pop_draw', '选项弹窗绘制'),
    (0xfd124, 0x56008, 'sb_erase', '滚动条擦除'),
    (0xfd128, 0x55f44, 'sb_draw', '滚动条绘制（页码小点）'),
]
STOCK_LAYOUT, STOCK_KEY, STOCK_ERASE, STOCK_DRAW = 0x545d4, 0x54500, 0x53ba0, 0x53d38
STOCK_SB_ERASE, STOCK_SB_DRAW = 0x56008, 0x55f44
ROW_MOVE, WIDGET_MOVE, SET_VALUE = 0x538f4, 0x57998, 0x538e0          # menuitem_move_resize, widget_move_resize, listitem_set_value_text
IS_VISIBLE, SET_VISFLAG, WIDGET_SHOW = 0x57800, 0x57810, 0x5776c
NEXT_INDEX, PREV_INDEX, SET_SELECTED, SB_SET_POS = 0x54004, 0x54078, 0x5388c, 0x55edc
UDIV = 0xb4a4c                                                        # R0 / R1 unsigned (clobbers R0-R3, P0, LC0)
GRID_X0, GRID_Y0, PITCH_X, PITCH_Y, CARD_W, CARD_H = 4, 4, 154, 78, 150, 74
INS_TOP, INS_BOT, INS_LEFT, INS_RIGHT = 30, 6, 5, 5                   # value area inside the card
LABEL_X, LABEL_Y, BAR_Y, CHEV_Y, ELLIPSIS_W = 10, 6, 14, 42, 9
CHEV = [(0, 0), (1, 1), (2, 2), (3, 3), (4, 4), (3, 5), (2, 6), (1, 7), (0, 8)]   # "›" from 2 x 2 dots (no glyph in the fonts)
POP_ROW, VIS_H, SB_X0 = 34, 238, 310
POP_Y = [35, 103, 205]                    # popup top per card row, on the stock row grid 1 + 34 m (bottom 239)
assert all((239 - y) % POP_ROW == 0 for y in POP_Y)
CORNER = [5, 3, 2, 1, 1]                                              # radius-8 corner insets, line by line


def build(img, org, L0, step=1):
    """L0: labels of the m9-plus code (for fillr)"""
    a = Asm(org)
    fillr = L0['fillr']

    def fill(x, y, w, h):
        """x/y/w/h: callables that emit code loading R0/R1/R2/R3"""
        x(); y(); w(); h(); a.call(fillr)

    # ------------------------------------------------ is_ml(R0 list) -> R0 = 1 for MENU / SET (clobbers R1, R2, P2)
    a.label('is_ml')
    a.li('P2', UIROOT); a.ld32('R1', 'P2', 0)
    a.li('R2', MENU_OFF); a.add('R2', 'R1', 'R2'); a.cmp('R0', '==', 'R2'); a.if_cc('ml_yes')
    a.li('R2', SET_OFF); a.add('R2', 'R1', 'R2'); a.cmp('R0', '==', 'R2'); a.if_cc('ml_yes')
    a.li('R0', 0); a.rts()
    a.label('ml_yes'); a.li('R0', 1); a.rts()

    # registers in both row methods: P5 row, R5 x0 (or value x0), R6 y0, R7 x1, [FP-0x14] y1
    def geometry(x0_off=0x14):
        a.ld32('R5', 'P5', x0_off); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c)
        a.ld32('R0', 'P5', 0x20); a.st32('FP', -0x14, 'R0')

    def r(reg, base, d=0):
        """emit reg = base + d ; base is 'x0' (R5), 'y0' (R6), 'x1' (R7), 'y1' ([FP-0x14]) or an int"""
        def f():
            if isinstance(base, int):
                a.li(reg, base + d); return
            if base == 'y1':
                a.ld32(reg, 'FP', -0x14)
            else:
                a.mov(reg, {'x0': 'R5', 'y0': 'R6', 'x1': 'R7'}[base])
            if d:
                a.li('R3' if reg != 'R3' else 'R2', d) if not -64 <= d < 64 else None
                if -64 <= d < 64:
                    a.add7(reg, d)
                else:
                    tmp = 'R3' if reg != 'R3' else 'R2'
                    a.add(reg, reg, tmp)
        return f

    def span(reg, lo, hi, d=0):
        """reg = hi - lo + d"""
        def f():
            r(reg, hi)()
            if lo == 'y1':
                a.ld32('R3' if reg != 'R3' else 'R2', 'FP', -0x14)
                a.sub(reg, reg, 'R3' if reg != 'R3' else 'R2')
            else:
                a.sub(reg, reg, {'x0': 'R5', 'y0': 'R6', 'x1': 'R7'}[lo])
            if d:
                a.add7(reg, d)
        return f

    def corners(left=True, right=True):
        """cut 2-px rounded corners out of the card x0+2 .. x1-2, y0+2 .. y1-2 (colour R4 = black)"""
        for side, on in (('l', left), ('r', right)):
            if not on:
                continue
            for top in (True, False):
                xb, dx2, dx1 = ('x0', 2, 2) if side == 'l' else ('x1', -4, -3)
                yb, dy2, dy1 = ('y0', 2, 3) if top else ('y1', -3, -4)
                fill(r('R0', xb, dx2), r('R1', yb, dy2), r('R2', 2), r('R3', 1))
                fill(r('R0', xb, dx1), r('R1', yb, dy1), r('R2', 1), r('R3', 1))

    if step != 2:
        # ================================================================ row erase (slot 0xfcf74): card + label
        a.label('row_erase')
        a.push(4, 3); a.link(0x30)          # text rect FP-0x10..-4, y1 FP-0x14
        a.mov('P5', 'R0')
        a.ld32('R0', 'P5', 0x3c); a.call('is_ml')
        a.cmp('R0', '==', 0); a.if_far('re_stock')
        geometry()
        a.li('R4', BLACK)
        fill(r('R0', 'x0'), r('R1', 'y0'), span('R2', 'x0', 'x1'), span('R3', 'y0', 'y1'))
        a.li('R4', CARD)
        a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('re_c1')
        a.li('R4', ROW)
        a.label('re_c1')
        fill(r('R0', 'x0', 2), r('R1', 'y0', 2), span('R2', 'x0', 'x1', -4), span('R3', 'y0', 'y1', -4))
        a.li('R4', BLACK)
        corners()
        a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('re_nobar')
        a.li('R4', RED)
        fill(r('R0', 'x0', 2), r('R1', 'y0', 8), r('R2', 3), span('R3', 'y0', 'y1', -16))
        a.label('re_nobar')
        # label colour: white when selected, dim when disabled (entry state 2), else grey
        a.li('R4', SUB)
        a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('re_l1')
        a.li('R4', WHITE)
        a.label('re_l1')
        a.ld32('P2', 'P5', 0x48); a.ld32('R0', 'P2', 8); a.cmp('R0', '==', 2); a.if_cc('re_l2', neg=True)
        a.li('R4', DIMTXT)
        a.label('re_l2')
        # label = ui_tr(entry[0]) in {x0+10, y0, x0+160, y1}, FONT1, v-centred + left (flags 7)
        a.ld32('P2', 'P5', 0x48); a.ld32('R0', 'P2', 0); a.call(UI_TR)
        a.mov('R1', 'R5'); a.add7('R1', 10); a.st32('FP', -0x10, 'R1')
        a.st32('FP', -0xc, 'R6')
        a.li('R2', 160); a.add('R1', 'R5', 'R2'); a.st32('FP', -0x8, 'R1')
        a.ld32('R1', 'FP', -0x14); a.st32('FP', -0x4, 'R1')
        a.li('R1', FONT1); a.st32('SP', 0xc, 'R1'); a.st32('SP', 0x10, 'R4'); a.li('R1', 7); a.st32('SP', 0x14, 'R1')
        a.mov('R1', 'R0')
        a.li('P2', CANVAS); a.ld32('R0', 'P2', 0)
        a.mov('R2', 'FP'); a.add7('R2', -0x10)
        a.call(DRAW_TEXT)
        a.li('R0', 0)
        a.unlink(); a.pop(4, 3); a.rts()
        a.label('re_stock')
        a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(SLOTS[0][1])

        # ================================================================ row draw (slot 0xfcf78): stock value on the card
        a.label('row_draw')
        a.push(4, 3); a.link(0x20)
        a.mov('P5', 'R0')
        a.ld32('R0', 'P5', 0x3c); a.call('is_ml')
        a.cmp('R0', '==', 0); a.if_far('rd_stock')
        # stock draw with: background = card colour, text = white, selection flag cleared (no red frame)
        a.ldb('R4', 'P5', 0x45); a.ld32('R5', 'P5', 0xd4); a.ld32('R6', 'P5', 0xd0)
        a.li('R0', CARD); a.cmp('R4', '==', 0); a.if_cc('rd_c1')
        a.li('R0', ROW)
        a.label('rd_c1')
        a.st32('P5', 0xd4, 'R0')
        a.li('R0', WHITE); a.st32('P5', 0xd0, 'R0')
        a.li('R0', 0); a.stb('P5', 0x45, 'R0')
        if step >= 3:
            # SET white balance row, popup closed: the stock draw runs with the current option's
            # prefix glyph removed and the value column moved right by WB_TEXT_DX; the new icon goes
            # into that gap afterwards. P4 = option (0 = not that row), P3 = its stock prefix.
            a.mov('R0', 'P5'); a.call('wb_row_opt'); a.mov('P4', 'R0')
            a.cmp('P4', '==', 0); a.if_cc('rd_nowb')
            a.ld32('P3', 'P4', 8); a.li('R0', 0); a.st32('P4', 8, 'R0')
            a.ld32('R0', 'P5', 0x24); a.li('R1', WB_TEXT_DX); a.add('R0', 'R0', 'R1'); a.st32('P5', 0x24, 'R0')
            a.label('rd_nowb')
        a.mov('R0', 'P5'); a.call(SLOTS[1][1])
        if step >= 3:
            a.cmp('P4', '==', 0); a.if_cc('rd_nowb2')
            a.st32('P4', 8, 'P3')
            a.ld32('R0', 'P5', 0x24); a.li('R1', WB_TEXT_DX); a.sub('R0', 'R0', 'R1'); a.st32('P5', 0x24, 'R0')
            a.label('rd_nowb2')
        a.stb('P5', 0x45, 'R4'); a.st32('P5', 0xd4, 'R5'); a.st32('P5', 0xd0, 'R6')
        # cut the card margins back out of the value part: 2 px top/bottom, 2 px right, rounded corners
        geometry(x0_off=0x24)
        a.li('R4', BLACK)
        fill(r('R0', 'x0'), r('R1', 'y0'), span('R2', 'x0', 'x1'), r('R3', 2))
        fill(r('R0', 'x0'), r('R1', 'y1', -2), span('R2', 'x0', 'x1'), r('R3', 2))
        fill(r('R0', 'x1', -2), r('R1', 'y0'), r('R2', 2), span('R3', 'y0', 'y1'))
        corners(left=False)
        if step >= 3:
            a.cmp('P4', '==', 0); a.if_cc('rd_noicon')
            a.ld32('R0', 'P5', 0x24); a.add7('R0', WB_ICON_DX)
            a.ld32('R1', 'P5', 0x20); a.ld32('R2', 'P5', 0x18); a.sub('R1', 'R1', 'R2'); a.add7('R1', -13); a.lsr('R1', 1)
            a.add('R1', 'R1', 'R2')
            a.ld32('R2', 'P4', 4); a.li('R4', WHITE); a.call('wb_icon')
            a.label('rd_noicon')
        a.li('R0', 0)
        a.unlink(); a.pop(4, 3); a.rts()
        a.label('rd_stock')
        a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(SLOTS[1][1])

    if step >= 3:
        build_pop3(a, L0)
    if step >= 4:
        build_sub4(a, L0, fw_question_text(img))
        if step >= 5:
            build_info5(a, L0)
        if step >= 6:
            build_play6(a, L0)
    if step < 3:
        # ============================================================ popup draw (slot 0xfd050): G2 colours, stock draw
        a.label('pop_draw')
        a.push(None, 5); a.link(0xc)
        a.mov('P5', 'R0')
        a.ld32('P2', 'P5', 0x3c); a.ld32('R0', 'P2', 0x3c); a.call('is_ml')
        a.cmp('R0', '==', 0); a.if_cc('pd_go')
        a.li('R0', ROW); a.st32('P5', 0x5c, 'R0')
        a.li('R0', SUB); a.st32('P5', 0x60, 'R0')
        a.label('pd_go')
        a.mov('R0', 'P5'); a.unlink(); a.pop(None, 5); a.jump_l(SLOTS[2][1])
    if step == 2:
        build_grid(a, L0, fill, geometry, r, span)
    a.align(4)
    return a


def build_grid(a, L0, fill, geometry, r, span):
    """step 2: 2 x 3 cards per page, left/right keys, page-dot indicator (docs/menu-restyle-plan.md)"""

    def entry(dst, idx):
        """dst = entry pointer of list P5 at index register idx (clobbers R0, R1, P2)"""
        a.mov('R0', idx); a.shl('R0', 2); a.li('R1', 0x2260); a.add('R0', 'R0', 'R1')
        a.mov('P2', 'R0'); a.add('P2', 'P2', 'P5'); a.ld32(dst, 'P2', 0)

    def ret(val=None, dr=4, pr=3):
        if val is not None:
            a.li('R0', val)
        a.unlink(); a.pop(dr, pr); a.rts()

    # ------------------------------------------------ pagef(R0 list, R1 index) -> R0 = page of that index
    # page = (number of not-hidden entries before the index) / 6 ; hidden (state 1) entries take no card,
    # exactly like the stock layout. (x * 43) >> 8 == x / 6 for x < 128 (lists hold at most 40 entries).
    a.label('pagef')
    a.mov('P0', 'R0'); a.li('R3', 0); a.li('R2', 0)
    a.li('P1', 0x2260); a.add('P1', 'P1', 'P0')
    a.label('pf_loop')
    a.cmp('R2', '<u', 'R1'); a.if_cc('pf_done', neg=True)
    a.ld32('P2', 'P1', 0); a.ld32('R0', 'P2', 8); a.cmp('R0', '==', 1); a.if_cc('pf_skip')
    a.add7('R3', 1)
    a.label('pf_skip')
    a.add7('P1', 4); a.add7('R2', 1); a.jump_s('pf_loop')
    a.label('pf_done')
    a.li('R1', 43); a.mul('R3', 'R1'); a.lsr('R3', 8); a.mov('R0', 'R3'); a.rts()

    # ================================================================ list layout (slot 0xfcfb8)
    # P5 list, R7 count, R6 index, R5 card ordinal, R4 page, P3 entry, P4 row; FP-4 card x, FP-8 card y
    a.label('grid_layout')
    a.push(4, 3); a.link(0x20)          # FP-4 card x, FP-8 card y, FP-0xc popup y
    a.mov('P5', 'R0'); a.call('is_ml')
    a.cmp('R0', '==', 0); a.if_far('gl_stock')
    a.ld32('R7', 'P5', 0x2328); a.cmp('R7', '==', 0); a.if_far('gl_empty')
    a.mov('R0', 'P5'); a.ld32('R1', 'P5', 0x232c); a.call('pagef'); a.mov('R4', 'R0')
    a.li('R5', 0); a.li('R6', 0)
    a.label('gl_loop')
    a.cmp('R6', '<u', 'R7'); a.if_far('gl_done', neg=True)
    entry('P3', 'R6'); a.ld32('P4', 'P3', 0x18)
    a.ld32('R0', 'P3', 8); a.cmp('R0', '==', 1); a.if_far('gl_hide')
    a.mov('R2', 'R5'); a.li('R1', 43); a.mul('R2', 'R1'); a.lsr('R2', 8)
    a.mov('R3', 'R5'); a.add7('R5', 1)
    a.cmp('R2', '==', 'R4'); a.if_far('gl_hide', neg=True)
    # card k = ordinal - 6 * page: column k & 1, row k >> 1
    a.li('R1', 6); a.mov('R2', 'R4'); a.mul('R2', 'R1'); a.sub('R3', 'R3', 'R2')
    a.li('R1', 1); a.and_('R0', 'R3', 'R1'); a.li('R1', PITCH_X); a.mul('R0', 'R1'); a.add7('R0', GRID_X0)
    a.st32('FP', -4, 'R0')
    a.lsr('R3', 1)
    a.la('P2', 'pop_y'); a.mov('P1', 'R3'); a.add('P2', 'P2', 'P1'); a.ldb('R0', 'P2', 0); a.st32('FP', -0xc, 'R0')
    a.li('R1', PITCH_Y); a.mul('R3', 'R1'); a.add7('R3', GRID_Y0); a.st32('FP', -8, 'R3')
    # popup: stock row move_resize with a stand-in row whose value column (x0 + 160 .. x1) is the card
    # column and whose height is the stock 34 px, so the stock popup maths (rows per screen, moving up
    # to stay on screen, one-cell mode for long lists, popup row height > 0) all stay as they were.
    # The stand-in row's y comes from POP_Y: the stock moves a popup up by WHOLE rows (rounded down),
    # which only lands on screen when y is on the stock 34-px row grid (1 + 34 m).
    a.li('R0', VIS_H); a.st32('P4', 0xcc, 'R0')
    a.ld32('R0', 'FP', -4); a.li('R1', CARD_W); a.add('R0', 'R0', 'R1'); a.st32('SP', 0xc, 'R0')
    a.ld32('R2', 'FP', -0xc); a.mov('R0', 'R2'); a.add7('R0', POP_ROW); a.st32('SP', 0x10, 'R0')
    a.ld32('R1', 'FP', -4); a.li('R0', -160); a.add('R1', 'R1', 'R0')
    a.mov('R0', 'P4'); a.call(ROW_MOVE)
    # the row itself = the card; its client rect (insets) = the value area under the label
    for off, v in ((4, INS_TOP), (8, INS_BOT), (0xc, INS_LEFT), (0x10, INS_RIGHT)):
        a.li('R0', v); a.st32('P4', off, 'R0')
    a.ld32('R1', 'FP', -4); a.ld32('R2', 'FP', -8)
    a.mov('R0', 'R1'); a.li('R3', CARD_W); a.add('R0', 'R0', 'R3'); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R2'); a.li('R3', CARD_H); a.add('R0', 'R0', 'R3'); a.st32('SP', 0x10, 'R0')
    a.mov('R0', 'P4'); a.call(WIDGET_MOVE)
    # value refresh exactly as the stock layout: id ? uiroot->vt+8(uiroot, id) : 0
    a.ld32('R1', 'P3', 4); a.cmp('R1', '==', 0); a.if_cc('gl_v0')
    a.li('P2', UIROOT); a.ld32('P1', 'P2', 0); a.ld32('P2', 'P1', 0); a.ld32('P2', 'P2', 8)
    a.mov('R0', 'P1'); a.call_p('P2'); a.mov('R1', 'R0')
    a.label('gl_v0')
    a.mov('R0', 'P4'); a.call(SET_VALUE)
    a.li('R1', 1); a.jump_s('gl_show')
    a.label('gl_hide')
    a.li('R1', 0)
    a.label('gl_show')
    a.ld32('P2', 'P4', 0); a.ld32('P2', 'P2', 0x3c); a.mov('R0', 'P4'); a.call_p('P2')
    a.add7('R6', 1); a.jump_l('gl_loop')
    a.label('gl_done')
    # page dots = the stock scroll-bar child (drawn by sb_draw), only when there is more than one page
    a.li('P1', 0x220c); a.add('P4', 'P5', 'P1')
    a.ld32('R0', 'P5', 0x232c); a.st32('P4', 0x4c, 'R0')
    a.li('R0', 6); a.cmp('R5', '<=', 'R0'); a.if_cc('gl_one')
    a.mov('R0', 'P4'); a.li('R1', 1); a.call(SET_VISFLAG)
    a.li('R0', 320); a.st32('SP', 0xc, 'R0'); a.li('R0', 240); a.st32('SP', 0x10, 'R0')
    a.li('R1', SB_X0); a.li('R2', 0); a.mov('R0', 'P4'); a.call(WIDGET_MOVE)
    ret(0)
    a.label('gl_one')
    a.mov('R0', 'P4'); a.call(IS_VISIBLE); a.cmp('R0', '==', 0); a.if_cc('gl_ret')
    a.mov('R0', 'P4'); a.li('R1', 0); a.call(WIDGET_SHOW)
    a.label('gl_ret')
    ret(0)
    a.label('gl_empty')
    ret(-9)
    a.label('gl_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_LAYOUT)

    # ================================================================ list keys (slot 0xfcfc4)
    # u/d = one row (2 entries), l/r and the wheel = one entry; wrap-around and skipping hidden entries
    # come from the stock next/prev functions. The selection is moved here and never by the stock
    # menulist_select (its scroll loop needs the stock layout). Every other key -> stock.
    # P5 list, R7 key, R6 steps, R5 row's own answer, R4 index, P4 row; FP-4 old index
    a.label('grid_key')
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0'); a.li('R2', 0xff); a.and_('R7', 'R1', 'R2')
    a.call('is_ml')
    a.cmp('R0', '==', 0); a.if_far('gk_stock')
    a.ld32('R0', 'P5', 0x2328); a.cmp('R0', '==', 0); a.if_far('gk_stock')
    for keys, steps in ((b'd', 2), (b'u', -2), (b'rw', 1), (b'lc', -1)):
        a.li('R6', steps)
        for k in keys:
            a.li('R0', k); a.cmp('R7', '==', 'R0'); a.if_cc('gk_nav')
    a.jump_l('gk_stock')
    a.label('gk_nav')
    a.ld32('R4', 'P5', 0x232c); a.st32('FP', -4, 'R4')
    entry('P2', 'R4'); a.ld32('P4', 'P2', 0x18)
    a.cmp('P4', '==', 0); a.if_far('gk_ret0')
    # the row sees the key first, as in stock (an open popup takes up/down/wheel)
    a.ld32('P2', 'P4', 0); a.ld32('P2', 'P2', 0x1c); a.mov('R0', 'P4'); a.mov('R1', 'R7'); a.call_p('P2')
    a.mov('R5', 'R0')
    a.cmp('R5', '<', 0); a.if_far('gk_ret_r5', neg=True)
    a.mov('R0', 'P4'); a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.call(IS_VISIBLE)
    a.cmp('R0', '==', 0); a.if_far('gk_out', neg=True)            # popup open: never move under it
    a.label('gk_step')
    a.cmp('R6', '==', 0); a.if_cc('gk_moved')
    a.mov('R0', 'P5'); a.mov('R1', 'R4')
    a.cmp('R6', '<', 0); a.if_cc('gk_back')
    a.call(NEXT_INDEX); a.add7('R6', -1); a.jump_s('gk_stepped')
    a.label('gk_back')
    a.call(PREV_INDEX); a.add7('R6', 1)
    a.label('gk_stepped')
    a.mov('R4', 'R0'); a.jump_s('gk_step')
    a.label('gk_moved')
    a.ld32('R0', 'FP', -4); a.cmp('R0', '==', 'R4'); a.if_far('gk_out')
    a.mov('R0', 'P4'); a.li('R1', 0); a.call(SET_SELECTED)
    a.st32('P5', 0x232c, 'R4')
    entry('P2', 'R4'); a.ld32('R0', 'P2', 0x18); a.li('R1', 1); a.call(SET_SELECTED)
    a.li('P1', 0x220c); a.add('P2', 'P5', 'P1'); a.mov('R0', 'P2'); a.mov('R1', 'R4'); a.call(SB_SET_POS)
    a.mov('R0', 'P5'); a.ld32('R1', 'FP', -4); a.call('pagef'); a.mov('R6', 'R0')
    a.mov('R0', 'P5'); a.mov('R1', 'R4'); a.call('pagef')
    a.cmp('R0', '==', 'R6'); a.if_cc('gk_out')
    a.ld32('P2', 'P5', 0); a.ld32('P2', 'P2', 0x10); a.mov('R0', 'P5'); a.call_p('P2')   # new page: layout
    a.label('gk_out')
    # answer as stock: left/right -> -0xc (not handled), up/down/wheel -> the row's own answer
    a.mov('R0', 'R5')
    for k in b'lr':
        a.li('R1', k); a.cmp('R7', '==', 'R1'); a.if_cc('gk_unh')
    ret()
    a.label('gk_unh')
    ret(-0xc)
    a.label('gk_ret_r5')
    a.mov('R0', 'R5'); ret()
    a.label('gk_ret0')
    ret(0)
    a.label('gk_stock')
    a.mov('R0', 'P5'); a.mov('R1', 'R7'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_KEY)

    # ================================================================ fit1(R0 str, R1 x, R2 pen y, R3 max width), colour R4
    # FONT1, top-left; drops trailing characters (whole UTF-8 sequences) until it fits (the stock text
    # drawer does not clip and wraps at the rect edge)
    a.label('fit1')
    a.push(5, 3); a.link(0x48)       # buf FP-0x30..-1, x FP-0x34, y FP-0x38, maxw FP-0x3c
    a.st32('FP', -0x34, 'R1'); a.st32('FP', -0x38, 'R2'); a.st32('FP', -0x3c, 'R3')
    a.mov('P3', 'R0')
    a.mov('P4', 'FP'); a.add7('P4', -0x30)
    a.li('R5', 47)
    a.label('f1_copy')
    a.ldb('R0', 'P3', 0)
    a.li('R1', 0x20); a.cmp('R0', '<u', 'R1'); a.if_cc('f1_copied')
    a.cmp('R5', '==', 0); a.if_cc('f1_copied')
    a.stb('P4', 0, 'R0'); a.add7('P3', 1); a.add7('P4', 1); a.add7('R5', -1)
    a.jump_s('f1_copy')
    a.label('f1_copied')
    a.li('R0', 0); a.stb('P4', 0, 'R0')
    a.li('R6', 0)                     # 1 once characters were dropped
    a.label('f1_measure')
    a.li('P2', CANVAS); a.ld32('R0', 'P2', 0)
    a.mov('R1', 'FP'); a.add7('R1', -0x30); a.li('R2', FONT1)
    a.call(TEXT_WIDTH)
    a.mov('R7', 'R0')
    a.ld32('R1', 'FP', -0x3c)
    a.cmp('R0', '<=', 'R1'); a.if_cc('f1_draw')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R1', '<=u', 'R0'); a.if_cc('f1_draw')
    a.cmp('R6', '==', 0); a.if_cc('f1_drop', neg=True)
    a.li('R6', 1); a.ld32('R1', 'FP', -0x3c); a.add7('R1', -ELLIPSIS_W); a.st32('FP', -0x3c, 'R1')   # room for the dots
    a.label('f1_drop')
    a.add7('P4', -1)
    a.ldb('R0', 'P4', 0)
    a.li('R1', 0); a.stb('P4', 0, 'R1')
    a.li('R1', 0xc0); a.and_('R0', 'R0', 'R1')
    a.li('R1', 0x80); a.cmp('R0', '==', 'R1'); a.if_cc('f1_measure', neg=True)
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R0', '<u', 'R1'); a.if_cc('f1_drop')
    a.jump_s('f1_measure')
    a.label('f1_draw')
    a.mov('R0', 'FP'); a.add7('R0', -0x30)
    a.ld32('R1', 'FP', -0x34); a.ld32('R2', 'FP', -0x38); a.li('R3', FONT1)
    a.call(L0['text'])
    a.cmp('R6', '==', 0); a.if_cc('f1_done')
    # "..." as three 2 x 2 dots on the baseline (FONT1 has no U+2026)
    a.cmp('R7', '<', 0); a.if_cc('f1_done')
    a.ld32('R1', 'FP', -0x34); a.add('R5', 'R7', 'R1'); a.add7('R5', 1)
    for i in range(3):
        a.mov('R0', 'R5'); a.ld32('R1', 'FP', -0x38); a.add7('R1', 15); a.li('R2', 2); a.li('R3', 2)
        a.call(L0['fillr']); a.add7('R5', 3)
    a.label('f1_done')
    a.unlink(); a.pop(5, 3); a.rts()

    # ================================================================ row erase (slot 0xfcf74): rounded card + label
    a.label('card_erase')
    a.push(4, 3); a.link(0x20)          # y1 FP-0x14
    a.mov('P5', 'R0')
    a.ld32('R0', 'P5', 0x3c); a.call('is_ml')
    a.cmp('R0', '==', 0); a.if_far('ce_stock')
    geometry()
    a.li('R4', BLACK)
    fill(r('R0', 'x0'), r('R1', 'y0'), span('R2', 'x0', 'x1'), span('R3', 'y0', 'y1'))
    a.li('R4', CARD)
    a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('ce_c1')
    a.li('R4', ROW)
    a.label('ce_c1')
    n = len(CORNER)
    fill(r('R0', 'x0'), r('R1', 'y0', n), span('R2', 'x0', 'x1'), span('R3', 'y0', 'y1', -2 * n))
    # rounded ends: line j (top and bottom) is inset by CORNER[j] on both sides
    a.la('P3', 'corner_tab'); a.li('P4', 0)
    a.label('ce_round')
    a.ldb('R0', 'P3', 0); a.add('R0', 'R0', 'R5')
    a.ldb('R2', 'P3', 0); a.shl('R2', 1); a.sub('R1', 'R7', 'R5'); a.sub('R2', 'R1', 'R2')
    a.mov('R1', 'P4'); a.add('R1', 'R1', 'R6')
    a.li('R3', 1); a.call(L0['fillr'])
    a.ldb('R0', 'P3', 0); a.add('R0', 'R0', 'R5')
    a.ldb('R2', 'P3', 0); a.shl('R2', 1); a.sub('R1', 'R7', 'R5'); a.sub('R2', 'R1', 'R2')
    a.ld32('R1', 'FP', -0x14); a.mov('R3', 'P4'); a.sub('R1', 'R1', 'R3'); a.add7('R1', -1)
    a.li('R3', 1); a.call(L0['fillr'])
    a.add7('P3', 1); a.add7('P4', 1)
    a.mov('R0', 'P4'); a.li('R1', n); a.cmp('R0', '<', 'R1'); a.if_cc('ce_round')
    # red bar on the left edge of the selected card
    a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('ce_nobar')
    a.li('R4', RED)
    fill(r('R0', 'x0'), r('R1', 'y0', BAR_Y), r('R2', 3), span('R3', 'y0', 'y1', -2 * BAR_Y))
    a.label('ce_nobar')
    a.mov('R0', 'P5'); a.call('card_label')
    ret(0)
    a.label('ce_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_ERASE)

    # ================================================================ card_label(R0 row): the label at the top of the card
    # grey; white when selected; dim when disabled (entry state 2). Drawn by the erase and again after
    # the stock value draw, whose background fill covers the whole height of the value column.
    a.label('card_label')
    a.push(4, 3); a.link(0xc)
    a.mov('P5', 'R0'); a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18)
    a.li('R4', SUB)
    a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('cl_1')
    a.li('R4', WHITE)
    a.label('cl_1')
    a.ld32('P2', 'P5', 0x48); a.ld32('R0', 'P2', 8); a.cmp('R0', '==', 2); a.if_cc('cl_2', neg=True)
    a.li('R4', DIMTXT)
    a.label('cl_2')
    a.ld32('P2', 'P5', 0x48); a.ld32('R0', 'P2', 0); a.call(UI_TR)
    a.mov('R1', 'R5'); a.add7('R1', LABEL_X)
    a.mov('R2', 'R6'); a.add7('R2', LABEL_Y)
    a.li('R3', CARD_W - LABEL_X - 2)
    a.call('fit1')
    ret(0)

    # ================================================================ fits2(R0 row) -> R0 = 1 if the value fits in FONT2, 2 if there is no value
    # measures what the stock value draw is about to draw (same choices: formatter text, else the
    # option label; prefix in font 1 or a 30-px arrow marker)
    a.label('fits2')
    a.push(4, 3); a.link(0x98)          # text buffer FP-0x80..-9 (the formatter writes < 100 bytes)
    a.mov('P5', 'R0'); a.ld32('P4', 'P5', 0x48)
    a.ld32('R7', 'P5', 0x2c); a.ld32('R0', 'P5', 0x24); a.sub('R7', 'R7', 'R0'); a.add7('R7', -10)
    a.li('R6', 0)
    a.mov('P2', 'FP'); a.li('P1', -0x80); a.add('P2', 'P2', 'P1'); a.mov('R5', 'P2')
    a.ld32('R0', 'P4', 0x14); a.cmp('R0', '==', 0); a.if_far('f2_noopt')
    a.mov('R0', 'P5'); a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.call(IS_VISIBLE)
    a.cmp('R0', '==', 0); a.if_far('f2_no', neg=True)
    a.ld32('R0', 'P5', 0xa0); a.li('R1', 20); a.mul('R0', 'R1'); a.ld32('R1', 'P4', 0x14); a.add('R0', 'R0', 'R1')
    a.mov('P3', 'R0')
    a.ld32('R1', 'P3', 8); a.cmp('R1', '==', 0); a.if_cc('f2_text')
    a.mov('P2', 'R1'); a.ldb('R0', 'P2', 0); a.li('R2', -0x56); a.add('R0', 'R0', 'R2')
    a.li('R2', 0xff); a.and_('R0', 'R0', 'R2'); a.cmp('R0', '<=u', 4); a.if_cc('f2_pretext', neg=True)
    a.li('R6', 30); a.jump_s('f2_text')            # arrow marker: 30 px
    a.label('f2_pretext')
    a.li('P2', CANVAS); a.ld32('R0', 'P2', 0); a.li('R2', 1); a.call(TEXT_WIDTH); a.mov('R6', 'R0')
    a.label('f2_text')
    a.ld32('P1', 'P4', 0x1c); a.cmp('P1', '==', 0); a.if_cc('f2_label')
    a.mov('R0', 'R5'); a.call_p('P1'); a.cmp('R0', '<', 0); a.if_cc('f2_label')
    a.mov('R1', 'R5'); a.jump_s('f2_measure')
    a.label('f2_label')
    a.ld32('R0', 'P3', 0); a.call(UI_TR); a.mov('R1', 'R0'); a.jump_s('f2_measure')
    a.label('f2_noopt')
    a.ld32('P1', 'P4', 0x1c); a.cmp('P1', '==', 0); a.if_cc('f2_none')
    a.mov('R0', 'R5'); a.call_p('P1'); a.cmp('R0', '<', 0); a.if_cc('f2_none')
    a.mov('R1', 'R5')
    a.label('f2_measure')
    # empty text (the formatters of Save user profile / Acoustic signal / Format write ""): the width
    # function returns an error code for "", so decide on the first byte
    a.mov('P2', 'R1'); a.ldb('R0', 'P2', 0); a.cmp('R0', '==', 0); a.if_cc('f2_text_ok', neg=True)
    a.cmp('R6', '==', 0); a.if_cc('f2_none')
    ret(1)
    a.label('f2_text_ok')
    a.li('P2', CANVAS); a.ld32('R0', 'P2', 0); a.li('R2', FONT2); a.call(TEXT_WIDTH)
    a.cmp('R0', '<', 0); a.if_cc('f2_no')
    a.add('R0', 'R0', 'R6'); a.cmp('R0', '<=', 'R7'); a.if_cc('f2_no', neg=True)
    ret(1)
    a.label('f2_no')
    ret(0)
    a.label('f2_none')
    ret(2)

    # ================================================================ row draw (slot 0xfcf78): value in the card
    # The STOCK value draw runs with the card colour as background, white text and the selection flag
    # cleared (no red frame). When the value fits, font slot 3 (FONT1) is pointed at FONT2's
    # descriptor for the length of that call, so the value comes out in the big font.
    a.label('card_draw')
    a.push(4, 3); a.link(0x30)          # saved font-3 descriptor FP-0x14..-1
    a.mov('P5', 'R0')
    a.ld32('R0', 'P5', 0x3c); a.call('is_ml')
    a.cmp('R0', '==', 0); a.if_far('cd_stock')
    a.ldb('R4', 'P5', 0x45); a.ld32('R5', 'P5', 0xd4); a.ld32('R6', 'P5', 0xd0)
    a.li('R0', CARD); a.cmp('R4', '==', 0); a.if_cc('cd_c1')
    a.li('R0', ROW)
    a.label('cd_c1')
    a.st32('P5', 0xd4, 'R0')
    a.li('R0', WHITE); a.st32('P5', 0xd0, 'R0')
    a.li('R0', 0); a.stb('P5', 0x45, 'R0')
    a.mov('R0', 'P5'); a.call('fits2'); a.mov('R7', 'R0')
    a.li('P2', CANVAS); a.ld32('P3', 'P2', 0)
    a.cmp('R7', '==', 1); a.if_cc('cd_plain', neg=True)
    for w in range(5):
        a.ld32('R0', 'P3', FONT_DESC(FONT1) + 4 * w); a.st32('FP', -0x14 + 4 * w, 'R0')
        a.ld32('R0', 'P3', FONT_DESC(FONT2) + 4 * w); a.st32('P3', FONT_DESC(FONT1) + 4 * w, 'R0')
    a.label('cd_plain')
    a.mov('R0', 'P5'); a.call(STOCK_DRAW)
    a.cmp('R7', '==', 1); a.if_cc('cd_rest', neg=True)
    for w in range(5):
        a.ld32('R0', 'FP', -0x14 + 4 * w); a.st32('P3', FONT_DESC(FONT1) + 4 * w, 'R0')
    a.label('cd_rest')
    a.stb('P5', 0x45, 'R4'); a.st32('P5', 0xd4, 'R5'); a.st32('P5', 0xd0, 'R6')
    a.mov('R0', 'P5'); a.call('card_label')
    # no value (dialogs, sub-pages): a chevron where the value would be
    a.cmp('R7', '==', 2); a.if_cc('cd_done', neg=True)
    a.li('R4', SUB)
    a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('cd_ch')
    a.li('R4', WHITE)
    a.label('cd_ch')
    a.ld32('P2', 'P5', 0x48); a.ld32('R0', 'P2', 8); a.cmp('R0', '==', 2); a.if_cc('cd_ch2', neg=True)
    a.li('R4', DIMTXT)
    a.label('cd_ch2')
    a.la('P3', 'chevron'); a.li('P4', len(CHEV))
    a.label('cd_chl')
    a.ldb('R0', 'P3', 0); a.ld32('R1', 'P5', 0x14); a.add('R0', 'R0', 'R1'); a.add7('R0', LABEL_X + 2)
    a.ldb('R1', 'P3', 1); a.ld32('R2', 'P5', 0x18); a.add('R1', 'R1', 'R2'); a.add7('R1', CHEV_Y)
    a.li('R2', 2); a.li('R3', 2); a.call(L0['fillr'])
    a.add7('P3', 2); a.add7('P4', -1); a.cmp('P4', '==', 0); a.if_cc('cd_chl', neg=True)
    a.label('cd_done')
    ret(0)
    a.label('cd_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_DRAW)

    # ================================================================ scroll bar erase / draw (slots 0xfd124 / 0xfd128): page dots
    a.label('sb_erase')
    a.push(None, 5); a.link(0xc)
    a.mov('P5', 'R0'); a.ld32('R0', 'P5', 0x3c); a.call('is_ml')
    a.cmp('R0', '==', 0); a.if_cc('se_stock')
    a.li('R0', 0); a.unlink(); a.pop(None, 5); a.rts()
    a.label('se_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(None, 5); a.jump_l(STOCK_SB_ERASE)

    # one dot per entry (y = 8 + k * 226 / n), the current page's dots lighter, the selected one a red bar
    a.label('sb_draw')
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0'); a.ld32('R0', 'P5', 0x3c); a.call('is_ml')
    a.cmp('R0', '==', 0); a.if_far('sd_stock')
    a.li('R4', BLACK)
    a.ld32('R0', 'P5', 0x14); a.ld32('R1', 'P5', 0x18)
    a.ld32('R2', 'P5', 0x1c); a.sub('R2', 'R2', 'R0'); a.ld32('R3', 'P5', 0x20); a.sub('R3', 'R3', 'R1')
    a.call(L0['fillr'])
    a.ld32('R7', 'P5', 0x48); a.cmp('R7', '==', 0); a.if_far('sd_ret')
    a.ld32('R6', 'P5', 0x4c)
    a.mov('R5', 'R6'); a.li('R1', 43); a.mul('R5', 'R1'); a.lsr('R5', 8); a.li('R1', 6); a.mul('R5', 'R1')
    a.li('P4', 0)
    a.label('sd_loop')
    a.mov('R0', 'P4'); a.cmp('R0', '<u', 'R7'); a.if_cc('sd_cur', neg=True)
    a.cmp('R0', '==', 'R6'); a.if_cc('sd_next')
    a.li('R4', DIMTXT)
    a.sub('R1', 'R0', 'R5'); a.li('R2', 6); a.cmp('R1', '<u', 'R2'); a.if_cc('sd_c', neg=True)
    a.li('R4', SUB)
    a.label('sd_c')
    a.li('R1', 226); a.mul('R0', 'R1'); a.mov('R1', 'R7'); a.call(UDIV)
    a.mov('R1', 'R0'); a.add7('R1', 8); a.li('R0', SB_X0 + 4); a.li('R2', 2); a.li('R3', 2); a.call(L0['fillr'])
    a.label('sd_next')
    a.add7('P4', 1); a.jump_s('sd_loop')
    a.label('sd_cur')
    a.mov('R0', 'R6'); a.li('R1', 226); a.mul('R0', 'R1'); a.mov('R1', 'R7'); a.call(UDIV)
    a.mov('R1', 'R0'); a.add7('R1', 8 - 3); a.li('R0', SB_X0 + 3); a.li('R2', 4); a.li('R3', 10)
    a.li('R4', RED); a.call(L0['fillr'])
    a.label('sd_ret')
    ret(0)
    a.label('sd_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_SB_DRAW)

    a.label('pop_y'); a.data(bytes(POP_Y))
    a.label('chevron'); a.data(bytes(v for p in CHEV for v in p))
    a.label('corner_tab'); a.data(bytes(CORNER))
    a.align(4)


# ---- step 3 (popups, design "方案 C", docs/menu-popup-designs.png) ------------------------------
SLOTS3 = SLOTS + [(0xfcfc4, 0x54500, 'ml_key', '菜单列表按键（行内切换时左右键）')]
OUTLINE = rgb('#5a5a60')
SEG_X, SEG_GAP, SEG_LINE = 165, 12, 7      # first segment x (= stock value x), gap, underline y from the row bottom
R7T, R6T, R5T, R4T = [4, 3, 2, 1], [4, 2, 1, 1], [3, 1, 1], [2, 1]   # rounded-corner insets (radius 7 / 6 / 5 / 4)
STOCK_POP_DRAW = 0x55154
STOCK_POP_FRAME = 0x5500c                  # optsel_draw_frame(popup, single-mode flag)
WB_ID, WB_ICON_DX, WB_TEXT_DX = 0x4002, 6, 24   # SET white balance: icon x, label x (= stock label after a prefix glyph)
# Step 7 on: the SET menu popups use the MAIN MENU look too (方案 C: 2-3 options inside the row,
# otherwise the rounded panel; white balance keeps its icons in the panel). Set by tools/hotpatch.py.
SET_POPUP_C = False
PANEL_ICON_DX, PANEL_ICON_TEXT_DX = 13, 33    # white balance in the panel: icon x, label x
WB_ICONS = [  # 13 x 13, '#' = lit; index = white-balance option value (docs/menu-wb-icons.png)
    ('auto', [
        '.###########.',
        '#...........#',
        '#.....#.....#',
        '#....#.#....#',
        '#....#.#....#',
        '#...#...#...#',
        '#...#...#...#',
        '#...#####...#',
        '#..#.....#..#',
        '#..#.....#..#',
        '#...........#',
        '.###########.',
        '.............',
    ]),
    ('tungsten', [
        '....#####....',
        '...#.....#...',
        '..#.......#..',
        '..#..#.#..#..',
        '..#..#.#..#..',
        '..#...#...#..',
        '...#..#..#...',
        '....#.#.#....',
        '.....###.....',
        '.....###.....',
        '.....###.....',
        '......#......',
        '.............',
    ]),
    ('fluo1', [
        '#.#.#.#.#....',
        '.............',
        '###########..',
        '#.........#..',
        '###########..',
        '.............',
        '#.#.#.#.#....',
        '..........#..',
        '.........##..',
        '..........#..',
        '..........#..',
        '.........###.',
        '.............',
    ]),
    ('fluo2', [
        '#.#.#.#.#....',
        '.............',
        '###########..',
        '#.........#..',
        '###########..',
        '.............',
        '#.#.#.#.#....',
        '.........##..',
        '........#..#.',
        '..........#..',
        '.........#...',
        '........####.',
        '.............',
    ]),
    ('day', [
        '......#......',
        '..#...#...#..',
        '...#.....#...',
        '.....###.....',
        '....#####....',
        '###.#####.###',
        '....#####....',
        '.....###.....',
        '...#.....#...',
        '..#...#...#..',
        '......#......',
        '.............',
        '.............',
    ]),
    ('flash', [
        '.......####..',
        '......####...',
        '.....####....',
        '....####.....',
        '...#######...',
        '.....####....',
        '....####.....',
        '...###.......',
        '..##.........',
        '.##..........',
        '.#...........',
        '.............',
        '.............',
    ]),
    ('cloudy', [
        '.............',
        '.............',
        '.....###.....',
        '....#...#....',
        '..###....#...',
        '.#........##.',
        '#...........#',
        '#...........#',
        '.#.........#.',
        '..#########..',
        '.............',
        '.............',
        '.............',
    ]),
    ('shade', [
        '......#......',
        '.....#.#.....',
        '....#...#....',
        '...#.....#...',
        '..#.......#..',
        '.###.....###.',
        '..#.......#..',
        '..#.#.#.#.#..',
        '..#..#.#.##..',
        '..#.#.#.#.#..',
        '..#########..',
        '.............',
        '.............',
    ]),
    ('manual', [
        '###########..',
        '#.........#..',
        '#.#######.#..',
        '#.#######.#..',
        '#.#######.#..',
        '#.........#..',
        '###########..',
        '....#........',
        '...###.......',
        '..#####......',
        '.............',
        '.............',
        '.............',
    ]),
    ('kelvin', [
        '.###########.',
        '#...........#',
        '#...#....#..#',
        '#...#...#...#',
        '#...#..#....#',
        '#...###.....#',
        '#...#..#....#',
        '#...#...#...#',
        '#...#....#..#',
        '#...........#',
        '.###########.',
        '.............',
        '.............',
    ]),
]


def build_pop3(a, L0):
    """MAIN MENU popups only (SET and the factory lists keep the step-1 popup):
    2-3 options whose labels fit next to each other -> picked inside the row (segments, red underline,
    left/right move); longer lists -> rounded panel, current option as a card with a red bar, a dot
    on the saved value, a thin position bar when the list is longer than the panel.
    Only the drawing changes: the popup widget keeps the stock size and position, so every stock
    division and window calculation sees the values it always saw."""
    fillr = L0['fillr']

    def ret(val=None, dr=4, pr=3):
        if val is not None:
            a.li('R0', val)
        a.unlink(); a.pop(dr, pr); a.rts()

    # ------------------------------------------------ rr(R0 x, R1 y, R2 w, R3 h), P0 = corner table (n, insets...), colour R4
    a.label('rr')
    a.push(4, 3); a.link(0x18)          # FP-4 h, FP-8 n
    a.mov('P3', 'P0'); a.mov('R5', 'R0'); a.mov('R6', 'R1'); a.mov('R7', 'R2'); a.st32('FP', -4, 'R3')
    a.ldb('R0', 'P3', 0); a.st32('FP', -8, 'R0'); a.add7('P3', 1)
    # middle part
    a.mov('R1', 'R6'); a.add('R1', 'R1', 'R0')
    a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R0'); a.sub('R3', 'R3', 'R0')
    a.cmp('R3', '<=', 0); a.if_cc('rr_nomid')
    a.mov('R0', 'R5'); a.mov('R2', 'R7'); a.call(fillr)
    a.label('rr_nomid')
    a.li('P4', 0)
    a.label('rr_loop')
    a.mov('R0', 'P4'); a.ld32('R1', 'FP', -8); a.cmp('R0', '<', 'R1'); a.if_cc('rr_done', neg=True)
    for top in (True, False):
        a.ldb('R2', 'P3', 0); a.add('R0', 'R5', 'R2'); a.shl('R2', 1); a.sub('R2', 'R7', 'R2')
        if top:
            a.mov('R1', 'P4'); a.add('R1', 'R1', 'R6')
        else:
            a.ld32('R1', 'FP', -4); a.add('R1', 'R1', 'R6'); a.add7('R1', -1); a.mov('R3', 'P4'); a.sub('R1', 'R1', 'R3')
        a.li('R3', 1); a.call(fillr)
    a.add7('P3', 1); a.add7('P4', 1); a.jump_s('rr_loop')
    a.label('rr_done')
    ret()

    # ------------------------------------------------ vtext(R0 str, R1 x, R2 y0, R3 y1), colour R4: FONT1, centred in y0..y1
    a.label('vtext')
    a.link(0x28)                         # rect FP-0x10..-1
    a.st32('FP', -0x10, 'R1'); a.st32('FP', -0xc, 'R2'); a.li('R1', 320); a.st32('FP', -8, 'R1'); a.st32('FP', -4, 'R3')
    a.li('R1', FONT1); a.st32('SP', 0xc, 'R1'); a.st32('SP', 0x10, 'R4'); a.li('R1', 7); a.st32('SP', 0x14, 'R1')
    a.mov('R1', 'R0')
    a.li('P2', CANVAS); a.ld32('R0', 'P2', 0)
    a.mov('R2', 'FP'); a.add7('R2', -0x10)
    a.call(DRAW_TEXT)
    a.unlink(); a.rts()

    # ------------------------------------------------ optlabel(R0 option) -> R0 label (translated when option byte +0xd is set)
    a.label('optlabel')
    a.link(0xc)
    a.mov('P2', 'R0'); a.ldb('R1', 'P2', 0xd); a.ld32('R0', 'P2', 0)
    a.cmp('R1', '==', 0); a.if_cc('ol_ret')
    a.call(UI_TR)
    a.label('ol_ret')
    a.unlink(); a.rts()

    # ------------------------------------------------ is_menu(R0 list) -> CC (clobbers R1, P2)
    def is_menu(reg):
        a.li('P2', UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', MENU_OFF); a.add('R1', 'R1', 'R2')
        a.cmp(reg, '==', 'R1')

    def is_set(reg):
        a.li('P2', UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', SET_OFF); a.add('R1', 'R1', 'R2')
        a.cmp(reg, '==', 'R1')

    n_ms = [0]

    def is_ms(reg):
        """CC = MAIN MENU list, or SET list when SET_POPUP_C (clobbers R1, R2, P2)"""
        is_menu(reg)
        if SET_POPUP_C:
            n_ms[0] += 1; ok = f'ms_ok{n_ms[0]}'
            a.if_cc(ok); is_set(reg); a.label(ok)

    # ------------------------------------------------ pop_single(R0 popup) -> R0 = 1 in the stock one-cell mode
    # ((count - 1) / (240 / h) + 1 > 2, exactly the stock test) or when the row height is unusable
    a.label('pop_single')
    a.push(None, 5); a.link(0xc)
    a.mov('P5', 'R0')
    a.ld32('R1', 'P5', 0x64); a.cmp('R1', '==', 0); a.if_cc('ps_yes')
    a.li('R0', 240); a.call(UDIV); a.mov('R1', 'R0')
    a.cmp('R1', '==', 0); a.if_cc('ps_yes')
    a.ld32('R0', 'P5', 0x4c); a.cmp('R0', '==', 0); a.if_cc('ps_yes')
    a.add7('R0', -1); a.call(UDIV); a.add7('R0', 1)
    a.cmp('R0', '<=u', 2); a.if_cc('ps_yes', neg=True)
    a.li('R0', 0); a.unlink(); a.pop(None, 5); a.rts()
    a.label('ps_yes')
    a.li('R0', 1); a.unlink(); a.pop(None, 5); a.rts()

    # ------------------------------------------------ wb_row_opt(R0 row) -> R0 = current option of the SET white-balance
    # row while its popup is closed, else 0
    a.label('wb_row_opt')
    a.push(None, 5); a.link(0xc)
    a.mov('P5', 'R0'); a.ld32('R0', 'P5', 0x3c)
    is_set('R0'); a.if_cc('wr_no', neg=True)
    a.ld32('P2', 'P5', 0x48); a.ld32('R0', 'P2', 4); a.li('R1', WB_ID); a.cmp('R0', '==', 'R1'); a.if_cc('wr_no', neg=True)
    a.ld32('R0', 'P2', 0x14); a.cmp('R0', '==', 0); a.if_cc('wr_no')
    a.mov('R0', 'P5'); a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.call(IS_VISIBLE)
    a.cmp('R0', '==', 0); a.if_cc('wr_no', neg=True)
    a.ld32('R0', 'P5', 0xa0); a.ld32('R1', 'P5', 0x4c); a.cmp('R0', '<u', 'R1'); a.if_cc('wr_no', neg=True)
    a.li('R1', 20); a.mul('R0', 'R1'); a.ld32('P2', 'P5', 0x48); a.ld32('R1', 'P2', 0x14); a.add('R0', 'R0', 'R1')
    a.unlink(); a.pop(None, 5); a.rts()
    a.label('wr_no')
    a.li('R0', 0); a.unlink(); a.pop(None, 5); a.rts()

    # ------------------------------------------------ wb_icon(R0 x, R1 y, R2 option value 0..9), colour R4: 13 x 13 icon
    # drawn as horizontal runs; other values draw nothing
    a.label('wb_icon')
    a.push(4, 3); a.link(0x14)          # FP-4 x, FP-8 y
    a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
    a.li('R0', len(WB_ICONS) - 1); a.cmp('R2', '<=u', 'R0'); a.if_far('wi_ret', neg=True)
    a.li('R0', 26); a.mul('R2', 'R0'); a.la('P3', 'wb_icons'); a.mov('P2', 'R2'); a.add('P3', 'P3', 'P2')
    a.li('P4', 0)
    a.label('wi_row')
    a.ldw('R5', 'P3', 0); a.li('R6', 0); a.li('R7', -1)
    a.label('wi_col')
    a.li('R0', 0); a.li('R1', 13); a.cmp('R6', '<', 'R1'); a.if_cc('wi_bit', neg=True)
    a.li('R1', 12); a.sub('R1', 'R1', 'R6'); a.mov('R0', 'R5'); a.lsr_r('R0', 'R1'); a.li('R1', 1); a.and_('R0', 'R0', 'R1')
    a.label('wi_bit')
    a.cmp('R0', '==', 0); a.if_cc('wi_off')
    a.cmp('R7', '<', 0); a.if_cc('wi_next', neg=True)
    a.mov('R7', 'R6'); a.jump_s('wi_next')
    a.label('wi_off')
    a.cmp('R7', '<', 0); a.if_cc('wi_next')
    a.ld32('R0', 'FP', -4); a.add('R0', 'R0', 'R7')
    a.ld32('R1', 'FP', -8); a.mov('R2', 'P4'); a.add('R1', 'R1', 'R2')
    a.sub('R2', 'R6', 'R7'); a.li('R3', 1); a.call(fillr)
    a.li('R7', -1)
    a.label('wi_next')
    a.add7('R6', 1); a.li('R1', 13); a.cmp('R6', '<=', 'R1'); a.if_cc('wi_col')
    a.add7('P3', 2); a.add7('P4', 1); a.mov('R0', 'P4'); a.li('R1', 13); a.cmp('R0', '<', 'R1'); a.if_cc('wi_row')
    a.label('wi_ret')
    ret()

    # ------------------------------------------------ text13(R0 str, R1 x, R2 y0, R3 y1), colour R4: font 3, flags 0x13
    # exactly the stock popup text call (rect to x 320)
    a.label('text13')
    a.link(0x28)
    a.st32('FP', -0x10, 'R1'); a.st32('FP', -0xc, 'R2'); a.li('R1', 320); a.st32('FP', -8, 'R1'); a.st32('FP', -4, 'R3')
    a.li('R1', FONT1); a.st32('SP', 0xc, 'R1'); a.st32('SP', 0x10, 'R4'); a.li('R1', 0x13); a.st32('SP', 0x14, 'R1')
    a.mov('R1', 'R0')
    a.li('P2', CANVAS); a.ld32('R0', 'P2', 0)
    a.mov('R2', 'FP'); a.add7('R2', -0x10)
    a.call(DRAW_TEXT)
    a.unlink(); a.rts()

    # ------------------------------------------------ seg_mode(R0 popup) -> R0 = 1 when the options are picked inside the row
    # MAIN MENU row, 2 or 3 options, no prefix icons, every label non-empty, all of them side by side
    # (gap SEG_GAP) fit between x0 + SEG_X and the row's right edge - 6.
    a.label('seg_mode')
    a.push(4, 3); a.link(0xc)
    a.mov('P5', 'R0'); a.ld32('P4', 'P5', 0x3c); a.ld32('R0', 'P4', 0x3c)
    is_ms('R0'); a.if_far('sm_no', neg=True)
    a.ld32('R7', 'P5', 0x4c)
    a.cmp('R7', '<', 2); a.if_far('sm_no')
    a.cmp('R7', '<=', 3); a.if_far('sm_no', neg=True)
    a.li('R6', 0); a.li('R5', 0); a.ld32('P3', 'P5', 0x48)
    a.label('sm_loop')
    a.cmp('R5', '<', 'R7'); a.if_cc('sm_fit', neg=True)
    a.ld32('R0', 'P3', 8); a.cmp('R0', '==', 0); a.if_far('sm_no', neg=True)
    a.mov('R0', 'P3'); a.call('optlabel')
    a.cmp('R0', '==', 0); a.if_far('sm_no')
    a.mov('P2', 'R0'); a.ldb('R1', 'P2', 0); a.cmp('R1', '==', 0); a.if_far('sm_no')
    a.mov('R1', 'R0'); a.li('P2', CANVAS); a.ld32('R0', 'P2', 0); a.li('R2', FONT1); a.call(TEXT_WIDTH)
    a.cmp('R0', '<', 0); a.if_far('sm_no')
    a.add('R6', 'R6', 'R0'); a.add7('R6', SEG_GAP)
    a.add7('P3', 20); a.add7('R5', 1); a.jump_s('sm_loop')
    a.label('sm_fit')
    a.add7('R6', -SEG_GAP)
    a.ld32('R0', 'P4', 0x1c); a.ld32('R1', 'P4', 0x14); a.sub('R0', 'R0', 'R1'); a.li('R1', SEG_X + 6); a.sub('R0', 'R0', 'R1')
    a.cmp('R6', '<=', 'R0'); a.if_cc('sm_no', neg=True)
    ret(1)
    a.label('sm_no')
    ret(0)

    # ================================================================ popup draw (slot 0xfd050)
    # P5 popup; list mode: FP-4 x0, FP-8 y0, FP-0xc x1, FP-0x10 y1, FP-0x14 row height
    a.label('pop_draw')
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0')
    a.ld32('P2', 'P5', 0x3c); a.ld32('R0', 'P2', 0x3c); a.call('is_ml')
    a.cmp('R0', '==', 0); a.if_far('p3_stock')
    a.li('R0', ROW); a.st32('P5', 0x5c, 'R0')                # step-1 colours (SET, and the stock fallback)
    a.li('R0', SUB); a.st32('P5', 0x60, 'R0')
    if SET_POPUP_C:
        a.li('R0', 0); a.st32('FP', -0x18, 'R0')              # 1 = white-balance icons in the panel
    a.ld32('P2', 'P5', 0x3c); a.ld32('R0', 'P2', 0x3c)
    is_set('R0'); a.if_cc('p3_notset', neg=True)
    a.ld32('R0', 'P5', 0x58); a.li('R1', WB_ID); a.cmp('R0', '==', 'R1')
    a.if_far('p3_common' if SET_POPUP_C else 'p3_stock', neg=True)
    a.ld32('R0', 'P5', 0x4c); a.ld32('R1', 'P5', 0x48); a.cmp('R1', '==', 0); a.if_far('p3_stock')
    a.mov('R0', 'P5'); a.call('pop_single'); a.cmp('R0', '==', 0); a.if_far('p3_stock', neg=True)
    if SET_POPUP_C:
        a.li('R0', 1); a.st32('FP', -0x18, 'R0'); a.jump_l('p3_list')
    else:
        a.jump_l('p3_wb')                                    # SET white balance -> stock look with the new icons
    a.label('p3_notset')
    a.ld32('P2', 'P5', 0x3c); a.ld32('R0', 'P2', 0x3c)
    is_ms('R0'); a.if_far('p3_stock', neg=True)
    a.label('p3_common')
    a.mov('R0', 'P5'); a.call('seg_mode')
    a.cmp('R0', '==', 0); a.if_far('p3_seg', neg=True)
    # one-cell mode ((count - 1) / (240 / h) + 1 > 2, as stock) -> stock draw
    a.mov('R0', 'P5'); a.call('pop_single'); a.cmp('R0', '==', 0); a.if_far('p3_stock', neg=True)

    # ---------------------------------------------------------------- list mode
    a.label('p3_list')
    a.ld32('R0', 'P5', 0x14); a.st32('FP', -4, 'R0')
    a.ld32('R0', 'P5', 0x18); a.st32('FP', -8, 'R0')
    a.ld32('R0', 'P5', 0x1c); a.st32('FP', -0xc, 'R0')
    a.ld32('R0', 'P5', 0x20); a.st32('FP', -0x10, 'R0')
    a.ld32('R0', 'P5', 0x64); a.st32('FP', -0x14, 'R0')

    def box(dx, dy, dw, dh, table, col):
        """rounded box at popup x0 + dx, y0 + dy, width w + dw, height h + dh"""
        a.li('R4', col)
        a.ld32('R0', 'FP', -4); a.add7('R0', dx)
        a.ld32('R1', 'FP', -8); a.add7('R1', dy)
        a.ld32('R2', 'FP', -0xc); a.ld32('R3', 'FP', -4); a.sub('R2', 'R2', 'R3'); a.add7('R2', dw)
        a.ld32('R3', 'FP', -0x10); a.ld32('P0', 'FP', -8); a.mov('R5', 'P0'); a.sub('R3', 'R3', 'R5'); a.add7('R3', dh)
        if table is None:
            a.call(fillr)
        else:
            a.la('P0', table); a.call('rr')
    box(0, 0, 0, 0, None, BLACK)
    box(1, 1, -2, -2, 'rt7', OUTLINE)
    box(2, 2, -4, -4, 'rt6', CARD)
    # rows: R5 option index (window +0x70 .. +0x74), R6 row y, P3 option
    a.ld32('R5', 'P5', 0x70); a.ld32('R6', 'FP', -8)
    a.mov('R0', 'R5'); a.li('R1', 20); a.mul('R0', 'R1'); a.ld32('R1', 'P5', 0x48); a.add('R0', 'R0', 'R1'); a.mov('P3', 'R0')
    a.label('p3_row')
    a.ld32('R0', 'P5', 0x74); a.cmp('R5', '<', 'R0'); a.if_far('p3_rows_done', neg=True)
    a.ld32('R0', 'P5', 0x4c); a.cmp('R5', '<', 'R0'); a.if_far('p3_rows_done', neg=True)
    a.ld32('R7', 'P5', 0x50); a.sub('R7', 'R7', 'R5')         # R7 == 0 -> current option
    a.cmp('R7', '==', 0); a.if_far('p3_plain', neg=True)
    a.li('R4', ROW)
    a.ld32('R0', 'FP', -4); a.add7('R0', 5); a.mov('R1', 'R6'); a.add7('R1', 3)
    a.ld32('R2', 'FP', -0xc); a.ld32('R3', 'FP', -4); a.sub('R2', 'R2', 'R3'); a.add7('R2', -14)
    a.ld32('R3', 'FP', -0x14); a.add7('R3', -6)
    a.la('P0', 'rt4'); a.call('rr')
    a.li('R4', RED)
    a.ld32('R0', 'FP', -4); a.add7('R0', 5); a.mov('R1', 'R6'); a.add7('R1', 9); a.li('R2', 3)
    a.ld32('R3', 'FP', -0x14); a.add7('R3', -18)
    a.call(fillr)
    a.label('p3_plain')
    a.li('R4', SUB); a.cmp('R7', '==', 0); a.if_cc('p3_tc', neg=True)
    a.li('R4', WHITE)
    a.label('p3_tc')
    if SET_POPUP_C:                                           # white balance: icon before the label
        a.ld32('R0', 'FP', -0x18); a.cmp('R0', '==', 0); a.if_cc('p3_noicon')
        a.ld32('R0', 'FP', -4); a.add7('R0', PANEL_ICON_DX)
        a.ld32('R1', 'FP', -0x14); a.add7('R1', -13); a.lsr('R1', 1); a.add('R1', 'R1', 'R6')
        a.ld32('R2', 'P3', 4); a.call('wb_icon')
        a.label('p3_noicon')
    a.mov('R0', 'P3'); a.call('optlabel')
    a.ld32('R1', 'FP', -4); a.add7('R1', 14)
    if SET_POPUP_C:
        a.ld32('R2', 'FP', -0x18); a.cmp('R2', '==', 0); a.if_cc('p3_tx')
        a.add7('R1', PANEL_ICON_TEXT_DX - 14)
        a.label('p3_tx')
    a.mov('R2', 'R6'); a.ld32('R3', 'FP', -0x14); a.add('R3', 'R3', 'R6')
    a.call('vtext')
    # saved value: a 4 x 4 dot (red on the current option)
    a.ld32('R0', 'P5', 0x54); a.cmp('R0', '==', 'R5'); a.if_cc('p3_nodot', neg=True)
    a.li('R4', SUB); a.cmp('R7', '==', 0); a.if_cc('p3_dc', neg=True)
    a.li('R4', RED)
    a.label('p3_dc')
    a.ld32('R0', 'FP', -0xc); a.add7('R0', -20)
    a.ld32('R1', 'FP', -0x14); a.lsr('R1', 1); a.add('R1', 'R1', 'R6'); a.add7('R1', -2)
    a.li('R2', 4); a.li('R3', 4); a.call(fillr)
    a.label('p3_nodot')
    a.ld32('R0', 'FP', -0x14); a.add('R6', 'R6', 'R0')
    a.add7('R5', 1); a.add7('P3', 20); a.jump_l('p3_row')
    a.label('p3_rows_done')
    # position bar when the list is longer than the window: track y0+6 .. y1-6, thumb >= 10 px
    a.ld32('R7', 'P5', 0x74); a.ld32('R0', 'P5', 0x70); a.sub('R7', 'R7', 'R0')        # rows shown
    a.ld32('R6', 'P5', 0x4c); a.cmp('R7', '<', 'R6'); a.if_far('p3_ret', neg=True)
    a.cmp('R7', '<=', 0); a.if_far('p3_ret')
    a.ld32('R5', 'FP', -0x10); a.ld32('R0', 'FP', -8); a.sub('R5', 'R5', 'R0'); a.add7('R5', -12)   # track length
    a.cmp('R5', '<=', 0); a.if_far('p3_ret')
    a.li('R4', DIMTXT)
    a.ld32('R0', 'FP', -0xc); a.add7('R0', -7); a.ld32('R1', 'FP', -8); a.add7('R1', 6); a.li('R2', 2); a.mov('R3', 'R5')
    a.call(fillr)
    a.mov('R0', 'R5'); a.mul('R0', 'R7'); a.mov('R1', 'R6'); a.call(UDIV); a.mov('P4', 'R0')   # thumb length
    a.li('R1', 10); a.cmp('R0', '<', 'R1'); a.if_cc('p3_th', neg=True)
    a.li('P4', 10)
    a.label('p3_th')
    a.mov('R0', 'P4'); a.sub('R0', 'R5', 'R0'); a.ld32('R1', 'P5', 0x70); a.mul('R0', 'R1')
    a.sub('R1', 'R6', 'R7'); a.call(UDIV)
    a.ld32('R1', 'FP', -8); a.add('R1', 'R1', 'R0'); a.add7('R1', 6)
    a.ld32('R0', 'FP', -0xc); a.add7('R0', -7); a.li('R2', 2); a.mov('R3', 'P4'); a.li('R4', WHITE)
    a.call(fillr)
    a.label('p3_ret')
    ret(0)

    # ---------------------------------------------------------------- inside the row (2-3 options)
    # P4 row; FP-4 x0, FP-8 y0, FP-0xc x1, FP-0x10 y1 of the ROW; R6 segment x, R5 index, P3 option
    a.label('p3_seg')
    a.ld32('P4', 'P5', 0x3c)
    a.ld32('R0', 'P4', 0x14); a.st32('FP', -4, 'R0')
    a.ld32('R0', 'P4', 0x18); a.st32('FP', -8, 'R0')
    a.ld32('R0', 'P4', 0x1c); a.st32('FP', -0xc, 'R0')
    a.ld32('R0', 'P4', 0x20); a.st32('FP', -0x10, 'R0')
    box(0, 0, 0, 0, None, BLACK)
    box(2, 2, -4, -4, 'rt5', RED)
    box(3, 3, -6, -6, 'rt4', ROW)
    a.li('R4', RED)
    a.ld32('R0', 'FP', -4); a.add7('R0', 2); a.ld32('R1', 'FP', -8); a.add7('R1', 8); a.li('R2', 3)
    a.ld32('R3', 'FP', -0x10); a.ld32('P0', 'FP', -8); a.mov('R5', 'P0'); a.sub('R3', 'R3', 'R5'); a.add7('R3', -16)
    a.call(fillr)
    a.ld32('P2', 'P4', 0x48); a.ld32('R0', 'P2', 0); a.call(UI_TR)
    a.li('R4', WHITE)
    a.ld32('R1', 'FP', -4); a.add7('R1', 10); a.ld32('R2', 'FP', -8); a.ld32('R3', 'FP', -0x10)
    a.call('vtext')
    a.ld32('R6', 'FP', -4); a.li('R0', SEG_X); a.add('R6', 'R6', 'R0')
    a.li('R5', 0); a.ld32('P3', 'P5', 0x48)
    a.label('p3_sl')
    a.ld32('R0', 'P5', 0x4c); a.cmp('R5', '<', 'R0'); a.if_far('p3_ret', neg=True)
    a.mov('R0', 'P3'); a.call('optlabel'); a.st32('FP', -0x14, 'R0')
    a.mov('R1', 'R0'); a.li('P2', CANVAS); a.ld32('R0', 'P2', 0); a.li('R2', FONT1); a.call(TEXT_WIDTH)
    a.mov('R7', 'R0')
    a.ld32('R0', 'P5', 0x50); a.cmp('R0', '==', 'R5')
    a.li('R4', SUB); a.if_cc('p3_sc', neg=True)
    a.li('R4', WHITE)
    a.label('p3_sc')
    a.ld32('R0', 'FP', -0x14); a.mov('R1', 'R6'); a.ld32('R2', 'FP', -8); a.ld32('R3', 'FP', -0x10)
    a.call('vtext')
    a.ld32('R0', 'P5', 0x50); a.cmp('R0', '==', 'R5'); a.if_cc('p3_noline', neg=True)
    a.li('R4', RED)
    a.mov('R0', 'R6'); a.ld32('R1', 'FP', -0x10); a.add7('R1', -SEG_LINE); a.mov('R2', 'R7'); a.li('R3', 2)
    a.call(fillr)
    a.label('p3_noline')
    a.add('R6', 'R6', 'R7'); a.add7('R6', SEG_GAP)
    a.add7('R5', 1); a.add7('P3', 20); a.jump_s('p3_sl')
    # ---------------------------------------------------------------- SET white balance popup
    # As stock 0x55154 (frame by the stock optsel_draw_frame, rows from the popup y0, current row
    # black with white text, others +0x5c / +0x60), but every option gets its 13 x 13 icon at
    # x0 + WB_ICON_DX and the label starts at x0 + WB_TEXT_DX (where the stock label after a prefix glyph sits).
    # FP-4 x0, FP-0xc x1, FP-0x14 row height; R5 index, R6 row y, P3 option
    a.label('p3_wb')
    a.mov('R0', 'P5'); a.li('R1', 0); a.call(STOCK_POP_FRAME)
    a.ld32('R0', 'P5', 0x14); a.st32('FP', -4, 'R0')
    a.ld32('R0', 'P5', 0x1c); a.st32('FP', -0xc, 'R0')
    a.ld32('R0', 'P5', 0x64); a.st32('FP', -0x14, 'R0')
    a.ld32('R5', 'P5', 0x70); a.ld32('R6', 'P5', 0x18)
    a.mov('R0', 'R5'); a.li('R1', 20); a.mul('R0', 'R1'); a.ld32('R1', 'P5', 0x48); a.add('R0', 'R0', 'R1'); a.mov('P3', 'R0')
    a.label('wb_row')
    a.ld32('R0', 'P5', 0x74); a.cmp('R5', '<', 'R0'); a.if_far('p3_ret', neg=True)
    a.ld32('R0', 'P5', 0x4c); a.cmp('R5', '<', 'R0'); a.if_far('p3_ret', neg=True)
    a.ld32('R4', 'P5', 0x60)
    a.ld32('R7', 'P5', 0x50); a.sub('R7', 'R7', 'R5')         # 0 -> current option
    a.cmp('R7', '==', 0); a.if_far('wb_plain', neg=True)
    # black bar: x0+2 .. x1-2, the row; 2 px less at the very top / bottom of the list (inside the frame)
    a.mov('R1', 'R6'); a.cmp('R5', '==', 0); a.if_cc('wb_t', neg=True)
    a.add7('R1', 2)
    a.label('wb_t')
    a.ld32('R3', 'FP', -0x14); a.add('R3', 'R3', 'R6')
    a.ld32('R0', 'P5', 0x4c); a.add7('R0', -1); a.cmp('R0', '==', 'R5'); a.if_cc('wb_b', neg=True)
    a.add7('R3', -2)
    a.label('wb_b')
    a.sub('R3', 'R3', 'R1')
    a.ld32('R0', 'FP', -4); a.add7('R0', 2); a.ld32('R2', 'FP', -0xc); a.sub('R2', 'R2', 'R0'); a.add7('R2', -2)
    a.li('R4', BLACK); a.call(fillr)
    a.li('R4', WHITE)
    a.label('wb_plain')
    a.ld32('R0', 'FP', -4); a.add7('R0', WB_ICON_DX)
    a.ld32('R1', 'FP', -0x14); a.add7('R1', -13); a.lsr('R1', 1); a.add('R1', 'R1', 'R6')
    a.ld32('R2', 'P3', 4); a.call('wb_icon')
    a.mov('R0', 'P3'); a.call('optlabel')
    a.ld32('R1', 'FP', -4); a.add7('R1', WB_TEXT_DX); a.mov('R2', 'R6'); a.ld32('R3', 'FP', -0x14); a.add('R3', 'R3', 'R6')
    a.call('text13')
    a.ld32('R0', 'FP', -0x14); a.add('R6', 'R6', 'R0')
    a.add7('R5', 1); a.add7('P3', 20); a.jump_l('wb_row')

    a.label('p3_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_POP_DRAW)

    # ================================================================ list keys (slot 0xfcfc4)
    # Only while a MAIN MENU popup in row mode is open: left -> previous ('c'), right -> next ('w'),
    # which the stock popup already handles (stock left/right would cancel it). Everything else and
    # every other list goes to the stock function unchanged.
    a.label('ml_key')
    a.push(4, 3); a.link(0xc)
    a.mov('P5', 'R0'); a.mov('R7', 'R1')
    is_ms('R0'); a.if_far('mk_stock', neg=True)
    a.ld32('R0', 'P5', 0x2328); a.cmp('R0', '==', 0); a.if_far('mk_stock')
    a.ld32('R0', 'P5', 0x232c); a.shl('R0', 2); a.li('R1', 0x2260); a.add('R0', 'R0', 'R1')
    a.mov('P2', 'R0'); a.add('P2', 'P2', 'P5'); a.ld32('P2', 'P2', 0)
    a.cmp('P2', '==', 0); a.if_far('mk_stock')
    a.ld32('R0', 'P2', 0x18); a.cmp('R0', '==', 0); a.if_far('mk_stock')
    a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.mov('P4', 'R0')
    a.call(IS_VISIBLE); a.cmp('R0', '==', 0); a.if_far('mk_stock')
    a.mov('R0', 'P4'); a.call('seg_mode'); a.cmp('R0', '==', 0); a.if_far('mk_stock')
    a.li('R2', 0xff); a.and_('R0', 'R7', 'R2')
    a.li('R6', ord('c')); a.li('R1', ord('l')); a.cmp('R0', '==', 'R1'); a.if_cc('mk_tr')
    a.li('R6', ord('w')); a.li('R1', ord('r')); a.cmp('R0', '==', 'R1'); a.if_cc('mk_tr')
    a.jump_s('mk_stock')
    a.label('mk_tr')
    a.li('R2', -0x100); a.and_('R7', 'R7', 'R2'); a.or_('R7', 'R7', 'R6')
    a.label('mk_stock')
    a.mov('R0', 'P5'); a.mov('R1', 'R7'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_KEY)

    a.align(2)
    a.label('wb_icons')
    for _, rows in WB_ICONS:
        a.data(b''.join(struct.pack('<H', int(r.replace('#', '1').replace('.', '0'), 2)) for r in rows))
    for name, t in (('rt7', R7T), ('rt6', R6T), ('rt5', R5T), ('rt4', R4T)):
        a.label(name); a.data(bytes([len(t)] + t))
    a.align(4)


# ---- step 4 (sub-pages, design "方案 1", docs/menu-subpage-designs.png) -------------------------
SLOTS4 = SLOTS3 + [
    (0xfd1b8, 0x5723c, 'ol_draw', '子页面列表绘制'),
    (0xfd170, 0x56814, 'og_draw', 'ISO 网格页绘制'),
    (0xfd008, 0x548f4, 'fl_draw', '带框文字（网格格子 / 是否按钮 / 数值 / 日期栏）绘制'),
    (0xfce40, 0x5251c, 'hb_draw', '顶栏绘制'),
    (0xfc6e4, 0x4342c, 'dt_draw', '日期设置页绘制'),
    (0xfce88, 0x52cd0, 'dt_draw', '时间设置页绘制'),
]
FILL_RECT = 0x88a58
CALLS4 = [  # (call site, stock target, new label, what): message box draw 0x41c60, P4 = the box
    (0x41c8a, FILL_RECT, 'mb_bg', '确认框背景'),
    (0x41e1a, DRAW_TEXT, 'mb_text', '确认框文字'),
]
VT_OL, VT_OG, VT_MB, VT_DATE, VT_TIME = 0xfd1a0, 0xfd158, 0xfc638, 0xfc6cc, 0xfce70
VT_LABEL = 0xfd1e8
STOCK_FL_DRAW, STOCK_HB_DRAW, STOCK_DLG_DRAW = 0x548f4, 0x5251c, 0x4d5b0
IS_VIS = 0x57800
MB_DEFS, MB_FW_ID = 0x102068, 0xb          # message box definitions (49 x 0x2c); firmware update question stays stock
RED_STOCK = 0xff00                          # stock "current" frame colour (date / time fields)
CHEV4 = [(0, 0), (1, 1), (2, 2), (3, 3), (2, 4), (1, 5), (0, 6)]


def fw_question_text(img):
    for i in range(49):
        o = MB_DEFS + i * 0x2c - BASE
        if struct.unpack_from('<I', img, o)[0] == MB_FW_ID:
            return struct.unpack_from('<I', img, o + 0x24)[0]
    raise SystemExit('firmware update message box not found')


def build_sub4(a, L0, fw_text):
    """方案 1 for the screens behind the menus. Only drawing changes; every key, value and
    window calculation stays stock. Each new method checks what it is drawing (the dialog's
    vtable, the parent of a header / framed text) and runs the stock method for anything else.
      list sub-pages (optlistdlg)     full-width cards, red bar, saved dot, position bar
      value sub-pages (Kelvin, ...)   the value spinner as a centred card with up/down marks
      option grid (Max ISO)           3 columns of cards
      date / time setting             value fields as cards, current one red outline + underline
      question boxes (Reset, Format,  message in a card, big No / Yes buttons
        Sensor cleaning, Delete all, Snapshot; NOT the firmware update question)
      their header bars               rounded card "parent › child"
    """
    fillr = L0['fillr']

    def ret(val=None, dr=4, pr=3):
        if val is not None:
            a.li('R0', val)
        a.unlink(); a.pop(dr, pr); a.rts()

    def canvas(reg='R0'):
        a.li('P2', CANVAS); a.ld32(reg, 'P2', 0)

    # ------------------------------------------------ vtx(R0 str, R1 x0, R2 y0, R3 y1, P0 font, P1 flags, P2 x1), colour R4
    a.label('vtx')
    a.link(0x28)
    a.st32('FP', -0x10, 'R1'); a.st32('FP', -0xc, 'R2'); a.st32('FP', -8, 'P2'); a.st32('FP', -4, 'R3')
    a.st32('SP', 0xc, 'P0'); a.st32('SP', 0x10, 'R4'); a.st32('SP', 0x14, 'P1')
    a.mov('R1', 'R0'); canvas()
    a.mov('R2', 'FP'); a.add7('R2', -0x10)
    a.call(DRAW_TEXT)
    a.unlink(); a.rts()

    # ------------------------------------------------ tw(R0 str, R1 font) -> R0 width
    a.label('tw')
    a.link(0xc)
    a.mov('R2', 'R1'); a.mov('R1', 'R0'); canvas()
    a.call(TEXT_WIDTH)
    a.unlink(); a.rts()

    # ------------------------------------------------ labtext(R0 label widget) -> R0 its text (translated when B[+0xc4])
    a.label('labtext')
    a.link(0xc)
    a.mov('P2', 'R0'); a.ldb('R1', 'P2', 0xc4); a.li('R2', 0x45); a.add('R0', 'R0', 'R2')
    a.cmp('R1', '==', 0); a.if_cc('lt_ret')
    a.call(UI_TR)
    a.label('lt_ret')
    a.unlink(); a.rts()

    # ------------------------------------------------ mb_ours(R0 message box) -> R0 = 1 for a restyled question box
    # (stock class, style 0, no progress part, not the firmware update question). Leaf: R1, R2, P2.
    a.label('mb_ours')
    a.mov('P2', 'R0'); a.cmp('P2', '==', 0); a.if_cc('mo_no')
    a.ld32('R1', 'P2', 0); a.li('R2', VT_MB); a.cmp('R1', '==', 'R2'); a.if_cc('mo_no', neg=True)
    a.ld32('R1', 'P2', 0x48); a.cmp('R1', '==', 0); a.if_cc('mo_no', neg=True)
    a.ld32('R1', 'P2', 0x8c); a.cmp('R1', '==', 0); a.if_cc('mo_no', neg=True)
    a.ld32('R1', 'P2', 0x88); a.li('R2', fw_text); a.cmp('R1', '==', 'R2'); a.if_cc('mo_no')
    a.li('R0', 1); a.rts()
    a.label('mo_no')
    a.li('R0', 0); a.rts()

    # ------------------------------------------------ hb_ours(R0 parent of a header) -> R0 = 1 when that screen is restyled
    a.label('hb_ours')
    a.link(0xc)
    a.mov('P2', 'R0'); a.cmp('P2', '==', 0); a.if_cc('ho_no')
    a.ld32('R1', 'P2', 0)
    for vt in (VT_OL, VT_OG, VT_DATE, VT_TIME):
        a.li('R2', vt); a.cmp('R1', '==', 'R2'); a.if_cc('ho_yes')
    a.call('mb_ours')
    a.unlink(); a.rts()
    a.label('ho_yes')
    a.li('R0', 1); a.unlink(); a.rts()
    a.label('ho_no')
    a.li('R0', 0); a.unlink(); a.rts()

    # ------------------------------------------------ dot(R0 x, R1 y, R2 = 1 on the current item): saved-value dot
    a.label('dot')
    a.link(0xc)
    a.li('R4', SUB); a.cmp('R2', '==', 0); a.if_cc('dt_c')
    a.li('R4', RED)
    a.label('dt_c')
    a.li('R2', 4); a.li('R3', 4); a.call(fillr)
    a.unlink(); a.rts()

    # ------------------------------------------------ posbar(R0 x, R1 y, R2 track length, R3 rows shown, P0 count, P1 first)
    a.label('posbar')
    a.push(4, 3); a.link(0x18)
    a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.mov('R5', 'R2'); a.mov('R7', 'R3'); a.mov('R6', 'P0'); a.mov('P5', 'P1')
    a.cmp('R7', '<', 'R6'); a.if_far('pb_ret', neg=True)
    a.cmp('R7', '<=', 0); a.if_far('pb_ret')
    a.cmp('R5', '<=', 0); a.if_far('pb_ret')
    a.li('R4', DIMTXT)
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.li('R2', 2); a.mov('R3', 'R5'); a.call(fillr)
    a.mov('R0', 'R5'); a.mul('R0', 'R7'); a.mov('R1', 'R6'); a.call(UDIV); a.mov('P4', 'R0')
    a.li('R1', 10); a.cmp('R0', '<', 'R1'); a.if_cc('pb_th', neg=True)
    a.li('P4', 10)
    a.label('pb_th')
    a.mov('R0', 'P4'); a.sub('R0', 'R5', 'R0'); a.mov('R1', 'P5'); a.mul('R0', 'R1')
    a.sub('R1', 'R6', 'R7'); a.call(UDIV)
    a.ld32('R1', 'FP', -8); a.add('R1', 'R1', 'R0')
    a.ld32('R0', 'FP', -4); a.li('R2', 2); a.mov('R3', 'P4'); a.li('R4', WHITE); a.call(fillr)
    a.label('pb_ret')
    ret()

    # ================================================================ header bar (slot 0xfce40)
    # P5 header; R5 x0, R6 y0, R7 x1, FP-0x14 y1; P4 / P3 first / second visible text label
    a.label('hb_draw')
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0')
    a.ld32('R0', 'P5', 0x368); a.cmp('R0', '==', 0); a.if_far('hb_stock', neg=True)
    a.ld32('R0', 'P5', 0x3c); a.call('hb_ours')
    a.cmp('R0', '==', 0); a.if_far('hb_stock')
    a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c); a.ld32('R0', 'P5', 0x20); a.st32('FP', -0x14, 'R0')
    a.li('R4', BLACK)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.sub('R2', 'R7', 'R5'); a.ld32('R3', 'FP', -0x14); a.sub('R3', 'R3', 'R6'); a.call(fillr)
    a.li('R4', CARD)
    a.mov('R0', 'R5'); a.add7('R0', 2); a.mov('R1', 'R6'); a.add7('R1', 2)
    a.sub('R2', 'R7', 'R5'); a.add7('R2', -9); a.ld32('R3', 'FP', -0x14); a.sub('R3', 'R3', 'R6'); a.add7('R3', -2)
    a.la('P0', 'rt4'); a.call('rr')
    # icon / right-hand labels keep drawing themselves, on the card colour
    a.li('R0', CARD)
    for off in (0x48, 0x2a0):
        a.li('P2', off); a.add('P2', 'P2', 'P5'); a.st32('P2', 0xb8, 'R0')
    a.li('P4', 0); a.li('P3', 0)
    for off in (0x110, 0x1d8):
        a.li('R0', off); a.mov('R1', 'P5'); a.add('R0', 'R0', 'R1'); a.st32('FP', -0x18, 'R0')
        a.call(IS_VIS); a.cmp('R0', '==', 0); a.if_cc(f'hb_n{off:x}')
        a.ld32('R0', 'FP', -0x18)
        a.cmp('P4', '==', 0); a.if_cc(f'hb_s{off:x}', neg=True)
        a.mov('P4', 'R0'); a.jump_s(f'hb_n{off:x}')
        a.label(f'hb_s{off:x}')
        a.mov('P3', 'R0')
        a.label(f'hb_n{off:x}')
    a.cmp('P4', '==', 0); a.if_far('hb_ret')
    a.li('R0', 10); a.add('R0', 'R0', 'R5'); a.st32('FP', -0x18, 'R0')          # text x
    a.li('R4', WHITE); a.cmp('P3', '==', 0); a.if_cc('hb_c1')
    a.li('R4', SUB)
    a.label('hb_c1')
    a.mov('R0', 'P4'); a.call('labtext'); a.st32('FP', -0x1c, 'R0')
    a.ld32('R1', 'FP', -0x18); a.mov('R2', 'R6'); a.add7('R2', 2); a.ld32('R3', 'FP', -0x14)
    a.li('P0', FONT1); a.li('P1', 7); a.li('P2', 320); a.call('vtx')
    a.ld32('R0', 'P4', 0x24); a.st32('P4', 0x2c, 'R0')                          # the label itself draws nothing now
    a.cmp('P3', '==', 0); a.if_far('hb_ret')
    a.ld32('R0', 'FP', -0x1c); a.li('R1', FONT1); a.call('tw')
    a.ld32('R1', 'FP', -0x18); a.add('R1', 'R1', 'R0'); a.add7('R1', 8); a.st32('FP', -0x18, 'R1')
    # chevron, vertically centred on the card
    a.li('R4', SUB)
    a.ld32('R0', 'FP', -0x14); a.add('R0', 'R0', 'R6'); a.lsr('R0', 1); a.add7('R0', -2); a.st32('FP', -0x1c, 'R0')
    for dx, dy in CHEV4:
        a.ld32('R0', 'FP', -0x18); a.add7('R0', dx); a.ld32('R1', 'FP', -0x1c); a.add7(  'R1', dy)
        a.li('R2', 2); a.li('R3', 1); a.call(fillr)
    a.ld32('R0', 'FP', -0x18); a.add7('R0', 12); a.st32('FP', -0x18, 'R0')
    a.mov('R0', 'P3'); a.call('labtext')
    a.li('R4', WHITE)
    a.ld32('R1', 'FP', -0x18); a.mov('R2', 'R6'); a.add7('R2', 2); a.ld32('R3', 'FP', -0x14)
    a.li('P0', FONT1); a.li('P1', 7); a.li('P2', 320); a.call('vtx')
    a.ld32('R0', 'P3', 0x24); a.st32('P3', 0x2c, 'R0')
    a.label('hb_ret')
    ret(0)
    a.label('hb_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_HB_DRAW)

    # ================================================================ list sub-page (slot 0xfd1b8)
    # P5 dialog; FP-4 x0, FP-8 y0, FP-0xc x1, FP-0x10 y1, FP-0x14 text x, FP-0x18 label; R5 index, R6 row y, P3 option
    a.label('ol_draw')
    a.push(4, 3); a.link(0x30)
    a.mov('P5', 'R0')
    for k, off in enumerate((0x14, 0x18, 0x1c, 0x20)):
        a.ld32('R0', 'P5', off); a.st32('FP', -4 * (k + 1), 'R0')
    a.li('R4', BLACK)
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -0xc); a.sub('R2', 'R2', 'R0')
    a.ld32('R3', 'FP', -0x10); a.sub('R3', 'R3', 'R1'); a.call(fillr)
    a.ldb('R0', 'P5', 0x40c); a.cmp('R0', '==', 0); a.if_far('sl_ret', neg=True)     # value mode: the spinner draws
    a.ld32('R0', 'P5', 0x78); a.cmp('R0', '==', 0); a.if_far('sl_ret')
    a.ld32('R5', 'P5', 0x688); a.ld32('R6', 'FP', -8); a.add7('R6', 35)
    a.mov('R0', 'R5'); a.li('R1', 20); a.mul('R0', 'R1'); a.ld32('R1', 'P5', 0x78); a.add('R0', 'R0', 'R1'); a.mov('P3', 'R0')
    a.label('sl_row')
    a.ld32('R0', 'P5', 0x68c); a.cmp('R5', '<u', 'R0'); a.if_far('sl_rows_done', neg=True)
    a.ld32('R0', 'P5', 0x7c); a.cmp('R5', '<u', 'R0'); a.if_far('sl_rows_done', neg=True)
    a.mov('R0', 'R6'); a.add7('R0', 34); a.ld32('R1', 'FP', -0x10); a.cmp('R1', '<', 'R0'); a.if_far('sl_rows_done')
    a.ld32('R7', 'P5', 0x80); a.sub('R7', 'R7', 'R5')                          # 0 -> current
    a.li('R4', CARD); a.cmp('R7', '==', 0); a.if_cc('sl_c1', neg=True)
    a.li('R4', ROW)
    a.label('sl_c1')
    a.ld32('R0', 'FP', -4); a.add7('R0', 2); a.mov('R1', 'R6'); a.add7('R1', 2)
    a.ld32('R2', 'FP', -0xc); a.ld32('R3', 'FP', -4); a.sub('R2', 'R2', 'R3'); a.add7('R2', -9); a.li('R3', 30)
    a.la('P0', 'rt4'); a.call('rr')
    a.cmp('R7', '==', 0); a.if_cc('sl_nobar', neg=True)
    a.li('R4', RED)
    a.ld32('R0', 'FP', -4); a.add7('R0', 2); a.mov('R1', 'R6'); a.add7('R1', 8); a.li('R2', 3); a.li('R3', 18); a.call(fillr)
    a.label('sl_nobar')
    a.li('R4', SUB); a.cmp('R7', '==', 0); a.if_cc('sl_c2', neg=True)
    a.li('R4', WHITE)
    a.label('sl_c2')
    a.ld32('R0', 'FP', -4); a.add7('R0', 12); a.st32('FP', -0x14, 'R0')
    # prefix glyph (font 1) as stock, then the label
    a.ld32('R0', 'P3', 8); a.cmp('R0', '==', 0); a.if_cc('sl_nopre')
    a.ld32('R1', 'FP', -0x14); a.mov('R2', 'R6'); a.mov('R3', 'R6'); a.add7('R3', 34)
    a.li('P0', 1); a.li('P1', 7); a.li('P2', 320); a.call('vtx')
    a.ld32('R0', 'P3', 8); a.li('R1', 1); a.call('tw')
    a.ld32('R1', 'FP', -0x14); a.add('R1', 'R1', 'R0'); a.st32('FP', -0x14, 'R1')
    a.label('sl_nopre')
    a.ld32('R0', 'P3', 0)
    a.ldb('R1', 'P5', 0x67d); a.cmp('R1', '==', 0); a.if_cc('sl_notr')
    a.ldb('R1', 'P3', 0xd); a.cmp('R1', '==', 0); a.if_cc('sl_notr')
    a.call(UI_TR)
    a.label('sl_notr')
    a.st32('FP', -0x18, 'R0')
    a.ld32('R1', 'FP', -0x14); a.mov('R2', 'R6'); a.mov('R3', 'R6'); a.add7('R3', 34)
    a.li('P0', FONT1); a.li('P1', 7); a.li('P2', 320); a.call('vtx')
    # saved value dot, only when the label leaves room for it
    a.ld32('R0', 'P5', 0x84); a.cmp('R0', '==', 'R5'); a.if_cc('sl_nodot', neg=True)
    a.ld32('R0', 'FP', -0x18); a.li('R1', FONT1); a.call('tw')
    a.ld32('R1', 'FP', -0x14); a.add('R0', 'R0', 'R1'); a.ld32('R1', 'FP', -0xc); a.add7('R1', -26)
    a.cmp('R0', '<', 'R1'); a.if_cc('sl_nodot', neg=True)
    a.ld32('R0', 'FP', -0xc); a.add7('R0', -20); a.mov('R1', 'R6'); a.add7('R1', 15)
    a.li('R2', 0); a.cmp('R7', '==', 0); a.if_cc('sl_d', neg=True)
    a.li('R2', 1)
    a.label('sl_d')
    a.call('dot')
    a.label('sl_nodot')
    a.add7('R6', 34); a.add7('R5', 1); a.add7('P3', 20); a.jump_l('sl_row')
    a.label('sl_rows_done')
    a.ld32('R0', 'FP', -0xc); a.add7('R0', -4)
    a.ld32('R1', 'FP', -8); a.add7('R1', 40)
    a.ld32('R2', 'FP', -0x10); a.sub('R2', 'R2', 'R1'); a.add7('R2', -6)
    a.ld32('R3', 'P5', 0x68c); a.ld32('P0', 'P5', 0x688); a.mov('R4', 'P0'); a.sub('R3', 'R3', 'R4')
    a.ld32('P1', 'P5', 0x688); a.ld32('P0', 'P5', 0x7c)
    a.call('posbar')
    a.label('sl_ret')
    ret(0)

    # ================================================================ option grid page (slot 0xfd170): black; the cells draw
    a.label('og_draw')
    a.push(4, 3); a.link(0xc)
    a.mov('P5', 'R0')
    a.li('R4', BLACK)
    a.ld32('R0', 'P5', 0x14); a.ld32('R1', 'P5', 0x18); a.ld32('R2', 'P5', 0x1c); a.sub('R2', 'R2', 'R0')
    a.ld32('R3', 'P5', 0x20); a.sub('R3', 'R3', 'R1'); a.call(fillr)
    ret(0)

    # ================================================================ date / time setting page (slots 0xfc6e4, 0xfce88)
    a.label('dt_draw')
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0')
    a.ldb('R0', 'P5', 0x51); a.cmp('R0', '==', 0); a.if_far('dt_stock', neg=True)
    a.li('R4', BLACK)
    a.ld32('R0', 'P5', 0x14); a.ld32('R1', 'P5', 0x18); a.ld32('R2', 'P5', 0x1c); a.sub('R2', 'R2', 'R0')
    a.ld32('R3', 'P5', 0x20); a.sub('R3', 'R3', 'R1'); a.call(fillr)
    # the field captions (plain labels) draw themselves after this: black / grey
    a.li('R2', VT_LABEL)
    for off in (0x3c4, 0x48c, 0x554):
        a.li('P2', off); a.add('P2', 'P2', 'P5')
        a.ld32('R0', 'P2', 0); a.cmp('R0', '==', 'R2'); a.if_cc(f'dt_l{off:x}', neg=True)
        a.li('R0', BLACK); a.st32('P2', 0xb8, 'R0'); a.li('R0', SUB); a.st32('P2', 0xac, 'R0')
        a.label(f'dt_l{off:x}')
    # the stock text line (empty for these pages), white, as stock
    a.ld32('R0', 'P5', 0x48); a.call(UI_TR)
    a.ld32('R1', 'P5', 0x3c0); a.add7('R1', 5); a.ld32('R2', 'P5', 0x28); a.ld32('R3', 'P5', 0x30)
    a.ld32('P2', 'P5', 0x2c); a.li('P0', FONT1); a.li('P1', 0x11); a.li('R4', WHITE); a.call('vtx')
    ret(0)
    a.label('dt_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_DLG_DRAW)

    # ================================================================ framed text (slot 0xfd008)
    # P5 widget, P4 its parent
    a.label('fl_draw')
    a.push(4, 3); a.link(0x30)
    a.mov('P5', 'R0'); a.ld32('P4', 'P5', 0x3c)
    a.cmp('P4', '==', 0); a.if_far('fl_stock')
    a.ld32('R1', 'P4', 0)
    a.li('R2', VT_OG); a.cmp('R1', '==', 'R2'); a.if_far('fl_grid')
    a.li('R2', VT_OL); a.cmp('R1', '==', 'R2'); a.if_far('fl_value')
    a.li('R2', VT_DATE); a.cmp('R1', '==', 'R2'); a.if_far('fl_date')
    a.li('R2', VT_TIME); a.cmp('R1', '==', 'R2'); a.if_far('fl_date')
    a.mov('R0', 'P4'); a.call('mb_ours'); a.cmp('R0', '==', 0); a.if_far('fl_button', neg=True)
    a.label('fl_stock')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.jump_l(STOCK_FL_DRAW)

    # ---------------------------------------------------------------- grid cell
    # FP-4 x, FP-8 y, FP-0xc h; R5 index, R7 = 0 on the current cell
    a.label('fl_grid')
    a.mov('R0', 'P5'); a.mov('R1', 'P4'); a.sub('R0', 'R0', 'R1'); a.li('R1', 0x3dc); a.sub('R0', 'R0', 'R1')
    a.li('R1', 0xdc); a.call(UDIV); a.mov('R5', 'R0')
    a.ld32('R0', 'P4', 0x4c); a.add7('R0', 2); a.li('R1', 3); a.call(UDIV); a.mov('R6', 'R0')     # rows
    a.li('R0', 40); a.li('R1', 5); a.cmp('R6', '<=u', 'R1'); a.if_cc('fg_p')
    a.li('R0', 202); a.mov('R1', 'R6'); a.call(UDIV)
    a.label('fg_p')
    a.mov('R6', 'R0')                                                            # row pitch
    a.mov('R0', 'R6'); a.add7('R0', -2); a.st32('FP', -0xc, 'R0')
    a.mov('R0', 'R5'); a.li('R1', 3); a.call(UDIV); a.mov('R7', 'R0')           # row
    a.mov('R1', 'R6'); a.mul('R1', 'R7'); a.ld32('R0', 'P4', 0x18); a.add('R1', 'R1', 'R0'); a.add7('R1', 38); a.st32('FP', -8, 'R1')
    a.li('R1', 3); a.mul('R1', 'R7'); a.sub('R0', 'R5', 'R1')                  # column
    a.li('R1', 105); a.mul('R0', 'R1'); a.ld32('R1', 'P4', 0x14); a.add('R0', 'R0', 'R1'); a.add7('R0', 4); a.st32('FP', -4, 'R0')
    a.ld32('R7', 'P4', 0x50); a.sub('R7', 'R7', 'R5')
    a.li('R4', CARD); a.cmp('R7', '==', 0); a.if_cc('fg_c1', neg=True)
    a.li('R4', ROW)
    a.label('fg_c1')
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.li('R2', 101); a.ld32('R3', 'FP', -0xc)
    a.la('P0', 'rt4'); a.call('rr')
    a.cmp('R7', '==', 0); a.if_cc('fg_nobar', neg=True)
    a.li('R4', RED)
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.add7('R1', 10); a.li('R2', 3); a.ld32('R3', 'FP', -0xc); a.add7('R3', -20)
    a.call(fillr)
    a.label('fg_nobar')
    a.li('R4', SUB); a.cmp('R7', '==', 0); a.if_cc('fg_c2', neg=True)
    a.li('R4', WHITE)
    a.label('fg_c2')
    a.mov('R0', 'P5'); a.call('labtext')
    a.ld32('R1', 'FP', -4); a.add7('R1', 10); a.ld32('R2', 'FP', -8); a.ld32('R3', 'FP', -0xc); a.add('R3', 'R3', 'R2')
    a.ld32('P2', 'FP', -4); a.li('R6', 101); a.mov('P0', 'R6'); a.add('P2', 'P2', 'P0')
    a.li('P0', FONT1); a.li('P1', 7); a.call('vtx')
    a.ld32('R0', 'P4', 0x54); a.cmp('R0', '==', 'R5'); a.if_cc('fl_ret', neg=True)
    a.ld32('R0', 'FP', -4); a.li('R1', 91); a.add('R0', 'R0', 'R1')
    a.ld32('R1', 'FP', -0xc); a.lsr('R1', 1); a.ld32('R2', 'FP', -8); a.add('R1', 'R1', 'R2'); a.add7('R1', -2)
    a.li('R2', 0); a.cmp('R7', '==', 0); a.if_cc('fg_d', neg=True)
    a.li('R2', 1)
    a.label('fg_d')
    a.call('dot')
    a.label('fl_ret')
    ret(0)

    # ---------------------------------------------------------------- value spinner of a list sub-page (Kelvin, ...)
    # FP-4 x0, FP-8 y0 of the page; the value in FONT2 when it fits, else FONT1
    a.label('fl_value')
    a.ld32('R0', 'P4', 0x14); a.st32('FP', -4, 'R0'); a.ld32('R0', 'P4', 0x18); a.st32('FP', -8, 'R0')
    a.li('R4', BLACK)
    a.ld32('R0', 'FP', -4); a.add7('R0', 50); a.ld32('R1', 'FP', -8); a.li('R2', 60); a.add('R1', 'R1', 'R2')
    a.li('R2', 220); a.li('R3', 120); a.call(fillr)
    a.li('R4', ROW)
    a.ld32('R0', 'FP', -4); a.add7('R0', 60); a.ld32('R1', 'FP', -8); a.li('R2', 80); a.add('R1', 'R1', 'R2')
    a.li('R2', 200); a.li('R3', 80); a.la('P0', 'rt6'); a.call('rr')
    a.li('R4', RED)
    a.ld32('R0', 'FP', -4); a.add7('R0', 60); a.ld32('R1', 'FP', -8); a.li('R2', 100); a.add('R1', 'R1', 'R2')
    a.li('R2', 3); a.li('R3', 40); a.call(fillr)
    a.li('R4', SUB)
    for k in range(4):     # small up / down triangles
        for y in (66 + k, 173 - k):
            a.ld32('R0', 'FP', -4); a.li('R1', 160 - k); a.add('R0', 'R0', 'R1')
            a.ld32('R1', 'FP', -8); a.li('R2', y); a.add('R1', 'R1', 'R2')
            a.li('R2', 2 * k + 1); a.li('R3', 1); a.call(fillr)
    a.mov('R0', 'P5'); a.call('labtext'); a.st32('FP', -0xc, 'R0')
    a.li('R6', FONT2)
    a.li('R1', FONT2); a.call('tw'); a.li('R1', 180); a.cmp('R0', '<=', 'R1'); a.if_cc('fv_f')
    a.li('R6', FONT1)
    a.label('fv_f')
    a.li('R4', WHITE)
    a.ld32('R0', 'FP', -0xc)
    a.ld32('R1', 'FP', -4); a.add7('R1', 60); a.ld32('R2', 'FP', -8); a.li('R3', 80); a.add('R2', 'R2', 'R3')
    a.mov('R3', 'R2'); a.li('P0', 80); a.mov('R7', 'P0'); a.add('R3', 'R3', 'R7')
    a.ld32('P2', 'FP', -4); a.li('P0', 260); a.add('P2', 'P2', 'P0')
    a.mov('P0', 'R6'); a.li('P1', 0xf); a.call('vtx')
    ret(0)

    # ---------------------------------------------------------------- date / time value field
    # FP-4 x0, FP-8 y0, FP-0xc w, FP-0x10 h of the card (field rect + 6 / 2 px); R7 = 1 on the current field
    a.label('fl_date')
    a.ld32('R0', 'P5', 0x24); a.add7('R0', -6); a.st32('FP', -4, 'R0')
    a.ld32('R0', 'P5', 0x28); a.add7('R0', -2); a.st32('FP', -8, 'R0')
    a.ld32('R0', 'P5', 0x2c); a.ld32('R1', 'P5', 0x24); a.sub('R0', 'R0', 'R1'); a.add7('R0', 12); a.st32('FP', -0xc, 'R0')
    a.ld32('R0', 'P5', 0x30); a.ld32('R1', 'P5', 0x28); a.sub('R0', 'R0', 'R1'); a.add7('R0', 4); a.st32('FP', -0x10, 'R0')
    a.li('R7', 0); a.ld32('R0', 'P5', 0xb0); a.li('R1', RED_STOCK); a.cmp('R0', '==', 'R1'); a.if_cc('fd_nc', neg=True)
    a.li('R7', 1)
    a.label('fd_nc')

    def card(table, col, d):
        a.li('R4', col)
        a.ld32('R0', 'FP', -4); a.add7('R0', d) if d else None
        a.ld32('R1', 'FP', -8); a.add7('R1', d) if d else None
        a.ld32('R2', 'FP', -0xc); a.add7('R2', -2 * d) if d else None
        a.ld32('R3', 'FP', -0x10); a.add7('R3', -2 * d) if d else None
        a.la('P0', table); a.call('rr')
    a.cmp('R7', '==', 0); a.if_cc('fd_plain')
    card('rt5', RED, 0)
    card('rt4', ROW, 1)
    a.jump_s('fd_text')
    a.label('fd_plain')
    card('rt5', CARD, 0)
    a.label('fd_text')
    a.mov('R0', 'P5'); a.call('labtext'); a.st32('FP', -0x14, 'R0')
    a.li('R4', WHITE)
    a.ld32('R1', 'FP', -4); a.ld32('R2', 'FP', -8); a.ld32('R3', 'FP', -0x10); a.add('R3', 'R3', 'R2')
    a.ld32('P2', 'FP', -0xc); a.mov('P0', 'R1'); a.add('P2', 'P2', 'P0')
    a.li('P0', FONT1); a.li('P1', 0xf); a.call('vtx')
    a.cmp('R7', '==', 0); a.if_far('fl_ret')
    a.ld32('R0', 'FP', -0x14); a.li('R1', FONT1); a.call('tw'); a.mov('R2', 'R0')
    a.ld32('R0', 'FP', -0xc); a.sub('R0', 'R0', 'R2'); a.asr('R0', 1); a.ld32('R1', 'FP', -4); a.add('R0', 'R0', 'R1')
    a.ld32('R1', 'FP', -8); a.ld32('R3', 'FP', -0x10); a.add('R1', 'R1', 'R3'); a.add7('R1', -6)
    a.li('R3', 2); a.li('R4', RED); a.call(fillr)
    a.jump_l('fl_ret')

    # ---------------------------------------------------------------- question box buttons: No left, Yes right
    # FP-4 x, FP-8 y of the button; R7 = 1 when selected (B[box + 0x400]: 0 -> No, else Yes)
    a.label('fl_button')
    a.mov('R0', 'P5'); a.mov('R1', 'P4'); a.sub('R0', 'R0', 'R1'); a.li('R1', 0x404); a.cmp('R0', '==', 'R1')
    a.li('R6', 1); a.if_cc('fb_yes')
    a.li('R6', 0)
    a.label('fb_yes')                                                            # R6 = 1 for Yes
    a.ldb('R0', 'P4', 0x400); a.li('R7', 0); a.cmp('R0', '==', 0); a.if_cc('fb_s0')
    a.li('R7', 1)
    a.label('fb_s0')
    a.sub('R7', 'R7', 'R6'); a.cmp('R7', '==', 0)                                # 0 -> selected
    a.li('R7', 0); a.if_cc('fb_s1', neg=True)
    a.li('R7', 1)
    a.label('fb_s1')
    a.ld32('R0', 'P4', 0x14); a.add7('R0', 2); a.cmp('R6', '==', 0); a.if_cc('fb_x')
    a.li('R1', 159); a.add('R0', 'R0', 'R1')
    a.label('fb_x')
    a.st32('FP', -4, 'R0')
    a.ld32('R0', 'P4', 0x18); a.li('R1', 170); a.add('R0', 'R0', 'R1'); a.st32('FP', -8, 'R0')
    a.li('R0', 152); a.st32('FP', -0xc, 'R0'); a.li('R0', 50); a.st32('FP', -0x10, 'R0')
    a.li('R4', BLACK)
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.li('R2', 152); a.li('R3', 50); a.call(fillr)
    a.cmp('R7', '==', 0); a.if_cc('fb_plain')
    card('rt6', RED, 0)
    card('rt5', ROW, 1)
    a.jump_s('fb_text')
    a.label('fb_plain')
    card('rt6', CARD, 0)
    a.label('fb_text')
    a.mov('R0', 'P5'); a.call('labtext')
    a.li('R4', SUB); a.cmp('R7', '==', 0); a.if_cc('fb_c')
    a.li('R4', WHITE)
    a.label('fb_c')
    a.ld32('R1', 'FP', -4); a.ld32('R2', 'FP', -8); a.mov('R3', 'R2'); a.add7('R3', 50)
    a.ld32('P2', 'FP', -4); a.li('P0', 152); a.add('P2', 'P2', 'P0')
    a.li('P0', FONT2); a.li('P1', 0xf); a.call('vtx')
    a.jump_l('fl_ret')

    # ================================================================ question box: background (call at 0x41c8a)
    # in: R0 canvas, R1 rect, R2 colour (stock FILL_RECT arguments); P4 = the box
    a.label('mb_bg')
    a.push(4, 3); a.link(0xc)
    a.mov('R5', 'R0'); a.mov('R6', 'R1'); a.mov('R7', 'R2')
    a.mov('R0', 'P4'); a.call('mb_ours')
    a.cmp('R0', '==', 0); a.if_cc('mbb_ours', neg=True)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.mov('R2', 'R7'); a.unlink(); a.pop(4, 3); a.jump_l(FILL_RECT)
    a.label('mbb_ours')
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.li('R2', BLACK); a.call(FILL_RECT)
    a.mov('P5', 'R6')
    a.li('R4', CARD)
    a.ld32('R0', 'P5', 0); a.add7('R0', 2); a.ld32('R1', 'P5', 4); a.add7('R1', 40)
    a.ld32('R2', 'P5', 8); a.ld32('R3', 'P5', 0); a.sub('R2', 'R2', 'R3'); a.add7('R2', -9); a.li('R3', 120)
    a.la('P0', 'rt6'); a.call('rr')
    ret(0)

    # ================================================================ question box: message text (call at 0x41e1a)
    # in: R0 canvas, R1 text, R2 rect, [SP + 0xc] font, [SP + 0x10] colour, [SP + 0x14] flags; P4 = the box.
    # Restyled: centred in the message card, white. Otherwise straight to the stock DRAW_TEXT.
    a.label('mb_text')
    a.link(0x40)
    a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R2')
    a.mov('R0', 'P4'); a.call('mb_ours')
    a.cmp('R0', '==', 0); a.if_cc('mbt_ours', neg=True)
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -0xc); a.unlink(); a.jump_l(DRAW_TEXT)
    a.label('mbt_ours')
    a.ld32('R0', 'P4', 0x14); a.add7('R0', 12); a.st32('FP', -0x20, 'R0')
    a.ld32('R0', 'P4', 0x18); a.add7('R0', 44); a.st32('FP', -0x1c, 'R0')
    a.ld32('R0', 'P4', 0x1c); a.add7('R0', -19); a.st32('FP', -0x18, 'R0')
    a.ld32('R0', 'P4', 0x18); a.li('R1', 156); a.add('R0', 'R0', 'R1'); a.st32('FP', -0x14, 'R0')
    a.ld32('R0', 'FP', 8 + 0xc); a.st32('SP', 0xc, 'R0')
    a.li('R0', WHITE); a.st32('SP', 0x10, 'R0')
    a.li('R0', 0xf); a.st32('SP', 0x14, 'R0')
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.mov('R2', 'FP'); a.add7('R2', -0x20)
    a.call(DRAW_TEXT)
    a.unlink(); a.rts()

    a.align(4)

# ---- step 5 = step 4 + INFO page (G2 方案 A, docs/info-g2-designs.png) ----------------------------
# The INFO draw slot already points at the m9-plus 方案 24 draw (tools/infopatch.py); step 5 points it at
# info_draw instead. Pointing 0xfcd08 back at 0x4f254 is still the stock INFO screen. Every number
# shown is read from the stock INFO children, exactly as infopatch does; nothing new is computed in the
# camera except free / total for the shots bar.
INFO_SLOT, INFO_STOCK = 0xfcd08, 0x4f254
INFO_TOTAL = 0x794                         # SD bar (+0x74c) maximum [+0x48] = card total MB; value [+0x4c] = 0x798
DIMBAR = rgb('#3a3a40')
RT10, RT2 = [7, 5, 3, 2, 2, 1, 1], [1]     # radius 10 / 2 corner insets (same rule as R4T..R7T)
TICKS = 57
# FONT1 digits as the design draws them (one 2 x 2 dot per font pixel, pitch 3): advance, 13 rows, bit 9 = left
DOT_DIGITS = {
    '0': (10, [120, 252, 204, 390, 390, 390, 390, 390, 390, 390, 204, 252, 120]),
    '1': (10, [8, 24, 120, 216, 152, 24, 24, 24, 24, 24, 24, 24, 24]),
    '2': (10, [120, 252, 462, 390, 6, 14, 12, 24, 48, 96, 192, 510, 510]),
    '3': (10, [120, 252, 454, 390, 6, 60, 60, 6, 6, 390, 462, 252, 120]),
    '4': (10, [12, 28, 28, 60, 108, 204, 204, 396, 1023, 1023, 12, 12, 12]),
    '5': (10, [254, 254, 192, 192, 440, 508, 398, 6, 6, 390, 462, 252, 120]),
    '6': (10, [120, 252, 198, 384, 384, 440, 508, 462, 390, 390, 206, 252, 120]),
    '7': (10, [510, 510, 6, 12, 12, 24, 24, 48, 48, 48, 96, 96, 96]),
    '8': (10, [120, 252, 390, 390, 390, 252, 252, 390, 390, 390, 390, 252, 120]),
    '9': (10, [120, 252, 460, 390, 390, 462, 254, 118, 6, 6, 396, 252, 120]),
    '-': (6, [0, 0, 0, 0, 0, 0, 0, 0, 480, 480, 0, 0, 0]),
}
# emulator-only test values "batt,free MB,total MB,shots text,lens text" (never in a camera build)
INFO_TEST = os.environ.get('M9_INFO_TEST')


def pen(top, h, font):
    """design text_mid(top, h) -> firmware pen y (top-left placement, as infopatch.text)"""
    asc, n = {FONT1: (-2, 16), FONT2: (-3, 21)}[font]
    return top + (h - n) // 2 - asc + infopatch.DY[font]


def build_info5(a, L0):
    fillr, text = L0['fillr'], L0['text']
    test = INFO_TEST.split(',') if INFO_TEST else None

    def rr(x, y, w, h, table, col):
        a.li('R4', col); a.li('R0', x); a.li('R1', y); a.li('R2', w); a.li('R3', h); a.la('P0', table); a.call('rr')

    def label(lab, x, top, h, col, font=FONT1):
        a.li('R4', col); a.li('R0', L0[lab]); a.li('R1', x); a.li('R2', pen(top, h, font)); a.li('R3', font); a.call(text)

    # ------------------------------------------------ dotnum(R0 str, R1 x, R2 y, R3 pitch), colour R4 -> R0 end x
    # '0'-'9' and '-' only, other bytes skipped; dot = pitch - 1 square
    a.label('dotnum')
    a.push(4, 3); a.link(0x24)      # FP-4 pitch, -8 dot, -0xc y0, -0x14 advance, -0x18 col x, -0x1c cols, -0x20 rows
    a.st32('FP', -4, 'R3'); a.add7('R3', -1); a.st32('FP', -8, 'R3'); a.st32('FP', -0xc, 'R2')
    a.mov('P3', 'R0'); a.mov('R5', 'R1')
    a.label('dn_char')
    a.ldb('R0', 'P3', 0); a.cmp('R0', '==', 0); a.if_far('dn_done')
    a.add7('P3', 1)
    a.li('R1', ord('-')); a.cmp('R0', '==', 'R1'); a.li('R1', 10); a.if_cc('dn_have')
    a.li('R1', ord('0')); a.sub('R1', 'R0', 'R1')
    a.li('R2', 10); a.cmp('R1', '<u', 'R2'); a.if_cc('dn_char', neg=True)
    a.label('dn_have')
    a.li('R2', 28); a.mul('R1', 'R2')
    a.la('P4', 'dot_digits'); a.mov('P0', 'R1'); a.add('P4', 'P4', 'P0')
    a.ldb('R0', 'P4', 0); a.st32('FP', -0x14, 'R0'); a.add7('P4', 2)
    a.ld32('R6', 'FP', -0xc)
    a.li('R0', 13); a.st32('FP', -0x20, 'R0')
    a.label('dn_row')
    a.ldw('R7', 'P4', 0); a.add7('P4', 2)
    a.st32('FP', -0x18, 'R5'); a.li('R0', 10); a.st32('FP', -0x1c, 'R0')
    a.label('dn_col')
    a.btst('R7', 9); a.if_cc('dn_skip', neg=True)
    a.ld32('R0', 'FP', -0x18); a.mov('R1', 'R6'); a.ld32('R2', 'FP', -8); a.mov('R3', 'R2'); a.call(fillr)
    a.label('dn_skip')
    a.shl('R7', 1)
    a.ld32('R0', 'FP', -0x18); a.ld32('R1', 'FP', -4); a.add('R0', 'R0', 'R1'); a.st32('FP', -0x18, 'R0')
    a.ld32('R0', 'FP', -0x1c); a.add7('R0', -1); a.st32('FP', -0x1c, 'R0'); a.cmp('R0', '==', 0); a.if_cc('dn_col', neg=True)
    a.ld32('R0', 'FP', -4); a.add('R6', 'R6', 'R0')
    a.ld32('R0', 'FP', -0x20); a.add7('R0', -1); a.st32('FP', -0x20, 'R0'); a.cmp('R0', '==', 0); a.if_cc('dn_row', neg=True)
    a.ld32('R0', 'FP', -0x14); a.ld32('R1', 'FP', -4); a.mul('R0', 'R1'); a.add('R5', 'R5', 'R0')
    a.jump_l('dn_char')
    a.label('dn_done')
    a.mov('R0', 'R5')
    a.unlink(); a.pop(4, 3); a.rts()

    # ------------------------------------------------ ifit(R0 str, R1 x, R2 max width), colour R4: one value line
    # (design fit(): top 172, height 30). FONT2 when it fits, else FONT1; while still too wide, drop the last
    # character (whole UTF-8 sequence). The string is copied (max 47 bytes, stops at any control byte).
    a.label('ifit')
    a.push(4, 3); a.link(0x48)       # buf FP-0x30..-1, x FP-0x34, maxw FP-0x3c
    a.st32('FP', -0x34, 'R1'); a.st32('FP', -0x3c, 'R2')
    a.mov('P3', 'R0'); a.mov('P4', 'FP'); a.add7('P4', -0x30)
    a.li('R5', 47)
    a.label('if_copy')
    a.ldb('R0', 'P3', 0)
    a.li('R1', 0x20); a.cmp('R0', '<u', 'R1'); a.if_cc('if_copied')
    a.cmp('R5', '==', 0); a.if_cc('if_copied')
    a.stb('P4', 0, 'R0'); a.add7('P3', 1); a.add7('P4', 1); a.add7('R5', -1)
    a.jump_s('if_copy')
    a.label('if_copied')
    a.li('R0', 0); a.stb('P4', 0, 'R0')
    a.li('R6', FONT2)
    a.label('if_measure')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'R6'); a.call('tw')
    a.ld32('R1', 'FP', -0x3c)
    a.cmp('R0', '<=', 'R1'); a.if_cc('if_draw')
    a.li('R0', FONT2); a.cmp('R6', '==', 'R0'); a.if_cc('if_trim', neg=True)
    a.li('R6', FONT1)
    a.jump_s('if_measure')
    a.label('if_trim')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R1', '<=u', 'R0'); a.if_cc('if_draw')
    a.label('if_drop')
    a.add7('P4', -1)
    a.ldb('R0', 'P4', 0)
    a.li('R1', 0); a.stb('P4', 0, 'R1')
    a.li('R1', 0xc0); a.and_('R0', 'R0', 'R1')
    a.li('R1', 0x80); a.cmp('R0', '==', 'R1'); a.if_cc('if_cont')
    a.jump_s('if_measure')
    a.label('if_cont')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R0', '<u', 'R1'); a.if_cc('if_drop')
    a.jump_s('if_measure')
    a.label('if_draw')
    a.li('R2', pen(172, 30, FONT2))
    a.li('R0', FONT1); a.cmp('R6', '==', 'R0'); a.if_cc('if_f2', neg=True)
    a.li('R2', pen(172, 30, FONT1))
    a.label('if_f2')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.ld32('R1', 'FP', -0x34); a.mov('R3', 'R6')
    a.call(text)
    a.unlink(); a.pop(4, 3); a.rts()

    # ------------------------------------------------ iwrap(R0 str, R1 x, R2 max width), colour R4: lens card value
    # One line when it fits (FONT2, else FONT1, same place as ifit); otherwise FONT1 wrapped at spaces into at
    # most 3 lines of 18 px centred on the value line (anything after line 3 is left out; a single word wider
    # than the card is cut). Works on a copy (max 47 bytes, stops at any control byte).
    a.label('iwrap')
    a.push(4, 3); a.link(0x54)       # buf FP-0x30..-1, x FP-0x34, maxw FP-0x38, line ptrs FP-0x44/-0x40/-0x3c
    a.st32('FP', -0x34, 'R1'); a.st32('FP', -0x38, 'R2')
    a.mov('P3', 'R0'); a.mov('P4', 'FP'); a.add7('P4', -0x30)
    a.li('R5', 47)
    a.label('iw_copy')
    a.ldb('R0', 'P3', 0)
    a.li('R1', 0x20); a.cmp('R0', '<u', 'R1'); a.if_cc('iw_copied')
    a.cmp('R5', '==', 0); a.if_cc('iw_copied')
    a.stb('P4', 0, 'R0'); a.add7('P3', 1); a.add7('P4', 1); a.add7('R5', -1)
    a.jump_s('iw_copy')
    a.label('iw_copied')
    a.li('R0', 0); a.stb('P4', 0, 'R0')
    for font, nxt in ((FONT2, 'iw_f1'), (FONT1, 'iw_wrap')):
        a.mov('R0', 'FP'); a.add7('R0', -0x30); a.li('R1', font); a.call('tw')
        a.ld32('R1', 'FP', -0x38); a.cmp('R0', '<=', 'R1'); a.if_cc(nxt, neg=True)
        a.mov('R0', 'FP'); a.add7('R0', -0x30); a.ld32('R1', 'FP', -0x34); a.li('R2', pen(172, 30, font)); a.li('R3', font)
        a.call(text)
        a.jump_l('iw_ret')
        a.label(nxt)
    # greedy wrap: P3 line start, P4 scan, R5 best break (0 = none yet), R6 line count, R7 char saved at the scan point
    a.mov('P3', 'FP'); a.add7('P3', -0x30)
    a.li('R6', 0)
    a.label('iw_line')
    a.ldb('R0', 'P3', 0); a.li('R1', 0x20); a.cmp('R0', '==', 'R1'); a.if_cc('iw_nosp', neg=True)
    a.add7('P3', 1); a.jump_s('iw_line')
    a.label('iw_nosp')
    a.cmp('R0', '==', 0); a.if_far('iw_draw')
    a.li('R0', 3); a.cmp('R6', '<', 'R0'); a.if_far('iw_draw', neg=True)
    a.mov('R0', 'R6'); a.shl('R0', 2); a.mov('P0', 'R0'); a.mov('P1', 'FP'); a.add('P0', 'P0', 'P1')
    a.st32('P0', -0x44, 'P3')
    a.add7('R6', 1)
    a.mov('P4', 'P3'); a.li('R5', 0)
    a.label('iw_scan')                                   # P4 -> next space or the end
    a.ldb('R7', 'P4', 0); a.cmp('R7', '==', 0); a.if_cc('iw_try')
    a.li('R0', 0x20); a.cmp('R7', '==', 'R0'); a.if_cc('iw_try')
    a.add7('P4', 1); a.jump_s('iw_scan')
    a.label('iw_try')
    a.li('R0', 0); a.stb('P4', 0, 'R0')
    a.mov('R0', 'P3'); a.li('R1', FONT1); a.call('tw')
    a.stb('P4', 0, 'R7')
    a.ld32('R1', 'FP', -0x38); a.cmp('R0', '<=', 'R1'); a.if_cc('iw_scanned', neg=True)
    a.mov('R5', 'P4')
    a.cmp('R7', '==', 0); a.if_cc('iw_scanned')
    a.add7('P4', 1); a.jump_s('iw_scan')
    a.label('iw_scanned')
    a.cmp('R5', '==', 0); a.if_cc('iw_cut')
    a.mov('P4', 'R5'); a.ldb('R0', 'P4', 0); a.mov('P3', 'P4')
    a.cmp('R0', '==', 0); a.if_far('iw_line')                # the rest fitted: P3 at the end
    a.li('R0', 0); a.stb('P4', 0, 'R0'); a.add7('P3', 1)
    a.jump_l('iw_line')
    # first word alone is too wide: next line after it, then cut it until it fits (whole UTF-8 sequences)
    a.label('iw_cut')
    a.mov('P3', 'P4'); a.cmp('R7', '==', 0); a.if_cc('iw_c0')
    a.add7('P3', 1)
    a.label('iw_c0')
    a.label('iw_drop')
    a.add7('P4', -1); a.ldb('R0', 'P4', 0); a.li('R1', 0); a.stb('P4', 0, 'R1')
    a.li('R1', 0xc0); a.and_('R0', 'R0', 'R1'); a.li('R1', 0x80); a.cmp('R0', '==', 'R1'); a.if_cc('iw_drop')
    a.mov('R0', 'R6'); a.add7('R0', -1); a.shl('R0', 2); a.mov('P0', 'R0'); a.mov('P1', 'FP'); a.add('P0', 'P0', 'P1')
    a.ld32('R0', 'P0', -0x44); a.li('R1', FONT1); a.call('tw')
    a.ld32('R1', 'FP', -0x38); a.cmp('R0', '<=', 'R1'); a.if_cc('iw_drop', neg=True)
    a.jump_l('iw_line')
    # lines: top of line i = 187 - 9 n + 18 i, FONT1 pen = top - 1 (pen(top, 18, FONT1))
    a.label('iw_draw')
    a.mov('R0', 'R6'); a.li('R1', 9); a.mul('R0', 'R1'); a.li('R7', 187 + pen(0, 18, FONT1)); a.sub('R7', 'R7', 'R0')
    a.mov('P3', 'FP'); a.add7('P3', -0x40); a.add7('P3', -4)
    a.label('iw_dl')
    a.cmp('R6', '==', 0); a.if_cc('iw_ret')
    a.ld32('R0', 'P3', 0); a.ld32('R1', 'FP', -0x34); a.mov('R2', 'R7'); a.li('R3', FONT1); a.call(text)
    a.add7('P3', 4); a.add7('R7', 18); a.add7('R6', -1)
    a.jump_s('iw_dl')
    a.label('iw_ret')
    a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ INFO draw (slot 0xfcd08), R0 = INFO widget
    a.label('info_draw')
    a.push(4, 3); a.link(0x30)       # buf FP-0x20..-1, FP-0x24 battery lit cells, FP-0x28 free ticks
    a.mov('P5', 'R0')
    a.ld32('R0', 'P5', 0x14); a.cmp('R0', '==', 0); a.if_far('id_stock', neg=True)
    a.ld32('R0', 'P5', 0x18); a.cmp('R0', '==', 0); a.if_far('id_stock', neg=True)
    a.li('R0', 0)
    for off in infopatch.CHILD_VISIBLE:
        a.stb('P5', off, 'R0')
    a.li('P2', CANVAS); a.ld32('R0', 'P2', 0)
    a.mov('R1', 'P5'); a.add7('R1', 0x14); a.li('R2', BLACK)
    a.call(FILL_RECT)
    rr(4, 4, 154, 120, 'rt10', CARD)
    rr(162, 4, 154, 120, 'rt10', CARD)
    for j in range(3):
        rr(4 + j * 104, 128, 100, 108, 'rt10', CARD)
    label('s_batt', 14, 8, 20, SUB)
    label('s_shots', 172, 8, 20, SUB)
    for j, lab in enumerate(('s_sd', 's_shutter', 's_lens')):
        label(lab, 14 + j * 104, 134, 20, SUB)

    # ---- battery %, clamped to 0..100 (R7)
    if test:
        a.li('R7', int(test[0]))
    else:
        a.ld32('R7', 'P5', infopatch.BATT_VALUE)
    a.cmp('R7', '<', 0); a.if_cc('ib_lo', neg=True)
    a.li('R7', 0)
    a.label('ib_lo')
    a.li('R0', 100); a.cmp('R0', '<', 'R7'); a.if_cc('ib_hi', neg=True)
    a.mov('R7', 'R0')
    a.label('ib_hi')
    a.mov('R0', 'FP'); a.add7('R0', -0x20); a.li('R1', L0['s_fmt_d']); a.mov('R2', 'R7')
    a.call(infopatch.SPRINTF)
    a.li('R4', WHITE)
    a.mov('R0', 'FP'); a.add7('R0', -0x20); a.li('R1', 14); a.li('R2', 40); a.li('R3', 3)
    a.call('dotnum')
    a.mov('R1', 'R0'); a.add7('R1', 2)
    a.li('R4', WHITE); a.li('R0', L0['s_pct']); a.li('R2', pen(62, 20, FONT1)); a.li('R3', FONT1); a.call(text)
    # 10 cells, lit = % / 10 on the left; lit cells red below 20 %
    a.mov('R0', 'R7'); a.li('R1', 10); a.call(UDIV); a.st32('FP', -0x24, 'R0')
    a.li('R6', WHITE)
    a.li('R0', 20); a.cmp('R7', '<', 'R0'); a.if_cc('ib_white', neg=True)
    a.li('R6', RED)
    a.label('ib_white')
    for k in range(10):
        a.li('R4', DIMBAR)
        a.ld32('R0', 'FP', -0x24); a.li('R1', k); a.cmp('R1', '<', 'R0'); a.if_cc(f'ib_c{k}', neg=True)
        a.mov('R4', 'R6')
        a.label(f'ib_c{k}')
        a.li('R0', 14 + k * 13); a.li('R1', 100); a.li('R2', 10); a.li('R3', 12); a.la('P0', 'rt2'); a.call('rr')
    a.ld32('R0', 'FP', -0x24); a.li('R1', 13); a.mul('R0', 'R1'); a.add7('R0', 12)
    a.li('R1', 96); a.li('R2', 2); a.li('R3', 20); a.li('R4', RED); a.call(fillr)

    # ---- remaining shots: the stock spinner text ("%d" or "---"); pitch 3 while it fits the card, else 2
    if test:
        a.la('P3', 'it_shots')
    else:
        a.mov('P3', 'P5'); a.li('R0', infopatch.SHOTS_TEXT); a.mov('P0', 'R0'); a.add('P3', 'P3', 'P0')
    a.mov('R0', 'P3'); a.li('R1', FONT1); a.call('tw')
    a.li('R3', 3); a.li('R2', 40)
    a.li('R1', 41); a.cmp('R0', '<=', 'R1'); a.if_cc('is_p3')
    a.li('R3', 2); a.li('R2', 53)
    a.label('is_p3')
    a.li('R4', WHITE); a.mov('R0', 'P3'); a.li('R1', 172)
    a.call('dotnum')
    a.mov('R1', 'R0'); a.add7('R1', 2)
    a.li('R4', WHITE); a.li('R0', L0['s_zhang']); a.li('R2', pen(62, 20, FONT1)); a.li('R3', FONT1); a.call(text)
    # card free / total as 57 ticks: free on the left (white), used on the right (dim), red cursor between
    if test:
        a.li('R5', int(test[1])); a.li('R6', int(test[2]))
    else:
        a.ld32('R5', 'P5', infopatch.FREE_MB); a.ld32('R6', 'P5', INFO_TOTAL)
    a.li('R0', 0)
    a.cmp('R6', '<=', 0); a.if_cc('it_have')
    a.mov('R0', 'R5'); a.li('R1', TICKS); a.mul('R0', 'R1'); a.mov('R1', 'R6'); a.call(UDIV)
    a.li('R1', TICKS); a.cmp('R1', '<u', 'R0'); a.if_cc('it_have', neg=True)
    a.mov('R0', 'R1')
    a.label('it_have')
    a.st32('FP', -0x28, 'R0')
    a.li('R7', 0)
    a.label('it_tick')
    a.li('R4', DIMBAR); a.ld32('R0', 'FP', -0x28); a.cmp('R7', '<', 'R0'); a.if_cc('it_dim', neg=True)
    a.li('R4', WHITE)
    a.label('it_dim')
    a.mov('R0', 'R7'); a.shl('R0', 1); a.li('R1', 172); a.add('R0', 'R0', 'R1')
    a.li('R1', 102); a.li('R2', 1); a.li('R3', 10); a.call(fillr)
    a.add7('R7', 1); a.li('R0', TICKS); a.cmp('R7', '<', 'R0'); a.if_cc('it_tick')
    a.ld32('R0', 'FP', -0x28); a.shl('R0', 1); a.li('R1', 171); a.add('R0', 'R0', 'R1')
    a.li('R1', 96); a.li('R2', 2); a.li('R3', 20); a.li('R4', RED); a.call(fillr)

    # ---- the three small cards: SD free MB, shutter speed, lens (stock strings)
    # free space in GB, rounded down: one decimal below 10 GB ("3.9 GB"), whole GB from 10 GB on ("29 GB")
    a.li('R0', 10240); a.cmp('R5', '<', 'R0'); a.if_cc('isd_dec')
    a.mov('R0', 'R5'); a.li('R1', 1024); a.call(UDIV); a.mov('R2', 'R0'); a.la('R1', 's_fmt_gb'); a.jump_s('isd_fmt')
    a.label('isd_dec')
    a.mov('R0', 'R5'); a.li('R1', 10); a.mul('R0', 'R1'); a.li('R1', 1024); a.call(UDIV); a.mov('R7', 'R0')   # tenths
    a.li('R1', 10); a.call(UDIV); a.mov('R6', 'R0')                                                         # whole GB
    a.li('R1', 10); a.mul('R0', 'R1'); a.sub('R0', 'R7', 'R0'); a.st32('SP', 0xc, 'R0')                     # tenth digit
    a.mov('R2', 'R6'); a.la('R1', 's_fmt_gb1')
    a.label('isd_fmt')
    a.mov('R0', 'FP'); a.add7('R0', -0x20)
    a.call(infopatch.SPRINTF)
    a.li('R4', WHITE); a.mov('R0', 'FP'); a.add7('R0', -0x20); a.li('R1', 14); a.li('R2', 82); a.call('ifit')
    a.li('R4', WHITE)
    a.mov('P0', 'P5'); a.li('R0', infopatch.SHUTTER_TEXT); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.mov('R0', 'P0')
    a.li('R1', 118); a.li('R2', 82); a.call('ifit')
    a.li('R4', WHITE)
    if test and len(test) > 4:
        a.la('R0', 'it_lens')
    else:
        a.mov('P0', 'P5'); a.li('R0', infopatch.LENS_TEXT); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.mov('R0', 'P0')
    a.li('R1', 222); a.li('R2', 82); a.call('iwrap')

    a.li('R0', 0)
    a.st32('P5', 0x40, 'R0')          # paint state clean, as widget_default_draw does
    a.unlink(); a.pop(4, 3); a.rts()

    a.label('id_stock')
    a.mov('R0', 'P5')
    a.unlink(); a.pop(4, 3)
    a.jump_l(INFO_STOCK)

    a.align(2)
    a.label('dot_digits')
    for ch in '0123456789-':
        adv, rows = DOT_DIGITS[ch]
        a.data(bytes((adv, 0)) + b''.join(struct.pack('<H', r) for r in rows))
    for name, t in (('rt10', RT10), ('rt2', RT2)):
        a.label(name); a.data(bytes([len(t)] + t))
    a.label('s_fmt_gb'); a.data(b'%d GB\0')
    a.label('s_fmt_gb1'); a.data(b'%d.%d GB\0')
    if test:
        a.label('it_shots'); a.data(test[3].encode() + b'\0')
        if len(test) > 4:
            a.label('it_lens'); a.data(test[4].encode() + b'\0')
    a.align(4)


# ---- step 6 = step 5 + playback top bar (方案 B) + delete menu (方案 A), docs/play-designs.png -------
# Two thin wrappers sit in front of the step-4 header / framed-text draws (whose code stays byte-identical);
# anything that is not the playback screen or the delete menu goes straight on to them.
VT_PLAY, VT_DEL = 0xfcd3c, 0xfc9cc          # playback screen; delete menu (title label +0x48, 2 framed options)
STOCK_DEL_ERASE = 0x47ac8                   # fills the menu rect grey 0x9b9b9b
SLOTS6 = [(sl, st, {'hb_draw': 'hb6_draw', 'fl_draw': 'fl6_draw'}.get(lab, lab), what) for sl, st, lab, what in SLOTS4] + [
    (0xfc9e0, STOCK_DEL_ERASE, 'db_erase', '回放删除菜单背景'),
]
PLAY_ICON = [(1, 1), (1, 3), (1, 5), (1, 7), (1, 9), (1, 7), (1, 5), (1, 3), (1, 1)]   # rows 1..9 of the 11 x 11 ▶: (start, length)


def build_play6(a, L0):
    fillr = L0['fillr']

    def ret(val=0):
        a.li('R0', val); a.unlink(); a.pop(4, 3); a.rts()

    def rect4():
        a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c); a.ld32('R0', 'P5', 0x20); a.st32('FP', -4, 'R0')

    # ================================================================ header bar (slot 0xfce40)
    # playback screen (style 1): solid card-colour bar, red ▶, the stock labels draw themselves on it
    # (white; page counter grey, 8 px from the edge; first text moved right of the icon)
    a.label('hb6_draw')
    a.mov('P2', 'R0')
    a.ld32('R1', 'P2', 0x368); a.cmp('R1', '==', 1); a.if_far('hb_draw', neg=True)
    a.ld32('P1', 'P2', 0x3c); a.cmp('P1', '==', 0); a.if_far('hb_draw')
    a.ld32('R1', 'P1', 0); a.li('R2', VT_PLAY); a.cmp('R1', '==', 'R2'); a.if_far('hb_draw', neg=True)
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0'); rect4()
    a.li('R4', CARD)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.sub('R2', 'R7', 'R5'); a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6'); a.call(fillr)
    a.li('R4', RED)
    for r, (x, n) in enumerate(PLAY_ICON):
        a.mov('R0', 'R5'); a.add7('R0', 8 + x); a.mov('R1', 'R6'); a.add7('R1', 8 + r); a.li('R2', n); a.li('R3', 1); a.call(fillr)
    for off, fg in ((0x48, None), (0x110, WHITE), (0x1d8, WHITE), (0x2a0, SUB)):
        a.li('P2', off); a.add('P2', 'P2', 'P5')
        a.li('R0', CARD); a.st32('P2', 0xb8, 'R0')
        if fg is not None:
            a.li('R0', fg); a.st32('P2', 0xac, 'R0')
    a.li('P2', 0x110); a.add('P2', 'P2', 'P5'); a.mov('R0', 'R5'); a.add7('R0', 26); a.st32('P2', 0x24, 'R0')
    a.li('P2', 0x2a0); a.add('P2', 'P2', 'P5'); a.mov('R0', 'R7'); a.add7('R0', -8); a.st32('P2', 0x2c, 'R0')
    ret()

    # ------------------------------------------------ db_wide(R0 delete menu) -> R0 = 1 when its title is wider than
    # 57 px (German, Italian, Russian): tighter layout, title 5 px further left, options 8 px further right
    a.label('db_wide')
    a.link(0xc)
    a.add7('R0', 0x24); a.add7('R0', 0x24); a.call('labtext')
    a.li('R1', FONT1); a.call('tw')
    a.mov('R1', 'R0'); a.li('R2', 57); a.li('R0', 0); a.cmp('R1', '<=', 'R2'); a.if_cc('dw_ret')
    a.li('R0', 1)
    a.label('dw_ret')
    a.unlink(); a.rts()

    # ================================================================ delete menu background (slot 0xfc9e0)
    # rounded panel in the stock rect (corners keep the photo), title drawn here in grey
    a.label('db_erase')
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0'); rect4()
    a.li('R4', OUTLINE)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.sub('R2', 'R7', 'R5'); a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6')
    a.la('P0', 'rt7'); a.call('rr')
    a.li('R4', CARD)
    a.mov('R0', 'R5'); a.add7('R0', 1); a.mov('R1', 'R6'); a.add7('R1', 1); a.sub('R2', 'R7', 'R5'); a.add7('R2', -2)
    a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6'); a.add7('R3', -2)
    a.la('P0', 'rt6'); a.call('rr')
    a.mov('R0', 'P5'); a.add7('R0', 0x24); a.add7('R0', 0x24); a.call(IS_VIS); a.cmp('R0', '==', 0); a.if_far('db_ret')
    a.mov('R0', 'P5'); a.call('db_wide')
    a.add7('R5', 10); a.cmp('R0', '==', 0); a.if_cc('db_tx')
    a.add7('R5', -5)
    a.label('db_tx')
    a.mov('R0', 'P5'); a.add7('R0', 0x24); a.add7('R0', 0x24); a.call('labtext')
    a.li('R4', SUB)
    a.mov('R1', 'R5'); a.mov('R2', 'R6'); a.ld32('R3', 'FP', -4)
    a.mov('P2', 'R7'); a.li('P0', FONT1); a.li('P1', 7); a.call('vtx')
    a.mov('P2', 'P5'); a.add7('P2', 0x24); a.add7('P2', 0x24); a.ld32('R0', 'P2', 0x24); a.st32('P2', 0x2c, 'R0')   # the label itself draws nothing
    a.label('db_ret')
    ret()

    # ================================================================ framed text (slot 0xfd008)
    # options of the delete menu: current = stock frame colour 0xff00 -> row card + red bar, white text
    a.label('fl6_draw')
    a.mov('P2', 'R0')
    a.ld32('P1', 'P2', 0x3c); a.cmp('P1', '==', 0); a.if_far('fl_draw')
    a.ld32('R1', 'P1', 0); a.li('R2', VT_DEL); a.cmp('R1', '==', 'R2'); a.if_far('fl_draw', neg=True)
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0'); rect4()
    a.add7('R7', -4)                                        # R5 row x, R7 row right edge, FP-8 text x
    a.ld32('R0', 'P5', 0x3c); a.call('db_wide')
    a.mov('R1', 'R5'); a.add7('R1', 6); a.add7('R5', -4)
    a.cmp('R0', '==', 0); a.if_cc('fd6_n')
    a.add7('R1', 4); a.add7('R5', 8); a.add7('R7', 1)
    a.label('fd6_n')
    a.st32('FP', -8, 'R1')
    a.li('R4', CARD)
    a.ld32('R0', 'P5', 0xb0); a.li('R1', RED_STOCK); a.cmp('R0', '==', 'R1'); a.if_cc('fd6_c', neg=True)
    a.li('R4', ROW)
    a.label('fd6_c')
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.sub('R2', 'R7', 'R5'); a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6')
    a.la('P0', 'rt4'); a.call('rr')
    a.ld32('R0', 'P5', 0xb0); a.li('R1', RED_STOCK); a.cmp('R0', '==', 'R1'); a.if_cc('fd6_text', neg=True)
    a.li('R4', RED)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.add7('R1', 5); a.li('R2', 3); a.li('R3', 16); a.call(fillr)
    a.label('fd6_text')
    a.mov('R0', 'P5'); a.call('labtext')
    a.li('R4', SUB)
    a.ld32('R1', 'P5', 0xb0); a.li('R2', RED_STOCK); a.cmp('R1', '==', 'R2'); a.if_cc('fd6_w', neg=True)
    a.li('R4', WHITE)
    a.label('fd6_w')
    a.ld32('R1', 'FP', -8); a.mov('R2', 'R6'); a.ld32('R3', 'FP', -4)
    a.ld32('P2', 'P5', 0x1c); a.li('P0', FONT1); a.li('P1', 7); a.call('vtx')
    ret()
    a.align(4)


STEP_NAME = {1: 'G2 菜单第 1 步（MENU / SET 卡片外观）',
             2: 'G2 菜单第 2 步（MENU / SET 每页 6 张卡片、左右键、页码小点）',
             3: 'G2 菜单第 1 步外观 + 主菜单弹出小菜单（方案 C：2–3 项行内切换，多项圆角面板）+ SET 白平衡图标',
             4: 'G2 菜单第 1 步外观 + 主菜单弹出小菜单（方案 C）+ SET 白平衡图标 + 子页面 / ISO 网格 / 日期时间 / 确认框（方案 1）',
             5: 'G2 菜单第 1 步外观 + 主菜单弹出小菜单（方案 C）+ SET 白平衡图标 + 子页面 / ISO 网格 / 日期时间 / 确认框（方案 1）+ INFO 页 G2 卡片（点阵数字）',
             6: 'G2 菜单第 1 步外观 + 主菜单弹出小菜单（方案 C）+ SET 白平衡图标 + 子页面 / ISO 网格 / 日期时间 / 确认框（方案 1）+ INFO 页 G2 卡片（点阵数字）+ 回放顶栏 / 删除菜单'}


def patches(img, step=2):
    """-> (asm, org, all patches, instruction count, number of patches that are the m9-plus base)"""
    a0, out, n0 = infopatch.patches(img)
    nbase = len(out)
    L0 = a0.labels
    org = infopatch.ORG + len(a0.assemble())
    org += (-org) % 4
    a = build(img, org, L0, step)
    code = a.assemble(); n = a.verify()
    end = org + len(code)
    assert end <= GAP_END, f'code too large: ends {end:#x}'
    assert img[org - BASE:end - BASE] == bytes(len(code)), 'target range is not all zero'
    out.append({"file": "BF547", "addr": hex(org), "orig": bytes(len(code)).hex(), "new": code.hex(),
                "note": f"新代码：{STEP_NAME[step]}，{len(code)} 字节，接在 m9-plus 代码后面"})
    for site, target, lab, what in (CALLS4 if step >= 4 else []):
        old, new = Asm(site), Asm(site)
        old.call(target); new.call(a.labels[lab])
        ob, nb = old.assemble(), new.assemble()
        assert img[site - BASE:site - BASE + 4] == ob, f'{site:#x} is not CALL {target:#x}'
        out.append({"file": "BF547", "addr": hex(site), "orig": ob.hex(), "new": nb.hex(),
                    "note": f"{what}：CALL {target:#x} → 新代码（改回即原厂）"})
    for slot, stock, lab, what in {1: SLOTS, 2: SLOTS2, 3: SLOTS3, 4: SLOTS4, 5: SLOTS4, 6: SLOTS6}[step]:
        cur = struct.unpack_from('<I', img, slot - BASE)[0]
        assert cur == stock, f'{slot:#x} holds {cur:#x}, expected {stock:#x}'
        out.append({"file": "BF547", "addr": hex(slot), "orig": struct.pack('<I', stock).hex(),
                    "new": struct.pack('<I', a.labels[lab]).hex(), "note": f"{what}方法槽 → 新代码（改回 {stock:#x} 即原厂）"})
    if step >= 5:
        # INFO draw slot: m9-plus base (方案 24 draw) -> step-5 draw; orig stays the stock 0x4f254
        info = [p for p in out[:nbase] if p['addr'] == hex(INFO_SLOT)]
        assert len(info) == 1 and info[0]['orig'] == struct.pack('<I', INFO_STOCK).hex()
        info[0]['new'] = struct.pack('<I', a.labels['info_draw']).hex()
        info[0]['note'] = f"INFO 方法表绘制槽 → G2 卡片 INFO（改回 {INFO_STOCK:#x} 即原厂）"
    assert img[POP_RED_SITE - BASE:POP_RED_SITE - BASE + 4] == POP_RED_OLD
    out.append({"file": "BF547", "addr": hex(POP_RED_SITE), "orig": POP_RED_OLD.hex(), "new": POP_RED_NEW.hex(),
                "note": "选项弹窗红框：R2 = 0xff00 → 0xe200（徕卡红）"})
    return a, org, out, n0 + n, nbase


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bf547')
    ap.add_argument('--step', type=int, default=2, choices=(1, 2, 3, 4, 5, 6))
    ap.add_argument('--mod', help='existing m9-plus mod.json to extend')
    ap.add_argument('--out', help='write the extended mod json here')
    args = ap.parse_args()
    img = open(args.bf547, 'rb').read()
    a, org, out, n, nbase = patches(img, args.step)
    print(f'{n} instructions verified with objdump; menu code {org:#x}..{org + len(a.code):#x} ({len(a.code)} bytes), '
          f'{GAP_END - org - len(a.code)} bytes of the gap left')
    for slot, stock, lab, what in {1: SLOTS, 2: SLOTS2, 3: SLOTS3, 4: SLOTS4, 5: SLOTS4, 6: SLOTS6}[args.step]:
        print(f'  {lab:12s} {a.labels[lab]:#x}')
    if args.mod:
        mod = json.load(open(args.mod))
        assert [(p['addr'], p['new']) for p in mod['patches']] == [(p['addr'], p['new']) for p in infopatch.patches(img)[1]], \
            'mod.json patches differ from what infopatch builds now'
        mod['name'] = mod['name'] + '；' + STEP_NAME[args.step]
        mod['patches'] = out
        json.dump(mod, open(args.out, 'w'), ensure_ascii=False, indent=1)
        print('wrote', args.out)
