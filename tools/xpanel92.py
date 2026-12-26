#!/usr/bin/env python3
"""Step 92 (the owner, 2026-12-20): DELETE quick panel (十字快调).

The owner: 「用 delete 键作为触发按钮 和调节 iso 一样 按住 delete 键可以亮起调节的面板 转动拨盘或者按方向键可以调节
上下是调节数值 左右是切换需要调节的不同的功能」「无调节后 1 秒息屏」「info 页的可以编辑的卡片都可以映射给转盘」.
Design: work/designs/十字面板_方案1左右切换_4方案.png, A (centre card of 方案 1, the neighbours' names + values at the sides).
Notes: docs/delete-panel-notes.md.

- Press DELETE while shooting (screen off, mode 0 / 1, the stock DELETE does nothing there) -> the INFO page opens the way the
  INFO key opens it (same call 0x493bc) and shows the panel instead of the INFO cards. Press DELETE on the INFO page -> the
  panel too. Up / down / thumb wheel = previous / next value (applied at once, the INFO card call ic_apply, so it is stored
  as from the menu), left / right = previous / next function (a ring). Release DELETE -> 1 s after the last change the panel
  closes (screen off again, or back to the INFO page it was opened from), like the ISO key's 2 s. While the panel is up,
  other keys that reach the INFO page are ignored (like the ISO grid while it waits to close), except INFO, which closes
  the page as always. SET never reaches the INFO page (the shooting screen takes it), so it does what it always does there.
- Functions (INFO card items, tools/infocells.py + infomore.py), in this ring order: 曝光补偿, 白平衡, 动态优化, ISO,
  AWB 增强, 压缩格式, 分辨率, 颗粒效果, 日期水印, 胶片风格. Starts on 曝光补偿, remembers the last one until power-off.
  Names, values and the stop at both ends: the INFO card functions (ic_tr, ic_opt, ic_otext, ic_val).
- Big current value: numbers / signs only (ASCII) and at most 55 px wide in FONT1 -> drawn in FONT1, then enlarged 2 x in
  place on the canvas (each new pixel = mean of 1, 2 or 4 old ones); with Chinese, or too wide -> FONT2 (FONT1 if still too
  wide) at normal size (2 x Chinese looked blocky in the emulator).

Hooks (stock values of these words / calls in brackets; each goes on to the previous one):
- root key table entry for 'x' 0xe8b54 (0x499de) -> pn_root (only when the stock entry would do nothing visible)
- INFO page draw 0xfcd08, key 0xfcd0c, hide 0xfcd20 -> pn_draw / pn_key / pn_hide
- root key release 0x492ba CALL 0x53760 -> CALL pn_rel (DELETE released: start the 1 s timer)
- main thread message 0x4e20 handler word 0x101f7c -> pn_evt (own event PN_EVT from our own timer object)
New code and data in free dead code (tools/freespace.py), each piece < 180 bytes.

    python3 tools/xpanel92.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import infocells as ic
from infocells import call_target
from infopatch import FONT1, FONT2
from menupatch import UIROOT, BLACK, WHITE, CARD, ROW, SUB, DIMTXT, RED
from pixopts import ROOT, built_image, put
from freespace import free

BASE = 0x20000
STEP_NAME = '第 92 步：按住 DELETE 出十字快调面板（上下 / 拨轮调值，左右换功能，松手 1 秒后关）'
ROOT_X, ROOT_END, OPEN_INFO, INFO_CASE = 0xe8b54, 0x4986e, 0x493bc, 0x49b16
SLOT_DRAW, SLOT_KEY, SLOT_HIDE = 0xfcd08, 0xfcd0c, 0xfcd20
REL_SITE, REL_STOCK = 0x492ba, 0x53760
EVT_WORD, EVT_MSG = 0x101f7c, 0x4e20
PN_EVT = 0x7c44                                   # step 89 uses 0x7c43; nothing in the stock code uses 0x7c44
TIMER_INIT, TIMER_START, TIMER_STOP = 0x81808, 0x81a6c, 0x81a9c
ISO_TIMER = 0x32618                               # uiroot + this: the ISO key's timer (we only read its thread, +0x3c)
KEYMASK = 0x32708                                 # uiroot + this: disabled-key bits (bit 2 INFO, bit 12 DELETE); +5 = busy byte
POST = 0x5326c
TICKS = 100                                       # 1 s
# step-31 INFO card functions (infocells placement, reproduced and checked in build())
IC = {'ic_tr': 0xcf3e0, 'ic_getv': 0xcf3fe, 'ic_apply': 0xcf41c, 'ic_rec': 0xcf448, 'ic_otext': 0xcf47a, 'ic_info': 0xcf522,
      'ic_inv': 0xcf53a, 'ic_val': 0xcf554, 'ic_opt': 0xcf778, 'ic_fit': 0xcc88c}
ISO, WB, EV, FMT, SIZE = 0, 1, 2, 3, 4
FILM, GRAIN, DATE, DR, AWB = 8, 9, 10, 11, 12
RING = [EV, WB, DR, ISO, AWB, FMT, SIZE, GRAIN, DATE, FILM]
N = len(RING)
# geometry (design A at 320 x 240); text tops are the tops of ic_fit's 30 px line box (glyphs ~ top + 8 .. top + 24)
CX, CARD_X, CARD_Y, CARD_W, CARD_H, IN_W = 160, 95, 14, 130, 212, 114
TITLE_T, LINE_Y, PREV_T, NEXT_T, UNIT_T = 15, 48, 56, 156, 187
UP_Y, DOWN_Y, TRI = 90, 154, 5
BIG_T, BIG_ORG, BIG_H, BIG_MAX = 95, 99, 24, 55   # FONT1 text box top, enlarged region top / height (small), max FONT1 width
FALL_T = 108
SIDE_L, SIDE_R, SIDE_W, SIDE_NAME_T, SIDE_VAL_T = 50, 270, 78, 93, 114
ARROW_L, ARROW_R, ARROW_Y, ARROW = 4, 316, 120, 4

LABELS = ('pn_xd', 'pn_on', 'pn_held', 'pn_from', 'pn_seq', 'pn_pos', 'pn_tini', 'pn_ring', 's_ev', 's_iso', 'pn_tobj',
          'pn_tstart', 'pn_tstop', 'pn_evt', 'pn_close', 'pn_rel', 'pn_root', 'pn_hide', 'pn_key', 'pn_ka', 'pn_koff', 'pn_k2', 'pn_chg',
          'pn_item', 'pn_mv', 'pn_name', 'pn_ct', 'pn_trv', 'pn_trh', 'pn_x2', 'pn_px', 'pn_big', 'pn_pv', 'pn_side',
          'pn_draw', 'pn_d2', 'pn_sides', 'pn_d3', 'pn_asc', 'pn_bign')


def chunks(G, X):
    def data(a):
        a.align(4)
        for k in ('pn_on', 'pn_held', 'pn_from', 'pn_seq', 'pn_pos', 'pn_tini', 'pn_xd'):
            a.label(k); a.data(bytes(4))
        a.label('pn_ring'); a.data(bytes(RING) + bytes(-N % 4))
        a.label('s_ev'); a.data(b'EV\0\0')
        a.label('s_iso'); a.data(b'ISO\0')

    def tobj(a):
        a.align(4); a.label('pn_tobj'); a.data(bytes(0x50))

    def timer(a):
        # pn_tstop: seq += 1 (a queued close event is then ignored), stop our timer if it was ever set up
        a.label('pn_tstop')
        a.link(0xc)
        a.li('P0', G['pn_seq']); a.ld32('R0', 'P0', 0); a.add7('R0', 1); a.st32('P0', 0, 'R0')
        a.li('P0', G['pn_tini']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('ts_r')
        a.li('R0', G['pn_tobj']); a.call(TIMER_STOP)
        a.label('ts_r'); a.unlink(); a.rts()

    def timer2(a):
        # pn_tstart: (re)start: in 1 s message 0x4e20 (PN_EVT, seq, 0) to the main thread (the ISO key timer's thread)
        a.label('pn_tstart')
        a.link(0x1c)
        a.li('P0', G['pn_tini']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('tg_go', neg=True)
        a.li('R0', 1); a.st32('P0', 0, 'R0')
        a.li('P2', UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', ISO_TIMER + 0x3c); a.add('R1', 'R1', 'R2'); a.mov('P2', 'R1')
        a.ld32('R1', 'P2', 0); a.li('R0', G['pn_tobj']); a.call(TIMER_INIT)
        a.label('tg_go')
        a.call(G['pn_tstop'])
        a.li('R0', 1); a.st32('SP', 0xc, 'R0')
        a.li('R0', PN_EVT); a.st32('SP', 0x10, 'R0')
        a.li('P0', G['pn_seq']); a.ld32('R0', 'P0', 0); a.st32('SP', 0x14, 'R0')
        a.li('R0', 0); a.st32('SP', 0x18, 'R0')
        a.li('R0', G['pn_tobj']); a.li('R1', EVT_MSG); a.li('R2', TICKS); a.call(TIMER_START)
        a.unlink(); a.rts()

    def evt(a):
        # main thread, message 0x4e20: R0 object, R1 message (+8 / +0xc / +0x10 = the three words)
        a.label('pn_evt')
        a.mov('P0', 'R1'); a.ld32('R2', 'P0', 8); a.li('R3', PN_EVT); a.cmp('R2', '==', 'R3'); a.if_far(X['prev_evt'], neg=True)
        a.link(0xc)
        a.li('P1', G['pn_on']); a.ld32('R3', 'P1', 0); a.cmp('R3', '==', 0); a.if_cc('ev_r')
        a.ld32('R2', 'P0', 0xc); a.li('P1', G['pn_seq']); a.ld32('R3', 'P1', 0); a.cmp('R2', '==', 'R3'); a.if_cc('ev_r', neg=True)
        a.li('P1', G['pn_held']); a.ld32('R3', 'P1', 0); a.cmp('R3', '==', 0); a.if_cc('ev_r', neg=True)
        a.call(G['pn_close'])
        a.label('ev_r'); a.li('R0', 0); a.unlink(); a.rts()

    def close(a):
        # pn_close: panel off; opened from the dark screen -> close the INFO page as the INFO key does, else back to INFO
        a.label('pn_close')
        a.link(0xc)
        a.li('P0', G['pn_on']); a.li('R0', 0); a.st32('P0', 0, 'R0')
        a.call(G['pn_tstop'])
        a.li('P0', G['pn_from']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('cl_inv', neg=True)
        a.li('P2', UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('R1', 'P2', 0x14); a.li('R2', 5); a.cmp('R1', '==', 'R2')
        a.if_cc('cl_inv', neg=True)
        a.call(OPEN_INFO); a.jump_s('cl_r')
        a.label('cl_inv'); a.call(X['ic_info']); a.mov('R0', 'P0'); a.call(X['ic_inv'])
        # a message is not a key: nothing repaints after it unless asked (as ui_broadcast_event 0x5787c does: uiroot vt+0x18)
        a.li('P2', UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x18); a.call_p('P2')
        a.label('cl_r'); a.unlink(); a.rts()

    def rel(a):
        # root key release, instead of CALL 0x53760 (R0 uiroot, R1 key): DELETE let go while the panel is held -> timer
        a.label('pn_rel')
        a.link(0x14); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.li('R2', 0xff); a.and_('R2', 'R1', 'R2'); a.li('R3', ord('x')); a.cmp('R2', '==', 'R3'); a.if_cc('rl_go', neg=True)
        a.li('R2', 0); a.li('P0', G['pn_xd']); a.st32('P0', 0, 'R2')
        a.li('P0', G['pn_on']); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_cc('rl_go')
        a.li('P0', G['pn_held']); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_cc('rl_go')
        a.li('R2', 0); a.st32('P0', 0, 'R2')
        a.call(G['pn_tstart'])
        a.label('rl_go'); a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.unlink(); a.jump_l(REL_STOCK)

    def root(a):
        # root key table case 'x' (inside uiroot_on_key: R6 = uiroot, R7 = result so far, R5 = key; ends at ROOT_END)
        a.label('pn_root')
        a.mov('P1', 'R6'); a.li('P2', KEYMASK); a.add('P2', 'P2', 'P1'); a.ld32('R0', 'P2', 0)
        a.btst('R0', 12); a.if_cc('rt_st')                      # DELETE disabled
        a.btst('R0', 2); a.if_cc('rt_st')                       # INFO disabled
        a.ldb('R0', 'P2', 5); a.cmp('R0', '==', 0); a.if_cc('rt_st', neg=True)          # busy
        a.ld32('R0', 'P1', 0x14); a.cmp('R0', '<=u', 1); a.if_cc('rt_st', neg=True)     # only the dark shooting screen
        a.cmp('R7', '<', 0); a.if_cc('rt_st', neg=True)                                  # a page took the key
        a.li('P2', 0x2fcc4); a.add('P2', 'P2', 'P1'); a.ld32('P2', 'P2', 0); a.li('P0', 0x431c); a.add('P2', 'P2', 'P0')
        a.ld32('R0', 'P2', 0); a.li('R1', 4); a.cmp('R0', '==', 'R1'); a.if_cc('rt_st')    # 0x493d8: the INFO key would not open the page now
        a.li('P0', G['pn_xd']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('rt_st', neg=True)  # held since a close
        a.li('R0', 1); a.st32('P0', 0, 'R0')
        a.li('R0', 1); a.li('P0', G['pn_on']); a.st32('P0', 0, 'R0'); a.li('P0', G['pn_held']); a.st32('P0', 0, 'R0')
        a.li('R0', 0); a.li('P0', G['pn_from']); a.st32('P0', 0, 'R0')
        a.call(G['pn_tstop'])
        a.jump_l(INFO_CASE)                                      # the INFO key's own case: opens the page, sets R7
        a.label('rt_st'); a.jump_l(X['stock_x'])

    def hide(a):
        a.label('pn_hide')                                       # INFO page hidden (R0 = page): panel off
        a.li('P0', G['pn_on']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_far(X['prev_hide'])
        a.li('R1', 0); a.st32('P0', 0, 'R1')
        a.link(0x10); a.st32('FP', -4, 'R0'); a.call(G['pn_tstop']); a.ld32('R0', 'FP', -4); a.unlink()
        a.jump_l(X['prev_hide'])

    def key(a):
        # INFO page key (R0 page, R1 key): 0 = used
        a.label('pn_key')
        a.li('R2', 0xff); a.and_('R2', 'R1', 'R2')
        a.li('P0', G['pn_on']); a.ld32('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_far(G['pn_ka'], neg=True)
        a.li('R3', ord('x')); a.cmp('R2', '==', 'R3'); a.if_far(X['prev_key'], neg=True)
        a.li('P1', G['pn_xd']); a.ld32('R3', 'P1', 0); a.cmp('R3', '==', 0); a.if_cc('ky_used', neg=True)
        a.li('R3', 1); a.st32('P1', 0, 'R3'); a.st32('P0', 0, 'R3'); a.li('P0', G['pn_held']); a.st32('P0', 0, 'R3'); a.li('P0', G['pn_from']); a.st32('P0', 0, 'R3')
        a.link(0x10); a.st32('FP', -4, 'R0'); a.call(G['pn_tstop']); a.ld32('R0', 'FP', -4); a.call(X['ic_inv'])
        a.li('R0', 0); a.unlink(); a.rts()
        a.label('ky_used'); a.li('R0', 0); a.rts()                # DELETE still down since the panel closed: nothing

    def ka(a):
        # pn_ka: the panel is on (R0 page, R1 key, R2 key char)
        a.label('pn_ka')
        a.link(0x14); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.li('R3', ord('x')); a.cmp('R2', '==', 'R3'); a.if_cc('ka_nx', neg=True)
        a.li('R3', 1); a.li('P0', G['pn_held']); a.st32('P0', 0, 'R3'); a.call(G['pn_tstop']); a.jump_s('ka_inv')
        a.label('ka_nx')
        a.mov('R0', 'R2'); a.call(G['pn_k2']); a.cmp('R0', '==', 0); a.if_cc('ka_other')
        a.li('P0', G['pn_held']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('ka_inv', neg=True)
        a.call(G['pn_tstart'])
        a.label('ka_inv'); a.ld32('R0', 'FP', -4); a.call(X['ic_inv'])
        a.label('ka_used'); a.li('R0', 0); a.unlink(); a.rts()
        a.label('ka_other')                                      # INFO: panel off, then as always; other keys: ignored
        a.ld32('R2', 'FP', -8); a.li('R3', 0xff); a.and_('R2', 'R2', 'R3'); a.li('R3', ord('i')); a.cmp('R2', '==', 'R3'); a.if_cc('ka_used', neg=True)
        a.ld32('R0', 'FP', -4); a.call(G['pn_koff'])
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.unlink(); a.jump_l(X['prev_key'])

    def kx(a):
        # pn_koff(R0 page): panel off at once, the page shows the INFO cards again
        a.label('pn_koff')
        a.link(0x10); a.st32('FP', -4, 'R0')
        a.li('R0', 0); a.li('P0', G['pn_on']); a.st32('P0', 0, 'R0')
        a.call(G['pn_tstop']); a.ld32('R0', 'FP', -4); a.call(X['ic_inv'])
        a.unlink(); a.rts()

    def k2(a):
        # pn_k2(R0 key) -> R0 1 = an arrow / the wheel (done), 0 = not ours
        a.label('pn_k2')
        a.link(0xc)
        for chars, d, fn in (('uc', -1, 'pn_chg'), ('dw', 1, 'pn_chg'), ('l', -1, 'pn_mv'), ('r', 1, 'pn_mv')):
            lab = f'k2_{fn}_{d + 1}'
            for ch in chars:
                a.li('R1', ord(ch)); a.cmp('R0', '==', 'R1'); a.if_cc(lab)
        a.li('R0', 0); a.unlink(); a.rts()
        for chars, d, fn in (('uc', -1, 'pn_chg'), ('dw', 1, 'pn_chg'), ('l', -1, 'pn_mv'), ('r', 1, 'pn_mv')):
            a.label(f'k2_{fn}_{d + 1}'); a.li('R0', d); a.call(G[fn]); a.li('R0', 1); a.unlink(); a.rts()

    def chg(a):
        # pn_chg(R0 -1 / +1): the current function's previous / next value, applied as the INFO cards do (stops at the ends)
        a.label('pn_chg')
        a.link(0x14); a.st32('FP', -4, 'R0')
        a.li('R0', 0); a.call(G['pn_item']); a.st32('FP', -8, 'R0')
        a.ld32('R1', 'FP', -4); a.call(X['ic_opt']); a.cmp('R0', '==', 0); a.if_cc('cg_r')
        a.mov('P1', 'R0'); a.ld32('R1', 'P1', 4); a.st32('FP', -4, 'R1')
        a.ld32('R0', 'FP', -8); a.call(X['ic_rec']); a.ld32('R0', 'P0', 4); a.ld32('R1', 'FP', -4); a.call(X['ic_apply'])
        a.label('cg_r'); a.unlink(); a.rts()
        # pn_item(R0 offset) -> R0 item of ring position pos + offset (wrapping); leaf, uses R1, P0, P1
        a.label('pn_item')
        a.li('P0', G['pn_pos']); a.ld32('R1', 'P0', 0); a.add('R1', 'R1', 'R0')
        a.cmp('R1', '<', 0); a.if_cc('it_a', neg=True); a.li('R0', N); a.add('R1', 'R1', 'R0')
        a.label('it_a'); a.li('R0', N); a.cmp('R1', '<', 'R0'); a.if_cc('it_b'); a.sub('R1', 'R1', 'R0')
        a.label('it_b'); a.li('P0', G['pn_ring']); a.mov('P1', 'R1'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0); a.rts()
        # pn_mv(R0 -1 / +1): next / previous function (ring); leaf
        a.label('pn_mv')
        a.li('P0', G['pn_pos']); a.ld32('R1', 'P0', 0); a.add('R1', 'R1', 'R0')
        a.cmp('R1', '<', 0); a.if_cc('mv_a', neg=True); a.li('R0', N); a.add('R1', 'R1', 'R0')
        a.label('mv_a'); a.li('R0', N); a.cmp('R1', '<', 'R0'); a.if_cc('mv_b'); a.sub('R1', 'R1', 'R0')
        a.label('mv_b'); a.st32('P0', 0, 'R1'); a.rts()

    def ct(a):
        # pn_name(R0 item) -> R0 translated name (the INFO card title)
        a.label('pn_name')
        a.link(0xc); a.call(X['ic_rec']); a.ld32('R0', 'P0', 0); a.call(X['ic_tr']); a.unlink(); a.rts()
        # pn_ct(R0 str, R1 centre x, R2 top, R3 first font, P0 max width), colour R4: ic_fit centred
        a.label('pn_ct')
        a.link(0x20)
        a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R2'); a.st32('FP', -0x10, 'R3'); a.st32('FP', -0x14, 'P0')
        a.mov('R1', 'R3'); a.call(X['tw']); a.ld32('R1', 'FP', -0x14); a.cmp('R0', '<=', 'R1'); a.if_cc('ct_ok')
        a.ld32('R2', 'FP', -0x10); a.cmp('R2', '==', FONT2); a.if_cc('ct_cl', neg=True)
        a.li('R1', FONT1); a.st32('FP', -0x10, 'R1'); a.ld32('R0', 'FP', -4); a.call(X['tw'])
        a.ld32('R1', 'FP', -0x14); a.cmp('R0', '<=', 'R1'); a.if_cc('ct_ok')
        a.label('ct_cl'); a.mov('R0', 'R1')
        a.label('ct_ok')
        a.lsr('R0', 1); a.ld32('R1', 'FP', -8); a.sub('R1', 'R1', 'R0')
        a.ld32('R0', 'FP', -4); a.ld32('R2', 'FP', -0xc); a.ld32('R3', 'FP', -0x10); a.ld32('P0', 'FP', -0x14)
        a.call(X['ic_fit'])
        a.unlink(); a.rts()

    def tri(a):
        # pn_trv(R0 centre x, R1 apex y, R2 +1 down / -1 up widening), red, TRI + 1 rows
        a.label('pn_trv')
        a.push(4, None); a.link(0xc)
        a.mov('R5', 'R0'); a.mov('R6', 'R1'); a.mov('R7', 'R2'); a.li('R4', RED)
        a.li('R0', 0); a.st32('FP', -4, 'R0')
        a.label('tv_l')
        a.ld32('R3', 'FP', -4)
        a.sub('R0', 'R5', 'R3'); a.mov('R1', 'R3'); a.mul('R1', 'R7'); a.add('R1', 'R1', 'R6')
        a.mov('R2', 'R3'); a.shl('R2', 1); a.add7('R2', 1); a.li('R3', 1); a.call(X['fillr'])
        a.ld32('R3', 'FP', -4); a.add7('R3', 1); a.st32('FP', -4, 'R3'); a.li('R0', TRI); a.cmp('R3', '<=', 'R0'); a.if_cc('tv_l')
        a.unlink(); a.pop(4, None); a.rts()
        # pn_trh(R0 apex x, R1 centre y, R2 +1 right / -1 left widening), grey, ARROW + 1 columns
        a.label('pn_trh')
        a.push(4, None); a.link(0xc)
        a.mov('R5', 'R0'); a.mov('R6', 'R1'); a.mov('R7', 'R2'); a.li('R4', SUB)
        a.li('R0', 0); a.st32('FP', -4, 'R0')
        a.label('th_l')
        a.ld32('R3', 'FP', -4)
        a.mov('R0', 'R3'); a.mul('R0', 'R7'); a.add('R0', 'R0', 'R5'); a.sub('R1', 'R6', 'R3')
        a.shl('R3', 1); a.add7('R3', 1); a.li('R2', 1); a.call(X['fillr'])
        a.ld32('R3', 'FP', -4); a.add7('R3', 1); a.st32('FP', -4, 'R3'); a.li('R0', ARROW); a.cmp('R3', '<=', 'R0'); a.if_cc('th_l')
        a.unlink(); a.pop(4, None); a.rts()

    def x2(a):
        # pn_x2(R0 x0, R1 y0, R2 w, R3 h): the w x h canvas block at (x0, y0) becomes 2w x 2h at the same top-left, in place.
        # Done backwards (last row, last column first), so every source pixel is read before it is overwritten:
        # new (2j + b, 2i + a) = mean of old rows j .. j + b, columns i .. i + a (1, 2 or 4 pixels, rounded).
        a.label('pn_x2')
        a.push(4, 3); a.link(0x14)
        a.st32('FP', -4, 'R2'); a.mov('R7', 'R3')
        a.li('P2', ic.CANVAS); a.ld32('P0', 'P2', 0)
        a.ld32('R4', 'P0', 0xec); a.mov('R2', 'R4'); a.shl('R4', 1); a.add('R4', 'R4', 'R2')      # R4 = bytes per row
        a.mul('R1', 'R4'); a.mov('R2', 'R0'); a.shl('R0', 1); a.add('R0', 'R0', 'R2'); a.add('R0', 'R0', 'R1')
        a.ld32('R1', 'P0', 0xe8); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0')                      # P5 = block origin
        a.mov('R5', 'R7'); a.shl('R5', 1)
        a.label('x2_y')
        a.add7('R5', -1); a.cmp('R5', '<', 0); a.if_cc('x2_end')
        a.ld32('R6', 'FP', -4); a.shl('R6', 1)
        a.label('x2_x')
        a.add7('R6', -1); a.cmp('R6', '<', 0); a.if_cc('x2_y')
        a.mov('R0', 'R5'); a.mul('R0', 'R4'); a.mov('R1', 'R6'); a.mov('R2', 'R6'); a.shl('R1', 1); a.add('R1', 'R1', 'R2')
        a.add('R0', 'R0', 'R1'); a.mov('P3', 'R0'); a.add('P3', 'P3', 'P5')                          # P3 = new pixel
        a.mov('R0', 'R5'); a.lsr('R0', 1); a.mul('R0', 'R4'); a.mov('R1', 'R6'); a.lsr('R1', 1); a.mov('R2', 'R1'); a.shl('R1', 1)
        a.add('R1', 'R1', 'R2'); a.add('R0', 'R0', 'R1'); a.mov('P4', 'R0'); a.add('P4', 'P4', 'P5')   # P4 = old pixel
        a.li('R2', 1); a.and_('R2', 'R6', 'R2'); a.li('R3', 1); a.and_('R3', 'R5', 'R3')
        for _ in range(3):
            a.call(G['pn_px'])
        a.jump_s('x2_x')
        a.label('x2_end'); a.unlink(); a.pop(4, 3); a.rts()

    def px(a):
        # pn_px: one byte: R2 = a (column pair), R3 = b (row pair), R4 = bytes per row, P3 new, P4 old; both pointers + 1
        a.label('pn_px')
        a.ldb('R0', 'P4', 0)
        a.cmp('R2', '==', 0); a.if_cc('px_b')
        a.ldb('R1', 'P4', 3); a.add('R0', 'R0', 'R1')
        a.label('px_b')
        a.cmp('R3', '==', 0); a.if_cc('px_s')
        a.mov('P2', 'R4'); a.add('P2', 'P2', 'P4'); a.ldb('R1', 'P2', 0); a.add('R0', 'R0', 'R1')
        a.cmp('R2', '==', 0); a.if_cc('px_s')
        a.ldb('R1', 'P2', 3); a.add('R0', 'R0', 'R1')
        a.label('px_s')
        a.add('R1', 'R2', 'R3'); a.add('R0', 'R0', 'R1'); a.lsr_r('R0', 'R1')
        a.stb('P3', 0, 'R0'); a.add7('P3', 1); a.add7('P4', 1); a.rts()

    def big(a):
        # pn_big(R0 str): white, 2 x FONT1 when it fits, else normal size
        a.label('pn_big')
        a.push(4, None); a.link(0x18); a.st32('FP', -4, 'R0')
        a.li('R1', FONT1); a.call(X['tw']); a.st32('FP', -8, 'R0')
        a.li('R1', BIG_MAX); a.cmp('R0', '<=', 'R1'); a.if_cc('bg_n', neg=True)
        a.ld32('R0', 'FP', -4); a.call(G['pn_asc']); a.cmp('R0', '==', 0); a.if_cc('bg_x2', neg=True)
        a.label('bg_n')
        a.ld32('R0', 'FP', -4); a.call(G['pn_bign']); a.unlink(); a.pop(4, None); a.rts()
        a.label('bg_x2')
        a.ld32('R0', 'FP', -8); a.add7('R0', 2); a.li('R1', CX); a.sub('R1', 'R1', 'R0'); a.st32('FP', -0xc, 'R1')            # block x = CX - (w + 2)
        a.add7('R1', 1); a.ld32('R0', 'FP', -4); a.li('R2', BIG_T); a.li('R3', FONT1); a.li('P0', BIG_MAX + 4); a.li('R4', WHITE)
        a.call(X['ic_fit'])
        a.ld32('R0', 'FP', -0xc); a.li('R1', BIG_ORG); a.ld32('R2', 'FP', -8); a.add7('R2', 2); a.li('R3', BIG_H)
        a.call(G['pn_x2'])
        a.unlink(); a.pop(4, None); a.rts()

    def bign(a):
        # pn_bign(R0 str): the current value in FONT2 (FONT1 if too wide), white, centred
        a.label('pn_bign')
        a.push(4, None); a.link(0xc)
        a.li('R1', CX); a.li('R2', FALL_T); a.li('R3', FONT2); a.li('P0', IN_W); a.li('R4', WHITE); a.call(G['pn_ct'])
        a.unlink(); a.pop(4, None); a.rts()

    def asc(a):
        # pn_asc(R0 str) -> R0 1 = only ASCII (digits, signs: drawn 2 x), 0 = has Chinese (drawn in FONT2); leaf
        a.label('pn_asc')
        a.mov('P0', 'R0')
        a.label('as_l')
        a.ldb('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('as_y')
        a.li('R1', 0x80); a.cmp('R0', '<u', 'R1'); a.if_cc('as_n', neg=True)
        a.add7('P0', 1); a.jump_s('as_l')
        a.label('as_y'); a.li('R0', 1); a.rts()
        a.label('as_n'); a.li('R0', 0); a.rts()

    def pv(a):
        # pn_pv(R0 item, R1 -1 / +1): the previous (above) / next (below) value and its red triangle, if there is one
        a.label('pn_pv')
        a.push(4, None); a.link(0x14); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.call(X['ic_opt']); a.cmp('R0', '==', 0); a.if_cc('pv_r')
        a.ld32('R1', 'FP', -4); a.call(X['ic_otext'])
        a.li('R1', CX); a.li('R2', PREV_T); a.ld32('R3', 'FP', -8); a.cmp('R3', '<', 0); a.if_cc('pv_t'); a.li('R2', NEXT_T)
        a.label('pv_t')
        a.li('R3', FONT1); a.li('P0', IN_W); a.li('R4', SUB); a.call(G['pn_ct'])
        a.li('R0', CX); a.li('R1', UP_Y); a.li('R2', 1); a.ld32('R3', 'FP', -8); a.cmp('R3', '<', 0); a.if_cc('pv_d')
        a.li('R1', DOWN_Y); a.li('R2', -1)
        a.label('pv_d'); a.call(G['pn_trv'])
        a.label('pv_r'); a.unlink(); a.pop(4, None); a.rts()

    def side(a):
        # pn_side(R0 ring offset -1 / +1, R1 centre x): neighbour's name (grey) and current value (dim)
        a.label('pn_side')
        a.push(4, None); a.link(0x38); a.st32('FP', -4, 'R1')
        a.call(G['pn_item']); a.mov('R7', 'R0')
        a.call(G['pn_name']); a.ld32('R1', 'FP', -4); a.li('R2', SIDE_NAME_T); a.li('R3', FONT1); a.li('P0', SIDE_W); a.li('R4', SUB)
        a.call(G['pn_ct'])
        a.mov('R0', 'R7'); a.mov('R1', 'FP'); a.add7('R1', -0x30); a.call(X['ic_val'])
        a.ld32('R1', 'FP', -4); a.li('R2', SIDE_VAL_T); a.li('R3', FONT1); a.li('P0', SIDE_W); a.li('R4', DIMTXT)
        a.call(G['pn_ct'])
        a.unlink(); a.pop(4, None); a.rts()

    def draw(a):
        # INFO page draw (R0 page): the panel while it is on, else the previous draw
        a.label('pn_draw')
        a.li('P0', G['pn_on']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_far(X['prev_draw'])
        a.mov('P1', 'R0'); a.ld32('R1', 'P1', 0x14); a.cmp('R1', '==', 0); a.if_far(X['prev_draw'], neg=True)
        a.ld32('R1', 'P1', 0x18); a.cmp('R1', '==', 0); a.if_far(X['prev_draw'], neg=True)
        a.push(4, None); a.link(0xc)
        a.li('R0', 0); a.li('R1', 0); a.li('R2', 320); a.li('R3', 240); a.li('R4', BLACK); a.call(X['fillr'])
        a.li('R0', CARD_X); a.li('R1', CARD_Y); a.li('R2', CARD_W); a.li('R3', CARD_H); a.li('P0', X['rt10']); a.li('R4', CARD)
        a.call(X['rr'])
        a.li('R0', 0); a.call(G['pn_item']); a.call(G['pn_d2'])
        a.call(G['pn_sides'])
        a.unlink(); a.pop(4, None); a.rts()

    def sides(a):
        # pn_sides: both neighbours with their grey arrows
        a.label('pn_sides')
        a.link(0xc)
        a.li('R0', -1); a.li('R1', SIDE_L); a.call(G['pn_side'])
        a.li('R0', 1); a.li('R1', SIDE_R); a.call(G['pn_side'])
        a.li('R0', ARROW_L); a.li('R1', ARROW_Y); a.li('R2', 1); a.call(G['pn_trh'])
        a.li('R0', ARROW_R); a.li('R1', ARROW_Y); a.li('R2', -1); a.call(G['pn_trh'])
        a.unlink(); a.rts()

    def d2(a):
        # pn_d2(R0 item): title, line, big current value, previous / next with triangles, unit
        a.label('pn_d2')
        a.push(4, None); a.link(0x38); a.mov('R7', 'R0')
        a.call(G['pn_name']); a.li('R1', CX); a.li('R2', TITLE_T); a.li('R3', FONT1); a.li('P0', IN_W); a.li('R4', WHITE)
        a.call(G['pn_ct'])
        a.li('R0', CARD_X + 12); a.li('R1', LINE_Y); a.li('R2', CARD_W - 24); a.li('R3', 1); a.li('R4', ROW); a.call(X['fillr'])
        a.mov('R0', 'R7'); a.mov('R1', 'FP'); a.add7('R1', -0x30); a.call(X['ic_val']); a.call(G['pn_big'])
        a.mov('R0', 'R7'); a.call(G['pn_d3'])
        a.unlink(); a.pop(4, None); a.rts()

    def d3(a):
        # pn_d3(R0 item): previous / next with triangles, unit (EV / ISO)
        a.label('pn_d3')
        a.push(4, None); a.link(0xc); a.mov('R7', 'R0')
        a.li('R1', -1); a.call(G['pn_pv'])
        a.mov('R0', 'R7'); a.li('R1', 1); a.call(G['pn_pv'])
        a.li('R0', G['s_ev']); a.cmp('R7', '==', EV); a.if_cc('d3_u')
        a.li('R0', G['s_iso']); a.cmp('R7', '==', ISO); a.if_cc('d3_r', neg=True)
        a.label('d3_u')
        a.li('R1', CX); a.li('R2', UNIT_T); a.li('R3', FONT1); a.li('P0', IN_W); a.li('R4', DIMTXT); a.call(G['pn_ct'])
        a.label('d3_r'); a.unlink(); a.pop(4, None); a.rts()

    return [('pn_data', data), ('pn_tobj', tobj), ('pn_timer', timer), ('pn_timer2', timer2), ('pn_evt', evt), ('pn_close', close), ('pn_rel', rel), ('pn_root', root),
            ('pn_hide', hide), ('pn_key', key), ('pn_ka', ka), ('pn_kx', kx), ('pn_k2', k2), ('pn_chg', chg), ('pn_ct', ct), ('pn_tri', tri), ('pn_x2', x2),
            ('pn_px', px), ('pn_big', big), ('pn_asc', asc), ('pn_bign', bign), ('pn_pv', pv), ('pn_side', side), ('pn_draw', draw), ('pn_sides', sides), ('pn_d2', d2), ('pn_d3', d3)]


def place(G0, X, regions):
    G = dict(G0, **{k: 0x100000 for k in LABELS})
    for _ in range(4):
        rs = [list(r) for r in regions]; out = []; newG = dict(G)
        for name, emit in chunks(G, X):
            probe = Asm(0x100000); emit(probe); n = len(probe.assemble())
            for r in sorted(rs, key=lambda r: r[1] - r[0]):
                lo = r[0] + (-r[0]) % 4
                if lo + n <= r[1]:
                    a = Asm(lo); emit(a); code = a.assemble(); a.verify(); assert len(code) == n, name
                    out.append((lo, code, a, name)); r[0] = lo + n
                    newG.update({k: v for k, v in a.labels.items() if k in LABELS})
                    break
            else:
                raise SystemExit(f'no room for {name} ({n} bytes)')
        if newG == G:
            return out, G
        G = newG
    raise SystemExit('placement did not settle')


def helpers(img, stock):
    """X: the drawing helpers and INFO card functions this step calls, checked against the image"""
    L0, L6, a6, c6 = ic.helpers(stock)
    for k in ('rr', 'tw'):
        o = L6[k] - a6.org; assert c6[o:o + 24] == img[L6[k] - BASE:L6[k] - BASE + 24], k
    X = {'fillr': L0['fillr'], 'rr': L6['rr'], 'tw': L6['tw'], 'rt10': L6['rt10']}
    X.update(IC)
    # the INFO card functions are where step 31 put them (tools/infocells.py placement reproduced exactly)
    sig = {'ic_tr': lambda a: (a.li('P2', ic.TRANSLATOR), a.ld32('R1', 'P2', 0)),
           'ic_getv': lambda a: (a.link(0x14), a.mov('R1', 'R0'), a.li('R0', -1)),
           'ic_apply': lambda a: (a.link(0x10), a.mov('R2', 'R1'), a.mov('R1', 'R0')),
           'ic_info': lambda a: (a.li('P2', UIROOT), a.ld32('P0', 'P2', 0)),
           'ic_inv': lambda a: (a.link(0xc), a.mov('P2', 'R0')),
           'ic_val': lambda a: (a.push(5, 5), a.link(0x14), a.mov('R7', 'R0'), a.mov('P5', 'R1')),
           'ic_otext': lambda a: (a.link(0x14), a.st32('FP', -4, 'R1'), a.mov('P0', 'R0')),
           'ic_fit': lambda a: (a.push(4, 3), a.link(0x48))}
    for k, emit in sig.items():
        t = Asm(0); emit(t); want = t.assemble()
        assert img[X[k] - BASE:X[k] - BASE + len(want)] == want, k
    assert img[IC['ic_rec'] - BASE:IC['ic_rec'] - BASE + 2] == Asm_bytes(lambda a: a.mov('R1', 'R0')), 'ic_rec'
    assert img[IC['ic_opt'] + 1 - BASE] == 0xe2, 'ic_opt (step 67 jump to ro_opt)'
    return X


def Asm_bytes(emit):
    a = Asm(0); emit(a); return a.assemble()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    X = helpers(img, stock)
    assert word(ROOT_X) == 0x499de and struct.unpack_from('<I', stock, ROOT_X - BASE)[0] == 0x499de
    assert call_target(img, REL_SITE) == REL_STOCK and at(img, REL_SITE, 4) == at(stock, REL_SITE, 4)
    assert call_target(img, 0x49b18) == OPEN_INFO and at(img, INFO_CASE, 2) == bytes.fromhex('0630') and at(img, 0x49b1c, 4) == bytes.fromhex('3830a82e')
    assert at(img, 0x493d8, 0x18) == at(stock, 0x493d8, 0x18) and at(stock, 0x493e6, 2) == bytes.fromhex('2160')
    X.update({'stock_x': word(ROOT_X), 'prev_draw': word(SLOT_DRAW), 'prev_key': word(SLOT_KEY), 'prev_hide': word(SLOT_HIDE),
              'prev_evt': word(EVT_WORD)})
    assert X['prev_key'] == 0xcabac and X['prev_hide'] == 0xcca66, X
    out, G = place({}, X, free(base_mod, 32))
    total = 0
    for lo, code, a, name in out:
        assert at(img, lo, len(code)) == at(stock, lo, len(code)), hex(lo)
        assert not any(p < lo + len(code) and lo < q for p, q in spans), hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 92 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
        total += len(code)
    print('placed', total, 'bytes:', ', '.join(f'{n}@{lo:#x}+{len(c)}' for lo, c, _, n in out))

    def change(addr, nb, note):
        old = at(img, addr, len(nb))
        if any(p <= addr < q for p, q in spans):
            put(m, addr, old, nb, '第 92 步：' + note)
        else:
            assert old == at(stock, addr, len(nb)), hex(addr)
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 92 步：' + note})

    def site(addr, emit, note):
        c = Asm(addr); emit(c); nb = c.assemble(); c.verify(); assert len(nb) == 4; change(addr, nb, note)

    change(ROOT_X, struct.pack('<I', G['pn_root']), '根按键表 DELETE 一项 → pn_root（黑屏拍摄时按 DELETE 打开十字快调面板）')
    change(SLOT_DRAW, struct.pack('<I', G['pn_draw']), 'INFO 页绘制先经过 pn_draw（面板开着时画面板）')
    change(SLOT_KEY, struct.pack('<I', G['pn_key']), 'INFO 页按键先经过 pn_key（DELETE 开面板；面板开着时上下 / 拨轮调值、左右换功能）')
    change(SLOT_HIDE, struct.pack('<I', G['pn_hide']), 'INFO 页隐藏时面板关')
    change(EVT_WORD, struct.pack('<I', G['pn_evt']), '主线程消息 0x4e20 先经过 pn_evt（面板 1 秒计时到）')
    site(REL_SITE, lambda c: c.call(G['pn_rel']), '松键先经过 pn_rel（松开 DELETE 开始 1 秒计时）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    G = build(sys.argv[1], sys.argv[2])
    print({k: hex(v) for k, v in sorted(G.items(), key=lambda t: t[1])})
