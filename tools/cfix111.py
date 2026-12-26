#!/usr/bin/env python3
"""Step 111 (the owner, 2026-12-22, build 109 on the camera): 「c 档位的功能完全没用 彻查」, 「存为 C 档 点击后应该弹窗提示保存成功」,
「delete 的设置太繁杂了 这么多选项直接列出来 可以弄个小菜单」, 「快捷操作选项按右方向出来的是一个小下拉菜单而不是进入这个页面」.

1. C 档 never came on. Step 96 had two lines of the controller's port P0 (SFR 0x3e0) the wrong way round. Right is:
   bit 1 low = S, bit 2 low = C, bit 0 low = self-timer. Evidence in the controller program (work/body/body.lst):
   - 0xc79c9: bit 0 low starts the countdown (timer 0xc7aba, LED 0xc7ae0, events 2 / 4 / 5);
   - 0xc7dce: bit 0 low with the dial on B = the T function (self-timer + B);
   - 0xc9622, 0xc9786 -> 0xc97da: after cocking, the shutter fires again only while bit 2 is low;
   - 0xca46a: bit 1 -> 1, bit 2 -> 3, bit 0 -> 2, and the camera's service page prints these as Single / Continous /
     SelfTimer (0x4609c: 1, 3, 2).
   The emulator had the same mistake (emu/live.py), so every test passed. sw_dec is corrected (C is looked at first).
2. The half press right after a shot did not ask: sw_poll stopped while B[uiroot + 0x3270d] was set, and that byte is not
   "camera busy" but "a picture is shown by itself" (set 0x48f52, cleared by the next key 0x49946). Only the 0.5 s timer
   looks at it now (sw_evt). A key that opens a page from the dark screen (SET, MENU, INFO, ISO, DELETE) asks before the
   page opens, so the page shows the right settings at once. The dark screen still never asks by itself.
3. INFO card / DELETE panel 个人设定: 「C 档」 instead of 「---」 while the C profile is on.
4. MENU 快捷操作: right key opens the page too. It was caught only for SET; right becomes SET one handler later (step 84).
5. 快捷操作 page, 16 rows -> 4: INFO 页布局 >, C 档, 存为 C 档, DELETE 快调面板 >.
   - 存为 C 档: SET saves at once (step 89's cs_save), the rows are read again (C 档 shows 开启 now; until step 110 it still
     said 关闭), and a notice box says 「已存为 C 档 / 拨到 C 就用这套设置」 for 2 s, or 「保存失败 / 请检查 SD 卡」. Right does
     nothing on this row, as on the stock action rows (step 84).
   - DELETE 快调面板 > opens a page of its own: 快调面板 关闭 / 开启, then the 12 items 隐藏 / 显示. SET or right changes a row
     at once, without a popup. MENU or left goes back to 快捷操作.

6. Formatting the card in the camera deleted \\CMODE.BIN and with it the C profile (step 89 also dropped its copy in memory at
   the next card mount). Now cs_mount writes the copy back when the card has no such file (ms_open), so the C profile
   also moves on to another card put in while the camera is on. A file on the card still wins.

How: step 100's key, table, title and init pieces and its 「Panel: ...」 texts are taken out (back to stock dead code) and new
ones are placed; its value / dispatch / record / layout pieces stay. fm_mode 3 = 快捷操作, 4 = the DELETE page.
Notice boxes: two definitions of our own (ids 0x3b, 0x3c). msgbox_find_def 0x40cb8 must return a table index >= 0; the
callers compute 0x102068 + 44 * index in 32 bits, so for any 4-byte aligned address there is such an index
(44 * index = address - 0x102068 mod 2^32). Nothing is copied into the stock table. The box is opened as step 14 does it: by the
message-box timer, 0.1 s later, from the UI thread.

    python3 tools/cfix111.py BASE.json OUT.json
"""
import json
import os
import re
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quick100 as q
import sw96
from bfasm import Asm
from freespace import free
from infocells import call_target
from infopatch import FONT1
from menupatch import SUB, WHITE, pen
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 111 步：C 档生效（C 和自拍两根线认反了），存为 C 档一按就存并提示，DELETE 面板设置收进子页，快捷操作右键可进'
OUT100 = ('q_init', 'q_key', 'q_key2', 'q_open', 'q_tab', 'q_tab2', 'q_hdr', 'q_opts', 'q_draw', 't_cancel', 't_dosave', 't_save',
          *(f't_pk{k}' for k in range(12)))
OUT96 = ('sw_dec', 'sw_poll', 'sw_key', 'sw_evt')
FIND_DEF, MB_DEFS, DEF_SIZE = 0x40cb8, 0x102068, 0x2c
ON_TOP = 4                                               # in UIROOT's object: the box or popup on top of the page (0: none)
TIMER_START, MAINOBJ, TIMER_OFF = 0x81a6c, 0xe2f6c, 0x369b0    # the message-box timer (tools/pixguide.py, pac_guide); MAINOBJ is not UIROOT (8 bytes apart)
ID_OK, ID_BAD = 0x3b, 0x3c
FOPEN = 0xa7c8c
CS_SAVE, CS_BUF, CS_IN = 0xa939c, 0x38e08, 0x38e0c   # step 89 (checked in build())
ID_DEL = q.ID_QUICK                                   # on page 3 the same id opens the DELETE page (value 0, triangle)
NQ, ND = 4, 1 + len(q.ORDER)                          # rows of the two pages
T_SAVED, T_BAD = 'Saved as C mode\nUsed when the switch is at C', 'Saving failed\nCheck the SD card'
T_SAVE, T_ON = 'Save as C mode', 'Quick panel'
TEXTS = {T_SAVED: ('已存为 C 档\n拨到 C 就用这套设置', '已存為 C 檔\n撥到 C 就用這套設定'),
         T_BAD: ('保存失败\n请检查 SD 卡', '儲存失敗\n請檢查 SD 卡'), T_ON: ('快调面板', '快調面板')}


def note_addr(m, step, name):
    for p in m['patches']:
        x = re.match(rf'第 {step} 步：{name}（(\d+) 字节', p.get('note', ''))
        if x:
            return int(p['addr'], 16), p
    raise SystemExit(f'step {step}: {name} not found')


def labels100(m, img):
    """addresses of every label of step 100, from the notes of its patches; the bytes are checked"""
    G = {}
    strings = ['t_quick', 't_save', 't_panel', 't_cancel', 't_dosave', 't_hide', 't_show'] + [f't_pk{k}' for k in range(12)]
    rows = [struct.unpack_from('<8I', img, q.TABLE + 32 * i - BASE) for i in range(36)]
    G['ic_opts'] = rows[32][5]
    pieces = [(n, mk, note_addr(m, 100, n)[0]) for n, mk in q.makers(strings)]
    dummy = {k: 0x100000 for k in ('qk_cfg', 'qk_n', 'qk_tb', 'qk_build', 'qk_tab', 'qk_hdr', 'qk_lab', 'o_save', 'o_show', 'qk_is', 'qk_rowp',
                                   'qk_open', 'qk_key2', 'qk_tab2', 'qk_nobar', 's_info', 's_cmode', *strings)}
    for n, mk, at in pieces:
        if mk is None:
            G[n] = at; continue
        a = mk(at, {**dummy, **G}); a.assemble()
        G.update({l: a.addr(l) for l in a.labels if not l.startswith('__')})
    h = struct.unpack_from('<16I', img, G['qk_hdr'] - BASE); G['s_info'], G['s_cmode'] = h[0], h[4]
    assert h[2] == G['ic_opts'] and h[9] == q.ID_SAVE
    for n, mk, at in pieces:                          # the same bytes as in the mod = the labels are right
        if mk is not None:
            c = mk(at, G).assemble(); assert img[at - BASE:at - BASE + len(c)] == c, n
    return G


def index(addr):
    """the non-negative table index i with 0x102068 + 44 * i = addr (mod 2^32)"""
    d = (addr - MB_DEFS) % (1 << 32); assert d % 4 == 0
    i = d // 4 * pow(11, -1, 1 << 30) % (1 << 30); assert (MB_DEFS + 44 * i) % (1 << 32) == addr
    return i


def makers(X):
    M = []

    def piece(fn):
        M.append((fn.__name__, fn)); return fn

    # ------------------------------------------------------------ the main switch (step 96)
    @piece
    def sw_dec(a, G):                                 # R0 port P0 byte or -1 -> R0 1 S / 2 self-timer / 3 C / -1
        a.label('sw_dec')
        a.cmp('R0', '<', 0); a.if_cc('d_no')
        a.mov('R1', 'R0')
        a.li('R0', 3); a.btst('R1', 2); a.if_cc('d_r', neg=True)           # bit 2 low: C
        a.li('R0', 2); a.btst('R1', 0); a.if_cc('d_r', neg=True)           # bit 0 low: self-timer
        a.li('R0', 1); a.btst('R1', 1); a.if_cc('d_r', neg=True)           # bit 1 low: S
        a.label('d_no'); a.li('R0', -1)
        a.label('d_r'); a.rts()

    @piece
    def sw_poll(a, G):                                # main thread: read the switch, switch the profile when it moved
        a.label('sw_poll')
        a.push(6, 5); a.link(0xc)
        a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_far('p_r')
        a.call(G['sw_box']); a.cmp('R0', '==', 0); a.if_far('p_r', neg=True)
        a.li('P5', X['sw_raw']); a.ld32('R6', 'P5', 0)
        a.call(X['sw_read']); a.call(G['sw_dec']); a.mov('R7', 'R0')
        a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 'R6'); a.if_cc('p_same')
        a.call(G['sw_line'])
        a.label('p_same')
        a.cmp('R7', '==', -1); a.if_cc('p_r')
        a.li('P0', sw96.CS['cs_last']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R7'); a.if_cc('p_r')
        a.st32('P0', 0, 'R7'); a.mov('R0', 'R7'); a.call(sw96.CS['cs_apply'])
        a.label('p_r'); a.li('R0', 0); a.unlink(); a.pop(6, 5); a.rts()

    @piece
    def sw_line(a, G):                                # the switch moved: draw the 固件 page's reading again when it is open
        a.label('sw_line')
        a.link(0xc)
        a.call(X['sw_mode']); a.cmp('R0', '==', 0); a.if_cc('l_r')
        a.li('P0', X['sw_pobj']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('l_r')        # 固件 page drawn once
        a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x34); a.li('R1', 1); a.call_p('P2')   # invalidate it
        a.li('P2', q.UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x18); a.call_p('P2')
        a.label('l_r'); a.unlink(); a.rts()

    @piece
    def sw_box(a, G):                                 # R0 != 0: a box or popup is on top of the page. Sensor cleaning shows one while the controller waits
        a.label('sw_box')                             # for the release in a loop of its own; stock sends it nothing then, nor do we
        a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.mov('P0', 'R0'); a.ld32('R0', 'P0', ON_TOP)
        a.li('P0', X['sw_pobj']); a.ld32('R1', 'P0', 0); a.cmp('R0', '==', 'R1'); a.if_cc('b_r', neg=True); a.li('R0', 0)      # the 固件 page shows the reading: go on
        a.label('b_r'); a.rts()

    @piece
    def sw_key(a, G):                                 # main thread message 0x4e24: R0 object, R1 message
        a.label('sw_key')
        a.push(6); a.link(0xc); a.mov('R7', 'R0'); a.mov('R6', 'R1')
        a.mov('P0', 'R1'); a.ld32('R0', 'P0', 0xc); a.cmp('R0', '==', 0); a.if_cc('k_go')              # key let go
        a.ldb('R2', 'P0', 8); a.li('R1', ord('e')); a.cmp('R2', '==', 'R1'); a.if_cc('k_ask')           # half press
        a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('k_go')
        a.mov('P0', 'R0'); a.ld32('R0', 'P0', 0x14); a.cmp('R0', '==', 0); a.if_cc('k_go', neg=True)   # lit: the timer asks
        a.li('P0', G['sw_ks'])
        a.label('k_l'); a.ldb('R1', 'P0', 0); a.add7('P0', 1); a.cmp('R1', '==', 0); a.if_cc('k_go')
        a.cmp('R1', '==', 'R2'); a.if_cc('k_l', neg=True)                                              # a key that opens a page
        a.label('k_ask'); a.call(G['sw_poll'])
        a.label('k_go')
        a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(X['prev_key']); a.mov('R7', 'R0')
        a.call(X['sw_mode']); a.cmp('R0', '==', 0); a.if_cc('k_r')
        a.call(X['sw_arm'])
        a.label('k_r'); a.mov('R0', 'R7'); a.unlink(); a.pop(6); a.rts()
        a.label('sw_ks'); a.data(b'smixt\0')                                                          # SET MENU INFO DELETE ISO

    @piece
    def sw_evt(a, G):                                 # main thread message 0x4e20: our timer -> read again while lit
        a.label('sw_evt')
        a.mov('P0', 'R1'); a.ld32('R2', 'P0', 8); a.li('R3', sw96.SW_EVT); a.cmp('R2', '==', 'R3'); a.if_far(X['prev_evt'], neg=True)
        a.link(0xc)
        a.li('P0', X['sw_armf']); a.li('R0', 0); a.st32('P0', 0, 'R0')
        a.call(X['sw_mode']); a.cmp('R0', '==', 0); a.if_cc('e_r')
        a.li('R0', sw96.BUSY); a.add('R1', 'R1', 'R0'); a.mov('P0', 'R1'); a.ldb('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('e_arm', neg=True)
        a.call(G['sw_poll'])
        a.label('e_arm'); a.call(X['sw_arm'])
        a.label('e_r'); a.li('R0', 0); a.unlink(); a.rts()

    @piece
    def qn_dash(a, G):                                # value text of a card without a value: R7 item, inside infocells' text routine
        a.label('qn_dash')
        a.li('R1', q.PROFILE); a.cmp('R7', '==', 'R1'); a.if_cc('n_d', neg=True)
        a.li('P0', CS_IN); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 1); a.if_cc('n_d', neg=True)
        a.li('R0', X['s_cmode']); a.jump_l(q.IC_TR)
        a.label('n_d'); a.li('R0', X['dash']); a.rts()

    # ------------------------------------------------------------ the two pages
    @piece
    def qn_init(a, G):                                # CALL 0x48e22 (R2 = row table): page 3 / 4 -> our tables
        a.label('qn_init')
        a.li('P0', q.FM_MODE); a.ld32('P1', 'P0', 0); a.cmp('P1', '==', 3); a.if_cc('i_us')
        a.li('P2', 4); a.cmp('P1', '==', 'P2'); a.if_far(q.FP_INIT, neg=True)
        a.label('i_us')
        a.link(0x1c); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R3'); a.st32('FP', -0x10, 'P1')
        a.call(G['qn_tab']); a.mov('R2', 'R0')
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R3', 'FP', -0xc); a.ld32('P1', 'FP', -0x10); a.unlink()
        a.cmp('R2', '==', 0); a.if_cc('i_no')
        a.cmp('P1', '==', 3); a.if_far(q.MENU_INIT)
        a.li('P1', 32 * (NQ + 1)); a.mov('P2', 'R2'); a.add('P2', 'P2', 'P1'); a.mov('R2', 'P2'); a.jump_l(q.MENU_INIT)
        a.label('i_no'); a.li('P0', q.FM_MODE); a.st32('P0', 0, 'R2'); a.jump_l(q.FP_INIT)          # no memory: the main list

    @piece
    def qn_is(a, G):                                  # R0 list -> R3 = 3 / 4 when it is the MENU list on that page, else 0 (R0, R1 kept)
        a.label('qn_is')
        a.li('P0', q.UIROOT); a.ld32('R3', 'P0', 0); a.li('R2', q.MENU_OFF); a.add('R2', 'R2', 'R3'); a.li('R3', 0)
        a.cmp('R0', '==', 'R2'); a.if_cc('is_r', neg=True)
        a.li('P0', q.FM_MODE); a.ld32('R2', 'P0', 0); a.cmp('R2', '<', 3); a.if_cc('is_r'); a.mov('R3', 'R2')
        a.label('is_r'); a.rts()

    @piece
    def qn_key(a, G):                                 # list key slot (R0 list, R1 key): the MENU list, a row selected, no popup open
        old = q.OLD[q.SLOT_LKEY]
        a.label('qn_key')
        a.li('P0', q.UIROOT); a.ld32('R3', 'P0', 0); a.li('R2', q.MENU_OFF); a.add('R2', 'R2', 'R3'); a.cmp('R0', '==', 'R2'); a.if_far(old, neg=True)
        a.mov('P1', 'R0'); a.ld32('R2', 'P1', 0x2328); a.cmp('R2', '==', 0); a.if_far(old)
        a.ld32('R2', 'P1', 0x232c); a.shl('R2', 2); a.mov('P2', 'R2'); a.add('P2', 'P2', 'P1'); a.ld32('P2', 'P2', 0x2260)
        a.cmp('P2', '==', 0); a.if_far(old)
        a.ld32('R2', 'P2', 0x18); a.cmp('R2', '==', 0); a.if_far(old)
        a.link(0x18); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'P2')
        a.li('R0', 0x50); a.add('R0', 'R0', 'R2'); a.call(q.IS_VISIBLE); a.li('R2', 0xff); a.and_('R2', 'R0', 'R2')
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('P2', 'FP', -0xc); a.unlink()
        a.cmp('R2', '==', 0); a.if_far(old, neg=True)
        a.jump_l(G['qn_key2'])

    @piece
    def qn_key2(a, G):                                # R0 list, R1 key, P2 row
        old = q.OLD[q.SLOT_LKEY]
        a.label('qn_key2')
        a.li('R2', 0xff); a.and_('R3', 'R1', 'R2')
        a.li('P0', q.FM_MODE); a.ld32('P0', 'P0', 0); a.cmp('P0', '==', 3); a.if_cc('y_3'); a.li('P1', 4); a.cmp('P0', '==', 'P1'); a.if_far(G['qn_key4'])
        a.cmp('P0', '==', 0); a.if_far(old, neg=True)
        a.label('y_3')                                                     # MENU or 快捷操作: SET / right on 0x10e0 goes one page on
        a.li('R2', ord('s')); a.cmp('R3', '==', 'R2'); a.if_cc('y_o'); a.li('R2', ord('r')); a.cmp('R3', '==', 'R2'); a.if_far(old, neg=True)
        a.label('y_o')
        a.ld32('P1', 'P2', 4); a.li('P2', q.ID_QUICK); a.cmp('P1', '==', 'P2'); a.if_far(G['qn_open'])
        a.li('P2', q.ID_SAVE); a.cmp('P1', '==', 'P2'); a.if_far(old, neg=True)
        a.li('R2', ord('s')); a.cmp('R3', '==', 'R2'); a.if_far(G['qn_save'])
        a.li('R0', 0); a.rts()                                             # right on 存为 C 档: nothing

    @piece
    def qn_key4(a, G):                                # DELETE page
        a.label('qn_key4')
        for k, to in (('s', 'qn_tog'), ('r', 'qn_tog'), ('m', 'qn_back'), ('l', 'qn_back')):
            a.li('R2', ord(k)); a.cmp('R3', '==', 'R2'); a.if_far(G[to])
        a.jump_l(q.OLD[q.SLOT_LKEY])

    @piece
    def qn_open(a, G):                                # one page on: P0 = 0 -> 3 (row and scroll of the main list kept), 3 -> 4
        a.label('qn_open')
        a.link(0xc)
        a.mov('P1', 'R0'); a.li('P2', q.FM_MODE); a.cmp('P0', '==', 0); a.if_cc('o_m')
        a.li('R2', 4); a.jump_s('o_go')
        a.label('o_m'); a.ld32('R2', 'P1', 0x232c); a.st32('P2', 4, 'R2'); a.ld32('R2', 'P1', 0x48); a.st32('P2', 8, 'R2'); a.li('R2', 3)
        a.label('o_go'); a.st32('P2', 0, 'R2')
        a.li('R2', 0); a.st32('P1', 0x48, 'R2'); a.li('R1', 0x00010001)
        a.label('qn_bld')                                                  # also from qn_back (its frame)
        a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.call(q.BUILD_MENUS)
        a.unlink(); a.li('R0', 0); a.rts()

    @piece
    def qn_back(a, G):                                # DELETE page -> 快捷操作, its last row
        a.label('qn_back')
        a.link(0xc)
        a.mov('P1', 'R0'); a.li('P0', q.FM_MODE); a.li('R2', 3); a.st32('P0', 0, 'R2')
        a.li('R2', NQ - 1); a.st32('P1', 0x232c, 'R2'); a.li('R2', 0); a.st32('P1', 0x48, 'R2')
        a.li('R1', 0x01000001); a.jump_l(G['qn_bld'])

    @piece
    def qn_tog(a, G):                                 # R0 list, P2 row: value 0 <-> 1 through the menu's own way (stored as ever)
        a.label('qn_tog')
        a.push(6); a.link(0x14)
        a.mov('R7', 'R0'); a.ld32('R6', 'P2', 4)
        a.mov('R1', 'R6'); a.mov('R2', 'FP'); a.add7('R2', -4); a.call(q.GET_SITE)
        a.ld32('R2', 'FP', -4); a.li('R0', 1); a.st32('SP', 0xc, 'R0'); a.sub('R2', 'R0', 'R2'); a.mov('R1', 'R6')
        a.li('P2', q.UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0xc); a.call_p('P2')
        a.mov('R0', 'R7'); a.call(G['qn_show'])
        a.li('R0', 0); a.unlink(); a.pop(6); a.rts()

    @piece
    def qn_show(a, G):                                # R0 list: read all values again and draw the page
        a.label('qn_show')
        a.push(7); a.link(0xc); a.mov('R7', 'R0')
        a.call(X['qk_layout'])
        a.mov('R0', 'R7'); a.li('R1', 1); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x34); a.call_p('P2')
        a.unlink(); a.pop(7); a.rts()

    @piece
    def qn_save(a, G):                                # R0 list: 存为 C 档, then the notice (0.1 s later, by the message-box timer)
        a.label('qn_save')
        a.push(7); a.link(0x20); a.mov('R7', 'R0')
        a.call(CS_SAVE)
        a.mov('R0', 'R7'); a.call(G['qn_show'])
        a.li('R7', ID_BAD)
        a.li('P0', CS_BUF); a.ld32('P0', 'P0', 0); a.cmp('P0', '==', 0); a.if_cc('v_n')
        a.ld32('R0', 'P0', 0); a.li('R1', X['magic']); a.cmp('R0', '==', 'R1'); a.if_cc('v_n', neg=True); a.li('R7', ID_OK)
        a.label('v_n')
        a.li('P2', MAINOBJ); a.ld32('R0', 'P2', 0); a.li('R1', TIMER_OFF); a.add('R0', 'R0', 'R1')
        a.li('R1', 1); a.st32('SP', 0xc, 'R1'); a.li('R1', 0x14); a.st32('SP', 0x10, 'R1')
        a.st32('SP', 0x14, 'R7'); a.li('R1', 0); a.st32('SP', 0x18, 'R1')
        a.li('R1', 0x4e20); a.li('R2', 10); a.call(TIMER_START)
        a.li('R0', 0); a.unlink(); a.pop(7); a.rts()

    @piece
    def qn_find(a, G):                                # msgbox_find_def (R1 id): our two notices, else step 14's
        a.label('qn_find')
        a.li('R2', ID_OK); a.cmp('R1', '==', 'R2'); a.if_cc('f_ok')
        a.li('R2', ID_BAD); a.cmp('R1', '==', 'R2'); a.if_far(X['prev_find'], neg=True)
        a.li('R0', index(G['qn_defs'] + DEF_SIZE)); a.rts()
        a.label('f_ok'); a.li('R0', index(G['qn_defs'])); a.rts()

    @piece
    def q_defs(a, G):                                 # id, style, key mask, 1, auto-close ticks, 1, title, heading, 0, text, 0
        a.label('qn_defs')
        for i, t in ((ID_OK, 't_saved'), (ID_BAD, 't_bad')):
            a.data(struct.pack('<11I', i, 2, 0, 1, 200, 1, X['s_cmode'], 0, 0, G[t], 0))

    @piece
    def qn_tab(a, G):                                 # -> R0 row tables (built once): 快捷操作 4 rows + end, DELETE 13 rows + end; 0 = no memory
        n = NQ + 1 + ND + 1
        a.label('qn_tab')
        a.li('P0', X['qk_tb']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('t_new'); a.rts()
        a.label('t_new'); a.link(0xc); a.li('R0', 32 * n); a.call(q.MALLOC); a.unlink()
        a.cmp('R0', '==', 0); a.if_cc('t_r')
        a.mov('P1', 'R0'); a.li('R1', 8 * n); a.li('R2', 0)
        a.label('t_z'); a.st32('P1', 0, 'R2'); a.add7('P1', 4); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('t_z', neg=True)
        a.mov('P0', 'R0'); a.li('P1', G['qn_hdr']); a.li('R1', NQ + 2)
        a.label('t_h')
        for s, d in ((0, 0), (4, 4), (8, 8), (12, 0xc), (16, 0x10), (20, 0x14), (24, 0x1c)):
            a.ld32('R2', 'P1', s); a.st32('P0', d, 'R2')
        a.add7('P1', 28); a.add7('P0', 32); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('t_h', neg=True)
        a.jump_l(G['qn_tab2'])
        a.label('t_r'); a.rts()

    @piece
    def qn_tab2(a, G):                                # the 12 items: title of the INFO item, id, 隐藏 / 显示
        a.label('qn_tab2')
        a.li('P1', X['qk_ord']); a.li('R1', q.ID_PK0)
        a.label('t_i')
        a.ldb('R2', 'P1', 0); a.shl('R2', 4); a.li('R3', q.ITEMS); a.add('R2', 'R2', 'R3'); a.mov('P2', 'R2'); a.ld32('R2', 'P2', 0); a.st32('P0', 0, 'R2')
        a.st32('P0', 4, 'R1'); a.li('R3', 6); a.st32('P0', 0xc, 'R3'); a.li('R2', G['o_show']); a.st32('P0', 0x14, 'R2')
        a.add7('P1', 1); a.add7('P0', 32); a.add7('R1', 1); a.li('R2', q.ID_PK0 + len(q.ORDER)); a.cmp('R1', '==', 'R2'); a.if_cc('t_i', neg=True)
        a.li('R2', 1); a.st32('P0', 8, 'R2')
        a.li('P0', X['qk_tb']); a.st32('P0', 0, 'R0'); a.rts()

    @piece
    def q_hdr(a, G):                                  # label, id, +8, +0xc, +0x10 (1 = action), options, value-text function
        a.label('qn_hdr')
        for r in ((X['s_info'], q.ID_IC, 0, 6, 0, X['ic_opts'], q.FM_ROW), (X['s_cmode'], q.ID_C, 0, 6, 0, q.OFFON, 0),
                  (G['t_save'], q.ID_SAVE, 0, 6, 1, 0, 0), (X['t_panel'], ID_DEL, 0, 6, 0, X['ic_opts'], q.FM_ROW),
                  (0, 0, 1, 0, 0, 0, 0), (G['t_on'], q.ID_PANEL, 0, 6, 0, q.OFFON, 0)):
            a.data(struct.pack('<7I', *r))

    @piece
    def q_show(a, G):
        a.label('o_show'); a.data(b''.join(struct.pack('<5I', X[t], v, 0, 0x100, 0) for v, t in enumerate(('t_hide', 't_show'))) + bytes(20))

    @piece
    def qn_draw(a, G):                                # draw slot: title + 「MENU 返回」
        a.label('qn_draw')
        a.link(0xc); a.call(G['qn_is']); a.unlink(); a.cmp('R3', '==', 0); a.if_far(q.OLD[q.SLOT_LDRAW])
        a.push(4); a.link(0x10); a.mov('R7', 'R3')
        a.call(q.STOCK_LDRAW)
        a.li('R0', X['t_quick']); a.cmp('R7', '==', 3); a.if_cc('w_3'); a.li('R0', X['t_panel'])
        a.label('w_3')
        a.call(q.IC_TR); a.li('R1', 10); a.li('R2', pen(5, 20, FONT1)); a.li('R3', FONT1); a.li('R4', WHITE); a.call(q.TEXT)
        a.li('R0', q.T_BACK); a.call(q.IC_TR); a.mov('R7', 'R0'); a.li('R1', FONT1); a.call(q.TW)
        a.li('R1', 310); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'R7'); a.li('R2', pen(5, 20, FONT1)); a.li('R3', FONT1); a.li('R4', SUB); a.call(q.TEXT)
        a.li('R0', 0); a.unlink(); a.pop(4); a.rts()

    # ------------------------------------------------------------ the C profile after formatting / on a new card (step 89's cs_mount)
    @piece
    def ms_open(a, G):                                # fopen(R0 path, R1 mode); P5 = the profile buffer. No file, but a profile in memory: write it, open again
        a.label('ms_open')
        a.link(0x18); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.call(FOPEN); a.cmp('R0', '==', 0); a.if_cc('o_r', neg=True)
        a.ld32('R1', 'P5', 0); a.li('R2', X['magic']); a.cmp('R1', '==', 'R2'); a.if_cc('o_r', neg=True)
        a.mov('R0', 'P5'); a.call(X['cs_write'])
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.call(FOPEN)
        a.label('o_r'); a.unlink(); a.rts()

    STR = {'t_save': T_SAVE, 't_on': T_ON, 't_saved': T_SAVED, 't_bad': T_BAD}
    for n, t in STR.items():
        M.append((n, (lambda n, t: lambda a, G: (a.label(n), a.data(t.encode() + b'\0')))(n, t)))
    return M


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    Q = labels100(m, img)
    X = {k: Q[k] for k in ('qk_tb', 'qk_ord', 'qk_layout', 'ic_opts', 's_info', 's_cmode', 't_quick', 't_panel', 't_hide', 't_show')}
    data96 = note_addr(m, 96, 'sw_data')[0]; probe = Asm(data96); sw96.chunks({}, {})[0][1](probe); code = probe.assemble()
    assert at(img, data96, len(code)) == code
    X.update({k: probe.addr(k) for k in ('sw_raw', 'sw_armf', 'sw_pobj')})
    X.update({k: note_addr(m, 96, k)[0] for k in ('sw_read', 'sw_mode', 'sw_arm')})
    old96 = {k: note_addr(m, 96, k)[0] for k in OUT96}
    assert word(sw96.KEY_WORD) == old96['sw_key'] and word(sw96.EVT_WORD) == old96['sw_evt']
    # the handlers those two go on to (step 96's chain): the CALL in sw_key, the far jump in sw_evt
    X['prev_key'] = sw96.KEY_STOCK
    assert sw96.KEY_STOCK in [call_target(img, x) for x in range(old96['sw_key'], old96['sw_key'] + 72, 2) if img[x + 1 - BASE] == 0xe3]
    far = [call_target(img, x) for x in range(old96['sw_evt'], old96['sw_evt'] + 64, 2) if img[x + 1 - BASE] == 0xe2]
    far = [x for x in far if x < 0xe3000]; assert len(far) == 1, far
    X['prev_evt'] = far[0]
    X['prev_find'] = call_target(img, FIND_DEF); assert X['prev_find'] == 0xd2dca, hex(X['prev_find'])
    # step 89: cs_last, cs_buf, cs_in in this order; cs_save
    d89 = note_addr(m, 89, 'data')[0]; assert d89 == sw96.CS['cs_last'] == CS_BUF - 4 == CS_IN - 8 and note_addr(m, 89, 'cs_save')[0] == CS_SAVE
    import cmode89
    X['magic'] = cmode89.MAGIC; X['cs_write'] = note_addr(m, 89, 'cs_write')[0]
    mnt, pm = note_addr(m, 89, 'cs_mount'); open_ = [x for x in range(mnt, mnt + len(pm['new']) // 2, 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == FOPEN]; assert len(open_) == 1, open_
    # the dash of the INFO cards: R0 = STR_DASH just before UNLINK / pop / RTS of the text routine
    import infocells
    c = Asm(0); c.li('R0', infocells.STR_DASH); n_li = len(c.assemble()); c = Asm(0); c.li('R0', infocells.STR_DASH); c.unlink(); c.pop(5, 5); c.rts(); pat = c.assemble()
    dash = [i + BASE for i in range(0, len(img), 2) if img[i:i + len(pat)] == pat]; assert len(dash) == 1, [hex(x) for x in dash]
    X['dash'] = infocells.STR_DASH
    # step 100's hooks and pieces
    assert word(q.SLOT_LKEY) == Q['qk_key'] and word(q.SLOT_LDRAW) == Q['qk_draw'] and word(q.SLOT_LAYOUT) == Q['qk_layout']
    assert call_target(img, q.INIT_SITE) == Q['qk_init']
    lay = note_addr(m, 100, 'q_layout')[0]
    is_call = [x for x in range(lay, lay + 40, 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == Q['qk_is']]; assert len(is_call) == 1
    gone = [note_addr(m, 100, n)[1] for n in OUT100] + [note_addr(m, 96, n)[1] for n in OUT96]
    for p in gone:                                    # untouched since; back to stock
        lo = int(p['addr'], 16); assert '；' not in p['note'], p['note']; assert p['orig'] == at(stock, lo, len(p['new']) // 2).hex()
        m['patches'].remove(p)
    with tempfile.TemporaryDirectory() as t:          # free space without them
        tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); regions = sorted(free(tm, 8), key=lambda r: r[1] - r[0])
    M = makers(X)

    class Dummy(dict):
        def __missing__(self, k): return 0x100000
    sized = []
    for name, emit in M:
        a = Asm(0x100000); emit(a, Dummy()); sized.append((len(a.assemble()), name, emit))
    place, G = {}, {}
    for n, name, emit in sorted(sized, key=lambda s: -s[0]):
        i = next((i for i, (lo, hi) in enumerate(regions) if hi - lo >= n), None)
        assert i is not None, f'no free space for {name}: {n} bytes, left {sorted((hi - lo for lo, hi in regions), reverse=True)[:12]}'
        lo = regions[i][0]; place[name] = lo
        regions[i] = (lo + n + -(lo + n) % 4, regions[i][1]); regions.sort(key=lambda r: r[1] - r[0])
        a = Asm(lo); emit(a, Dummy()); a.assemble()
        G.update({l: a.addr(l) for l in a.labels if not l.startswith('__')})
    spans = []
    for n, name, emit in sized:
        lo = place[name]; a = Asm(lo); emit(a, G); code = a.assemble(); a.verify(); assert len(code) == n, name
        assert all(G[l] == a.addr(l) for l in a.labels if not l.startswith('__')) and lo % 4 == 0
        assert at(stock, lo, n) == at(built_image(m), lo, n), name
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, n).hex(), 'new': code.hex(),
                             'note': f'第 111 步：{name}（{n} 字节，没人调用的原厂代码，tools/freespace.py）'})
        spans.append((lo, lo + n))
    assert all(a[1] <= b[0] for a, b in zip(sorted(spans), sorted(spans)[1:]))

    def site(addr, emit, note, size=4):
        c = Asm(addr); emit(c); nb = c.assemble(); c.verify(); nb += bytes(size - len(nb)); put(m, addr, at(img, addr, size), nb, '第 111 步：' + note)
    slot = lambda addr, new, note: put(m, addr, at(img, addr, 4), struct.pack('<I', new), '第 111 步：' + note)
    site(q.INIT_SITE, lambda c: c.call(G['qn_init']), 'MENU 行表：快捷操作页、DELETE 页用自己的表')
    slot(q.SLOT_LKEY, G['qn_key'], 'MENU 按键先经过 qn_key（SET 和右键都能进快捷操作）')
    slot(q.SLOT_LDRAW, G['qn_draw'], '快捷操作页、DELETE 页的标题')
    site(is_call[0], lambda c: c.call(G['qn_is']), '排版也用于 DELETE 页')
    site(FIND_DEF, lambda c: c.jump_l(G['qn_find']), '提示框定义先经过 qn_find（已存为 C 档 / 保存失败）')
    slot(sw96.KEY_WORD, G['sw_key'], '主线程按键消息先经过新的 sw_key')
    slot(sw96.EVT_WORD, G['sw_evt'], '主线程界面消息先经过新的 sw_evt')
    site(dash[0], lambda c: c.call(G['qn_dash']), '个人设定卡片：用着 C 档时显示「C 档」', size=n_li)
    site(open_[0], lambda c: c.call(G['ms_open']), '插卡：卡上没有 C 档文件、内存里有就写回去（格式化后不丢）')
    # texts: the 「Panel: ...」 titles go, three new ones
    for code_ in ('zh_s', 'zh'):
        for k in [k for k in m['text_add'][code_] if k.startswith(q.PANEL_EN)] + ['Cancel', 'Save']:
            del m['text_add'][code_][k]
    for k, v in TEXTS.items():
        for code_, t in zip(('zh_s', 'zh'), v):
            assert k not in m['text_add'][code_], k; m['text_add'][code_][k] = t
    import fix98
    d = os.path.dirname(os.path.abspath(out_mod)); m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    with tempfile.TemporaryDirectory() as t:
        fix98.fonts(out_mod, t)
        for f in ('FONT1', 'FONT2'):
            shutil.copy(os.path.join(t, f'{f}-t98'), os.path.join(d, f'{f}-t111'))
    m['replace']['GUI/FONT1'] = 'FONT1-t111'; m['replace']['GUI/FONT2'] = 'FONT2-t111'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(', '.join(f'{name}@{place[name]:#x}/{n}' for n, name, _ in sized)); print('dash', hex(dash[0]), 'prev_evt', hex(X['prev_evt']))
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
