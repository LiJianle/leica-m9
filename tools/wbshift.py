#!/usr/bin/env python3
"""Step 8: MENU item 「白平衡偏移」 (white-balance shift, like the WB-shift grid of modern cameras) and the
"暗部×1 + 高光轻压" tone tables, on top of step 7 (tools/hotpatch.py).

White-balance shift
- A 19 x 19 grid, -9..+9 on two axes: left/right = 冷/暖 (blue/amber), up/down = 绿/品红 (green/magenta).
  It is applied on top of whatever white balance is chosen (auto, presets, Kelvin, grey card).
- Gains: the BF547 decides the R/G/B gains (Q14) in thumbproc_compute_awb (docs/awb-path.md). Every
  mode reaches the same instruction at 0xb01cc (`R0 = B[P3 + 0x4204] (Z)`) right after the gains are in
  the settings block sb (R4) and BEFORE they are turned into the DNG AsShotNeutral, the LCD/thumbnail
  gains and (later) the JPEG gains for the BF561. That instruction becomes CALL wbs_gain, which (shift
  not 0,0 only) multiplies gR, gB by exp(+-0.0105 a) and gG by exp(0.014 g), then renormalises like stock
  (smallest gain = 1.0 = 0x4000, all <= 0xffff) and finally executes the displaced load. So the LCD
  review, the JPEG and the DNG's as-shot white balance all carry the shift. Shift 0,0 = stock exactly.
  The grey-card measurement is stored by the stock code BEFORE 0xb01cc, so it is never shifted twice.
  One step changes R/B by about 2.1 % (about 3.5 mired); 9 steps about 21 % (first version: 3 % / 31 %).
- MENU (bottom): the row shows 关闭 or e.g. 「暖2 绿1」 (value formatter). SET opens the grid panel (the
  stock option popup with one dummy option; its draw slot and the list key slot are chained in front of
  the step-3 methods): arrows / thumb wheel move the red cursor, SET keeps it, MENU cancels. RAM only:
  back to 0,0 (off) at every power-up, like the other switches.

    python3 tools/wbshift.py work/unpacked/BF547 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu8.json
"""
import argparse
import json
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import infopatch
import hotpatch
import menupatch
from infopatch import CANVAS, DRAW_TEXT, rgb
from menupatch import UIROOT, MENU_OFF, IS_VISIBLE, UDIV, BLACK, WHITE, CARD, ROW, SUB, RED, OUTLINE, FONT1

ID_WBS = 0x10f3
MENU_LABEL = '白平衡偏移'
STEP_NAME = '白平衡偏移（坐标格）+ 色调表「暗部×1 + 高光轻压」'
GAIN_SITE = 0xb01cc                 # thumbproc_compute_awb: R0 = B[P3 + 0x4204] (Z), all WB modes join here
N = 9                               # -N..+N per axis
K_AB, K_GM = 0.0105, 0.014          # ln gain per step: R up / B down (amber), G up (green); 0.7 x the first
                                    # version (0.015, 0.02), the owner found the range too big (2026-12-12)
F_R = [round(16384 * math.exp(K_AB * i)) for i in range(-N, N + 1)]
F_B = [round(16384 * math.exp(-K_AB * i)) for i in range(-N, N + 1)]
F_G = [round(16384 * math.exp(K_GM * i)) for i in range(-N, N + 1)]
LUTS_FILE = 'LUTS-hl'               # tools/tonemod.py --strength 1 --shoulder 215

# panel and grid (screen 320 x 240)
PX0, PY0, PX1, PY1 = 2, 2, 318, 238
CELL = 8
GW = CELL * (2 * N + 1)             # 171
GX0, GY0 = 160 - GW // 2, 54
GX1, GY1 = GX0 + GW, GY0 + GW
MID = CELL * N + CELL // 2          # centre line offset inside the grid
COL_BLUE, COL_AMBER, COL_GREEN, COL_MAG = rgb('#3d7fe0'), rgb('#e8a030'), rgb('#3cb44b'), rgb('#c848a8')
DOT = rgb('#5e5e66')
S = {'title': MENU_LABEL, 'off': '关闭', 'warm': '暖', 'cool': '冷', 'green': '绿', 'mag': '品红', 'sp': ' '}


def model(gains, a, g):
    """Python reference of wbs_gain: (gR, gG, gB) Q14 -> shifted, renormalised gains"""
    if a == 0 and g == 0:
        return tuple(gains)
    r = gains[0] * F_R[a + N] >> 14
    gg = gains[1] * F_G[g + N] >> 14
    b = gains[2] * F_B[a + N] >> 14
    m = min(r, gg, b)
    if m == 0:
        return tuple(gains)
    return tuple(min(0xffff, max(0x4000, (v << 14) // m)) for v in (r, gg, b))


def items(a):
    return [lambda: struct.pack('<8I', a.labels['wbs_label'], ID_WBS, 0, 6, 0, a.labels['wbs_opts'], 0, a.labels['wbs_row'])]


def chain(L):
    return L['get8'], L['disp8']


def emit(a, L0, L6):
    fillr = L0['fillr']

    def ret(val=None):
        if val is not None:
            a.li('R0', val)
        a.unlink(); a.pop(4, 3); a.rts()

    # ------------------------------------------------ value hooks (in front of step 7's get7 / disp7)
    a.label('get8')                          # R0 obj, R1 id, R2 -> u32 out: the dummy option 0
    a.li('R3', ID_WBS); a.cmp('R1', '==', 'R3'); a.if_far('get7', neg=True)
    a.mov('P0', 'R2'); a.li('R3', 0); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()
    a.label('disp8')                         # the popup's SET posts the dummy option; the key hook stores the value
    a.li('R3', ID_WBS); a.cmp('R1', '==', 'R3'); a.if_far('disp7', neg=True)
    a.li('R0', 0); a.rts()

    # ------------------------------------------------ fmt(R0 buf, R1 a, R2 g) -> R0 length: "关闭" / "暖2 绿1" ...
    def put(key):
        bs = S[key].encode()
        for i, ch in enumerate(bs):
            a.li('R3', ch); a.stb('P0', i, 'R3')
        a.add7('P0', len(bs))

    a.label('wbs_fmt')
    a.mov('P0', 'R0'); a.mov('P1', 'R0')
    a.cmp('R1', '==', 0); a.if_cc('wf_nz', neg=True)
    a.cmp('R2', '==', 0); a.if_cc('wf_nz', neg=True)
    put('off'); a.jump_s('wf_end')
    a.label('wf_nz')
    a.cmp('R1', '==', 0); a.if_cc('wf_g')
    a.cmp('R1', '<', 0); a.if_cc('wf_cool')
    put('warm'); a.mov('R3', 'R1'); a.jump_s('wf_da')
    a.label('wf_cool')
    put('cool'); a.li('R3', 0); a.sub('R3', 'R3', 'R1')
    a.label('wf_da')
    a.add7('R3', 48); a.stb('P0', 0, 'R3'); a.add7('P0', 1)
    a.cmp('R2', '==', 0); a.if_cc('wf_end')
    put('sp')
    a.label('wf_g')
    a.cmp('R2', '==', 0); a.if_cc('wf_end')
    a.cmp('R2', '<', 0); a.if_cc('wf_mag')
    put('green'); a.mov('R3', 'R2'); a.jump_s('wf_dg')
    a.label('wf_mag')
    put('mag'); a.li('R3', 0); a.sub('R3', 'R3', 'R2')
    a.label('wf_dg')
    a.add7('R3', 48); a.stb('P0', 0, 'R3'); a.add7('P0', 1)
    a.label('wf_end')
    a.li('R3', 0); a.stb('P0', 0, 'R3')
    a.mov('R0', 'P0'); a.mov('R1', 'P1'); a.sub('R0', 'R0', 'R1')
    a.rts()

    # ------------------------------------------------ row value formatter: int f(char *buf)
    a.label('wbs_row')
    a.link(0xc)
    a.la('P0', 'wbs_val'); a.ld32('R1', 'P0', 0); a.ld32('R2', 'P0', 4)
    a.call('wbs_fmt')
    a.unlink(); a.rts()

    # ------------------------------------------------ atext(R0 str, R1 x0, R2 y0, R3 x1, P0 y1, P1 flags), colour R4, FONT1
    a.label('atext')
    a.link(0x28)
    a.st32('FP', -0x10, 'R1'); a.st32('FP', -0xc, 'R2'); a.st32('FP', -8, 'R3'); a.mov('R1', 'P0'); a.st32('FP', -4, 'R1')
    a.li('R1', FONT1); a.st32('SP', 0xc, 'R1'); a.st32('SP', 0x10, 'R4'); a.mov('R1', 'P1'); a.st32('SP', 0x14, 'R1')
    a.mov('R1', 'R0')
    a.li('P2', CANVAS); a.ld32('R0', 'P2', 0)
    a.mov('R2', 'FP'); a.add7('R2', -0x10)
    a.call(DRAW_TEXT)
    a.unlink(); a.rts()

    def text(label, x0, y0, x1, y1, flags, col):
        a.la('P2', label); a.mov('R0', 'P2')
        a.li('R1', x0); a.li('R2', y0); a.li('R3', x1); a.li('P0', y1); a.li('P1', flags); a.li('R4', col)
        a.call('atext')

    def rect(x, y, w, h, col):
        a.li('R0', x); a.li('R1', y); a.li('R2', w); a.li('R3', h); a.li('R4', col); a.call(fillr)

    def cell_xy(pa, pg):
        """R0 = x, R1 = y of the (CELL-1)-square marker of the cell held in pa (-N..N) / pg (-N..N) registers"""
        a.mov('R0', pa); a.add7('R0', N); a.li('R2', CELL); a.mul('R0', 'R2'); a.li('R2', GX0 + 1); a.add('R0', 'R0', 'R2')
        a.li('R1', N); a.sub('R1', 'R1', pg); a.li('R2', CELL); a.mul('R1', 'R2'); a.li('R2', GY0 + 1); a.add('R1', 'R1', 'R2')

    # ================================================================ popup draw (slot 0xfd050, in front of step 3)
    a.label('wbs_pop')
    a.mov('P0', 'R0'); a.ld32('R1', 'P0', 0x58); a.li('R2', ID_WBS); a.cmp('R1', '==', 'R2')
    a.if_far(L6['pop_draw'], neg=True)
    a.push(4, 3); a.link(0x10)
    rect(PX0, PY0, PX1 - PX0, PY1 - PY0, BLACK)
    for d, tab, col in ((1, 'rt7', OUTLINE), (2, 'rt6', CARD)):
        a.li('R0', PX0 + d); a.li('R1', PY0 + d); a.li('R2', PX1 - PX0 - 2 * d); a.li('R3', PY1 - PY0 - 2 * d)
        a.li('R4', col); a.li('P0', L6[tab]); a.call(L6['rr'])
    text('wbs_s_title', PX0 + 14, PY0 + 6, PX1, PY0 + 30, 0x07, SUB)
    # readout of the cursor position, right-aligned
    a.la('P5', 'wbs_tmp')
    a.la('P2', 'wbs_buf'); a.mov('R0', 'P2'); a.ld32('R1', 'P5', 0); a.ld32('R2', 'P5', 4); a.call('wbs_fmt')
    text('wbs_buf', PX0 + 14, PY0 + 6, PX1 - 14, PY0 + 30, 0x0b, WHITE)
    # axis labels
    text('wbs_s_green', GX0, GY0 - 26, GX1, GY0 - 6, 0x0f, SUB)
    text('wbs_s_mag', GX0, GY1 + 6, GX1, GY1 + 26, 0x0f, SUB)
    text('wbs_s_cool', GX0 - 50, GY0, GX0 - 6, GY1, 0x0f, SUB)
    text('wbs_s_warm', GX1 + 6, GY0, GX1 + 50, GY1, 0x0f, SUB)
    # colour strips round the grid, grid field, centre cross
    rect(GX0 - 5, GY0, 3, GW, COL_BLUE)
    rect(GX1 + 2, GY0, 3, GW, COL_AMBER)
    rect(GX0, GY0 - 5, GW, 3, COL_GREEN)
    rect(GX0, GY1 + 2, GW, 3, COL_MAG)
    rect(GX0, GY0, GW, GW, ROW)
    rect(GX0 + MID, GY0, 1, GW, OUTLINE)
    rect(GX0, GY0 + MID, GW, 1, OUTLINE)
    # a dot in every cell
    a.li('R5', GY0 + CELL // 2)
    a.label('wp_dy')
    a.li('R6', GX0 + CELL // 2)
    a.label('wp_dx')
    a.mov('R0', 'R6'); a.mov('R1', 'R5'); a.li('R2', 1); a.li('R3', 1); a.li('R4', DOT); a.call(fillr)
    a.add7('R6', CELL); a.li('R7', GX1); a.cmp('R6', '<', 'R7'); a.if_cc('wp_dx')
    a.add7('R5', CELL); a.li('R7', GY1); a.cmp('R5', '<', 'R7'); a.if_cc('wp_dy')
    # saved value: white ring (only when the cursor is elsewhere)
    a.la('P4', 'wbs_val')
    a.ld32('R6', 'P4', 0); a.ld32('R7', 'P4', 4)
    a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 'R6'); a.if_cc('wp_ring', neg=True)
    a.ld32('R0', 'P5', 4); a.cmp('R0', '==', 'R7'); a.if_cc('wp_cur')
    a.label('wp_ring')
    cell_xy('R6', 'R7'); a.li('R2', CELL - 1); a.li('R3', CELL - 1); a.li('R4', WHITE); a.call(fillr)
    cell_xy('R6', 'R7'); a.add7('R0', 1); a.add7('R1', 1); a.li('R2', CELL - 3); a.li('R3', CELL - 3); a.li('R4', ROW); a.call(fillr)
    a.label('wp_cur')
    a.ld32('R6', 'P5', 0); a.ld32('R7', 'P5', 4)
    cell_xy('R6', 'R7'); a.li('R2', CELL - 1); a.li('R3', CELL - 1); a.li('R4', RED); a.call(fillr)
    ret(0)

    # ================================================================ list keys (slot 0xfcfc4, in front of step 3)
    # Only for our row in the MAIN MENU: SET with the popup closed loads the cursor from the saved value
    # (then the stock opens the popup); with the popup open the arrows / wheel move the cursor and redraw
    # the popup, SET saves the cursor (then the stock closes it), MENU and other keys go to the stock
    # (cancel). Every other row and list -> step 3's ml_key unchanged.
    a.label('wbs_key')
    a.push(4, 3); a.link(0xc)
    a.mov('P5', 'R0'); a.mov('R7', 'R1')
    a.li('P2', UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', MENU_OFF); a.add('R2', 'R1', 'R2')
    a.cmp('R0', '==', 'R2'); a.if_far('wk_stock', neg=True)
    a.ld32('R0', 'P5', 0x2328); a.cmp('R0', '==', 0); a.if_far('wk_stock')
    a.ld32('R0', 'P5', 0x232c); a.shl('R0', 2); a.li('R1', 0x2260); a.add('R0', 'R0', 'R1')
    a.mov('P2', 'R0'); a.add('P2', 'P2', 'P5'); a.ld32('P2', 'P2', 0)
    a.cmp('P2', '==', 0); a.if_far('wk_stock')
    a.ld32('R0', 'P2', 4); a.li('R1', ID_WBS); a.cmp('R0', '==', 'R1'); a.if_far('wk_stock', neg=True)
    a.ld32('R0', 'P2', 0x18); a.cmp('R0', '==', 0); a.if_far('wk_stock')
    a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.mov('P4', 'R0')
    a.call(IS_VISIBLE)
    a.li('R2', 0xff); a.and_('R6', 'R7', 'R2')                # key character
    a.la('P3', 'wbs_tmp')
    a.cmp('R0', '==', 0); a.if_far('wk_closed')
    a.ld32('R4', 'P3', 0); a.ld32('R5', 'P3', 4)
    for keys, reg, d in ((('l', 'c'), 'R4', -1), (('r', 'w'), 'R4', 1), (('u',), 'R5', 1), (('d',), 'R5', -1)):
        nxt = f'wk_n{keys[0]}'
        for k in keys:
            a.li('R2', ord(k)); a.cmp('R6', '==', 'R2'); a.if_cc(nxt + 'y')
        a.jump_s(nxt)
        a.label(nxt + 'y'); a.add7(reg, d); a.jump_s('wk_clamp')
        a.label(nxt)
    a.li('R2', ord('s')); a.cmp('R6', '==', 'R2'); a.if_far('wk_stock', neg=True)
    # SET: keep the cursor, then the stock closes the popup (full repaint -> the row shows the new value)
    a.la('P2', 'wbs_val'); a.st32('P2', 0, 'R4'); a.st32('P2', 4, 'R5')
    a.jump_l('wk_stock')
    a.label('wk_clamp')
    for reg in ('R4', 'R5'):
        a.li('R2', N); a.cmp('R2', '<', reg); a.if_cc(f'wk_hi{reg}', neg=True)
        a.mov(reg, 'R2')
        a.label(f'wk_hi{reg}')
        a.li('R2', -N); a.cmp(reg, '<', 'R2'); a.if_cc(f'wk_lo{reg}', neg=True)
        a.mov(reg, 'R2')
        a.label(f'wk_lo{reg}')
    a.st32('P3', 0, 'R4'); a.st32('P3', 4, 'R5')
    a.ld32('P2', 'P4', 0); a.ld32('P2', 'P2', 0x34); a.mov('R0', 'P4'); a.li('R1', 1); a.call_p('P2')   # invalidate the popup
    ret(0)
    a.label('wk_closed')
    a.li('R2', ord('s')); a.cmp('R6', '==', 'R2'); a.if_cc('wk_stock', neg=True)
    a.la('P2', 'wbs_val'); a.ld32('R0', 'P2', 0); a.ld32('R1', 'P2', 4); a.st32('P3', 0, 'R0'); a.st32('P3', 4, 'R1')
    a.label('wk_stock')
    a.mov('R0', 'P5'); a.mov('R1', 'R7'); a.unlink(); a.pop(4, 3); a.jump_l(L6['ml_key'])

    emit_gain(a)

    # ================================================================ data
    a.align(4)
    a.label('wbs_val'); a.data(struct.pack('<2i', 0, 0))     # saved shift (a, g): RAM only, 0,0 at power-up
    a.label('wbs_tmp'); a.data(struct.pack('<2i', 0, 0))     # cursor while the panel is open
    a.label('wbs_opts'); a.data(lambda: struct.pack('<5I', a.labels['wbs_s_off'], 0, 0, 0, 0) + bytes(20), 40)
    a.label('wbs_buf'); a.data(bytes(24))
    a.label('wbs_label'); a.data(MENU_LABEL.encode() + b'\0')
    for key in ('title', 'off', 'green', 'mag', 'cool', 'warm'):
        a.label(f'wbs_s_{key}'); a.data(S[key].encode() + b'\0')


def emit_gain(a):
    """wbs_gain and its factor tables; needs label 'wbs_val' (s32 a, s32 g)"""
    # ================================================================ gains (CALL at 0xb01cc in thumbproc_compute_awb)
    # In: R4 = settings block sb (gains u16 LE at +0xf/+0x11/+0x13), P3 = thumbproc object. Out: the
    # displaced R0 = B[P3 + 0x4204] (Z). R1-R3, P0-P2 are dead at the site; CC is set right after.
    a.label('wbs_gain')
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R4')
    a.la('P4', 'wbs_val'); a.ld32('R6', 'P4', 0); a.ld32('R7', 'P4', 4)
    a.cmp('R6', '==', 0); a.if_cc('wg_go', neg=True)
    a.cmp('R7', '==', 0); a.if_far('wg_out')
    a.label('wg_go')

    def ld16(d, off):
        a.ldb(d, 'P5', off); a.ldb('R3', 'P5', off + 1); a.shl('R3', 8); a.or_(d, d, 'R3')

    def scaled(dst, off, table, idx):
        """dst = gain(off) * table[idx + N] >> 14"""
        a.mov('R0', idx); a.add7('R0', N); a.add('R0', 'R0', 'R0'); a.la('P0', table); a.mov('R1', 'P0'); a.add('R0', 'R0', 'R1')
        a.mov('P0', 'R0'); a.ldw('R2', 'P0', 0)
        ld16(dst, off); a.mul(dst, 'R2'); a.lsr(dst, 14)

    scaled('R4', 0xf, 'wbs_fr', 'R6')
    scaled('R5', 0x13, 'wbs_fb', 'R6')
    scaled('R6', 0x11, 'wbs_fg', 'R7')                       # R6 (a) is no longer needed
    # m = min(R4, R5, R6) -> R7
    a.mov('R7', 'R4')
    a.cmp('R5', '<u', 'R7'); a.if_cc('wg_m1', neg=True); a.mov('R7', 'R5'); a.label('wg_m1')
    a.cmp('R6', '<u', 'R7'); a.if_cc('wg_m2', neg=True); a.mov('R7', 'R6'); a.label('wg_m2')
    a.cmp('R7', '==', 0); a.if_far('wg_out')
    for reg, off in (('R4', 0xf), ('R6', 0x11), ('R5', 0x13)):
        a.mov('R0', reg); a.shl('R0', 14); a.mov('R1', 'R7'); a.call(UDIV)
        a.li('R1', 0xffff); a.cmp('R1', '<u', 'R0'); a.if_cc(f'wg_c{off}', neg=True); a.mov('R0', 'R1'); a.label(f'wg_c{off}')
        a.li('R1', 0x4000); a.cmp('R0', '<u', 'R1'); a.if_cc(f'wg_f{off}', neg=True); a.mov('R0', 'R1'); a.label(f'wg_f{off}')
        a.stb('P5', off, 'R0'); a.lsr('R0', 8); a.stb('P5', off + 1, 'R0')
    a.label('wg_out')
    a.unlink(); a.pop(4, 3)
    a.ldb('R0', 'P3', 0x4204)                                 # the displaced instruction
    a.rts()
    a.align(2)
    for lab, t in (('wbs_fr', F_R), ('wbs_fg', F_G), ('wbs_fb', F_B)):
        a.label(lab); a.data(struct.pack(f'<{len(t)}H', *t))


def finish(img, L, out):
    for slot, lab, what in ((0xfcfc4, 'wbs_key', '菜单列表按键'), (0xfd050, 'wbs_pop', '选项弹窗绘制')):
        hit = [p for p in out if p.get('addr') == hex(slot)]
        assert len(hit) == 1, hex(slot)
        hit[0]['new'] = struct.pack('<I', L[lab]).hex()
        hit[0]['note'] = f"{what}方法槽 → 白平衡偏移（其他行接着走第 3 步的代码；改回 {hit[0]['orig']} 即原厂）"
    out.append(infopatch.site_patch(img, GAIN_SITE, lambda c: c.ldb('R0', 'P3', 0x4204), lambda c: c.call(L['wbs_gain']),
                                    '白平衡增益定下来之后（所有白平衡模式都经过这里）：加上白平衡偏移；偏移为 0,0 时不改'))
    return out


def check_glyphs(fw_dir):
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    text = MENU_LABEL + ''.join(S.values())
    missing = sorted({ch for ch in text if ch != ' ' and not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bf547')
    ap.add_argument('--mod', help='m9-plus mod.json to extend')
    ap.add_argument('--out', help='write the extended mod json here')
    args = ap.parse_args()
    fw_dir = os.path.dirname(os.path.abspath(args.bf547))
    img = open(args.bf547, 'rb').read()
    hotpatch.check_glyphs(fw_dir); check_glyphs(fw_dir)
    a, org, out, n = hotpatch.patches(img, fw_dir, sys.modules[__name__])
    end = org + len(a.code)
    print(f'{n} BF547 instructions verified with objdump; step 7+8 code {org:#x}..{end:#x} ({len(a.code)} bytes), '
          f'{infopatch.GAP_END - end} bytes of the gap left')
    for k in ('get8', 'disp8', 'wbs_key', 'wbs_pop', 'wbs_gain', 'wbs_row', 'wbs_val', 'menu7'):
        print(f'  {k:9s} {a.labels[k]:#x}')
    if args.mod:
        mod = json.load(open(args.mod))
        assert [(p['addr'], p['new']) for p in mod['patches']] == [(p['addr'], p['new']) for p in infopatch.patches(img)[1]], \
            'mod.json patches differ from what infopatch builds now'
        mod['name'] = mod['name'] + '；' + menupatch.STEP_NAME[6] + '；' + hotpatch.STEP_NAME + '；' + STEP_NAME
        mod['patches'] = out
        mod['replace'] = {'LUTS/PROCESS/LUTS': LUTS_FILE}
        json.dump(mod, open(args.out, 'w'), ensure_ascii=False, indent=1)
        print('wrote', args.out)
