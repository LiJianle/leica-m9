#!/usr/bin/env python3
"""Step 129 (the owner, 2026-12-26): 「delete 页面选择功能也感觉难受  这么多选择   可以这样  就给3 个档位 每个点击后小菜单选择功能      delete 页原本
下面的小圆点也就不需要了」, 「可以类似 info 页的设置  但是不要一样」, 「设置面板选 1」, 「这两个就改为功能名吧」, 「暗一点 文字」.

The DELETE panel holds three functions instead of up to twelve:
  - it opens with the middle one in the centre, left / right turn the three round; no dots at the bottom any more
  - below the two icons at the sides stands the name of the function (small, the grey of the icons), not its value
Its page (MENU, 快捷操作, DELETE 快调面板) shows the panel's three places instead of thirteen rows:
  - left / right (wheel) choose a place: red corners, white; SET opens a small menu with all twelve functions in two columns, the
    ones in the panel marked with a red dot (「我们不用写左中右 … 列表里用红点表示已经被选就行」); arrows / wheel move, SET takes the function (one that already has a place: the two change
    places), MENU closes the menu
  - up / down go to the row 「按住 DELETE 打开」 below, SET or right switches it; MENU (left on that row) goes back
Stored where the shown functions were (the word qk_cfg of step 100): bits 0-11 = three numbers in ORDER, bit 23 = 「these are places」.
A settings record from an older build has bit 23 clear: the present places stay (first start: 白平衡 / 曝光补偿 / 胶片风格). An older build
that reads a new record shows some of its twelve functions, nothing worse.

The page is the MENU list with one row; everything above the row is drawn by us after the list, and all keys come to us first. The
stock selection must never be moved to a row that is not visible (0x5420c would scroll for ever), so the list keeps its only row
selected and we write the row's highlight flag ourselves.

    python3 tools/panel3_129.py BASE.json OUT.json        (BASE = mod-menu128.json)
"""
import json
import os
import re
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np

import cfix111 as c1
import dotfont117 as dot
import infocells as ic
import panel126 as p6
import panelfont126 as pf
import panelfont129 as pn
import quick100 as q
import quickgroup128 as g8
import swprof118 as s1
import xpanel117 as xp
from codecheck import listing
from freespace import free
from infocells import call_target
from infopatch import FONT1
from menupatch import SUB, WHITE, pen
from pixopts import ROOT, built_image, put
from xpanel117 import Asm
from xpanel92 import helpers

BASE = 0x20000
DATA = 0xe3000                                              # from here on no program code
MARK = '第 129 步'
STEP_NAME = MARK + '：DELETE 面板只留左、中、右三个功能，两侧写功能名，去掉圆点；设置页改成三个位置，SET 弹出小菜单选功能'
FLAG, KEEP = 1 << 23, 0x7f0000                              # qk_cfg: places are stored; panel off + choices of C / 自拍档
PLACES = (q.WB, q.EV, q.FILM)
DEF = FLAG | sum(q.ORDER.index(k) << 4 * i for i, k in enumerate(PLACES))
N_ID = 6                                                    # 0x10e0 .. 0x10e5: two unused, the switch, the three places
X0, DX, Y_ICON, Y_NAME, Y_HINT, NAME_W = 53, 107, 96, 135, 185, 100      # the three places
ROW_TOP, ROW_END = 202, 236                                 # the row below them
BX, BY, BW, BH, TOP, COL, IW, IH = 20, 45, 280, 188, 49, (26, 162), 132, 30     # the small menu, its two columns
rgb = lambda c: (c & 0xff) << 24 | (c >> 8 & 0xff) << 16 | (c >> 16) << 8
FILL, EDGE, PICK, RED, TXT = rgb(0x161618), rgb(0x5a5a60), rgb(0x2e2e33), xp.RED, rgb(0xc4c4ca)
OPEN, LAST, TOG, BACK = 4, 5, 6, 7                          # what a key does on the page; 0 .. 3: go to that place / the row
KEYS = {'l': (2, 0, 1, BACK), 'r': (1, 2, 0, TOG), 'u': (3, 3, 3, LAST), 'd': (3, 3, 3, LAST), 'c': (3, 0, 1, 2), 'w': (1, 2, 3, 0),
        's': (OPEN, OPEN, OPEN, TOG), 'm': (BACK,) * 4}
MOVES = {'u': 11, 'c': 11, 'd': 1, 'w': 1, 'l': 6, 'r': 6}  # in the small menu, modulo 12
OLD_KEY = q.OLD[q.SLOT_LKEY]
CASE_M, ROOT_M = q.ROOT_X - 4 * (ord('x') - ord('m')), 0x49b60      # root key switch: table entry of MENU, its stock code
T_HINT, T_DOT = 'SET: change', chr(dot.DOT + 1)
TEXTS = {T_HINT: ('SET 换功能', 'SET 換功能')}
utf = xp.utf


# ---------------------------------------------------------------- pieces of older steps, written anew at their place
def q_data(a, G):                                           # qk_cfg, qk_n, qk_tb, qk_ord, qk_build (leaf): ring = the three places, the middle one present
    a.label('qk_cfg'); a.data(struct.pack('<3I', DEF, 3, 0)); a.label('qk_ord'); a.data(bytes(q.ORDER))
    a.label('qk_build')
    a.la('P0', 'qk_cfg'); a.ld32('R2', 'P0', 0); a.li('P2', q.PN_RING); a.li('R3', 3)
    a.label('b_l'); a.li('R1', 15); a.and_('R0', 'R2', 'R1'); a.li('R1', len(q.ORDER)); a.cmp('R0', '<u', 'R1'); a.if_cc('b_o'); a.li('R0', 0)
    a.label('b_o'); a.la('P0', 'qk_ord'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0); a.stb('P2', 0, 'R0')
    a.add7('P2', 1); a.lsr('R2', 4); a.add7('R3', -1); a.cmp('R3', '==', 0); a.if_cc('b_l', neg=True)
    a.li('P0', q.PN_POS); a.li('R0', 1); a.st32('P0', 0, 'R0'); a.rts()


def q_get(a, G):                                            # R0 obj, R1 id, R2 -> u32 out
    a.label('qk_get')
    a.mov('P1', 'R0'); a.li('R0', q.ID_QUICK); a.sub('R3', 'R1', 'R0'); a.li('R0', N_ID); a.cmp('R3', '<u', 'R0'); a.mov('R0', 'P1'); a.if_far(q.OLD_GET, neg=True)
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.li('R1', 0); a.cmp('R3', '<u', 2); a.if_cc('g_st')
    a.cmp('R3', '==', 2); a.if_cc('g_it', neg=True)
    a.lsr('R0', q.OFF_BIT); a.li('R1', 1); a.and_('R0', 'R0', 'R1'); a.sub('R1', 'R1', 'R0'); a.jump_s('g_st')
    a.label('g_it'); a.add7('R3', -3); a.shl('R3', 2); a.lsr_r('R0', 'R3'); a.li('R1', 15); a.and_('R1', 'R0', 'R1')
    a.label('g_st'); a.mov('P0', 'R2'); a.st32('P0', 0, 'R1'); a.li('R0', 0); a.rts()


def q_disp(a, G):                                           # R0 obj, R1 id, R2 value
    a.label('qk_disp')
    a.mov('P1', 'R0'); a.li('R0', q.ID_QUICK); a.sub('R3', 'R1', 'R0'); a.li('R0', N_ID); a.cmp('R3', '<u', 'R0'); a.mov('R0', 'P1'); a.if_far(q.OLD_DISP, neg=True)
    a.cmp('R3', '<u', 2); a.if_cc('d_r')
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.link(0xc)
    a.cmp('R3', '==', 2); a.if_cc('d_it', neg=True)
    a.li('R1', 1 << q.OFF_BIT); a.or_('R0', 'R0', 'R1'); a.cmp('R2', '==', 0); a.if_cc('d_put'); a.sub('R0', 'R0', 'R1'); a.jump_s('d_put')
    a.label('d_it'); a.add7('R3', -3); a.call(G['pk_put'])
    a.label('d_put'); a.st32('P0', 0, 'R0'); a.call(G['qk_build']); a.unlink()
    a.label('d_r'); a.li('R0', 0); a.rts()


def q_des(a, G):                                            # CALL at 0x75030, R4 = TLV context, R7 = stock result (kept)
    a.label('qk_des')
    a.cmp('R7', '<', 0); a.if_far(q.OLD_DES)
    a.link(0x14); a.mov('R0', 'SP'); a.add7('R0', 0x10); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R4'); a.li('R1', q.TAG); a.li('R2', 4); a.call(q.TLV_GET)
    a.cmp('R0', '==', 0); a.if_cc('ds_r', neg=True)
    a.ld32('R1', 'SP', 0x10); a.call(G['pk_load'])
    a.label('ds_r'); a.unlink(); a.jump_l(q.OLD_DES)


def q_keys(a, G):                                           # DELETE opens the panel (switched off: stock), always with the middle function
    a.label('qk_root')
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.li('R1', 1 << q.OFF_BIT); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0); a.if_far(q.STOCK_X, neg=True)
    a.li('P0', q.PN_POS); a.li('R0', 1); a.st32('P0', 0, 'R0'); a.jump_l(q.PN_ROOT)
    for _ in range(3): a.nop()                              # qk_ikey stays where the key slot of the INFO page points to
    a.label('qk_ikey')                                      # INFO page key (R0 page, R1 key): DELETE while the panel is closed
    a.li('R2', 0xff); a.and_('R2', 'R1', 'R2'); a.li('R3', ord('x')); a.cmp('R2', '==', 'R3'); a.if_far(q.PN_KEY, neg=True)
    a.li('P0', q.PN_ON); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_far(q.PN_KEY, neg=True)
    a.li('P0', G['qk_cfg']); a.ld32('R2', 'P0', 0); a.li('R3', 1 << q.OFF_BIT); a.and_('R2', 'R2', 'R3'); a.cmp('R2', '==', 0); a.if_far(q.OLD_IKEY, neg=True)
    a.li('P0', q.PN_POS); a.li('R2', 1); a.st32('P0', 0, 'R2'); a.jump_l(q.PN_KEY)


def pd_draw(a, G):                                          # called by pn_draw on the cleared screen
    a.label('pd_draw')
    a.push(7); a.link(0xc); a.li('R0', 0); a.call(q.PN_ITEM); a.mov('R7', 'R0'); a.call(G['pd_idx'])
    for f in ('pd_head', 'pd_opts', 'pd_val'): a.mov('R0', 'R7'); a.call(G[f])
    a.li('R0', -1); a.call(G['pd_side']); a.li('R0', 1); a.call(G['pd_side']); a.unlink(); a.pop(7); a.rts()


def pd_sval(a, G, X):                                       # pd_sval(R0 item, R1 middle): the function's name, small, in the grey of the icon
    BUF = p6.BUF; y = p6.CY + p6.SIDE_DY
    a.label('pd_sval')
    a.push(4, None); a.link(0x28 + BUF + 0xc); a.mov('R5', 'R1')
    a.call(xp.PN_NAME); a.mov('R7', 'R0'); a.li('R4', SUB)
    a.li('R6', -(0x28 + BUF)); a.mov('R1', 'FP'); a.add('R6', 'R6', 'R1'); a.mov('R1', 'R6'); a.li('R2', G['pd_smn']); a.call(G['pd_map']); a.cmp('R0', '==', 0); a.if_cc('sd_p')
    a.mov('R0', 'R6'); a.li('R1', FONT1); a.call(X['tw']); a.li('R1', p6.SIDE_W); a.cmp('R0', '<=', 'R1'); a.if_cc('sd_p', neg=True)
    a.lsr('R0', 1); a.sub('R1', 'R5', 'R0'); a.mov('R0', 'R6'); a.li('R2', y - pf.SMID); a.li('R3', FONT1); a.call(X['text']); a.jump_s('sd_r')
    a.label('sd_p'); a.mov('R0', 'R7'); a.mov('R1', 'R5'); a.li('R2', y - 14); a.li('R3', FONT1); a.li('P0', p6.SIDE_W); a.call(xp.PN_CT)
    a.label('sd_r'); a.unlink(); a.pop(4, None); a.rts()


def gr_rowp(a, G):                                          # as in step 128; the place of the row comes from gr_pos
    a.label('gr_rowp')
    a.link(0x18); a.call(G['gr_pos'])
    a.li('R1', q.ROW_Y); a.cmp('R2', '<', 'R1'); a.if_cc('p_hide'); a.li('R1', q.ROWS_END); a.cmp('R1', '<', 'R0'); a.if_cc('p_hide')
    a.ld32('R1', 'P5', 0x2c); a.st32('SP', 0xc, 'R1'); a.st32('SP', 0x10, 'R0')
    a.mov('R0', 'P3'); a.ld32('R1', 'P5', 0x24); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 8); a.call_p('P2')
    a.li('R1', 0); a.cmp('R5', '==', 0); a.if_cc('p_v')
    a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 8); a.mov('R1', 'R5'); a.call_p('P2'); a.mov('R1', 'R0')
    a.label('p_v'); a.mov('R0', 'P3'); a.call(0x538e0); a.li('R1', 1); a.jump_s('p_set')
    a.label('p_hide'); a.li('R1', 0)
    a.label('p_set'); a.mov('R0', 'P3'); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 0x3c); a.call_p('P2')
    a.unlink(); a.rts()


# ---------------------------------------------------------------- new pieces
def pk_put(a, G):                                           # R0 qk_cfg, R2 number of a function, R3 place -> R0 with it; a function that has a place already changes with it (P0 kept)
    a.label('pk_put')
    a.li('R1', len(q.ORDER)); a.cmp('R2', '<u', 'R1'); a.if_cc('u_go'); a.rts()
    a.label('u_go'); a.push(4); a.li('R4', 15); a.shl('R3', 2); a.mov('R1', 'R0'); a.lsr_r('R1', 'R3'); a.and_('R1', 'R1', 'R4')
    a.li('R5', 0); a.li('R6', 8)
    a.label('u_l'); a.mov('R7', 'R0'); a.lsr_r('R7', 'R6'); a.and_('R7', 'R7', 'R4'); a.cmp('R7', '==', 'R2'); a.movcc('R7', 'R1'); a.cmp('R6', '==', 'R3'); a.movcc('R7', 'R2')
    a.shl('R5', 4); a.or_('R5', 'R5', 'R7'); a.add7('R6', -4); a.cmp('R6', '<', 0); a.if_cc('u_l', neg=True)
    a.lsr('R0', 12); a.shl('R0', 12); a.or_('R0', 'R0', 'R5'); a.pop(4); a.rts()


def pk_load(a, G):                                          # R1 the stored word: into qk_cfg; an older one has no places: ours stay
    a.label('pk_load')
    a.mov('R0', 'R1'); a.lsr('R0', 24); a.li('R2', q.MAGIC); a.cmp('R0', '==', 'R2'); a.if_cc('o_go'); a.rts()
    a.label('o_go'); a.li('P0', G['qk_cfg']); a.btst('R1', 23); a.if_cc('o_n')
    a.ld32('R2', 'P0', 0); a.li('R3', FLAG | 0xfff); a.and_('R2', 'R2', 'R3'); a.li('R3', KEEP); a.and_('R1', 'R1', 'R3'); a.or_('R1', 'R1', 'R2')
    a.label('o_n'); a.li('R3', FLAG | KEEP | 0xfff); a.and_('R1', 'R1', 'R3'); a.st32('P0', 0, 'R1'); a.jump_l(G['qk_build'])


def pg_st(a, G): a.label('pg_st'); a.data(struct.pack('<3i', 0, -1, 0))      # place 0 .. 2 or 3 = the row; line of the small menu, -1 = closed; the place before the row


def pg_open(a, G):                                          # in front of qn_open (P0 page, R0 list): the first place
    a.label('pg_open'); a.li('P1', G['pg_st']); a.li('R2', 0); a.st32('P1', 0, 'R2'); a.st32('P1', 8, 'R2'); a.jump_l(G['qn_open'])


def pg_root(a, G):                                          # root key switch, case MENU (it sets P1, R0 first): after a half-press MENU shows the page as it was, but with the small menu closed
    a.label('pg_root'); a.li('P1', G['pg_st']); a.li('R0', -1); a.st32('P1', 4, 'R0'); a.jump_l(ROOT_M)


def qn_tab2(a, G): a.label('qn_tab2'); a.li('R2', 1); a.st32('P0', 8, 'R2'); a.li('P0', G['qk_tb']); a.st32('P0', 0, 'R0'); a.rts()       # end of the table


def gr_pos(a, G):                                           # R7 top as the list has it -> R2 top, R0 end; hidden: R2 = 0 (leaf)
    a.label('gr_pos')
    a.li('P0', q.FM_MODE); a.ld32('R1', 'P0', 0); a.li('R2', 4); a.cmp('R1', '==', 'R2'); a.if_cc('g_4')
    a.mov('R2', 'R7'); a.mov('R0', 'R7'); a.add7('R0', q.ROW_H); a.cmp('R1', '==', 3); a.if_cc('g_1', neg=True)
    a.mov('R1', 'R7'); a.li('R3', -g8.FIRST); a.add('R1', 'R1', 'R3'); a.cmp('R1', '<', 0); a.if_cc('g_1')
    a.lsr('R1', 5); a.shl('R1', 1); a.add7('R2', g8.TOP - g8.FIRST); a.sub('R2', 'R2', 'R1'); a.mov('R0', 'R2'); a.add7('R0', g8.PITCH)
    a.label('g_1'); a.rts()
    a.label('g_4'); a.li('P0', G['pg_st']); a.ld32('R1', 'P0', 4); a.li('R0', ROW_END); a.li('R2', ROW_TOP); a.cmp('R1', '<', 0); a.if_cc('g_1'); a.li('R2', 0); a.rts()


# keys: frame of pg_key: R7 key, R6 place or line, R5 list, P4 row, P5 pg_st, FP-4 the key word
def pg_key(a, G):                                           # R0 list, R1 key, R3 its character, P2 row
    a.label('pg_key')
    a.push(5, 4); a.link(0x14); a.mov('R5', 'R0'); a.st32('FP', -4, 'R1'); a.mov('R7', 'R3'); a.mov('P4', 'P2'); a.li('P5', G['pg_st'])
    a.ld32('R6', 'P5', 4); a.cmp('R6', '<', 0); a.if_far(G['pg_kpop'], neg=True)
    a.ld32('R6', 'P5', 0); a.li('P1', G['pg_tab'])
    a.label('k_l'); a.ldb('R0', 'P1', 0); a.cmp('R0', '==', 0); a.if_far(G['pg_not']); a.cmp('R0', '==', 'R7'); a.if_cc('k_h'); a.add7('P1', 5); a.jump_s('k_l')
    a.label('k_h'); a.mov('P0', 'R6'); a.add('P1', 'P1', 'P0'); a.ldb('R0', 'P1', 1); a.jump_l(G['pg_go'])


def pg_tab(a, G):
    a.label('pg_tab'); a.data(b''.join(k.encode() + bytes(v) for k, v in KEYS.items()) + b'\0'); a.label('pg_tb2'); a.data(b''.join(k.encode() + bytes([v]) for k, v in MOVES.items()) + b'\0')


def pg_not(a, G):                                           # not one of ours: as before
    a.label('pg_not'); a.mov('R0', 'R5'); a.ld32('R1', 'FP', -4); a.mov('P2', 'P4'); a.unlink(); a.pop(5, 4); a.jump_l(OLD_KEY)


def pg_go(a, G):                                            # R0 = what to do (KEYS)
    a.label('pg_go')
    a.li('R1', OPEN); a.cmp('R0', '==', 'R1'); a.if_cc('o_pop'); a.li('R1', TOG); a.cmp('R0', '==', 'R1'); a.if_cc('o_tog'); a.li('R1', BACK); a.cmp('R0', '==', 'R1'); a.if_cc('o_bk')
    a.li('R1', LAST); a.cmp('R0', '==', 'R1'); a.if_cc('o_set', neg=True); a.ld32('R0', 'P5', 8)
    a.label('o_set'); a.st32('P5', 0, 'R0'); a.cmp('R0', '==', 3); a.if_cc('pg_shw'); a.st32('P5', 8, 'R0')
    a.label('pg_shw'); a.mov('R0', 'R5'); a.call(G['qn_show']); a.li('R0', 0); a.unlink(); a.pop(5, 4); a.rts()
    a.label('o_pop'); a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.shl('R6', 2); a.lsr_r('R0', 'R6'); a.li('R1', 15); a.and_('R0', 'R0', 'R1'); a.st32('P5', 4, 'R0'); a.jump_s('pg_shw')
    a.label('o_tog'); a.mov('R0', 'R5'); a.mov('P2', 'P4'); a.unlink(); a.pop(5, 4); a.jump_l(G['qn_tog'])
    a.label('o_bk'); a.mov('R0', 'R5'); a.unlink(); a.pop(5, 4); a.jump_l(G['qn_back'])


def pg_kpop(a, G):                                          # small menu open, R6 its line
    a.label('pg_kpop')
    a.li('P1', G['pg_tb2'])
    a.label('m_l'); a.ldb('R0', 'P1', 0); a.cmp('R0', '==', 0); a.if_cc('m_n'); a.cmp('R0', '==', 'R7'); a.if_cc('m_h'); a.add7('P1', 2); a.jump_s('m_l')
    a.label('m_h'); a.ldb('R0', 'P1', 1); a.add('R0', 'R0', 'R6'); a.li('R1', len(q.ORDER)); a.cmp('R0', '<', 'R1'); a.if_cc('m_o'); a.sub('R0', 'R0', 'R1')
    a.label('m_o'); a.st32('P5', 4, 'R0'); a.jump_l(G['pg_shw'])
    a.label('m_n'); a.li('R0', ord('s')); a.cmp('R7', '==', 'R0'); a.if_cc('m_t'); a.li('R0', ord('m')); a.cmp('R7', '==', 'R0'); a.if_far(G['pg_not'], neg=True)
    a.li('R0', -1); a.jump_s('m_o')
    a.label('m_t'); a.li('R0', -1); a.st32('P5', 4, 'R0'); a.ld32('R1', 'P5', 0); a.li('R0', q.ID_PK0); a.add('R1', 'R1', 'R0'); a.mov('R2', 'R6'); a.li('R0', 1); a.st32('SP', 0xc, 'R0')
    a.li('P2', q.UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0xc); a.call_p('P2'); a.jump_l(G['pg_shw'])      # the menu's own way to store a value


def pg_ldr(a, G):                                           # draw slot of the list (R0): as before, then on the DELETE page ours; the row's highlight = our choice
    a.label('pg_ldr')
    a.push(None, 5); a.link(0xc); a.mov('P5', 'R0'); a.call(G['qn_draw']); a.mov('R0', 'P5'); a.call(G['qn_is']); a.li('R2', 4); a.cmp('R3', '==', 'R2'); a.if_cc('l_r', neg=True)
    a.li('P0', G['pg_st']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 3); a.li('R1', 0); a.li('R2', 1); a.movcc('R1', 'R2')
    a.ld32('P1', 'P5', 0x2260); a.ld32('P1', 'P1', 0x18); a.stb('P1', 0x45, 'R1')
    a.ld32('R0', 'P0', 4); a.cmp('R0', '<', 0); a.if_cc('l_p'); a.call(G['pg_box']); a.jump_s('l_r')
    a.label('l_p'); a.call(G['pg_draw'])
    a.label('l_r'); a.li('R0', 0); a.unlink(); a.pop(None, 5); a.rts()


def pg_draw(a, G):                                          # the three places
    a.label('pg_draw')
    a.push(4, None); a.link(0x10); a.li('R7', 0); a.li('R6', X0)
    a.label('w_l'); a.li('P0', q.PN_RING); a.mov('P1', 'R7'); a.add('P0', 'P0', 'P1'); a.ldb('R5', 'P0', 0)
    a.li('R4', SUB); a.li('P0', G['pg_st']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R7'); a.if_cc('w_n', neg=True); a.li('R4', WHITE); a.mov('R0', 'R6'); a.call(G['pg_cor'])
    a.label('w_n'); a.mov('R0', 'R5'); a.shl('R0', 16); a.li('R1', utf(dot.ICON)); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0')
    a.mov('R0', 'FP'); a.add7('R0', -4); a.mov('R1', 'R6'); a.add7('R1', -20); a.li('R2', Y_ICON - dot.MID); a.li('R3', FONT1); a.call(G['text'])
    a.mov('R0', 'R5'); a.call(xp.PN_NAME); a.mov('R1', 'R6'); a.li('R2', Y_NAME - 14); a.li('R3', FONT1); a.li('P0', NAME_W); a.call(xp.PN_CT)
    a.add7('R6', 63); a.add7('R6', DX - 63); a.add7('R7', 1); a.cmp('R7', '==', 3); a.if_cc('w_l', neg=True)
    a.unlink(); a.pop(4, None); a.rts()


def pg_cor(a, G):                                           # red corners round the place in the middle of R0, 「SET 换功能」 below
    a.label('pg_cor')
    a.push(4, 5); a.link(0xc); a.mov('R7', 'R0'); a.li('P5', G['pg_ct']); a.li('R6', 8); a.li('R4', RED)
    a.label('c_l'); a.ldb('R0', 'P5', 0, signed=True); a.add('R0', 'R0', 'R7'); a.ldb('R1', 'P5', 1); a.ldb('R2', 'P5', 2); a.ldb('R3', 'P5', 3); a.call(G['fillr'])
    a.add7('P5', 4); a.add7('R6', -1); a.cmp('R6', '==', 0); a.if_cc('c_l', neg=True)
    a.li('R0', G['t_hint']); a.call(q.IC_TR); a.mov('R1', 'R7'); a.li('R2', Y_HINT - 14); a.li('R3', FONT1); a.li('P0', NAME_W); a.li('R4', SUB); a.call(xp.PN_CT)
    a.unlink(); a.pop(4, 5); a.rts()


def pg_ct(a, G):
    a.label('pg_ct')
    for s in ((-47, 58, 10, 2), (-47, 58, 2, 10), (37, 58, 10, 2), (45, 58, 2, 10), (-47, 164, 10, 2), (-47, 156, 2, 10), (37, 164, 10, 2), (45, 156, 2, 10)): a.data(struct.pack('<b3B', *s))


def pg_box(a, G):                                           # the small menu
    a.label('pg_box')
    a.push(4, None); a.link(0xc)
    for d, c in ((0, EDGE), (1, FILL)):
        a.li('R0', BX + d); a.li('R1', BY + d); a.li('R2', BW - 2 * d); a.li('R3', BH - 2 * d); a.li('P0', G['rt10']); a.li('R4', c); a.call(G['rr'])
    a.li('R7', 0)
    a.label('x_l'); a.mov('R0', 'R7'); a.call(G['pg_item']); a.add7('R7', 1); a.li('R0', len(q.ORDER)); a.cmp('R7', '==', 'R0'); a.if_cc('x_l', neg=True)
    a.unlink(); a.pop(4, None); a.rts()


def pg_item(a, G):                                          # line R0 of it: R7 number, R6 top, R5 left
    a.label('pg_item')
    a.push(4, None); a.link(0xc); a.mov('R7', 'R0'); a.li('R5', COL[0]); a.li('R1', 6); a.cmp('R0', '<', 'R1'); a.if_cc('i_1'); a.sub('R0', 'R0', 'R1'); a.li('R5', COL[1])
    a.label('i_1'); a.li('R6', IH); a.mul('R6', 'R0'); a.add7('R6', TOP); a.li('R4', TXT)
    a.li('P0', G['pg_st']); a.ld32('R0', 'P0', 4); a.cmp('R0', '==', 'R7'); a.if_cc('i_2', neg=True)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.li('R2', IW); a.li('R3', IH); a.li('R4', PICK); a.call(G['fillr'])
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.add7('R1', 6); a.li('R2', 3); a.li('R3', IH - 12); a.li('R4', RED); a.call(G['fillr']); a.li('R4', WHITE)
    a.label('i_2'); a.li('P0', G['qk_ord']); a.mov('P1', 'R7'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0); a.call(xp.PN_NAME)
    a.mov('R1', 'R5'); a.add7('R1', 10); a.mov('R2', 'R6'); a.add7('R2', pen(0, IH, FONT1)); a.li('R3', FONT1); a.call(G['text'])
    a.jump_l(G['pg_mark'])


def pg_mark(a, G):                                          # (frame of pg_item) a red dot at the right end when the function is in the panel
    a.label('pg_mark')
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.li('R1', 15); a.li('R3', 0)
    a.label('a_l'); a.and_('R2', 'R0', 'R1'); a.cmp('R2', '==', 'R7'); a.if_cc('a_h'); a.lsr('R0', 4); a.add7('R3', 1); a.cmp('R3', '==', 3); a.if_cc('a_l', neg=True); a.jump_s('a_r')
    a.label('a_h'); a.li('R0', G['t_dot']); a.mov('R1', 'R5'); a.li('R2', IW - 16); a.add('R1', 'R1', 'R2'); a.mov('R2', 'R6'); a.add7('R2', IH // 2 - dot.MID); a.li('R3', FONT1); a.li('R4', RED); a.call(G['text'])
    a.label('a_r'); a.unlink(); a.pop(4, None); a.rts()


def pd_smn(a, G): a.label('pd_smn'); a.data(struct.pack('<5I', *pn.NAME[:2], G['pd_han'], *pn.NAME[3:]))       # the small alphabet with the characters of the names


NEW = [pk_put, pk_load, pg_st, pg_open, pg_root, qn_tab2, gr_pos, pg_key, pg_tab, pg_not, pg_go, pg_kpop, pg_ldr, pg_draw, pg_cor, pg_ct, pg_box, pg_item, pg_mark, pd_smn]
STRINGS = {'t_hint': T_HINT, 't_dot': T_DOT}
for _n, _t in STRINGS.items():
    def _f(a, G, n=_n, t=_t): a.label(n); a.data(t.encode() + b'\0')
    _f.__name__ = _n; NEW.append(_f)


def inside(img, lo, k):
    """addresses in the middle of a piece that something outside it points to: table words, CALL, JUMP.L"""
    w = np.frombuffer(bytes(img[:len(img) & ~3]), '<u4'); ok = (w > lo) & (w < lo + k)
    ok &= (w < 0x3e400) | (w >= 0x3e800) | (np.arange(len(w)) * 4 + BASE >= DATA)      # in program code these are loads and stores: [P5 + 0xc] = R0 is e628 0003
    T = set(w[ok].tolist())
    h = np.frombuffer(bytes(img[:len(img) & ~1]), '<u2').astype(np.int64); i = np.nonzero((h[:-1] >> 9) == 0x71)[0]; o = (h[i] & 0xff) << 16 | h[i + 1]; o = np.where(o >> 23, o - (1 << 24), o); x = BASE + 2 * i; t = x + 2 * o
    return {int(a) for a in T} | {int(a) for a, s in zip(t, x) if lo < a < lo + k and not lo <= s < lo + k}


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    N = lambda s, n: c1.note_addr(m, s, n); size = lambda p: len(p['new']) // 2

    def asm(lo, f, *x): a = Asm(lo); f(a, *x); b = a.assemble(); a.verify(); return b, {k: a.addr(k) for k in a.labels if not k.startswith('__')}

    def piece(lo, f, *x):                                   # whole words, 24 bytes at least: what tools/codecheck.py takes for code
        b, l = asm(lo, f, *x); return b if f.__name__ in STRINGS or f is pg_st else b + bytes(max(24 - len(b), -len(b) % 4)), l
    X = helpers(img, stock); X['text'] = ic.helpers(stock)[0]['text']
    G = {k: X[k] for k in ('fillr', 'rr', 'tw', 'text', 'rt10')}
    G.update({n: N(s, n)[0] for s, l in ((111, ('qn_open', 'qn_back', 'qn_tog', 'qn_show', 'qn_draw', 'qn_is')), (117, ('pd_idx', 'pd_opts', 'pd_val', 'pd_draw')), (126, ('pd_head', 'pd_side', 'pd_han', 'pd_map', 'pd_sval'))) for n in l})
    qd = N(100, 'q_data')[0]; G.update(qk_cfg=qd, qk_n=qd + 4, qk_tb=qd + 8, qk_ord=qd + 12, qk_build=qd + 24)
    assert word(qd) == q.DEFAULT and at(img, qd + 12, 12) == bytes(q.ORDER) and word(q.SLOT_LDRAW) == G['qn_draw'] and call_target(img, 0x3c8ce) == G['qk_build']
    names = [bytes(img[word(q.ITEMS + 16 * k) - BASE:]).split(b'\0', 1)[0].decode() for k in q.ORDER]; pn.check(m, names, p6.SIDE_W)
    # ------------------------------------------------ what is not needed any more: the 13 rows and their texts, the dots, the short values
    gone = {n: N(s, n) for s, n in ((111, 'qn_tab2'), (111, 'qn_key4'), (117, 'pd_dots'), (119, 'pd_short'), (100, 't_hide'), (100, 't_show'))}
    for lo, p in gone.values(): m['patches'].remove(p)
    for lang in ('zh_s', 'zh'):
        for t in ('Hide', 'Show'): del m['text_add'][lang][t]
        for t, v in TEXTS.items(): assert t not in m['text_add'][lang]; m['text_add'][lang][t] = v[lang == 'zh']
    # ------------------------------------------------ places for the new pieces
    with tempfile.TemporaryDirectory() as t: tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); room = [list(r) for r in free(tm, 8)]
    now = built_image(m); start = {int(x, 16) for x in re.findall(r'^\s*([0-9a-f]+):\t', listing(now), re.M)}      # a piece begins where an instruction of the dead code does, so a listing stays in step
    for r in room: r[0] = next((x for x in range(r[0] + -r[0] % 4, r[1], 4) if x in start), r[1])
    D = {**{k: 0x100000 for f in NEW for k in (f.__name__, 'pg_shw', 'pg_tb2')}, **G}; W = {}
    length = {f.__name__: len(piece(0x100000, f, D)[0]) for f in NEW}
    for f in sorted(NEW, key=lambda f: -length[f.__name__]):
        n = f.__name__; k = length[n]; r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0], default=None); assert r, (n, k, sorted((r[1] - r[0] for r in room))[-5:]); W[n] = r[0]; r[0] += k + -k % 4
    for _ in range(2):
        for f in NEW: G.update(asm(W[f.__name__], f, {**D, **G, **W})[1])
    for f in NEW:
        n = f.__name__; lo = W[n]; c = piece(lo, f, G)[0]; k = len(c); assert k == length[n] and lo % 4 == 0 and at(stock, lo, k) == at(now, lo, k), n
        m['patches'].append(dict(file='BF547', addr=hex(lo), orig=at(stock, lo, k).hex(), new=c.hex(), note=f'{MARK}：{n}（{k} 字节，没人调用的原厂代码，tools/freespace.py）'))
    print(sum(length.values()), 'bytes in', len(NEW), 'places;', ', '.join(f'{n}@{W[n]:#x}+{length[n]}' for n in W))

    # ------------------------------------------------ in place
    def anew(s, n, f, note, *x):
        lo, p = N(s, n); k = size(p); c, l = asm(lo, f, G, *x); assert len(c) <= k, (n, len(c), k); bad = inside(now, lo, k) - set(l.values()); assert not bad, f'{n}: entered at {[hex(b) for b in bad]}, no label there: {l}'
        put(m, lo, at(now, lo, k), c + bytes(k - len(c)), MARK + '：' + note); print(n, k, '->', len(c))
    anew(100, 'q_data', q_data, '三个位置（各 4 位，第 23 位 = 新格式）'); assert asm(qd, q_data, G)[1]['qk_build'] == G['qk_build']
    anew(100, 'q_get', q_get, '三个位置的值'); anew(100, 'q_disp', q_disp, '换一个位置的功能'); anew(100, 'q_des', q_des, '旧设置没有位置：保持现在的'); anew(100, 'q_keys', q_keys, '每次从中间的功能开始')
    anew(117, 'pd_draw', pd_draw, '不再画圆点'); anew(126, 'pd_sval', pd_sval, '两侧写功能名，和图标一样的灰色', X); anew(128, 'gr_rowp', gr_rowp, '行的位置由 gr_pos 定')
    lo, p = N(111, 'q_show'); o = at(img, q.OFFON, 60); assert size(p) == 60 and word(q.OFFON + 40) == 0; put(m, lo, at(now, lo, 60), o, MARK + '：关闭 / 开启（和 OFFON 一样，另一份，menu119 的直接切换认不出它，按键先到 pg_key）')
    hd = N(118, 'q_hdr')[0] + 16 * 7; assert word(hd + 4) & 0xffff == q.ID_PANEL and word(hd + 8) == q.OFFON; put(m, hd + 8, struct.pack('<I', q.OFFON), struct.pack('<I', lo), MARK + '：开关用另一份选项')
    put(m, q.PN_RING, at(now, q.PN_RING, 3), bytes(PLACES), MARK + '：第一次开机（还没有存过设置）的三个功能')
    # step 118's row table and keys, made again with other numbers
    Y = {'qk_tb': G['qk_tb'], 'qn_tab2': gone['qn_tab2'][0], 'qn_key4': gone['qn_key4'][0], 'qn_open': G['qn_open']}; H = {n: N(118, n)[0] for n in ('q_hdr', 'qn_save')}; H['qn_hdr'] = H['q_hdr']; M = dict(s1.makers(Y)); Y2 = {**Y, 'qn_tab2': W['qn_tab2'], 'qn_key4': W['pg_key'], 'qn_open': W['pg_open']}
    M2 = dict(s1.makers(Y2)); nd = c1.ND
    for n in ('qn_tab', 'qn_key2'):
        lo, p = N(118, n); a, _ = asm(lo, M[n], H); assert a == at(img, lo, len(a)) and len(a) == size(p), n
        c1.ND = 1; b, _ = asm(lo, M2[n], H); c1.ND = nd; assert len(b) == len(a); put(m, lo, a, b, MARK + ('：DELETE 页只剩一行' if n == 'qn_tab' else '：DELETE 页的按键到 pg_key，打开时从左边的位置开始'))
    assert word(CASE_M) == ROOT_M and at(img, ROOT_M, 6) == asm(ROOT_M, lambda a: (a.mov('P1', 'R6'), a.hi('P2', 3)))[0]
    m['patches'].append(dict(file='BF547', addr=hex(CASE_M), orig=struct.pack('<I', ROOT_M).hex(), new=struct.pack('<I', W['pg_root']).hex(), note=MARK + '：按 MENU 打开菜单时小菜单总是关着（pg_root）'))
    put(m, q.SLOT_LDRAW, struct.pack('<I', G['qn_draw']), struct.pack('<I', W['pg_ldr']), MARK + '：画完菜单后画三个位置或小菜单（pg_ldr）')
    # ------------------------------------------------ nobody calls the places given back
    after = built_image(m)
    for n, (lo, p) in gone.items():
        k = size(p); c = [hex(x) for x in range(BASE, BASE + len(after) - 4, 2) if after[x + 1 - BASE] in (0xe2, 0xe3) and call_target(after, x) == lo and lo not in W.values()]; assert not c, (n, c)
        if lo not in W.values(): assert after.find(struct.pack('<I', lo)) < 0, n
    d = os.path.dirname(os.path.abspath(out_mod)); f = pn.add(open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), m['replace']['GUI/FONT1']), 'rb').read())
    open(os.path.join(d, 'FONT1-t129'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t129'
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
