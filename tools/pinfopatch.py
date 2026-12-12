#!/usr/bin/env python3
"""Playback INFO page (回放时按 INFO 的信息页) in the G2 look, 方案 B (docs/pinfo-designs.png):
histogram card, photo card, and two text cards「曝光 · 文件」and「拍摄」on black; top bar as the
playback page (step 6). Only drawing and positions change; every text is still made by the stock
formatters (pinfo_update 0x4e8b8) and every key still goes to the stock handlers.

The page (class vtable 0xfcca4, built by pinfo_screen_init 0x4eb80, lives in the playback screen at
+0x1b3c4) has: header bar +0x48, histogram +0xac0 (vtable 0xfca8c, shared with the playback view),
image view +0x3508, and nine text labels:
    +0x480 exposure mode   +0x9f8 focal length (hidden without lens data)   +0x548 EV (+ bracketing)
    +0x610 resolution      +0x6d8 file format     +0x7a0 white balance
    +0x868 user profile    +0x930 file name       +0x3b8 date and time

Changed (each one word or one CALL; put the stock value back = stock):
- vtable 0xfccb4 layout  0x4ed88 -> pi_layout: stock layout, then pi_flow.
- vtable 0xfccb8 erase   0x4e694 -> pi_erase: black, four rounded cards, captions, red marks
  (stock: one light grey 0x9b9b9b fill).
- vtable 0xfccbc draw    0x4ecd8 -> pi_draw: the stock first step (0x57618), then the small resolution
  icon left of the resolution text (stock: white frame round the photo + big resolution icon).
- 0x4eab8 / 0x4eade / 0x4eb6c CALL pinfo_update -> pu_wrap: the same call, then pi_flow.
- vtable 0xfcaa4 histogram draw 0x4cc6c -> ph_draw: for the histogram of this page only, a solid dark
  background and no white frame, then the stock bars; every other histogram goes to the stock method.
- header bar draw slot 0xfce40 (step 6 hb6_draw) -> ph_head: this page's header in the playback-bar
  look; every other header goes on to hb6_draw.

pi_flow places the labels by their real text width: exposure mode, focal length and EV share a row when
they fit, resolution and file format too, everything else has its own row. Rows are 24 px, fewer when
long texts (bracketing, "DNG & JPG basic", 12-hour clock) need more rows, so the cards always fit.

Code: spare region 0xd3676-0xd3e14 (eCos counter methods, unused; tools/deadcode.py).
"""
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import infopatch
import menupatch
from infopatch import rgb, CANVAS, FONT1

REGION = (0xd3676, 0xd3e14)

VT_PI, VT_HIST = 0xfcca4, 0xfca8c
SLOT_LAYOUT, SLOT_ERASE, SLOT_DRAW = VT_PI + 0x10, VT_PI + 0x14, VT_PI + 0x18
SLOT_HIST_DRAW = VT_HIST + 0x18
SLOT_HEAD_DRAW = 0xfce40
STOCK_LAYOUT, STOCK_ERASE, STOCK_DRAW, STOCK_HIST_DRAW = 0x4ed88, 0x4e694, 0x4ecd8, 0x4cc6c
PINFO_UPDATE, UPDATE_SITES = 0x4e8b8, (0x4eab8, 0x4eade, 0x4eb6c)
DRAW_RESET = 0x57618            # first step of every stock draw method (redraw state)
WIDGET_MOVE, IS_VISIBLE = 0x57998, 0x57800
HIST_COMPUTE, HIST_LUMA, HIST_RGB = 0x4c1f8, 0x4cc10, 0x4ca9c
SETTINGS_PTR = 0xe2fc8          # histogram display mode: [[0xe2fc8] + 0xac * [+0x488] + 0x40] == 1 -> RGB

L_MODE, L_FOCAL, L_EV, L_RES, L_FMT, L_WB, L_USER, L_FILE, L_DATE = (
    0x480, 0x9f8, 0x548, 0x610, 0x6d8, 0x7a0, 0x868, 0x930, 0x3b8)
HIST, VIEW, HEAD = 0xac0, 0x3508, 0x48

BLACK, CARD, SUB, WHITE, RED = rgb('#000000'), rgb('#1c1c1f'), rgb('#8e8e94'), rgb('#ffffff'), rgb('#e20613')
HISTBG = rgb('#0e0e10')
CORNER = [5, 3, 2, 1, 1]        # radius 8, as the menu cards

# geometry (screen pixels)
HC = (4, 30, 140, 104)          # histogram card
PC = (4, 138, 140, 98)          # photo card
HIST_R = (10, 50, 138, 128)     # histogram widget rect
VIEW_R = (10, 144, 138, 230)    # image view rect
RX, RW = 148, 168               # right cards
TX, TMAX, GAP, ICON_W = 156, 312, 14, 20
TOP, BOTTOM, CARD_GAP = 30, 236, 4
CAP_H, PAD_B = 24, 4            # caption zone at the top of a text card, padding under the last row
CAP1, CAP2, CAP0 = '曝光 · 文件', '拍摄', '直方图'

# rows: (label, joins the previous row when it fits, has the resolution icon)
CARD1 = [(L_MODE, False, False), (L_FOCAL, True, False), (L_EV, True, False),
         (L_RES, False, True), (L_FMT, True, False), (L_WB, False, False)]
CARD2 = [(L_USER, False, False), (L_FILE, False, False), (L_DATE, False, False)]


def pen(top, h):
    return menupatch.pen(top, h, FONT1)


def helpers(img):
    """labels of the shared helpers in the step-13 code (fillr/text from the INFO code, tw/labtext/
    hb6_draw from the menu code), checked against the firmware the patches go on"""
    a0 = infopatch.build(img); a0.assemble()
    menupatch.SET_POPUP_C = True
    a6 = menupatch.patches(img, 6)[0]; a6.assemble()
    return a0.labels, a6.labels


def build(img):
    L0, L6 = helpers(img)
    fillr, text, tw, labtext, hb6 = L0['fillr'], L0['text'], L6['tw'], L6['labtext'], L6['hb6_draw']
    a = Asm(REGION[0])

    def rr(x, y, w, h, col):
        a.li('R4', col); a.li('R0', x); a.li('R1', y); a.li('R2', w); a.li('R3', h); a.la('P0', 'corner')
        a.call('rr8')

    def fill(x, y, w, h, col):
        a.li('R4', col); a.li('R0', x); a.li('R1', y); a.li('R2', w); a.li('R3', h); a.call(fillr)

    def caption(lab, x, top):
        a.li('R4', SUB); a.la('R0', lab); a.li('R1', x); a.li('R2', pen(top, 18)); a.li('R3', FONT1)
        a.call(text)

    def widget(reg, off):
        """reg (P) = page (P5) + off"""
        a.li(reg, off); a.add(reg, reg, 'P5')

    def move(off, r):
        """move child off of the page in P5 to rect r = (x0, y0, x1, y1)"""
        a.li('R0', r[2]); a.st32('SP', 0xc, 'R0'); a.li('R0', r[3]); a.st32('SP', 0x10, 'R0')
        a.li('R0', off); a.mov('R1', 'P5'); a.add('R0', 'R0', 'R1')
        a.li('R1', r[0]); a.li('R2', r[1]); a.call(WIDGET_MOVE)

    # ================================================================ pi_layout (slot 0xfccb4)
    a.label('pi_layout')
    a.push(7, 5); a.link(0x10)
    a.mov('P5', 'R0'); a.call(STOCK_LAYOUT); a.mov('R7', 'R0')
    a.mov('R0', 'P5'); a.call('pi_flow')
    a.mov('R0', 'R7')
    a.unlink(); a.pop(7, 5); a.rts()

    # ================================================================ pu_wrap (the three CALL pinfo_update)
    a.label('pu_wrap')
    a.push(7, 5); a.link(0x10)
    a.mov('P5', 'R0'); a.call(PINFO_UPDATE); a.mov('R7', 'R0')
    a.mov('R0', 'P5'); a.call('pi_flow')
    a.mov('R0', 'R7')
    a.unlink(); a.pop(7, 5); a.rts()

    # ================================================================ pi_flow(R0 page)
    # FP-4 x, FP-8 row y, FP-0xc rows of card 1, FP-0x10 pass (0 count, 1 place), FP-0x14 row height,
    # FP-0x18 1 once the current card has a row, FP-0x1c rows of card 1 (FP-0xc counts both cards)
    a.label('pi_flow')
    a.push(4, 3); a.link(0x30)
    a.mov('P5', 'R0')
    # colours of the nine labels: white on the card colour
    a.la('P3', 'lab_tab')
    a.label('pf_col')
    a.ldw('R0', 'P3', 0); a.cmp('R0', '==', 0); a.if_cc('pf_cold')
    a.mov('P2', 'R0'); a.add('P2', 'P2', 'P5')
    a.li('R0', WHITE); a.st32('P2', 0xac, 'R0')
    a.li('R0', CARD); a.st32('P2', 0xb0, 'R0'); a.st32('P2', 0xb8, 'R0')
    a.add7('P3', 4); a.jump_s('pf_col')
    a.label('pf_cold')
    move(HIST, HIST_R)
    move(VIEW, VIEW_R)
    # pass 0: count the rows of card 1; pass 1: place
    a.li('R0', 0); a.st32('FP', -0x10, 'R0'); a.li('R0', 24); a.st32('FP', -0x14, 'R0')
    a.label('pf_pass')
    a.li('R0', TX); a.st32('FP', -4, 'R0')
    a.li('R0', TOP + CAP_H); a.st32('FP', -8, 'R0')
    a.li('R0', 0); a.st32('FP', -0xc, 'R0')
    a.li('R0', 0); a.st32('FP', -0x18, 'R0')          # 1 once the card has a row
    a.la('P3', 'lab_tab')
    a.label('pf_loop')
    a.ldw('R0', 'P3', 0); a.cmp('R0', '==', 0); a.if_far('pf_end')
    a.ldw('R1', 'P3', 2); a.btst('R1', 2); a.if_cc('pf_call', neg=True)
    # card 2 starts under card 1; FP-0x1c = rows of card 1
    a.ld32('R0', 'FP', -0xc); a.st32('FP', -0x1c, 'R0')
    a.ld32('R0', 'FP', -8); a.ld32('R1', 'FP', -0x14); a.add('R0', 'R0', 'R1')
    a.add7('R0', PAD_B + CARD_GAP + CAP_H); a.st32('FP', -8, 'R0')
    a.li('R0', TX); a.st32('FP', -4, 'R0')
    a.li('R0', 0); a.st32('FP', -0x18, 'R0')
    a.ldw('R0', 'P3', 0); a.ldw('R1', 'P3', 2)
    a.label('pf_call')
    a.call('pf_item')
    a.add7('P3', 4); a.jump_s('pf_loop')
    a.label('pf_end')
    a.ld32('R0', 'FP', -0x10); a.cmp('R0', '==', 0); a.if_far('pf_done', neg=True)
    # row height: 24, less while the cards do not fit: 2 * (CAP_H + PAD_B) + CARD_GAP + rows * h <= height
    a.ld32('R2', 'FP', -0x1c); a.add7('R2', len(CARD2))           # all rows
    a.li('R1', 24)
    a.label('pf_h')
    a.mov('R0', 'R2'); a.mul('R0', 'R1'); a.add7('R0', 2 * (CAP_H + PAD_B) + CARD_GAP)
    a.li('R3', BOTTOM - TOP); a.cmp('R0', '<=', 'R3'); a.if_cc('pf_hok')
    a.add7('R1', -1); a.jump_s('pf_h')
    a.label('pf_hok')
    a.st32('FP', -0x14, 'R1')
    # card heights for pi_erase
    a.ld32('R0', 'FP', -0x1c); a.mul('R0', 'R1'); a.add7('R0', CAP_H + PAD_B)
    a.la('P2', 'card1_h'); a.st32('P2', 0, 'R0')
    a.li('R0', len(CARD2)); a.mul('R0', 'R1'); a.add7('R0', CAP_H + PAD_B)
    a.la('P2', 'card2_h'); a.st32('P2', 0, 'R0')
    a.li('R0', 1); a.st32('FP', -0x10, 'R0'); a.jump_l('pf_pass')
    a.label('pf_done')
    a.unlink(); a.pop(4, 3); a.rts()

    # ---- pf_item(R0 label offset, R1 flags: 1 join, 2 icon); uses the frame of pi_flow (through P3) and the page P5
    # hidden labels (focal length without lens data) take no place
    a.label('pf_item')
    a.push(4, 3); a.mov('P3', 'FP'); a.link(0x14)      # P3 = frame of pi_flow
    a.mov('P4', 'R0'); a.add('P4', 'P4', 'P5'); a.mov('R6', 'R1')
    a.mov('R0', 'P4'); a.call(IS_VISIBLE); a.li('R1', 0xff); a.and_('R0', 'R0', 'R1')
    a.cmp('R0', '==', 0); a.if_far('pi_ret')
    a.mov('R0', 'P4'); a.call(labtext); a.li('R1', FONT1); a.call(tw); a.mov('R5', 'R0')      # text width
    a.mov('R4', 'R5'); a.btst('R6', 1); a.if_cc('pi_noic', neg=True); a.add7('R4', ICON_W)
    a.label('pi_noic')                                  # R4 = width with the icon
    a.ld32('R0', 'P3', -0x18); a.cmp('R0', '==', 0); a.if_cc('pi_new')
    a.btst('R6', 0); a.if_cc('pi_newrow', neg=True)
    a.ld32('R0', 'P3', -4); a.add7('R0', GAP); a.add('R1', 'R0', 'R4'); a.li('R2', TMAX)
    a.cmp('R1', '<=', 'R2'); a.if_cc('pi_put')
    a.label('pi_newrow')
    a.ld32('R0', 'P3', -8); a.ld32('R1', 'P3', -0x14); a.add('R0', 'R0', 'R1'); a.st32('P3', -8, 'R0')
    a.label('pi_new')
    a.li('R0', 1); a.st32('P3', -0x18, 'R0')
    a.ld32('R0', 'P3', -0xc); a.add7('R0', 1); a.st32('P3', -0xc, 'R0')
    # first item of a row: at TX, or further left when wider than the card (x = 316 - width, >= 150)
    a.li('R0', TX); a.add('R1', 'R0', 'R4'); a.li('R2', 316); a.cmp('R1', '<=', 'R2'); a.if_cc('pi_put')
    a.sub('R0', 'R2', 'R4'); a.li('R1', 150); a.cmp('R0', '<', 'R1'); a.if_cc('pi_put', neg=True); a.mov('R0', 'R1')
    a.label('pi_put')                                   # R0 = x of the item (icon first)
    a.add('R1', 'R0', 'R4'); a.st32('P3', -4, 'R1')
    a.ld32('R1', 'P3', -0x10); a.cmp('R1', '==', 0); a.if_cc('pi_ret')
    a.btst('R6', 1); a.if_cc('pi_noic2', neg=True); a.add7('R0', ICON_W)
    a.label('pi_noic2')
    # rect: x .. x + width + 4, row y .. row y + row height
    a.mov('R1', 'R0'); a.add('R0', 'R0', 'R5'); a.add7('R0', 4); a.st32('SP', 0xc, 'R0')
    a.ld32('R2', 'P3', -8); a.ld32('R0', 'P3', -0x14); a.add('R0', 'R0', 'R2'); a.st32('SP', 0x10, 'R0')
    a.mov('R0', 'P4'); a.call(WIDGET_MOVE)
    a.label('pi_ret')
    a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ pi_erase (slot 0xfccb8)
    a.label('pi_erase')
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0')
    a.ld32('R0', 'P5', 0x24); a.ld32('R1', 'P5', 0x28)
    a.ld32('R2', 'P5', 0x2c); a.sub('R2', 'R2', 'R0'); a.ld32('R3', 'P5', 0x30); a.sub('R3', 'R3', 'R1')
    a.li('R4', BLACK); a.call(fillr)
    rr(*HC, CARD); rr(*PC, CARD)
    caption('s_cap0', 12, HC[1] + 2)
    fill(VIEW_R[0], VIEW_R[1], VIEW_R[2] - VIEW_R[0], VIEW_R[3] - VIEW_R[1], BLACK)
    # text cards from the heights pi_flow found
    a.la('P2', 'card1_h'); a.ld32('R3', 'P2', 0); a.li('R4', CARD); a.li('R0', RX); a.li('R1', TOP); a.li('R2', RW)
    a.la('P0', 'corner'); a.call('rr8')
    a.la('P2', 'card1_h'); a.ld32('R1', 'P2', 0); a.add7('R1', TOP + CARD_GAP)
    a.la('P2', 'card2_h'); a.ld32('R3', 'P2', 0); a.li('R4', CARD); a.li('R0', RX); a.li('R2', RW)
    a.la('P0', 'corner'); a.call('rr8')
    fill(RX, TOP + 5, 3, 14, RED)
    caption('s_cap1', TX, TOP + 2)
    a.la('P2', 'card1_h'); a.ld32('R7', 'P2', 0); a.add7('R7', TOP + CARD_GAP)       # card 2 top
    a.li('R4', RED); a.li('R0', RX); a.mov('R1', 'R7'); a.add7('R1', 5); a.li('R2', 3); a.li('R3', 14); a.call(fillr)
    a.li('R4', SUB); a.la('R0', 's_cap2'); a.li('R1', TX); a.mov('R2', 'R7'); a.add7('R2', pen(2, 18)); a.li('R3', FONT1)
    a.call(text)
    a.li('R0', 0)
    a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ pi_draw (slot 0xfccbc)
    a.label('pi_draw')
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0'); a.call(DRAW_RESET); a.mov('R7', 'R0')
    widget('P4', L_RES)
    a.mov('R0', 'P4'); a.call(IS_VISIBLE); a.li('R1', 0xff); a.and_('R0', 'R0', 'R1')
    a.cmp('R0', '==', 0); a.if_far('pd_ret')
    # icon: 16 x 11 frame with a 10 x 5 box, ICON_W left of the label, centred in its row
    a.ld32('R5', 'P4', 0x14); a.add7('R5', -ICON_W)
    a.ld32('R6', 'P4', 0x18); a.ld32('R0', 'P4', 0x20); a.sub('R0', 'R0', 'R6'); a.add7('R0', -11); a.asr('R0', 1)
    a.add('R6', 'R6', 'R0')
    for dx, dy, w, h, col in ((0, 0, 16, 11, WHITE), (1, 1, 14, 9, CARD), (3, 3, 10, 5, WHITE)):
        a.li('R4', col); a.mov('R0', 'R5'); a.add7('R0', dx); a.mov('R1', 'R6'); a.add7('R1', dy)
        a.li('R2', w); a.li('R3', h); a.call(fillr)
    a.label('pd_ret')
    a.mov('R0', 'R7')
    a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ ph_draw (histogram slot 0xfcaa4)
    a.label('ph_draw')
    a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0x3c)
    a.cmp('P2', '==', 0); a.if_far('ph_stock')
    a.ld32('R1', 'P2', 0); a.li('R2', VT_PI); a.cmp('R1', '==', 'R2'); a.if_far('ph_stock', neg=True)
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0')
    a.ld32('R0', 'P5', 0x24); a.ld32('R1', 'P5', 0x28)
    a.ld32('R2', 'P5', 0x2c); a.sub('R2', 'R2', 'R0'); a.ld32('R3', 'P5', 0x30); a.sub('R3', 'R3', 'R1')
    a.li('R4', HISTBG); a.call(fillr)
    a.mov('R0', 'P5'); a.call(HIST_COMPUTE)
    a.li('P2', SETTINGS_PTR); a.ld32('P2', 'P2', 0)
    a.ld32('R0', 'P2', 0x488); a.li('R1', 0xac); a.mul('R0', 'R1'); a.mov('P1', 'R0'); a.add('P2', 'P2', 'P1')
    a.ld32('R0', 'P2', 0x40); a.cmp('R0', '==', 1); a.if_cc('ph_rgb')
    a.mov('R0', 'P5'); a.call(HIST_LUMA); a.jump_s('ph_ret')
    a.label('ph_rgb')
    a.mov('R0', 'P5'); a.call(HIST_RGB)
    a.label('ph_ret')
    a.unlink(); a.pop(4, 3); a.rts()
    a.label('ph_stock')
    a.jump_l(STOCK_HIST_DRAW)

    # ================================================================ ph_head (header bar slot 0xfce40)
    # this page's header (parent vtable 0xfcca4): same look as hb6_draw gives the playback page
    a.label('ph_head')
    a.mov('P2', 'R0'); a.ld32('P1', 'P2', 0x3c)
    a.cmp('P1', '==', 0); a.if_far('hh_next')
    a.ld32('R1', 'P1', 0); a.li('R2', VT_PI); a.cmp('R1', '==', 'R2'); a.if_far('hh_next', neg=True)
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0')
    a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c)
    a.ld32('R3', 'P5', 0x20); a.sub('R3', 'R3', 'R6'); a.sub('R2', 'R7', 'R5')
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.li('R4', CARD); a.call(fillr)
    a.li('R4', RED)
    a.la('P3', 'play_tab'); a.mov('R7', 'R6'); a.add7('R7', 8)
    a.label('hh_icon')
    a.ldb('R2', 'P3', 1); a.cmp('R2', '==', 0); a.if_cc('hh_icond')
    a.ldb('R0', 'P3', 0); a.add('R0', 'R0', 'R5'); a.add7('R0', 8); a.mov('R1', 'R7'); a.li('R3', 1)
    a.call(fillr)
    a.add7('P3', 2); a.add7('R7', 1); a.jump_s('hh_icon')
    a.label('hh_icond')
    a.ld32('R7', 'P5', 0x1c)
    for off, fg in ((0x48, None), (0x110, WHITE), (0x1d8, WHITE), (0x2a0, SUB)):
        widget('P2', off)
        a.li('R0', CARD); a.st32('P2', 0xb8, 'R0')
        if fg is not None:
            a.li('R0', fg); a.st32('P2', 0xac, 'R0')
    widget('P2', 0x110); a.mov('R0', 'R5'); a.add7('R0', 26); a.st32('P2', 0x24, 'R0')
    widget('P2', 0x2a0); a.mov('R0', 'R7'); a.add7('R0', -8); a.st32('P2', 0x2c, 'R0')
    a.li('R0', 0)
    a.unlink(); a.pop(4, 3); a.rts()
    a.label('hh_next')
    a.jump_l(hb6)

    # ================================================================ rr8(R0 x, R1 y, R2 w, R3 h), P0 corner table, colour R4
    a.label('rr8')
    a.push(4, 3); a.link(0x18)
    a.mov('P3', 'P0'); a.mov('R5', 'R0'); a.mov('R6', 'R1'); a.mov('R7', 'R2'); a.st32('FP', -4, 'R3')
    n = len(CORNER)
    a.mov('R1', 'R6'); a.add7('R1', n); a.add7('R3', -2 * n)
    a.mov('R0', 'R5'); a.mov('R2', 'R7'); a.call(fillr)
    a.li('P4', 0)
    a.label('r8_loop')
    a.mov('R0', 'P4'); a.li('R1', n); a.cmp('R0', '<', 'R1'); a.if_cc('r8_done', neg=True)
    for top in (True, False):
        a.ldb('R2', 'P3', 0); a.add('R0', 'R5', 'R2'); a.shl('R2', 1); a.sub('R2', 'R7', 'R2')
        if top:
            a.mov('R1', 'P4'); a.add('R1', 'R1', 'R6')
        else:
            a.ld32('R1', 'FP', -4); a.add('R1', 'R1', 'R6'); a.add7('R1', -1); a.mov('R3', 'P4'); a.sub('R1', 'R1', 'R3')
        a.li('R3', 1); a.call(fillr)
    a.add7('P3', 1); a.add7('P4', 1); a.jump_s('r8_loop')
    a.label('r8_done')
    a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ data
    a.align(4)
    a.label('card1_h'); a.data(struct.pack('<I', CAP_H + PAD_B + 3 * 24))
    a.label('card2_h'); a.data(struct.pack('<I', CAP_H + PAD_B + 3 * 24))
    a.label('lab_tab')
    for k, (off, join, icon) in enumerate(CARD1 + CARD2):
        a.data(struct.pack('<HH', off, int(join) | (2 if icon else 0) | (4 if k == len(CARD1) else 0)))
    a.data(bytes(4))
    a.label('corner'); a.data(bytes(CORNER))
    a.label('play_tab'); a.data(b''.join(bytes(t) for t in menupatch.PLAY_ICON) + bytes(2))
    a.label('s_cap0'); a.data(CAP0.encode() + b'\0')
    a.label('s_cap1'); a.data(CAP1.encode() + b'\0')
    a.label('s_cap2'); a.data(CAP2.encode() + b'\0')
    a.align(4)
    return a, L6


def glyphs():
    return CAP0 + CAP1 + CAP2


def patches(img):
    a, L6 = build(img)
    code = a.assemble(); n = a.verify()
    lo, hi = REGION
    assert lo + len(code) <= hi, f'{len(code)} bytes > {hi - lo}'
    L = a.labels
    out = [{"file": "BF547", "addr": hex(lo), "orig": img[lo - 0x20000:lo - 0x20000 + len(code)].hex(),
            "new": code.hex(),
            "note": f"回放信息页（方案 B）的新代码（{len(code)} 字节，放在没人调用的原厂代码 {lo:#x}–{hi:#x}，tools/deadcode.py）"}]

    def word(addr, stock, new, note):
        assert struct.unpack_from('<I', img, addr - 0x20000)[0] == stock, hex(addr)
        out.append({"file": "BF547", "addr": hex(addr), "orig": struct.pack('<I', stock).hex(),
                    "new": struct.pack('<I', new).hex(), "note": note})

    word(SLOT_LAYOUT, STOCK_LAYOUT, L['pi_layout'], f'回放信息页排版方法槽 → 新代码（改回 {STOCK_LAYOUT:#x} 即原厂）')
    word(SLOT_ERASE, STOCK_ERASE, L['pi_erase'], f'回放信息页背景方法槽 → 黑底 + 卡片（改回 {STOCK_ERASE:#x} 即原厂）')
    word(SLOT_DRAW, STOCK_DRAW, L['pi_draw'], f'回放信息页绘制方法槽 → 新代码（改回 {STOCK_DRAW:#x} 即原厂）')
    word(SLOT_HIST_DRAW, STOCK_HIST_DRAW, L['ph_draw'], f'直方图绘制方法槽 → 只有回放信息页里的直方图换深色底（改回 {STOCK_HIST_DRAW:#x} 即原厂）')
    for site in UPDATE_SITES:
        out.append(infopatch.site_patch(img, site, lambda c: c.call(PINFO_UPDATE), lambda c: c.call(L['pu_wrap']),
                                        '回放信息页填文字之后按文字宽度重新排版'))
    return out, L, L6, n, len(code)


def apply_to_mod(base_mod, out_mod, fw_dir):
    import json
    img = open(os.path.join(fw_dir, 'BF547'), 'rb').read()
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    missing = sorted({ch for ch in glyphs() if ch != ' ' and not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'
    new, L, L6, n, size = patches(img)
    m = json.load(open(base_mod))
    head = [p for p in m['patches'] if p.get('addr') == hex(SLOT_HEAD_DRAW)]
    assert len(head) == 1 and struct.unpack('<I', bytes.fromhex(head[0]['new']))[0] == L6['hb6_draw'], \
        'step-6 header slot / helper addresses do not match the base mod'
    head[0]['new'] = struct.pack('<I', L['ph_head']).hex()
    head[0]['note'] = '顶栏绘制方法槽 → 回放信息页的顶栏（同回放页）→ 第 6 步代码（改回 0x5251c 即原厂）'
    taken = set()
    for p in m['patches']:
        if 'addr' in p:
            a0 = int(p['addr'], 16); taken.update(range(a0, a0 + len(p['new']) // 2))
    for p in new:
        a0 = int(p['addr'], 16)
        assert not taken & set(range(a0, a0 + len(p['new']) // 2)), f"{p['addr']} already patched"
    m['patches'] += new
    m['name'] += '；回放信息页美化（方案 B）'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'{n} instructions verified, {size} of {REGION[1] - REGION[0]} bytes; wrote {out_mod} ({len(m["patches"])} patches)')


if __name__ == '__main__':
    ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    apply_to_mod(sys.argv[1], sys.argv[2], os.path.join(ROOT, 'work', 'unpacked'))
