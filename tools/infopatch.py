#!/usr/bin/env python3
"""BF547 patch: INFO screen redesign 24 ("双卡片") plus the refined auto white balance (tools/awbpatch.py).

New code goes into the unused zero gap 0x2733c..0x2c0c0 (docs/info-impl-notes.md section 4).
Only two vtable words change: 0xfcd08 (draw) and 0xfcd18 (on_event). Pointing them back at
0x4f254 / 0x4f1a0 restores the stock INFO screen exactly.

    python3 tools/infopatch.py work/unpacked/BF547                 # assemble, verify, print summary
    python3 tools/infopatch.py work/unpacked/BF547 --json out.json  # write the mod.json "patches" list

Everything the screen shows is read from values the stock INFO code already computed (the hidden
child widgets): battery %, free MB, remaining-shots text, shutter text, lens text. Nothing new is
computed and no camera code is called except drawing primitives and sprintf.
"""
import argparse
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import awbpatch

BASE = 0x20000
ORG = 0x27340
GAP_END = 0x2c0c0
CANVAS = 0x25676c
FILL_RECT, DRAW_TEXT, TEXT_WIDTH, SPRINTF = 0x88a58, 0x8928c, 0x89550, 0xc5a60
STOCK_DRAW, STOCK_EVENT = 0x4f254, 0x4f1a0
SLOT_DRAW, SLOT_EVENT = 0xfcd08, 0xfcd18
# MENU switches (see build): hooks, relocated main menu table, ids, stock "Off"/"On" option labels
GET_VALUE, DISPATCH, TONE_SITE = 0x42530, 0x42854, 0x370a6
MENU_TABLE = 0x1029b4
MENU_REFS = [(0x48e12, 'R2', 'hi'), (0x48e1e, 'R2', 'lo'), (0x42f36, 'R0', 'hi'), (0x42f3e, 'R0', 'lo')]
ID_AWB, ID_TONE = 0x10f0, 0x10f1
AWB_DEFAULT, TONE_DEFAULT = 0, 1       # power-up state of the two MENU switches
STR_OFF, STR_ON = 0xf45cc, 0xf38c8
MENU_LABEL_AWB, MENU_LABEL_TONE = '自动白平衡细调', '暗部高光细节'
FONT1, FONT2 = 3, 2
# test hook: M9_FIT_TEST=1 shrinks the text widths to exercise the FONT1 fallback and trimming
FIT_TEST = os.environ.get('M9_FIT_TEST') == '1'


def rgb(h):
    """#RRGGBB -> canvas colour word 0xBBGGRR00"""
    r, g, b = int(h[1:3], 16), int(h[3:5], 16), int(h[5:7], 16)
    return (b << 24) | (g << 16) | (r << 8)


WHITE, GREY, PANEL, DARK, GREEN, RED, BLACK = (rgb(c) for c in
    ('#ffffff', '#a0a0a0', '#1e1e1e', '#2a2a2a', '#00ff00', '#ff0000', '#000000'))

# child widgets whose visible byte (+0x44) is cleared on every draw
CHILD_VISIBLE = [0x8c, 0x154, 0x21c, 0x2e4, 0x3c0, 0x488, 0x564, 0x62c, 0x708, 0x790]
BATT_VALUE, FREE_MB, SHOTS_TEXT, SHUTTER_TEXT, LENS_TEXT = 0x710, 0x798, 0x2e5, 0x489, 0x62d

# 3x5 block digits, rows top to bottom; bit 14 = top-left cell
GLYPHS = {'0': '111101101101111', '1': '010110010010111', '2': '111001111100111', '3': '111001111001111',
          '4': '101101111001001', '5': '111100111001111', '6': '111100111101111', '7': '111001010010010',
          '8': '111101111101111', '9': '111101111001111', '-': '000000111000000'}

# design text positions are line-box tops (baseline = top + 13 for FONT1, top + 16 for FONT2);
# the firmware pen puts the baseline at y + 17 / y + 21
DY = {FONT1: -4, FONT2: -5}


def build(img):
    a = Asm(ORG)

    def canvas(reg='R0'):
        a.li('P2', CANVAS); a.ld32(reg, 'P2', 0)

    # ================================================================ on_event wrapper (slot 0xfcd18)
    # stock handler, then invalidate(self, 1) so the INFO screen (children hidden) repaints itself
    a.label('on_event')
    a.push(None, 5); a.link(0x10)
    a.mov('P5', 'R0')
    a.ld32('R3', 'FP', 0x18)          # 4th incoming argument (1 saved reg), passed through
    a.st32('SP', 0xc, 'R3')
    a.call(STOCK_EVENT)
    a.st32('FP', -4, 'R0')            # keep the stock return value
    a.mov('R0', 'P5'); a.li('R1', 1)
    a.ld32('P2', 'P5', 0); a.ld32('P2', 'P2', 0x34); a.call_p('P2')
    a.ld32('R0', 'FP', -4)
    a.unlink(); a.pop(None, 5); a.rts()

    # ================================================================ MENU switches (bottom of the main MENU)
    # Two new menu items with their own ids. The stock code asks menu_item_get_value (0x42530) for
    # an item's current value and main_msg_dispatch (0x42854) to apply a new one; both entries jump
    # here first. Our ids are answered from / stored in a RAM word, every other id continues into
    # the stock function exactly as before (the displaced first instructions are executed here).
    a.label('get_hook')                      # R0 obj, R1 id, R2 -> u32 out
    a.li('R3', ID_AWB); a.cmp('R1', '==', 'R3'); a.if_cc('gh_awb')
    a.li('R3', ID_TONE); a.cmp('R1', '==', 'R3'); a.if_cc('gh_tone')
    a.hi('P0', 0xe)                          # displaced: P0.H = 0xe
    a.jump_l(GET_VALUE + 4)
    a.label('gh_awb'); a.la('P0', 'awb_on'); a.jump_s('gh_have')
    a.label('gh_tone'); a.la('P0', 'tone_on')
    a.label('gh_have')
    a.ld32('R3', 'P0', 0); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()

    a.label('disp_hook')                     # R0 obj, R1 id, R2 value, [SP+0xc] flag
    a.li('R3', ID_AWB); a.cmp('R1', '==', 'R3'); a.if_cc('dh_awb')
    a.li('R3', ID_TONE); a.cmp('R1', '==', 'R3'); a.if_cc('dh_tone')
    a.push(4, 3)                             # displaced: [--SP] = (R7:4, P5:3); P2.H = 0xe
    a.hi('P2', 0xe)
    a.jump_l(DISPATCH + 6)
    a.label('dh_awb'); a.la('P0', 'awb_on'); a.jump_s('dh_set')
    a.label('dh_tone'); a.la('P0', 'tone_on')
    a.label('dh_set')
    a.cmp('R2', '==', 0); a.li('R3', 0); a.if_cc('dh_store')
    a.li('R3', 1)
    a.label('dh_store')
    a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()

    # ================================================================ shadow/highlight detail switch
    # acqrec_fill_proc_settings reads the contrast setting into the BF561 settings byte 0xa with
    # "R0 = B[P5 + 0x440] (X)" at 0x370a6; that instruction is replaced by CALL tone_hook (the
    # function has done LINK, so RETS is saved). Switch on and contrast "Standard" (2) -> send 1, the
    # tone-table slot that holds the standard curve with the extra shadow/highlight detail (LUTS).
    # The camera's own setting, the menu and EXIF stay "Standard".
    a.label('tone_hook')
    a.push(7, 3)
    a.ldb('R0', 'P5', 0x440, signed=True)    # the displaced load
    a.la('P3', 'tone_on'); a.ld32('R7', 'P3', 0)
    a.cmp('R7', '==', 0); a.if_cc('tn_done')
    a.li('R7', 2); a.cmp('R0', '==', 'R7'); a.if_cc('tn_done', neg=True)
    a.li('R0', 1)
    a.label('tn_done')
    a.pop(7, 3); a.rts()

    # ================================================================ fillr(R0 x, R1 y, R2 w, R3 h), colour R4
    a.label('fillr')
    a.link(0x1c)
    a.st32('FP', -0x10, 'R0'); a.st32('FP', -0xc, 'R1')
    a.add('R0', 'R0', 'R2'); a.add('R1', 'R1', 'R3')
    a.st32('FP', -0x8, 'R0'); a.st32('FP', -0x4, 'R1')
    canvas()
    a.mov('R1', 'FP'); a.add7('R1', -0x10)
    a.mov('R2', 'R4')
    a.call(FILL_RECT)
    a.unlink(); a.rts()

    # ================================================================ text(R0 str, R1 x, R2 pen y, R3 font), colour R4
    # top-left placement (flags 5), rect to the screen edge. Returns the drawn width.
    a.label('text')
    a.link(0x28)
    a.st32('FP', -0x10, 'R1'); a.st32('FP', -0xc, 'R2')
    a.li('R1', 320); a.st32('FP', -0x8, 'R1'); a.li('R1', 240); a.st32('FP', -0x4, 'R1')
    a.st32('SP', 0xc, 'R3'); a.st32('SP', 0x10, 'R4'); a.li('R1', 5); a.st32('SP', 0x14, 'R1')
    a.mov('R1', 'R0')
    canvas()
    a.mov('R2', 'FP'); a.add7('R2', -0x10)
    a.call(DRAW_TEXT)
    a.unlink(); a.rts()

    # ================================================================ fittext(R0 str, R1 x, R2 pen y FONT2, R3 max width), colour R4
    # The stock text drawer does not clip and wraps at the screen edge, so a long lens name could
    # run below the framebuffer. Copy the string (stop at any control byte, max 47 bytes); if it is
    # wider than R3 in FONT2 use FONT1 (pen y + 2 keeps the baseline close); while still too wide,
    # drop the last character (whole UTF-8 sequence).
    a.label('fittext')
    a.push(4, 3); a.link(0x48)       # buf FP-0x30..-1, x FP-0x34, y FP-0x38, maxw FP-0x3c
    a.st32('FP', -0x34, 'R1'); a.st32('FP', -0x38, 'R2'); a.st32('FP', -0x3c, 'R3')
    a.mov('P3', 'R0')
    a.mov('P4', 'FP'); a.add7('P4', -0x30)
    a.li('R5', 47)                    # bytes left
    a.label('ft_copy')
    a.ldb('R0', 'P3', 0)
    a.li('R1', 0x20); a.cmp('R0', '<u', 'R1'); a.if_cc('ft_copied')
    a.cmp('R5', '==', 0); a.if_cc('ft_copied')
    a.stb('P4', 0, 'R0'); a.add7('P3', 1); a.add7('P4', 1); a.add7('R5', -1)
    a.jump_s('ft_copy')
    a.label('ft_copied')
    a.li('R0', 0); a.stb('P4', 0, 'R0')            # P4 = terminator position
    a.li('R6', FONT2)
    a.label('ft_measure')
    canvas()
    a.mov('R1', 'FP'); a.add7('R1', -0x30)
    a.mov('R2', 'R6')
    a.call(TEXT_WIDTH)
    a.ld32('R1', 'FP', -0x3c)
    a.cmp('R0', '<=', 'R1'); a.if_cc('ft_draw')
    # too wide: FONT2 -> FONT1 first
    a.li('R0', FONT2); a.cmp('R6', '==', 'R0'); a.if_cc('ft_trim', neg=True)
    a.li('R6', FONT1)
    a.jump_s('ft_measure')
    a.label('ft_trim')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R1', '<=u', 'R0'); a.if_cc('ft_draw')  # empty: nothing left to drop
    a.label('ft_drop')
    a.add7('P4', -1)
    a.ldb('R0', 'P4', 0)
    a.li('R1', 0); a.stb('P4', 0, 'R1')
    a.li('R1', 0xc0); a.and_('R0', 'R0', 'R1')
    a.li('R1', 0x80); a.cmp('R0', '==', 'R1'); a.if_cc('ft_cont')     # continuation byte: keep dropping
    a.jump_s('ft_measure')
    a.label('ft_cont')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R0', '<u', 'R1'); a.if_cc('ft_drop')
    a.jump_s('ft_measure')
    a.label('ft_draw')
    a.mov('R0', 'FP'); a.add7('R0', -0x30)
    a.ld32('R1', 'FP', -0x34); a.ld32('R2', 'FP', -0x38)
    a.li('R3', FONT1); a.cmp('R6', '==', 'R3'); a.if_cc('ft_f2', neg=True)
    a.add7('R2', 2)
    a.label('ft_f2')
    a.mov('R3', 'R6')
    a.call('text')
    a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ chunky(R0 str, R1 x, R2 y, R3 cell), gap R5, colour R4
    # 3x5 block digits ('0'-'9', '-'; other bytes skipped). Returns R0 = x just after the last digit.
    a.label('chunky')
    a.push(4, 3); a.link(0x18)       # cell FP-4, mask FP-8, gap FP-0xc
    a.mov('P3', 'R0'); a.mov('R6', 'R1'); a.mov('R7', 'R2')
    a.st32('FP', -0x4, 'R3'); a.st32('FP', -0xc, 'R5')
    a.label('ch_next')
    a.ldb('R0', 'P3', 0)
    a.cmp('R0', '==', 0); a.if_cc('ch_done')
    a.add7('P3', 1)
    a.li('R1', 0x2d); a.cmp('R0', '==', 'R1'); a.if_cc('ch_dash')
    a.add7('R0', -0x30)
    a.li('R1', 9); a.cmp('R0', '<=u', 'R1'); a.if_cc('ch_next', neg=True)
    a.jump_s('ch_have')
    a.label('ch_dash'); a.li('R0', 10)
    a.label('ch_have')
    a.shl('R0', 1)
    a.la('P4', 'glyphs')
    a.mov('P2', 'R0'); a.add('P4', 'P4', 'P2')
    a.ldw('R0', 'P4', 0)
    a.st32('FP', -0x8, 'R0')
    a.li('P5', 0)
    a.label('ch_cell')
    a.ld32('R0', 'FP', -0x8)
    a.mov('R1', 'P5'); a.li('R2', 14); a.sub('R2', 'R2', 'R1')
    a.lsr_r('R0', 'R2')
    a.btst('R0', 0); a.if_cc('ch_skip', neg=True)
    a.la('P2', 'rowcol')
    a.mov('P1', 'P5'); a.add('P2', 'P2', 'P1')
    a.ldb('R0', 'P2', 0)              # (row << 4) | col
    a.ld32('R3', 'FP', -0x4)
    a.mov('R1', 'R0'); a.lsr('R1', 4)
    a.li('R2', 0xf); a.and_('R0', 'R0', 'R2')
    a.mul('R0', 'R3'); a.mul('R1', 'R3')
    a.add('R0', 'R0', 'R6'); a.add('R1', 'R1', 'R7')
    a.mov('R2', 'R3')
    a.call('fillr')
    a.label('ch_skip')
    a.add7('P5', 1)
    a.li('R0', 15); a.mov('R1', 'P5'); a.cmp('R1', '<', 'R0'); a.if_cc('ch_cell')
    a.ld32('R3', 'FP', -0x4)
    a.add('R0', 'R3', 'R3'); a.add('R0', 'R0', 'R3')
    a.add('R6', 'R6', 'R0')
    a.ld32('R0', 'FP', -0xc); a.add('R6', 'R6', 'R0')
    a.jump_s('ch_next')
    a.label('ch_done')
    a.ld32('R0', 'FP', -0xc)
    a.sub('R0', 'R6', 'R0')
    a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ draw (slot 0xfcd08), R0 = INFO widget
    a.label('draw')
    a.push(4, 3); a.link(0x40)       # buf FP-0x20..-1
    a.mov('P5', 'R0')
    # only for the full-screen INFO widget at (0,0); anything else -> stock draw
    a.ld32('R0', 'P5', 0x14); a.cmp('R0', '==', 0); a.if_far('stock', neg=True)
    a.ld32('R0', 'P5', 0x18); a.cmp('R0', '==', 0); a.if_far('stock', neg=True)
    # hide the stock children (the paint walk reads this byte after our draw)
    a.li('R0', 0)
    for off in CHILD_VISIBLE:
        a.stb('P5', off, 'R0')
    # background over the widget's own rect, as stock does
    canvas()
    a.mov('R1', 'P5'); a.add7('R1', 0x14)
    a.li('R2', BLACK)
    a.call(FILL_RECT)

    def fill(x, y, w, h, col=None):
        if col is not None:
            a.li('R4', col)
        a.li('R0', x); a.li('R1', y); a.li('R2', w); a.li('R3', h); a.call('fillr')

    def label_text(lab, x, y, font, col):
        a.li('R4', col)
        a.la('R0', lab); a.li('R1', x); a.li('R2', y + DY[font]); a.li('R3', font); a.call('text')

    # two cards with title bars
    for x in (4, 164):
        fill(x, 4, 152, 148, PANEL)
        fill(x, 4, 152, 26, DARK)
    label_text('s_batt', 14, 9, FONT1, WHITE)
    label_text('s_shots', 174, 9, FONT1, WHITE)

    # ---- battery: value clamped to 0..100, kept in R7
    a.ld32('R7', 'P5', BATT_VALUE)
    a.cmp('R7', '<', 0); a.if_cc('b_lo', neg=True)
    a.li('R7', 0)
    a.label('b_lo')
    a.li('R0', 100); a.cmp('R0', '<', 'R7'); a.if_cc('b_hi', neg=True)
    a.mov('R7', 'R0')
    a.label('b_hi')
    a.mov('R0', 'FP'); a.add7('R0', -0x20); a.la('R1', 's_fmt_d'); a.mov('R2', 'R7')
    a.call(SPRINTF)
    a.li('R4', WHITE); a.li('R5', 8)
    a.mov('R0', 'FP'); a.add7('R0', -0x20); a.li('R1', 16); a.li('R2', 44); a.li('R3', 10)
    a.call('chunky')
    a.mov('R1', 'R0'); a.add7('R1', 6)
    a.la('R0', 's_pct'); a.li('R2', 73 + DY[FONT2]); a.li('R3', FONT2)
    a.call('text')
    # 5 cells: cell i lit when value >= 20*i + 10 (= round(value*5/100) > i); red below 20 %
    a.li('R6', GREEN)
    a.li('R0', 20); a.cmp('R7', '<', 'R0'); a.if_cc('b_green', neg=True)
    a.li('R6', RED)
    a.label('b_green')
    for i in range(5):
        a.li('R4', DARK)
        a.li('R0', 20 * i + 10); a.cmp('R7', '<', 'R0'); a.if_cc(f'cell{i}')
        a.mov('R4', 'R6')
        a.label(f'cell{i}')
        fill(16 + 26 * i, 112, 22, 28)

    # ---- remaining shots: the stock spinner text ("%d" or "---")
    a.mov('P0', 'P5'); a.li('R0', SHOTS_TEXT); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1')
    a.mov('P2', 'P0'); a.li('R2', 0)                  # R2 = strlen
    a.label('len')
    a.ldb('R0', 'P2', 0); a.cmp('R0', '==', 0); a.if_cc('len_done')
    a.add7('P2', 1); a.add7('R2', 1)
    a.li('R0', 16); a.cmp('R2', '<', 'R0'); a.if_cc('len')
    a.label('len_done')
    a.li('R3', 8)                                     # <= 4 chars: cell 8 (4 digits = 114 px)
    a.li('R0', 5); a.cmp('R2', '<', 'R0'); a.if_cc('cell_ok')
    a.li('R3', 6)                                     # 5 chars: cell 6 (also 114 px)
    a.li('R0', 6); a.cmp('R2', '<', 'R0'); a.if_cc('cell_ok')
    a.li('R3', 4)                                     # 6+ chars: cell 4
    a.label('cell_ok')
    a.li('R4', WHITE); a.li('R5', 6)
    a.mov('R0', 'P0'); a.li('R1', 174); a.li('R2', 44)
    a.call('chunky')
    a.mov('R1', 'R0'); a.add7('R1', 4)
    a.la('R0', 's_zhang'); a.li('R2', 63 + DY[FONT2]); a.li('R3', FONT2)
    a.call('text')

    # ---- SD card free space
    label_text('s_sd', 174, 102, FONT1, GREY)
    a.mov('R0', 'FP'); a.add7('R0', -0x20); a.la('R1', 's_fmt_mb'); a.ld32('R2', 'P5', FREE_MB)
    a.call(SPRINTF)
    a.li('R4', WHITE)
    a.mov('R0', 'FP'); a.add7('R0', -0x20); a.li('R1', 174); a.li('R2', 122 + DY[FONT2]); a.li('R3', 140)
    a.call('fittext')

    # ---- shutter speed and lens: the stock spinner strings
    label_text('s_shutter', 12, 168, FONT1, GREY)
    a.li('R4', WHITE)
    a.mov('P0', 'P5'); a.li('R0', SHUTTER_TEXT); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.mov('R0', 'P0')
    a.li('R1', 12); a.li('R2', 190 + DY[FONT2]); a.li('R3', 75 if FIT_TEST else 154)
    a.call('fittext')
    label_text('s_lens', 172, 168, FONT1, GREY)
    a.li('R4', WHITE)
    a.mov('P0', 'P5'); a.li('R0', LENS_TEXT); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.mov('R0', 'P0')
    a.li('R1', 172); a.li('R2', 190 + DY[FONT2]); a.li('R3', 60 if FIT_TEST else 144)
    a.call('fittext')

    a.li('R0', 0)
    a.st32('P5', 0x40, 'R0')          # paint state clean, as widget_default_draw does
    a.unlink(); a.pop(4, 3); a.rts()

    a.label('stock')
    a.mov('R0', 'P5')
    a.unlink(); a.pop(4, 3)
    a.jump_l(STOCK_DRAW)

    # ================================================================ refined auto white balance
    awbpatch.emit(a)

    # ================================================================ data
    a.align(4)
    # MENU switches: RAM only, back to these defaults at every power-up (the MENU shows and changes them).
    # AWB refinement defaults to off since v3: on the first real photos it moved only ~2% and the wrong way.
    a.label('awb_on'); a.data(struct.pack('<I', AWB_DEFAULT))
    a.label('tone_on'); a.data(struct.pack('<I', TONE_DEFAULT))
    # options of both items, same layout as the stock Off/On lists (e.g. 0xe6f9c): label, value, 0, 0x100, 0
    a.label('opts_onoff')
    a.data(struct.pack('<5I', STR_OFF, 0, 0, 0x100, 0) + struct.pack('<5I', STR_ON, 1, 0, 0x100, 0) + bytes(20))
    # main MENU table: the 30 stock entries copied unchanged, then the two new ones, then the stock
    # terminator. The stock table at 0x1029b4 stays in place but is no longer referenced.
    a.label('menu_main')
    stock_tab = img[MENU_TABLE - BASE:MENU_TABLE - BASE + 31 * 32]
    assert stock_tab[30 * 32:30 * 32 + 4] == bytes(4) and all(stock_tab[i * 32:i * 32 + 4] != bytes(4) for i in range(30))
    a.data(stock_tab[:30 * 32])
    for lab, ident in (('s_m_awb', ID_AWB), ('s_m_tone', ID_TONE)):
        a.data(lambda lab=lab, ident=ident: struct.pack('<8I', a.labels[lab], ident, 0, 6, 0, a.labels['opts_onoff'], 0, 0), 32)
    a.data(stock_tab[30 * 32:31 * 32])
    a.label('glyphs')
    a.data(b''.join(struct.pack('<H', int(GLYPHS[k], 2)) for k in '0123456789-'))
    a.label('rowcol')
    a.data(bytes((i // 3) << 4 | (i % 3) for i in range(15)) + b'\0')
    for name, s in (('s_batt', '电池'), ('s_shots', '可拍'), ('s_pct', '%'), ('s_zhang', '张'), ('s_sd', 'SD卡'),
                    ('s_shutter', '快门速度'), ('s_lens', '镜头'), ('s_fmt_d', '%d'), ('s_fmt_mb', '%d MB'),
                    ('s_m_awb', MENU_LABEL_AWB), ('s_m_tone', MENU_LABEL_TONE)):
        a.label(name); a.data(s.encode() + b'\0')
    a.align(4)
    return a


def site_patch(img, addr, stock_asm, new_asm, note):
    """one in-place instruction patch: assemble stock and new bytes at addr, check the stock bytes"""
    c = Asm(addr); stock_asm(c); old = c.assemble(); c.verify()
    c = Asm(addr); new_asm(c); new = c.assemble(); c.verify()
    assert len(old) == len(new), (hex(addr), old.hex(), new.hex())
    assert img[addr - BASE:addr - BASE + len(old)] == old, f'unexpected bytes at {addr:#x}'
    return {"file": "BF547", "addr": hex(addr), "orig": old.hex(), "new": new.hex(), "note": note}


def patches(img):
    a = build(img)
    code = a.assemble()
    n = a.verify()
    end = ORG + len(code)
    assert end <= GAP_END, f'code too large: ends {end:#x}'
    off = ORG - BASE
    assert img[off:off + len(code)] == bytes(len(code)), 'target gap is not all zero'
    L = a.labels
    out = [{"file": "BF547", "addr": hex(ORG), "orig": bytes(len(code)).hex(), "new": code.hex(),
            "note": f"新代码：INFO 方案24、自动白平衡细调、MENU 两个开关（{len(code)} 字节，放在未使用的零区）"}]
    for slot, stock, new, what in ((SLOT_DRAW, STOCK_DRAW, L['draw'], '绘制'),
                                   (SLOT_EVENT, STOCK_EVENT, L['on_event'], '事件')):
        cur = struct.unpack_from('<I', img, slot - BASE)[0]
        assert cur == stock, f'{slot:#x} holds {cur:#x}, expected {stock:#x}'
        out.append({"file": "BF547", "addr": hex(slot), "orig": struct.pack('<I', stock).hex(),
                    "new": struct.pack('<I', new).hex(), "note": f"INFO 方法表{what}槽 → 新代码（改回 {stock:#x} 即原厂）"})
    # the one CALL in thumbproc_compute_awb that runs the stock estimator -> refined AWB wrapper
    out.append(site_patch(img, awbpatch.AWB_CALL_SITE, lambda c: c.call(awbpatch.AWB_STOCK), lambda c: c.call(L['awb']),
                          f"自动白平衡：CALL 0xaba68 → 新代码 {L['awb']:#x}（先调用原厂估算，开关打开时再细调）"))
    # menu value getter / setting dispatcher: first instruction(s) -> jump to the hooks
    out.append(site_patch(img, GET_VALUE, lambda c: c.hi('P0', 0xe), lambda c: c.jump_l(L['get_hook']),
                          "menu_item_get_value 入口 → 新开关取值（其他编号照原样继续）"))
    out.append(site_patch(img, DISPATCH, lambda c: (c.push(4, 3), c.hi('P2', 0xe)),
                          lambda c: (c.jump_l(L['disp_hook']), c.nop()),
                          "main_msg_dispatch 入口 → 新开关写入（其他编号照原样继续）"))
    # contrast byte for the BF561 -> tone hook
    out.append(site_patch(img, TONE_SITE, lambda c: c.ldb('R0', 'P5', 0x440, signed=True),
                          lambda c: c.call(L['tone_hook']),
                          "拍照参数的反差字节：开关打开且反差=标准时改用细节色调表那一档"))
    # main MENU table pointer (builder and menu switcher) -> relocated table with the two new items
    for addr, reg, half in MENU_REFS:
        val = MENU_TABLE >> 16 if half == 'hi' else MENU_TABLE & 0xffff
        nval = L['menu_main'] >> 16 if half == 'hi' else L['menu_main'] & 0xffff
        f = 'hi' if half == 'hi' else 'lo'
        out.append(site_patch(img, addr, lambda c, f=f, reg=reg, val=val: getattr(c, f)(reg, val),
                              lambda c, f=f, reg=reg, nval=nval: getattr(c, f)(reg, nval),
                              f"主菜单表地址 0x1029b4 → {L['menu_main']:#x}（复制的原表 + 两个新项）"))
    return a, out, n


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bf547')
    ap.add_argument('--json')
    args = ap.parse_args()
    img = open(args.bf547, 'rb').read()
    a, out, n = patches(img)
    print(f'{n} instructions verified with objdump; code {ORG:#x}..{ORG + len(a.code):#x} ({len(a.code)} bytes)')
    for k in ('on_event', 'get_hook', 'disp_hook', 'tone_hook', 'fillr', 'text', 'fittext', 'chunky', 'draw', 'stock',
              'awb', 'awb_on', 'tone_on', 'opts_onoff', 'menu_main'):
        print(f'  {k:9s} {a.labels[k]:#x}')
    if args.json:
        json.dump(out, open(args.json, 'w'), ensure_ascii=False, indent=1)
        print('wrote', args.json)
