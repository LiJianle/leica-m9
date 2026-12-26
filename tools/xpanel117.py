#!/usr/bin/env python3
"""Step 117 (the owner, 2026-12-24): new look of the DELETE quick panel, design 32 「带设定」 of round 4.

The owner picked 11 -> 25 -> 32 of 40 drafts (work/designs/十字菜单_*), then 「中文有点拥挤」: more room between the lines and between
the characters (work/designs/十字菜单_32号_行距对比.png). Keys, functions and timing are those of steps 92 / 100 / 111; only what is
drawn changes:
- the chosen value in the middle, in dots; two options above and two below it (the list the up / down keys walk through)
- left / right: the neighbour functions as a 13 x 13 dot icon with the value they have now
- top: name of the function, "4/10"; bottom: one dot per option, the present one red
The dots are ordinary glyphs in FONT1 (tools/dotfont117.py), so the camera draws them with its normal text function.
A value with other characters (Japanese, Russian ...) or wider than MAXW is written in FONT2 / FONT1 as before.

Hook: pn_draw (step 92, 0xc20ec) clears the screen, then CALL pd_draw instead of drawing the old card, and returns.
The old drawing pieces (pn_d2, pn_d3, pn_sides, pn_side, pn_pv, pn_tri, pn_x2, pn_px, pn_big, pn_asc, pn_bign, pn_big2, pn_cvt, pn_lat)
are not called any more: their patches are taken out (stock dead code again) and the room is used for the new ones.

    python3 tools/xpanel117.py mods/m9-plus/mod-menu116.json mods/m9-plus/mod-menu117.json
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bfasm
import dotfont117 as dot
import infocells as ic
from bfasm import Asm, hexs, regnum
from freespace import free
from infocells import call_target
from infopatch import FONT1, FONT2
from menupatch import SUB, WHITE, rgb
from pixopts import ROOT, built_image, put
from xpanel92 import helpers

BASE = 0x20000
STEP_NAME = '第 117 步：DELETE 十字面板换成点阵样式（当前值居中，上下各两档，左右功能带当前设定）'
OLD = ('pn_d2', 'pn_d3', 'pn_sides', 'pn_side', 'pn_pv', 'pn_tri', 'pn_x2', 'pn_px', 'pn_big', 'pn_asc', 'pn_bign', 'pn_big2', 'pn_cvt', 'pn_lat')
PN_DRAW, HOOK, HOOK_END = 0xc20ec, 0xc213a, 0xc2176
PN_CHG, CHG, CHG_END = 0x2d97c, 0x2d99a, 0x2d9b8         # set by the check in build(): pn_chg after ic_opt; its UNLINK
PN_ITEM, PN_NAME, PN_CT, QK_N = 0x2d9be, 0xc2740, 0xc2756, 0x98d6c
FMT_IN = 0xf4a00                                    # "%d/%d"
ISO, WB, LENS, PROFILE = 0, 1, 5, 13
# geometry
CY, SIDE_DX, MAXW, SIDE_W = 121, 122, 164, 76       # middle line; icons at 160 -+ SIDE_DX; widest dot text / side value
PLAIN_W, OPT_W = 198, 300                           # widest value in ordinary letters (between the icons) / option above or below
GREY1, GREY2, DOTC, RED = rgb('#aaaab0'), rgb('#64646a'), rgb('#58585e'), rgb('#e20613')
TOPS = {-2: (CY - 75 - 14, GREY2), -1: (CY - 47 - 14, GREY1), 1: (CY + 47 - 14, GREY1), 2: (CY + 75 - 14, GREY2)}   # ic_fit tops
NAME_X, NAME_TOP, NUM_R, NUM_PEN = 12, 4, 308, 9
SPAN, STEP, DOT_Y = 200, 22, 224


class Asm(Asm):
    def li(self, d, v):
        """as bfasm's li, but 16 bit signed constants in one 4 byte instruction (Rn = v (X))"""
        g, n = regnum(d); sv = (v & 0xffffffff) - (1 << 32 if v & 0x80000000 else 0)
        if not -64 <= sv < 64 and -0x8000 <= sv < 0x8000: self._emit(4, lambda pc: [0xe120 | g << 3 | n, sv & 0xffff], f'{d} = {hexs(sv)} (X);')
        else: super().li(d, v)


def makers(X):
    M = []

    def piece(fn):
        M.append((fn.__name__, fn)); return fn

    @piece
    def pd_data(o, G):                                # present option entry, its number, how many; tops / colours of the four options
        a = Asm(o); a.label('pd_cur'); a.data(bytes(12))
        a.label('pd_tab'); a.data(b''.join(struct.pack('<2I', *TOPS.get(k, (0, 0))) for k in range(-2, 3)))
        return a

    @piece
    def pd_zh(o, G):                                  # characters with dot glyphs, ends with 0
        a = Asm(o); a.label('pd_zh'); a.data(struct.pack(f'<{len(dot.ZH) + 1}H', *map(ord, dot.ZH), 0)); return a

    @piece
    def pd_draw(o, G):                                # called by pn_draw on the cleared screen
        a = Asm(o); a.label('pd_draw')
        a.push(7); a.link(0xc)
        a.li('R0', 0); a.call(PN_ITEM); a.mov('R7', 'R0')
        a.call(G['pd_idx'])
        for f in ('pd_head', 'pd_opts', 'pd_val'):
            a.mov('R0', 'R7'); a.call(G[f])
        a.li('P0', QK_N); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 1); a.if_cc('dr_d')       # the only function: no neighbours
        a.li('R0', -1); a.call(G['pd_side']); a.li('R0', 1); a.call(G['pd_side'])
        a.label('dr_d'); a.call(G['pd_dots'])
        a.unlink(); a.pop(7); a.rts()
        return a

    @piece
    def pd_nth(o, G):
        # pd_nth(R0 item, R1 k) -> R0 the item's k-th option entry or 0: the options ic_opt steps through (lens: 自动 first;
        # white balance without the grey card entry, profiles without 速写, unless that is the present one)
        a = Asm(o); a.label('pd_nth')
        a.link(0x14); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.li('R2', LENS); a.cmp('R0', '==', 'R2'); a.if_cc('nt_g', neg=True)
        a.li('R0', ic.DET_AUTO); a.cmp('R1', '==', 0); a.if_cc('nt_r')
        a.add7('R1', -1); a.st32('FP', -8, 'R1')
        a.label('nt_g'); a.ld32('R0', 'FP', -4); a.call(X['ic_rec']); a.ld32('P1', 'P0', 8); a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8)
        a.label('nt_l'); a.ld32('R2', 'P1', 0); a.cmp('R2', '==', 0); a.if_cc('nt_0')
        a.ld32('R2', 'P1', 4); a.li('R3', WB); a.cmp('R0', '==', 'R3'); a.li('R3', ic.WB_SKIP); a.if_cc('nt_c')
        a.li('R3', PROFILE); a.cmp('R0', '==', 'R3'); a.li('R3', 1); a.if_cc('nt_k', neg=True)
        a.label('nt_c'); a.cmp('R2', '==', 'R3'); a.if_cc('nt_k', neg=True)
        a.li('P0', G['pd_cur']); a.ld32('R2', 'P0', 0); a.mov('R3', 'P1'); a.cmp('R2', '==', 'R3'); a.if_cc('nt_n', neg=True)
        a.label('nt_k'); a.cmp('R1', '==', 0); a.if_cc('nt_h'); a.add7('R1', -1)
        a.label('nt_n'); a.add7('P1', 20); a.jump_s('nt_l')
        a.label('nt_h'); a.mov('R0', 'P1'); a.jump_s('nt_r')
        a.label('nt_0'); a.li('R0', 0)
        a.label('nt_r'); a.unlink(); a.rts()
        return a

    @piece
    def pd_idx(o, G):                                 # pd_idx(R0 item): pd_cur = {present entry, its number or -1, number of options}
        a = Asm(o); a.label('pd_idx')
        a.push(6); a.link(0xc); a.mov('R7', 'R0')
        a.li('R1', 0); a.call(X['ic_opt']); a.li('P0', G['pd_cur']); a.st32('P0', 0, 'R0'); a.li('R0', -1); a.st32('P0', 4, 'R0')
        a.li('R6', 0)
        a.label('ix_l'); a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(G['pd_nth']); a.li('P0', G['pd_cur'])
        a.cmp('R0', '==', 0); a.if_cc('ix_e')
        a.ld32('R1', 'P0', 0); a.cmp('R0', '==', 'R1'); a.if_cc('ix_n', neg=True); a.st32('P0', 4, 'R6')
        a.label('ix_n'); a.add7('R6', 1); a.li('R0', 99); a.cmp('R6', '<', 'R0'); a.if_cc('ix_l')
        a.label('ix_e'); a.st32('P0', 8, 'R6'); a.unlink(); a.pop(6); a.rts()
        return a

    @piece
    def pd_head(o, G):                                # name of the function, "4/10"
        a = Asm(o); a.label('pd_head')
        a.push(4, None); a.link(0x28)
        a.call(PN_NAME); a.li('R1', NAME_X); a.li('R2', NAME_TOP); a.li('R3', FONT1); a.li('P0', 200); a.li('R4', WHITE); a.call(X['ic_fit'])
        a.li('P0', G['pd_cur']); a.ld32('R2', 'P0', 4); a.cmp('R2', '<', 0); a.if_cc('hd_r'); a.add7('R2', 1)
        a.ld32('R0', 'P0', 8); a.st32('SP', 0xc, 'R0'); a.mov('R7', 'FP'); a.add7('R7', -0x18); a.mov('R0', 'R7'); a.li('R1', FMT_IN); a.call(ic.SPRINTF)
        a.mov('R0', 'R7'); a.li('R1', FONT1); a.call(X['tw']); a.li('R1', NUM_R); a.sub('R1', 'R1', 'R0')
        a.mov('R0', 'R7'); a.li('R2', NUM_PEN); a.li('R3', FONT1); a.li('R4', GREY2); a.call(X['text'])
        a.label('hd_r'); a.unlink(); a.pop(4, None); a.rts()
        return a

    @piece
    def pd_opts(o, G):                                # the four options around the present one
        a = Asm(o); a.label('pd_opts')
        a.push(7); a.link(0xc); a.mov('R7', 'R0')
        for k in (-2, -1, 1, 2):
            a.mov('R0', 'R7'); a.li('R1', k); a.call(G['pd_one'])
        a.unlink(); a.pop(7); a.rts()
        return a

    @piece
    def pd_one(o, G):                                 # pd_one(R0 item, R1 k): option k places on, when the keys can go that way
        a = Asm(o); a.label('pd_one')
        a.push(4, None); a.link(0xc); a.mov('R7', 'R0'); a.mov('R6', 'R1')
        a.li('R1', 1); a.cmp('R6', '<', 0); a.if_cc('on_d', neg=True); a.li('R1', -1)
        a.label('on_d'); a.call(X['ic_opt']); a.cmp('R0', '==', 0); a.if_cc('on_r')
        a.li('P0', G['pd_cur']); a.ld32('R1', 'P0', 4); a.add('R1', 'R1', 'R6'); a.cmp('R1', '<', 0); a.if_cc('on_r')
        a.mov('R0', 'R7'); a.call(G['pd_nth']); a.cmp('R0', '==', 0); a.if_cc('on_r')
        a.mov('R1', 'R7'); a.call(X['ic_otext'])
        a.add7('R6', 2); a.shl('R6', 3); a.li('P0', G['pd_tab']); a.mov('P1', 'R6'); a.add('P0', 'P0', 'P1'); a.ld32('R2', 'P0', 0); a.ld32('R4', 'P0', 4)
        a.li('R1', 160); a.li('R3', FONT1); a.li('P0', OPT_W); a.call(PN_CT)
        a.label('on_r'); a.unlink(); a.pop(4, None); a.rts()
        return a

    @piece
    def pd_val(o, G):                                 # pd_val(R0 item): the present value, in dots when it can be
        a = Asm(o); a.label('pd_val')
        a.push(4, None); a.link(0xb0)                                 # text buffer FP-0x24, dot string FP-0x90 (up to 8 x 12 + 1), SP + 0..0xb = callee args
        a.mov('R1', 'FP'); a.add7('R1', -0x24); a.call(X['ic_val']); a.mov('R7', 'R0'); a.li('R6', 0); a.li('R4', WHITE)
        a.li('R5', -0x90); a.mov('R0', 'FP'); a.add('R5', 'R5', 'R0')
        a.label('vl_l'); a.mov('R0', 'R7'); a.mov('R1', 'R5'); a.mov('R2', 'R6'); a.call(G['pd_cvt']); a.cmp('R0', '==', 0); a.if_cc('vl_n')
        a.mov('R0', 'R5'); a.li('R1', FONT1); a.call(X['tw']); a.li('R1', MAXW); a.cmp('R0', '<=', 'R1'); a.if_cc('vl_n', neg=True)
        a.lsr('R0', 1); a.li('R1', 160); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'R5'); a.li('R2', CY - dot.MID); a.li('R3', FONT1); a.call(X['text']); a.jump_s('vl_r')
        a.label('vl_n'); a.add7('R6', 1); a.cmp('R6', '==', 3); a.if_cc('vl_l', neg=True)
        a.mov('R0', 'R7'); a.li('R1', 160); a.li('R2', CY - 13); a.li('R3', FONT2); a.li('P0', PLAIN_W); a.call(PN_CT)
        a.label('vl_r'); a.unlink(); a.pop(4, None); a.rts()
        return a

    @piece
    def pd_cvt(o, G):
        # pd_cvt(R0 text, R1 dst, R2 kind 0 large / 1 small ASCII dots, 2 Chinese) -> R0 1 = dst is the text in dot glyphs, 0 = not possible
        a = Asm(o); a.label('pd_cvt')
        a.cmp('R2', '==', 2); a.if_far(G['pd_cvz'])
        a.link(0xc); a.mov('P0', 'R0'); a.mov('P1', 'R1'); a.shl('R2', 7); a.li('R1', dot.FIG); a.add('R2', 'R2', 'R1'); a.li('R3', 16)
        a.label('cv_l'); a.ldb('R0', 'P0', 0); a.add7('P0', 1); a.cmp('R0', '==', 0); a.if_cc('cv_e')
        a.add7('R3', -1); a.cmp('R3', '==', 0); a.if_cc('cv_n')
        a.li('R1', 0x80); a.cmp('R0', '<u', 'R1'); a.if_cc('cv_a')
        a.li('R1', 0xc2); a.cmp('R0', '==', 'R1'); a.if_cc('cv_n', neg=True)                                                     # plus-minus C2 B1
        a.ldb('R0', 'P0', 0); a.add7('P0', 1); a.li('R1', 0xb1); a.cmp('R0', '==', 'R1'); a.if_cc('cv_n', neg=True); a.li('R0', 0x7f); a.jump_s('cv_p')
        a.label('cv_a'); a.li('R1', 0x20); a.cmp('R0', '<u', 'R1'); a.if_cc('cv_n')
        a.btst('R2', 7); a.li('R1', 0x7f); a.if_cc('cv_t'); a.li('R1', 0x60)                                                     # no small letters in the large dots
        a.label('cv_t'); a.cmp('R0', '<u', 'R1'); a.if_cc('cv_n', neg=True)
        a.label('cv_p'); a.add('R0', 'R0', 'R2'); a.call(G['pd_put']); a.jump_s('cv_l')
        a.label('cv_e'); a.stb('P1', 0, 'R0'); a.li('R0', 1); a.unlink(); a.rts()
        a.label('cv_n'); a.li('R0', 0); a.unlink(); a.rts()
        return a

    @piece
    def pd_cvz(o, G):                                 # kind 2: every character from pd_zh -> its four strips
        a = Asm(o); a.label('pd_cvz')
        a.link(0xc); a.mov('P0', 'R0'); a.mov('P1', 'R1'); a.li('R3', 9)
        a.label('cz_l'); a.ldb('R0', 'P0', 0); a.add7('P0', 1); a.cmp('R0', '==', 0); a.if_cc('cz_e')
        a.add7('R3', -1); a.cmp('R3', '==', 0); a.if_cc('cz_n')
        a.li('R1', 0x80); a.cmp('R0', '<u', 'R1'); a.if_cc('cz_f')
        a.li('R1', 0xe0); a.cmp('R0', '<u', 'R1'); a.if_cc('cz_n')
        a.shl('R0', 28); a.lsr('R0', 16); a.ldb('R1', 'P0', 0); a.shl('R1', 26); a.lsr('R1', 20); a.add('R0', 'R0', 'R1')
        a.ldb('R1', 'P0', 1); a.shl('R1', 26); a.lsr('R1', 26); a.add('R0', 'R0', 'R1'); a.add7('P0', 2)
        a.label('cz_f'); a.li('P2', G['pd_zh']); a.li('R2', 0)
        a.label('cz_s'); a.ldw('R1', 'P2', 0); a.cmp('R1', '==', 0); a.if_cc('cz_n'); a.cmp('R1', '==', 'R0'); a.if_cc('cz_h')
        a.add7('P2', 2); a.add7('R2', dot.CUT); a.jump_s('cz_s')
        a.label('cz_h'); a.li('R0', dot.HAN); a.add('R0', 'R0', 'R2')
        for k in range(dot.CUT):
            a.call(G['pd_put']); a.add7('R0', 1)
        a.jump_s('cz_l')
        a.label('cz_e'); a.stb('P1', 0, 'R0'); a.li('R0', 1); a.unlink(); a.rts()
        a.label('cz_n'); a.li('R0', 0); a.unlink(); a.rts()
        return a

    @piece
    def pd_put(o, G):                                 # pd_put(R0 code U+E000..EFFF, P1 dst): three UTF-8 bytes, P1 += 3; changes R1, P2 only (leaf)
        a = Asm(o); a.label('pd_put')
        a.mov('P2', 'R2'); a.li('R1', 0xee); a.stb('P1', 0, 'R1')
        a.li('R2', 0x80)
        a.mov('R1', 'R0'); a.shl('R1', 20); a.lsr('R1', 26); a.or_('R1', 'R1', 'R2'); a.stb('P1', 1, 'R1')
        a.mov('R1', 'R0'); a.shl('R1', 26); a.lsr('R1', 26); a.or_('R1', 'R1', 'R2'); a.stb('P1', 2, 'R1')
        a.add7('P1', 3); a.mov('R2', 'P2'); a.rts()
        return a

    @piece
    def pd_side(o, G):                                # pd_side(R0 -1 / +1): the neighbour's icon and present value
        a = Asm(o); a.label('pd_side')
        a.push(4, None); a.link(0x38)
        a.li('R5', SIDE_DX); a.mul('R5', 'R0'); a.li('R1', 160); a.add('R5', 'R5', 'R1')
        a.call(PN_ITEM); a.mov('R6', 'R0')
        a.shl('R0', 16); a.li('R1', utf(dot.ICON)); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0')
        a.mov('R0', 'FP'); a.add7('R0', -4); a.mov('R1', 'R5'); a.add7('R1', -20); a.li('R2', CY - 12 - dot.MID); a.li('R3', FONT1); a.li('R4', SUB); a.call(X['text'])
        a.mov('R0', 'R6'); a.mov('R1', 'FP'); a.add7('R1', -0x28); a.call(X['ic_val'])
        a.mov('R1', 'R5'); a.li('R2', CY + 21 - 14); a.li('R3', FONT1); a.li('P0', SIDE_W); a.li('R4', WHITE); a.call(PN_CT)
        a.unlink(); a.pop(4, None); a.rts()
        return a

    @piece
    def pd_apl(o, G):
        # called by pn_chg with R0 = the option entry to choose, item at its FP - 8: as the INFO card does it, a lens needs 镜头检测 = Manual
        # first and 自动 is a value of 镜头检测 (until step 116 the panel only set the lens number, so 镜头 never changed there)
        a = Asm(o); a.label('pd_apl')
        a.push(6); a.ld32('R7', 'FP', -8); a.link(0xc); a.mov('R6', 'R0')
        a.li('R0', LENS); a.cmp('R7', '==', 'R0'); a.if_cc('ap_v', neg=True)
        a.li('R0', ic.DET_TAB + 60); a.cmp('R6', '<u', 'R0'); a.if_cc('ap_l', neg=True)
        a.mov('P0', 'R6'); a.ld32('R1', 'P0', 4); a.jump_s('ap_d')
        a.label('ap_l'); a.li('R0', ic.ID_LENS_DET); a.call(X['ic_getv']); a.li('R1', ic.LENS_MANUAL); a.cmp('R0', '==', 'R1'); a.if_cc('ap_v'); a.li('R7', 0x80 | LENS)
        a.label('ap_d'); a.li('R0', ic.ID_LENS_DET); a.call(X['ic_apply']); a.li('R0', 0x80 | LENS); a.cmp('R7', '==', 'R0'); a.if_cc('ap_r', neg=True); a.li('R7', LENS)
        a.label('ap_v'); a.mov('R0', 'R7'); a.call(X['ic_rec']); a.ld32('R0', 'P0', 4); a.mov('P1', 'R6'); a.ld32('R1', 'P1', 4); a.call(X['ic_apply'])
        a.label('ap_r'); a.unlink(); a.pop(6); a.rts()
        return a

    @piece
    def pd_dots(o, G):                                # one dot per option, the present one red
        a = Asm(o); a.label('pd_dots')
        a.push(4, 5); a.link(0x14)
        a.li('P5', G['pd_cur']); a.ld32('R6', 'P5', 8); a.add7('R6', -1); a.cmp('R6', '<=', 0); a.if_cc('dt_r')      # R6 = options - 1
        a.ld32('R0', 'P5', 4); a.cmp('R0', '<', 0); a.if_cc('dt_r')
        a.li('R5', STEP); a.mul('R5', 'R6'); a.li('R0', SPAN); a.cmp('R5', '<', 'R0'); a.if_cc('dt_s'); a.mov('R5', 'R0')
        a.label('dt_s'); a.li('R7', 0)
        a.label('dt_l'); a.li('R4', DOTC); a.li('R1', utf(dot.DOT)); a.ld32('R0', 'P5', 4); a.cmp('R0', '==', 'R7'); a.if_cc('dt_n', neg=True)
        a.li('R4', RED); a.li('R1', utf(dot.DOT + 1))
        a.label('dt_n'); a.st32('FP', -4, 'R1')
        a.mov('R0', 'R5'); a.mul('R0', 'R7'); a.mov('R1', 'R6'); a.call(ic.UDIV)
        a.mov('R1', 'R5'); a.lsr('R1', 1); a.sub('R1', 'R0', 'R1'); a.li('R0', 160 - 4); a.add('R1', 'R1', 'R0')
        a.mov('R0', 'FP'); a.add7('R0', -4); a.li('R2', DOT_Y - dot.MID); a.li('R3', FONT1); a.call(X['text'])
        a.add7('R7', 1); a.cmp('R7', '<=', 'R6'); a.if_cc('dt_l')
        a.label('dt_r'); a.unlink(); a.pop(4, 5); a.rts()
        return a
    return M


def utf(c): return int.from_bytes(chr(c).encode(), 'little')         # as a little-endian word with its 0 at the end


def check_texts(m, img):
    """every Chinese option text of the twelve functions has dot glyphs and none is too wide for them"""
    from m9fw import lang_code, parse_trans
    import quick100 as q
    T = {lang_code(r): dict(p) for r, p in parse_trans(open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'TRANS'), 'rb').read())[1]}
    w = lambda x: struct.unpack_from('<I', img, x - BASE)[0]; s = lambda x: bytes(img[x - BASE:img.index(b'\0', x - BASE)]).decode()
    short = {'DNG & JPG fine': 'DNG+fine', 'DNG & JPG basic': 'DNG+bas.'}; n = 0
    G = dot.all_glyphs()
    for k in q.ORDER:
        assert k in dot.ICONS, k
        x = w(q.ITEMS + 16 * k + 8); texts = []
        if BASE <= x < BASE + len(img):
            while w(x): texts.append(s(w(x))); x += 20
        else: texts = {ISO: ['AUTO ISO', 'PULL 80'], LENS: ['Auto', 'Uncoded']}[k]           # lists built in RAM: these, figures, lens names
        for t in texts:
            t = short.get(t, t)
            for lang in ('zh_s', 'zh'):
                v = m['text_add'][lang].get(t) or T[lang].get(t) or t
                if v in ('p1', 'p2', 'p3', 'p4'): continue                      # replaced by the saved names
                if all(c < '\x7f' or c == '±' for c in v): n += 1; continue
                assert set(v) <= set(dot.ZH), (v, set(v) - set(dot.ZH))
                width = sum(G[dot.HAN + dot.CUT * dot.ZH.index(c) + j][0] for c in v for j in range(dot.CUT)); assert width <= MAXW and len(v) <= 8, (v, width); n += 1; assert 1 + len(v) * 3 * dot.CUT <= 0x90 - 0x24
    print(n, 'Chinese option texts have dot glyphs')


def take_out(m, img):
    """drop the old drawing pieces, after checking that nothing but themselves and the old card code calls them"""
    old = [p for p in m['patches'] if p['file'] == 'BF547' and any(f'：{n}（' in p.get('note', '') for n in OLD)]; assert len(old) == len(OLD), len(old)
    sp = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in old] + [(HOOK, HOOK_END)]
    inside = lambda x: any(a <= x < b for a, b in sp[:-1])
    for x in range(BASE, BASE + len(img) - 4, 2):                             # CALL / JUMP.L into them (a data word that looks like one is fine only inside them)
        if img[x + 1 - BASE] in (0xe2, 0xe3) and inside(call_target(img, x)): assert any(a <= x < b for a, b in sp), hex(x)
    for a, b in sp[:-1]:
        i = bytes(img).find(struct.pack('<I', a)); assert i < 0, (hex(a), hex(i + BASE))                                   # nor a pointer to one
        lohi = bfasm.Asm(0); lohi.li('P2', a); assert bytes(img).find(lohi.assemble()[:4]) < 0 or a & 0xffff == 0, hex(a)
    m['patches'] = [p for p in m['patches'] if p not in old]
    print('taken out:', sum(b - a for a, b in sp[:-1]), 'bytes of the old panel')


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    X = helpers(img, stock); X['text'] = ic.helpers(stock)[0]['text']
    t = bfasm.Asm(0); t.li('R0', 95); t.li('R1', 14)                                 # pn_draw: the old card starts here, ends before UNLINK
    card = t.assemble(); assert at(img, HOOK, len(card)) == card and call_target(img, HOOK - 4) == X['fillr'] and call_target(img, 0xc216e) == 0x6b8c0
    assert at(img, HOOK_END, 4) == bytes.fromhex('01e80000') and call_target(img, 0xc216a) == PN_ITEM and call_target(img, PN_CT + 0x5e) == X['ic_fit']
    assert call_target(img, PN_NAME + 4) == X['ic_rec'] and at(img, FMT_IN, 6) == b'%d/%d\0' and struct.unpack_from('<I', img, QK_N - BASE)[0] == 10
    assert (WHITE, SUB, RED) == (rgb('#ffffff'), rgb('#8e8e94'), rgb('#e20613'))
    t = bfasm.Asm(0); t.mov('P1', 'R0'); t.ld32('R1', 'P1', 4); t.st32('FP', -4, 'R1'); t.ld32('R0', 'FP', -8); chg = t.assemble()
    assert at(img, CHG, len(chg)) == chg and call_target(img, CHG_END - 4) == X['ic_apply'] and at(img, CHG_END, 4) == bytes.fromhex('01e80000') and call_target(img, CHG - 8) == X['ic_opt'], 'pn_chg'
    check_texts(m, img)
    take_out(m, img); img = built_image(m)
    with tempfile.NamedTemporaryFile('w', suffix='.json', dir=os.path.dirname(os.path.abspath(base_mod))) as t: json.dump(m, t); t.flush(); room = free(t.name, 32)
    M = makers(X); names = ('pd_cur', 'pd_tab', *[n for n, _ in M if n != 'pd_data'])
    dummy = dict.fromkeys(names, 0x100000); G = dict(dummy); regions = [[lo + (-lo) % 4, hi] for lo, hi in room]; where = {}
    print({n: len(mk(0x100000, dummy).assemble()) for n, mk in M}, 'room', [b - a for a, b in regions][:12])
    for n, k in sorted(((n, len(mk(0x100000, dummy).assemble())) for n, mk in M), key=lambda t: -t[1]):     # biggest first, tightest place
        r = min((r for r in regions if r[1] - r[0] >= k), key=lambda r: r[1] - r[0], default=None); assert r, (n, k)
        where[n] = r[0]; r[0] += k + (-k) % 4
    for n, mk in M:
        t = mk(where[n], dummy); t.assemble(); G.update({l: t.addr(l) for l in names if l in t.labels})
    total = 0
    for n, mk in M:
        a = mk(where[n], G); code = a.assemble(); a.verify(); lo = where[n]; total += len(code)
        assert at(img, lo, len(code)) == at(stock, lo, len(code)), hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 117 步：{n}（{len(code)} 字节，没人调用的原厂代码，tools/freespace.py）'})
    c = Asm(HOOK); c.call(G['pd_draw']); c.jump_s(HOOK_END); nb = c.assemble(); c.verify()
    put(m, HOOK, at(img, HOOK, len(nb)), nb, '第 117 步：清屏后画新面板 pd_draw，旧卡片不再画')
    c = Asm(CHG); c.call(G['pd_apl']); c.jump_s(CHG_END); nb = c.assemble(); c.verify()
    put(m, CHG, at(img, CHG, len(nb)), nb, '第 117 步：选值改走 pd_apl（镜头先把镜头检测设成手动）')
    f = dot.add(open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), m['replace']['GUI/FONT1']), 'rb').read())
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), 'FONT1-t117'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t117'
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(total, 'bytes:', ', '.join(f'{n}@{where[n]:#x}' for n, _ in M))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
