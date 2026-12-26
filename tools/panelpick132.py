#!/usr/bin/env python3
"""Step 132 (the owner, 2026-12-26): 「我们这个功能的选择更简单点  点进去后顶上是开关  下面是各种选项可以选择   最多选 5 个吧  有个五分之几的示意
然后之前去掉的 delete 页面的底下的小红点 示意选择到第几个的那个也加回来吧  3 个或三个以内的时候不用显示」.

The page MENU, 快捷操作, DELETE 快调面板:
  - at the top the switch 「按住 DELETE 打开」, below it all twelve functions in a grid of 3 x 4; a red dot = in the panel; SET puts one in or takes it out
  - between them how many of five: five dots and 「3/5」. With five in, the others are dim and SET does nothing on them; the last one cannot be taken out
  - left / right / wheel go through switch and functions in reading order, up / down by rows, no wrapping; on the switch left goes back, right switches;
    MENU goes back
  - the names stand in the middle of their boxes, the red dots in the upper right corners (「很多文字没居中 注意检查」)
The panel holds one to five functions in the order of the page and opens with the first of them. With four or five a row of dots at the bottom shows
which one is present (as in step 126); with two the other one stands at one side only, with one at none.

Stored in the same word (qk_cfg) as before: bit 12 set = bits 0-11 are one bit per function; without it (builds 129 - 131) they are three numbers, which
are taken over. An older build that gets a new record shows three of its functions, nothing worse.

「右上角这个可以去掉」 (the owner, the same day): the 「10/19」 at the top right of the panel is gone.

The small menu, the red corners and the hint of step 129 are gone, their places are free again.

    python3 tools/panelpick132.py mods/m9-plus/mod-menu131.json mods/m9-plus/mod-menu132.json        test: tools/pick132test.py
"""
import json
import os
import re
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import dotfont117 as dot
import infocells as ic
import panel126 as p6
import panel3_129 as p3
import quick100 as q
import quickgroup128 as g8
import xpanel117 as xp
from codecheck import listing
from freespace import free
from infocells import call_target
from infopatch import FONT1
from menupatch import CARD, RED, ROW, SUB, WHITE, pen
from pixopts import ROOT, built_image, put
from swprof118 import Asm
from xpanel92 import helpers

BASE = 0x20000
MARK = '第 132 步'
STEP_NAME = MARK + '：DELETE 面板的设置页：顶上开关，下面 12 个功能直接打点选，最多 5 个，标出几分之五；面板多于 3 个时底部有圆点'
FLAG, NEW_BIT, KEEP, MOST = p3.FLAG, 1 << 12, p3.KEEP, 5
FIRST = (q.EV, q.WB, q.FILM)                                # as before the step, in the order of the page
DEF = FLAG | NEW_BIT | sum(1 << q.ORDER.index(k) for k in FIRST)
SKIPPED = (0xc2140, 0xc2176)                                # in pn_draw (step 92): jumped over since step 117
XS, YS, CW, CH, NAME_X, NAME_W = (2, 109, 216), (98, 133, 168, 203), 102, 32, 51, 84      # the grid
CAP_Y, CAP_X, DOTS_X, DOTS_P, NUM_X = 72, 10, 222, 12, 310       # the line between: top of its 20 px; its text; the first of five dots, their distance; right end of 3/5
NARROW = 3
DOT_X, DOT_DY, NAME_UP = 95, 7, 16                                       # the red dot in the upper right corner of a box; the name stands in the middle of the box
TXT, DIM, OFF_DOT = p3.TXT, p3.EDGE, xp.DOTC
SET_, MENU_ = 100, 101
KEYS = {'l': -1, 'r': 1, 'u': -3, 'd': 3, 'c': -1, 'w': 1, 's': SET_, 'm': MENU_}
TEXTS = {'Functions': ('选择功能', '選擇功能')}
utf = xp.utf


def goes(at, key):
    """the page's rule: place 0 = the switch, 1 .. 12 -> the new place, or 'back' / 'switch' / 'pick'"""
    if key == 'm': return 'back'
    if key == 's': return 'pick' if at else 'switch'
    if at == 0: return {'l': 'back', 'r': 'switch'}.get(key, int(KEYS[key] > 0))
    n = max(at + KEYS[key], 0); return n if n <= len(q.ORDER) else at


def shl_r(a, d, s): a._emit(2, lambda pc: [0x4080 | int(s[1]) << 3 | int(d[1])], f'{d} <<= {s};')


# ---------------------------------------------------------------- the stored word
def q_data(a, G):
    a.label('qk_cfg'); a.data(struct.pack('<3I', DEF, 3, 0)); a.label('qk_ord'); a.data(bytes(q.ORDER)); a.label('qk_build'); a.jump_l(G['pk_bld'])


def pk_bld(a, G):                                           # qk_cfg -> ring, qk_n, first one present; more than five: the rest is taken out; none: the first ones (leaf)
    a.label('pk_bld')
    a.li('P0', G['qk_cfg']); a.ld32('R2', 'P0', 0); a.li('R3', 0xfff); a.and_('R1', 'R2', 'R3'); a.cmp('R1', '==', 0); a.if_cc('b_ok', neg=True); a.li('R3', DEF & 0xfff); a.or_('R2', 'R2', 'R3')
    a.label('b_ok'); a.li('P2', q.PN_RING); a.li('P1', G['qk_ord']); a.li('R3', 0); a.li('R1', 0)
    a.label('b_l'); a.mov('R0', 'R2'); a.lsr_r('R0', 'R1'); a.btst('R0', 0); a.if_cc('b_n', neg=True)
    a.li('R0', MOST); a.cmp('R3', '==', 'R0'); a.if_cc('b_x'); a.ldb('R0', 'P1', 0); a.stb('P2', 0, 'R0'); a.add7('P2', 1); a.add7('R3', 1); a.jump_s('b_n')
    a.label('b_x'); a.li('R0', 1); shl_r(a, 'R0', 'R1'); a.sub('R2', 'R2', 'R0')
    a.label('b_n'); a.add7('P1', 1); a.add7('R1', 1); a.li('R0', len(q.ORDER)); a.cmp('R1', '==', 'R0'); a.if_cc('b_l', neg=True)
    a.st32('P0', 0, 'R2'); a.st32('P0', 4, 'R3'); a.li('P0', q.PN_POS); a.li('R0', 0); a.st32('P0', 0, 'R0'); a.rts()


def pk_load(a, G):                                          # R1 the stored word (leaf)
    a.label('pk_load')
    a.mov('R0', 'R1'); a.lsr('R0', 24); a.li('R2', q.MAGIC); a.cmp('R0', '==', 'R2'); a.if_cc('o_go'); a.rts()
    a.label('o_go'); a.li('P0', G['qk_cfg']); a.mov('P1', 'R1'); a.btst('R1', 23); a.if_cc('o_3'); a.ld32('R1', 'P0', 0); a.jump_s('o_n')       # before step 129: ours stay
    a.label('o_3'); a.btst('R1', 12); a.if_cc('o_n'); a.li('R3', 0)                                      # steps 129 - 131: three numbers
    for _ in range(3): a.li('R0', 15); a.and_('R0', 'R0', 'R1'); a.li('R2', 1); shl_r(a, 'R2', 'R0'); a.or_('R3', 'R3', 'R2'); a.lsr('R1', 4)
    a.mov('R1', 'R3')
    a.label('o_n'); a.li('R2', 0xfff); a.and_('R1', 'R1', 'R2'); a.li('R2', KEEP); a.mov('R0', 'P1'); a.and_('R0', 'R0', 'R2'); a.or_('R1', 'R1', 'R0')
    a.li('R2', FLAG | NEW_BIT); a.or_('R1', 'R1', 'R2'); a.st32('P0', 0, 'R1'); a.jump_l(G['qk_build'])


def q_get(a, G):                                            # R0 obj, R1 id, R2 -> u32 out: the switch; the twelve bits
    a.label('qk_get')
    a.mov('P1', 'R0'); a.li('R0', q.ID_QUICK); a.sub('R3', 'R1', 'R0'); a.li('R0', p3.N_ID); a.cmp('R3', '<u', 'R0'); a.mov('R0', 'P1'); a.if_far(q.OLD_GET, neg=True)
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.li('R1', 0); a.cmp('R3', '<u', 2); a.if_cc('g_st')
    a.cmp('R3', '==', 2); a.if_cc('g_it', neg=True)
    a.lsr('R0', q.OFF_BIT); a.li('R1', 1); a.and_('R0', 'R0', 'R1'); a.sub('R1', 'R1', 'R0'); a.jump_s('g_st')
    a.label('g_it'); a.li('R1', 0xfff); a.and_('R1', 'R0', 'R1')
    a.label('g_st'); a.mov('P0', 'R2'); a.st32('P0', 0, 'R1'); a.li('R0', 0); a.rts()


def q_disp(a, G):                                           # R0 obj, R1 id, R2 value
    a.label('qk_disp')
    a.mov('P1', 'R0'); a.li('R0', q.ID_QUICK); a.sub('R3', 'R1', 'R0'); a.li('R0', p3.N_ID); a.cmp('R3', '<u', 'R0'); a.mov('R0', 'P1'); a.if_far(q.OLD_DISP, neg=True)
    a.cmp('R3', '<u', 2); a.if_cc('d_r')
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.link(0xc)
    a.cmp('R3', '==', 2); a.if_cc('d_it', neg=True)
    a.li('R1', 1 << q.OFF_BIT); a.or_('R0', 'R0', 'R1'); a.cmp('R2', '==', 0); a.if_cc('d_put'); a.sub('R0', 'R0', 'R1'); a.jump_s('d_put')
    a.label('d_it'); a.lsr('R0', 12); a.shl('R0', 12); a.li('R1', 0xfff); a.and_('R1', 'R2', 'R1'); a.or_('R0', 'R0', 'R1')
    a.label('d_put'); a.st32('P0', 0, 'R0'); a.call(G['qk_build']); a.unlink()
    a.label('d_r'); a.li('R0', 0); a.rts()


def q_keys(a, G):                                           # as in step 129, but the first function
    a.label('qk_root')
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.li('R1', 1 << q.OFF_BIT); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0); a.if_far(q.STOCK_X, neg=True)
    a.li('P0', q.PN_POS); a.li('R0', 0); a.st32('P0', 0, 'R0'); a.jump_l(q.PN_ROOT)
    for _ in range(3): a.nop()                              # qk_ikey stays where the key slot of the INFO page points to
    a.label('qk_ikey')
    a.li('R2', 0xff); a.and_('R2', 'R1', 'R2'); a.li('R3', ord('x')); a.cmp('R2', '==', 'R3'); a.if_far(q.PN_KEY, neg=True)
    a.li('P0', q.PN_ON); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_far(q.PN_KEY, neg=True)
    a.li('P0', G['qk_cfg']); a.ld32('R2', 'P0', 0); a.li('R3', 1 << q.OFF_BIT); a.and_('R2', 'R2', 'R3'); a.cmp('R2', '==', 0); a.if_far(q.OLD_IKEY, neg=True)
    a.li('P0', q.PN_POS); a.li('R2', 0); a.st32('P0', 0, 'R2'); a.jump_l(q.PN_KEY)


# ---------------------------------------------------------------- the panel
def pd_draw(a, G):
    a.label('pd_draw')
    a.push(7); a.link(0xc); a.li('R0', 0); a.call(q.PN_ITEM); a.mov('R7', 'R0'); a.call(G['pd_idx'])
    for f in ('pd_head', 'pd_opts', 'pd_val'): a.mov('R0', 'R7'); a.call(G[f])
    a.call(G['pd_sds']); a.unlink(); a.pop(7); a.rts()


def pd_sds(a, G):                                           # one function: no neighbour; two: the other one at the side it is on; more: both; four and five: the dots too
    a.label('pd_sds')
    a.push(7); a.link(0xc); a.li('P0', G['qk_n']); a.ld32('R7', 'P0', 0); a.cmp('R7', '<=', 1); a.if_cc('s_r')
    a.li('P0', q.PN_POS); a.ld32('R1', 'P0', 0); a.li('R0', 1); a.cmp('R7', '==', 2); a.if_cc('s_2')
    a.call(G['pd_side']); a.li('R0', -1); a.call(G['pd_side']); a.cmp('R7', '<=', 3); a.if_cc('s_r'); a.call(G['pd_dots']); a.jump_s('s_r')
    a.label('s_2'); a.cmp('R1', '==', 0); a.if_cc('s_g'); a.li('R0', -1)
    a.label('s_g'); a.call(G['pd_side'])
    a.label('s_r'); a.unlink(); a.pop(7); a.rts()


def pd_ctr(a, G):
    """pd_ctr(R0 dot characters, R1 x): draws the large value; with a narrow first or last character (自 日 白) it stood up to 3.5 px beside the middle"""
    han = dot.HAN & 0xfff
    a.label('pd_ctr'); a.mov('P1', 'R0'); a.mov('P2', 'R1'); a.mov('P0', 'R0'); a.li('R3', -NARROW)
    a.label('ce_t'); a.ldb('R0', 'P0', 1); a.shl('R0', 26); a.lsr('R0', 20); a.ldb('R1', 'P0', 2); a.shl('R1', 26); a.lsr('R1', 26); a.add('R0', 'R0', 'R1')
    a.li('R1', han); a.cmp('R0', '<u', 'R1'); a.if_cc('ce_d')                               # large or small ASCII dots
    for c in '自日白': a.li('R1', han + dot.CUT * dot.ZH.index(c)); a.cmp('R0', '==', 'R1'); a.if_cc('ce_h')
    a.jump_s('ce_n')
    a.label('ce_h'); a.mov('R0', 'P2'); a.add('R0', 'R0', 'R3'); a.mov('P2', 'R0')
    a.label('ce_n'); a.cmp('R3', '<', 0); a.if_cc('ce_d', neg=True); a.li('R3', NARROW)
    a.label('ce_l'); a.ldb('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('ce_e'); a.add7('P0', 3); a.jump_s('ce_l')
    a.label('ce_e'); a.add7('P0', -3 * dot.CUT); a.jump_s('ce_t')
    a.label('ce_d'); a.mov('R0', 'P1'); a.mov('R1', 'P2'); a.li('R2', p6.CY - dot.MID); a.li('R3', FONT1); a.jump_l(G['text'])


def pd_dots(a, G):                                          # one dot per function, the present one red
    a.label('pd_dots')
    a.push(4, None); a.link(0xc); a.li('P0', G['qk_n']); a.ld32('R6', 'P0', 0); a.li('R5', -xp.STEP // 2); a.mul('R5', 'R6'); a.li('R0', 160 - 4 + xp.STEP // 2); a.add('R5', 'R5', 'R0'); a.li('R7', 0)
    a.label('e_l'); a.li('P0', q.PN_POS); a.ld32('R1', 'P0', 0); a.li('R4', RED); a.li('R0', G['t_dot']); a.cmp('R1', '==', 'R7'); a.if_cc('e_r'); a.li('R4', OFF_DOT); a.li('R0', G['t_dt0'])
    a.label('e_r'); a.mov('R1', 'R5'); a.li('R2', p6.DOT_Y - dot.MID); a.li('R3', FONT1); a.call(G['text'])
    a.add7('R5', xp.STEP); a.add7('R7', 1); a.cmp('R7', '==', 'R6'); a.if_cc('e_l', neg=True); a.unlink(); a.pop(4, None); a.rts()


# ---------------------------------------------------------------- the page
def gr_pos(a, G):                                           # R7 top as the list has it -> R2 top, R0 end (leaf): only the groups of 快捷操作
    a.label('gr_pos')
    a.li('P0', q.FM_MODE); a.ld32('R1', 'P0', 0); a.mov('R2', 'R7'); a.mov('R0', 'R7'); a.add7('R0', q.ROW_H); a.cmp('R1', '==', 3); a.if_cc('g_1', neg=True)
    a.mov('R1', 'R7'); a.li('R3', -g8.FIRST); a.add('R1', 'R1', 'R3'); a.cmp('R1', '<', 0); a.if_cc('g_1')
    a.lsr('R1', 5); a.shl('R1', 1); a.add7('R2', g8.TOP - g8.FIRST); a.sub('R2', 'R2', 'R1'); a.mov('R0', 'R2'); a.add7('R0', g8.PITCH)
    a.label('g_1'); a.rts()


# keys: frame of pg_key: R7 key, R6 place (0 = the switch), R5 list, P4 row, P5 pg_st, FP-4 the key word
def pg_key(a, G):                                           # R0 list, R1 key, R3 its character, P2 row
    a.label('pg_key')
    a.push(5, 4); a.link(0x14); a.mov('R5', 'R0'); a.st32('FP', -4, 'R1'); a.mov('R7', 'R3'); a.mov('P4', 'P2'); a.li('P5', G['pg_st']); a.ld32('R6', 'P5', 0); a.li('P1', G['pg_tab'])
    a.label('k_l'); a.ldb('R1', 'P1', 0); a.cmp('R1', '==', 0); a.if_far(G['pg_not']); a.ldb('R0', 'P1', 1, signed=True); a.add7('P1', 2); a.cmp('R1', '==', 'R7'); a.if_cc('k_l', neg=True); a.jump_l(G['pg_go'])


def pg_tab(a, G): a.label('pg_tab'); a.data(b''.join(k.encode() + struct.pack('b', v) for k, v in KEYS.items()) + b'\0')


def pg_go(a, G):                                            # R0 = the key's number
    a.label('pg_go')
    a.li('R1', MENU_); a.cmp('R0', '==', 'R1'); a.if_cc('o_bk'); a.li('R1', SET_); a.cmp('R0', '==', 'R1'); a.if_cc('o_set')
    a.cmp('R6', '==', 0); a.if_cc('o_row'); a.add('R1', 'R0', 'R6'); a.cmp('R1', '<', 0); a.if_cc('o_0'); a.li('R2', len(q.ORDER)); a.cmp('R1', '<=', 'R2'); a.if_cc('o_st'); a.mov('R1', 'R6')
    a.label('o_st'); a.st32('P5', 0, 'R1')
    a.label('pg_shw'); a.mov('R0', 'R5'); a.call(G['qn_show']); a.li('R0', 0); a.unlink(); a.pop(5, 4); a.rts()
    a.label('o_row'); a.li('R1', ord('l')); a.cmp('R7', '==', 'R1'); a.if_cc('o_bk'); a.li('R1', ord('r')); a.cmp('R7', '==', 'R1'); a.if_cc('o_tog'); a.li('R1', 1); a.cmp('R0', '<', 0); a.if_cc('o_st', neg=True)
    a.label('o_0'); a.li('R1', 0); a.jump_s('o_st')
    a.label('o_set'); a.cmp('R6', '==', 0); a.if_far(G['pg_sel'], neg=True)
    a.label('o_tog'); a.mov('R0', 'R5'); a.mov('P2', 'P4'); a.unlink(); a.pop(5, 4); a.jump_l(G['qn_tog'])
    a.label('o_bk'); a.mov('R0', 'R5'); a.unlink(); a.pop(5, 4); a.jump_l(G['qn_back'])


def pg_sel(a, G):                                           # function R6 - 1 in or out, through the menu's own way to store a value
    a.label('pg_sel')
    a.li('P0', G['qk_cfg']); a.ld32('R2', 'P0', 0); a.li('R0', 0xfff); a.and_('R2', 'R2', 'R0'); a.li('R1', 1); a.add7('R6', -1); shl_r(a, 'R1', 'R6')
    a.and_('R0', 'R2', 'R1'); a.cmp('R0', '==', 0); a.if_cc('t_in'); a.sub('R2', 'R2', 'R1'); a.cmp('R2', '==', 0); a.if_cc('t_no'); a.jump_s('t_go')
    a.label('t_in'); a.ld32('R0', 'P0', 4); a.li('R3', MOST); a.cmp('R0', '==', 'R3'); a.if_cc('t_no'); a.or_('R2', 'R2', 'R1')
    a.label('t_go'); a.li('R0', 1); a.st32('SP', 0xc, 'R0'); a.li('R1', q.ID_PK0)
    a.li('P2', q.UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0xc); a.call_p('P2')
    a.label('t_no'); a.jump_l(G['pg_shw'])


def pg_ldr(a, G):                                           # draw slot of the list (R0): as before, then on the DELETE page ours; the row's highlight = our choice
    a.label('pg_ldr')
    a.push(None, 5); a.link(0xc); a.mov('P5', 'R0'); a.call(G['qn_draw']); a.mov('R0', 'P5'); a.call(G['qn_is']); a.li('R2', 4); a.cmp('R3', '==', 'R2'); a.if_cc('l_r', neg=True)
    a.li('P0', G['pg_st']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.li('R1', 0); a.li('R2', 1); a.movcc('R1', 'R2')
    a.ld32('P1', 'P5', 0x2260); a.ld32('P1', 'P1', 0x18); a.stb('P1', 0x45, 'R1'); a.call(G['pg_draw'])
    a.label('l_r'); a.li('R0', 0); a.unlink(); a.pop(None, 5); a.rts()


def pg_draw(a, G):                                          # 「选择功能」, five dots, 3/5; then the grid
    a.label('pg_draw')
    a.push(4, None); a.link(0x10); a.li('P0', G['qk_n']); a.ld32('R6', 'P0', 0)
    a.li('R0', G['t_fn']); a.call(q.IC_TR); a.li('R1', CAP_X); a.li('R2', CAP_Y + pen(0, 20, FONT1)); a.li('R3', FONT1); a.li('R4', SUB); a.call(G['text'])
    a.li('R7', 0); a.li('R5', DOTS_X - 4)
    a.label('w_d'); a.li('R4', RED); a.li('R0', G['t_dot']); a.cmp('R7', '<', 'R6'); a.if_cc('w_r'); a.li('R4', OFF_DOT); a.li('R0', G['t_dt0'])
    a.label('w_r'); a.mov('R1', 'R5'); a.li('R2', CAP_Y + 10 - dot.MID); a.li('R3', FONT1); a.call(G['text']); a.add7('R5', DOTS_P); a.add7('R7', 1); a.li('R0', MOST); a.cmp('R7', '==', 'R0'); a.if_cc('w_d', neg=True)
    a.jump_l(G['pg_dr2'])


def pg_dr2(a, G):                                           # (frame of pg_draw)
    a.label('pg_dr2')
    a.li('R0', int.from_bytes(b'0/' + b'%d' % MOST + b'\0', 'little')); a.add('R0', 'R0', 'R6'); a.st32('FP', -4, 'R0'); a.mov('R0', 'FP'); a.add7('R0', -4); a.li('R1', FONT1); a.call(G['tw'])
    a.li('R1', NUM_X); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'FP'); a.add7('R0', -4); a.li('R2', CAP_Y + pen(0, 20, FONT1)); a.li('R3', FONT1); a.li('R4', WHITE); a.call(G['text'])
    a.li('R7', 0)
    a.label('w_c'); a.mov('R0', 'R7'); a.call(G['pg_chip']); a.add7('R7', 1); a.li('R0', len(q.ORDER)); a.cmp('R7', '==', 'R0'); a.if_cc('w_c', neg=True)
    a.unlink(); a.pop(4, None); a.rts()


def pg_ct(a, G): a.label('pg_ct'); a.data(bytes(v for y in YS for x in XS for v in (x, y)))


def pg_chip(a, G):                                          # function number R0: box, bar when it is the place of the keys
    a.label('pg_chip')
    a.push(4, None); a.link(0x10); a.mov('R7', 'R0'); a.li('P0', G['pg_ct']); a.shl('R0', 1); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ldb('R5', 'P0', 0); a.ldb('R6', 'P0', 1)
    a.li('P0', G['pg_st']); a.ld32('R0', 'P0', 0); a.add7('R0', -1); a.li('R4', CARD); a.cmp('R0', '==', 'R7'); a.if_cc('i_1', neg=True); a.li('R4', ROW)
    a.label('i_1'); a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.li('R2', CW); a.li('R3', CH); a.li('P0', G['rt4']); a.call(G['rr'])
    a.li('R0', ROW); a.cmp('R4', '==', 'R0'); a.li('R4', SUB); a.if_cc('i_2', neg=True)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.add7('R1', 8); a.li('R2', 3); a.li('R3', CH - 16); a.li('R4', RED); a.call(G['fillr']); a.li('R4', WHITE)
    a.label('i_2'); a.jump_l(G['pg_chp2'])


def pg_chp2(a, G):                                          # (frame of pg_chip) its red dot, its name; R4 = white at the place of the keys, else grey
    a.label('pg_chp2')
    a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.lsr_r('R0', 'R7'); a.ld32('R1', 'P0', 4); a.btst('R0', 0); a.if_cc('j_in')
    a.li('R2', SUB); a.cmp('R4', '==', 'R2'); a.if_cc('j_n', neg=True); a.li('R2', MOST); a.cmp('R1', '==', 'R2'); a.if_cc('j_n', neg=True); a.li('R4', DIM); a.jump_s('j_n')
    a.label('j_in'); a.li('R2', SUB); a.cmp('R4', '==', 'R2'); a.if_cc('j_w', neg=True); a.li('R4', TXT)
    a.label('j_w'); a.st32('SP', 0xc, 'R4'); a.li('R0', G['t_dot']); a.mov('R1', 'R5'); a.add7('R1', 63); a.add7('R1', DOT_X - 4 - 63); a.mov('R2', 'R6'); a.add7('R2', DOT_DY - dot.MID); a.li('R3', FONT1); a.li('R4', RED); a.call(G['text']); a.ld32('R4', 'SP', 0xc)
    a.label('j_n'); a.li('P0', G['qk_ord']); a.mov('P1', 'R7'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0); a.call(xp.PN_NAME)
    a.mov('R1', 'R5'); a.add7('R1', NAME_X); a.mov('R2', 'R6'); a.add7('R2', CH // 2 - NAME_UP); a.li('R3', FONT1); a.li('P0', NAME_W); a.call(xp.PN_CT)
    a.unlink(); a.pop(4, None); a.rts()


NEW = [pd_ctr, pk_bld, pk_load, pd_sds, pd_dots, pg_tab, pg_go, pg_sel, pg_ldr, pg_draw, pg_dr2, pg_ct, pg_chip, pg_chp2]
STRINGS = {'t_fn': 'Functions', 't_dt0': chr(dot.DOT)}
for _n, _t in STRINGS.items():
    def _f(a, G, n=_n, t=_t): a.label(n); a.data(t.encode() + b'\0')
    _f.__name__ = _n; NEW.append(_f)
GONE = ('pk_put', 'pk_load', 'pg_root', 'pg_tab', 'pg_go', 'pg_kpop', 'pg_ldr', 'pg_draw', 'pg_cor', 'pg_ct', 'pg_box', 'pg_item', 'pg_mark', 't_hint')


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]; N = lambda s, n: c1.note_addr(m, s, n); size = lambda p: len(p['new']) // 2

    def asm(lo, f, *x): a = Asm(lo); f(a, *x); b = a.assemble(); a.verify(); return b, {k: a.addr(k) for k in a.labels if not k.startswith('__')}

    def piece(lo, f, *x): b, l = asm(lo, f, *x); return b if f.__name__ in STRINGS or f is pg_ct else b + bytes(max(24 - len(b), -len(b) % 4)), l
    X = helpers(img, stock); _, L6, a6, c6 = ic.helpers(stock); G = {k: X[k] for k in ('fillr', 'rr', 'tw')}; G['text'] = ic.helpers(stock)[0]['text']; G['rt4'] = L6['rt4']; o = L6['rt4'] - a6.org; assert at(img, G['rt4'], 4) == c6[o:o + 4]
    G.update({n: N(s, n)[0] for s, l in ((111, ('qn_open', 'qn_back', 'qn_tog', 'qn_show', 'qn_draw', 'qn_is')), (117, ('pd_idx', 'pd_opts', 'pd_val', 'pd_draw')), (126, ('pd_head', 'pd_side')), (129, ('pg_st', 'pg_key', 'pg_not', 't_dot', 'gr_pos'))) for n in l})
    qd = N(100, 'q_data')[0]; G.update(qk_cfg=qd, qk_n=qd + 4, qk_tb=qd + 8, qk_ord=qd + 12, qk_build=qd + 24); assert xp.QK_N == qd + 4 and word(qd) == p3.DEF
    old = {n: N(129, n) for n in GONE}; assert word(q.SLOT_LDRAW) == old['pg_ldr'][0] and word(p3.CASE_M) == old['pg_root'][0]
    old['pd_num'] = N(126, 'pd_num'); head = N(126, 'pd_head')[0]; num = next(x for x in range(head, head + 112, 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == old['pd_num'][0])      # 「10/19」 at the top right
    m['patches'] = [p for p in m['patches'] if not any(p is o[1] for o in old.values()) and int(p.get('addr', '0'), 16) != p3.CASE_M]       # MENU: the factory's own way again
    for lang in ('zh_s', 'zh'):
        del m['text_add'][lang][p3.T_HINT]
        for t, v in TEXTS.items(): assert t not in m['text_add'][lang]; m['text_add'][lang][t] = v[lang == 'zh']
    with tempfile.TemporaryDirectory() as t: tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); room = [list(r) for r in free(tm, 8)]
    now = built_image(m); start = {int(x, 16) for x in re.findall(r'^\s*([0-9a-f]+):\t', listing(now), re.M)}
    for r in room: r[0] = next((x for x in range(r[0] + -r[0] % 4, r[1], 4) if x in start), r[1])
    D = {**{k: 0x100000 for f in NEW for k in (f.__name__, 'pg_shw')}, **G}; W = {}; length = {f.__name__: len(piece(0x100000, f, D)[0]) for f in NEW}
    for f in sorted(NEW, key=lambda f: -length[f.__name__]):
        n = f.__name__; k = length[n]; r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0], default=None); assert r, (n, k, sorted((r[1] - r[0] for r in room))[-6:]); W[n] = r[0]; r[0] += k + -k % 4
    for _ in range(2):
        for f in NEW: G.update(asm(W[f.__name__], f, {**D, **G, **W})[1])
    for f in NEW:
        n = f.__name__; lo = W[n]; c = piece(lo, f, G)[0]; k = len(c); assert k == length[n] and lo % 4 == 0 and at(stock, lo, k) == at(now, lo, k), n
        m['patches'].append(dict(file='BF547', addr=hex(lo), orig=at(stock, lo, k).hex(), new=c.hex(), note=f'{MARK}：{n}（{k} 字节，没人调用的原厂代码，tools/freespace.py）'))
    print(sum(length.values()), 'bytes in', len(NEW), 'places;', ', '.join(f'{n}@{W[n]:#x}+{length[n]}' for n in W))

    def anew(s, n, f, note):
        lo, p = N(s, n); k = size(p); c, l = asm(lo, f, G); assert len(c) <= k, (n, len(c), k); bad = p3.inside(now, lo, k) - set(l.values()); assert not bad, f'{n}: entered at {[hex(b) for b in bad]}, no label there: {l}'
        put(m, lo, at(now, lo, k), c + bytes(k - len(c)), MARK + '：' + note); print(n, k, '->', len(c)); return l
    l = anew(100, 'q_data', q_data, '每个功能一位（第 12 位 = 新格式）'); assert l['qk_build'] == G['qk_build']
    anew(100, 'q_get', q_get, '选中的功能'); anew(100, 'q_disp', q_disp, '改选中的功能'); anew(100, 'q_des', p3.q_des, '→ 新的 pk_load'); anew(100, 'q_keys', q_keys, '从第一个功能开始')
    anew(117, 'pd_draw', pd_draw, '两侧和圆点由 pd_sds 画'); anew(129, 'gr_pos', gr_pos, 'DELETE 页的行也在顶上'); anew(129, 'pg_key', pg_key, '按键：顶上一行加 3 × 4 格')
    put(m, q.PN_RING, at(now, q.PN_RING, 3), bytes(FIRST), MARK + '：第一次开机的三个功能，按页面的顺序'); put(m, q.SLOT_LDRAW, struct.pack('<I', old['pg_ldr'][0]), struct.pack('<I', W['pg_ldr']), MARK + '：→ 新的 pg_ldr')
    val = G['pd_val']; call = next(x for x in range(val, val + 116, 2) if now[x + 1 - BASE] == 0xe3 and call_target(now, x) == G['text']); a = Asm(call); a.call(W['pd_ctr']); put(m, call, at(now, call, 4), a.assemble(), MARK + '：大字数值按字的墨迹居中')
    put(m, num, at(now, num, 4), bytes(4), MARK + '：右上角不再写「10/19」')
    lo, hi = SKIPPED; assert struct.unpack('<H', at(img, lo - 2, 2))[0] == 0x2000 | (hi - lo + 2) // 2 and not {x for x in p3.inside(img, lo - 2, hi - lo + 2)}
    put(m, lo, at(now, lo, hi - lo), bytes(hi - lo), MARK + '：pn_draw 里早已跳过的旧画法清空（还写着已经让出来的地址）')
    after = built_image(m); assert at(after, p3.CASE_M, 4) == at(stock, p3.CASE_M, 4)
    for n, (lo, p) in old.items():
        if lo in W.values(): continue
        c = [hex(x) for x in range(BASE, BASE + len(after) - 4, 2) if after[x + 1 - BASE] in (0xe2, 0xe3) and call_target(after, x) == lo]; assert not c and after.find(struct.pack('<I', lo)) < 0, (n, c)
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
