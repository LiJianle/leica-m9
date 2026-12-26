#!/usr/bin/env python3
"""Step 118 (the owner, 2026-12-24): 「c档和自拍档都弄成快捷使用自定义的个人配置吧，可以选择现有的个人配置，也可以把当前设置保存为这个档位的个人配置，
比如c档默认保存到第5个个人配置，自拍档保存到第6个」, 「第56相当于专门给这两个档位用的，原厂个人保存配置还是之前那四个，相当于写入的权限分开」.

Use, MENU 快捷操作 (6 rows, one screen):
  INFO 页布局 > | C 档 | 当前配置存为 C 档 | 自拍档 | 当前配置存自拍档 | DELETE 快调面板 >
- C 档: 原厂连拍 / 个人设定1-4 (the camera's own profiles, with the names the owner gave them) / 个人设定5; 自拍档: 原厂自拍, 1-4, 个人设定6
  (all seven in both lists do not fit into the popup).
- 当前配置存为 C 档 writes profile 5 and chooses it for C; 当前配置存自拍档 writes profile 6 and chooses it for the self-timer
  position. Nothing else writes these two; the camera's own 保存用户个人设定 still offers 1-4 only.
- Made simpler after 「假装自己是一个第一次用这个的老m9 用户 … 尽量减少学习成本」: the option that gives the position back is called
  what it does (not 关闭); choosing 5 / 6 while it is empty saves the active settings there, with the notice of the row below, instead
  of a dead end; the first profile for the self-timer position says that there is no countdown; the SET row 设定用户个人设定 shows
  个人设定5 / 6 while in use (it said "-") and its list names 1-4 as everywhere else.
- Switch to C / self-timer: the settings of S are kept aside, the chosen profile is used; back at S they return. C <-> self-timer
  goes straight from one to the other. A change made there is not kept (as at C before), also with one of 1-4 chosen.
- 「c和自拍档可以关闭，关闭就默认回原厂的功能」: with a profile the self-timer position releases at once, 原厂自拍 = the stock self-timer. The
  countdown belongs to the top-cover controller, but the stock menu 自拍设定 has 关闭 too: the controller then gets 0 seconds
  (parameter 9), sets its flag 0x1d9a bit 3 (0xca666) and the release at this position is the normal one (0xc7c06). sw_st sends this 0
  as long as the row 自拍档 is on, wherever the switch is (S and C have no use for the number, and a quick press right after moving
  the switch must not start a countdown); cs_timer sends it again when that changes; the setting itself stays. Continuous shooting at C is the controller's alone (0xc9622), as before.

Where it is kept:
- The choice of both positions: settings record 0xf904 (step 100's word), bits 17-19 C, 20-22 self-timer: 0 never set, 1 off,
  2-5 slot of the profile 1-4, 6 / 7 profile 5 / 6. Older firmware masks these bits off. Never set = as before: C uses
  profile 5 when the file says that it is on, self-timer off.
- Profiles 5 and 6: \\CMODE.BIN, now two records of the old 184 bytes, C first. Both ways compatible: a file of step 89-117 is the
  first record, and older firmware reads just that.
- Card mount: a record on the card wins; one that the card does not have but the camera's memory has stays and is written to
  the card (new card, formatted card, or a file from before this step).

- The settings are read from the controller 1-2 s after switching on. A key pressed before that made the camera look at the switch
  when the choice was not known yet, and not again: cs_load forgets the position when the settings have been read (they are the S
  ones then, whatever was in use), so the next look (key, half press, lit screen, card mount) decides anew.

Code: the pieces cs_* of steps 89 / 115, ms_open (111), the page's table and save pieces (111 / 113) are taken out and written anew;
cs_lock, cs_unlock, cs_off, sv_file, sv_fill, sv_again, ck_* stay (ck_swap: new place of the copy of S).
cs_in = 0 or position << 4 | choice (position 1 C, 2 self-timer), so everything that tests it for 0 is right as it is.

    python3 tools/swprof118.py mods/m9-plus/mod-menu117.json mods/m9-plus/mod-menu118.json        test: tools/swproftest.py
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aafont
import bfasm
import cfix111 as c1
import cmode89 as c0
import dotfont117
import fix98
import quick100 as q
import sw96
from awbname116 import glyph
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put
from xpanel117 import Asm

BASE = 0x20000
STEP_NAME = '第 118 步：C 档和自拍档各用一套个人设定（可选 1–4，或自己的 5 / 6）'
REC, SLOT, MAGIC, ACTIVE = c0.FILE, c0.SLOT, c0.MAGIC, c0.ACTIVE
SNAP, TMP, BUF = 2 * REC, 2 * REC + SLOT, 4 * REC + SLOT       # buffer: record C, record T, slot 0 of S, room to read the file
ID_C, ID_T, ID_SAVE, ID_SAVET = q.ID_C, 0x10ff, q.ID_SAVE, 0x10df
SEL_C, SEL_BITS = 17, 3                                         # in qk_cfg
OFF, OWN = 1, 6                                                 # choices: 1 off, 2-5 slot, 6 / 7 own
BOX = dict(ok0=0x3b, bad=0x3c, ok1=0x40, direct=0x41)
GUARD = 400                                                     # step 113: SET on the same row again within 4 s after a save does nothing
NOW = 0xc0064
WPARAM, TIMER = 0x3fd38, 0xc                                    # body_cmd23_write_param (R0 body, R1 option, R2 value); 自拍设定 in a slot
PF_ROW, PF_OPTS, PF_STOCK, UI_TR, STRCPY = 0x102e8c, 0x10293c, 0x74cbc, 0x40570, 0xc5a60      # SET row 设定用户个人设定, its options, its value text
ST_SITE, ST_ENC = 0x3fde0, 0x3e838                              # body_cmd23_write_param, option 1 (parameter 9): the only CALL of the encoder
P5, P6 = 'Profile 5', 'Profile 6'
T_LAB, T_SAVET = 'Self-timer mode', 'Save as self-timer'
T_STOCK_C, T_STOCK_T = 'Standard burst', 'Standard timer'
T_OK0, T_OK1 = 'Saved as Profile 5\nUsed when the switch is at C', 'Saved as Profile 6\nUsed at the self-timer position\nReleases at once, no countdown'
T_DIRECT = 'Used at the self-timer position\nReleases at once, no countdown'
TEXTS = {P5: ('个人设定5', '個人設定5'), P6: ('个人设定6', '個人設定6'), T_LAB: ('自拍档', '自拍檔'), T_SAVET: ('当前配置存自拍档', '目前設定存自拍檔'),
         T_OK0: ('已存为个人设定5\n拨到 C 就用这套设置', '已存為個人設定5\n撥到 C 就用這套設定'),
         T_OK1: ('已存为个人设定6\n拨到自拍档就用这套设置\n按快门直接拍 不倒计时', '已存為個人設定6\n撥到自拍檔就用這套設定\n按快門直接拍 不倒計時'),
         T_DIRECT: ('拨到自拍档就用这套设置\n按快门直接拍 不倒计时', '撥到自拍檔就用這套設定\n按快門直接拍 不倒計時'),
         T_STOCK_C: ('原厂连拍', '原廠連拍'), T_STOCK_T: ('原厂自拍', '原廠自拍')}
OUT = {89: ('cs_apply', 'cs_enter', 'cs_leave', 'cs_want', 'cs_getbuf', 'cs_write', 'cs_save', 'cs_disp', 'cs_get', 'cs_mount', 'cs_dec', 'cs_evt'),
       111: ('ms_open', 'qn_dash', 'qn_key2', 'qn_tab', 'q_hdr', 'qn_find', 'q_defs', 't_saved'), 113: ('qn_save', 'qn_sav2')}


def makers(X):
    M = []

    def piece(fn): M.append((fn.__name__, fn)); return fn

    def options(stock, own, value):                   # the stock function, 1-4 with their names, the position's own one
        rows = [(stock, OFF)] + [(X['names'] + 11 * k, 2 + k) for k in range(4)] + [(own, value)]
        return b''.join(struct.pack('<5I', t, v, 0, 0x100, 0) for t, v in rows) + bytes(20)

    # ------------------------------------------------------------ what a position uses
    @piece
    def cs_sel(a, G):                                 # R0 position (0 C, 1 self-timer) -> R0 1 off / 2-5 slot / 6, 7 own (only when it is there). Leaf; R3 = position
        a.label('cs_sel')
        a.mov('R3', 'R0'); a.li('P0', X['qk_cfg']); a.ld32('R1', 'P0', 0); a.lsr('R1', SEL_C); a.cmp('R3', '==', 0); a.if_cc('l_c'); a.lsr('R1', SEL_BITS)
        a.label('l_c'); a.li('R0', 7); a.and_('R1', 'R1', 'R0')
        a.li('P0', X['cs_buf']); a.ld32('P1', 'P0', 0)
        a.cmp('R1', '==', 0); a.if_cc('l_have', neg=True)
        a.li('R1', OFF); a.cmp('R3', '==', 0); a.if_cc('l_r', neg=True)          # never set: self-timer off, C by the flag in the file
        a.cmp('P1', '==', 0); a.if_cc('l_r'); a.ld32('R2', 'P1', 4); a.cmp('R2', '==', 0); a.if_cc('l_r'); a.li('R1', OWN)
        a.label('l_have'); a.li('R0', OWN); a.cmp('R1', '<', 'R0'); a.if_cc('l_r')
        a.sub('R2', 'R1', 'R0'); a.li('R0', OFF)
        a.cmp('P1', '==', 0); a.if_cc('l_no'); a.cmp('R2', '==', 0); a.if_cc('l_1'); a.li('P2', REC); a.add('P1', 'P1', 'P2')
        a.label('l_1'); a.ld32('R2', 'P1', 0); a.li('R0', MAGIC); a.cmp('R2', '==', 'R0'); a.li('R0', OFF); a.if_cc('l_no', neg=True)
        a.label('l_r'); a.mov('R0', 'R1')
        a.label('l_no'); a.rts()

    @piece
    def cs_set(a, G):                                 # R0 position, R1 choice: kept in step 100's word. Leaf
        a.label('cs_set')
        a.li('P0', X['qk_cfg']); a.ld32('R2', 'P0', 0); a.li('R3', 7 << SEL_C); a.shl('R1', SEL_C); a.cmp('R0', '==', 0); a.if_cc('e_c')
        a.shl('R3', SEL_BITS); a.shl('R1', SEL_BITS)
        a.label('e_c'); a.or_('R2', 'R2', 'R3'); a.sub('R2', 'R2', 'R3'); a.or_('R2', 'R2', 'R1'); a.st32('P0', 0, 'R2'); a.rts()

    @piece
    def cs_want(a, G):                                # R0 switch value (1 S, 2 self-timer, 3 C) -> R0 0 / position << 4 | choice
        a.label('cs_want')
        a.li('R1', 3); a.sub('R0', 'R1', 'R0'); a.li('R1', 1); a.cmp('R0', '<=u', 1); a.if_cc('h_us'); a.li('R0', 0); a.rts()
        a.label('h_us'); a.link(0xc); a.call(G['cs_sel']); a.unlink()
        a.cmp('R0', '==', OFF); a.if_cc('h_off'); a.add7('R3', 1); a.shl('R3', 4); a.or_('R0', 'R0', 'R3'); a.rts()
        a.label('h_off'); a.li('R0', 0); a.rts()

    # ------------------------------------------------------------ switching (main thread)
    @piece
    def cs_apply(a, G):                               # R0 switch value
        a.label('cs_apply')
        a.push(6, 3); a.link(0x10)
        a.mov('R6', 'R0'); a.call(G['cs_timer']); a.mov('R0', 'R6'); a.call(G['cs_want']); a.mov('R6', 'R0')
        a.li('P4', X['cs_in']); a.ld32('R0', 'P4', 0); a.cmp('R0', '==', 'R6'); a.if_far('a_ret')
        a.call(G['cs_getbuf']); a.mov('P5', 'R0'); a.cmp('P5', '==', 0); a.if_far('a_ret')
        a.call(X['cs_lock'])
        a.li('P0', c0.SETPTR); a.ld32('P3', 'P0', 0)
        a.cmp('R6', '==', 0); a.if_cc('a_out')
        a.ld32('R0', 'P3', ACTIVE); a.cmp('R0', '==', 1); a.if_cc('a_again')      # 速写: no switching, look again later
        a.ld32('R0', 'P4', 0); a.cmp('R0', '==', 0); a.if_cc('a_in', neg=True)    # C <-> self-timer: S is aside already
        a.call(G['cs_keep'])
        a.label('a_in'); a.call(G['cs_put']); a.jump_s('a_go')
        a.label('a_out'); a.call(G['cs_back'])
        a.label('a_go'); a.st32('P4', 0, 'R6'); a.st32('FP', -4, 'R0')
        a.li('R0', 0xff); a.st32('P3', ACTIVE, 'R0')                              # slot "changed": the stock function applies every setting
        a.mov('R0', 'P3'); a.call(c0.SELECT)
        a.ld32('R0', 'FP', -4); a.call(c0.PF_UNPACK)
        a.call(X['cs_unlock'])
        a.li('R0', 6); a.li('R1', 2); a.li('R2', 0); a.call(c0.POST); a.jump_s('a_ret')
        a.label('a_again'); a.call(X['sv_again'])
        a.label('a_ret'); a.li('R0', 0); a.unlink(); a.pop(6, 3); a.rts()

    @piece
    def cs_evt(a, G):                                 # main thread, message 0x4e20: ours (sent at a card mount) -> look at the position known now, not at the one when it was sent
        a.label('cs_evt')
        a.mov('P0', 'R1'); a.ld32('R2', 'P0', 8); a.li('R3', c0.EVT); a.cmp('R2', '==', 'R3'); a.if_far(c0.EVT_STOCK, neg=True)
        a.li('P0', X['cs_last']); a.ld32('R0', 'P0', 0); a.jump_l(G['cs_apply'])

    @piece
    def cs_keep(a, G):                                # P5 buffer, P3 settings: slot 0, the active slot and the m9-plus word of S aside
        a.label('cs_keep')
        a.link(0xc)
        a.ld32('R0', 'P3', ACTIVE); a.li('P0', X['cs_prev']); a.st32('P0', 0, 'R0')
        a.call(c0.PF_PACK); a.li('P0', X['cs_spf']); a.st32('P0', 0, 'R0')
        a.mov('R0', 'P5'); a.li('R1', SNAP); a.add('R0', 'R0', 'R1'); a.mov('R1', 'P3'); a.li('R2', SLOT); a.call(c0.MEMCPY)
        a.unlink(); a.rts()

    @piece
    def cs_back(a, G):                                # P5, P3: slot 0 of S back -> R0 its word, R1 its slot
        a.label('cs_back')
        a.link(0xc)
        a.mov('R0', 'P3'); a.mov('R1', 'P5'); a.li('R2', SNAP); a.add('R1', 'R1', 'R2'); a.li('R2', SLOT); a.call(c0.MEMCPY)
        a.li('P0', X['cs_spf']); a.ld32('R0', 'P0', 0); a.li('P0', X['cs_prev']); a.ld32('R1', 'P0', 0)
        a.unlink(); a.rts()

    @piece
    def cs_put(a, G):                                 # P5, P3, R6 choice -> R0 word to set after the slot is chosen (0: none), R1 slot
        a.label('cs_put')
        a.link(0xc)
        a.li('R0', 15); a.and_('R0', 'R6', 'R0'); a.li('R1', OWN); a.sub('R0', 'R0', 'R1'); a.cmp('R0', '<', 0); a.if_cc('u_own', neg=True)
        a.call(G['cs_back']); a.call(c0.PF_UNPACK)                                # 1-4: from the S settings; choosing the slot sets the profile's own word (step 32)
        a.li('R1', 15); a.and_('R1', 'R6', 'R1'); a.li('R0', 0); a.jump_s('u_r')
        a.label('u_own'); a.li('R1', REC); a.mul('R0', 'R1'); a.mov('R1', 'P5'); a.add('R1', 'R1', 'R0')
        a.mov('P1', 'R1'); a.ld32('R0', 'P1', 8); a.st32('FP', -4, 'R0')
        a.add7('R1', 12); a.mov('R0', 'P3'); a.li('R2', SLOT); a.call(c0.MEMCPY)
        a.ld32('R0', 'FP', -4); a.li('R1', 0)
        a.label('u_r'); a.unlink(); a.rts()

    @piece
    def sw_st(a, G):                                  # setting 自拍设定 -> seconds for the controller (R0 body, R1 value, R2 -> 16 bit out): 0 while 自拍档 is on
        a.label('sw_st')
        a.link(0x18); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R2')
        a.li('R0', 1); a.call(G['cs_sel']); a.cmp('R0', '==', OFF)
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -0xc); a.unlink(); a.if_far(ST_ENC)
        a.li('R0', 0); a.mov('P0', 'R2'); a.stw('P0', 0, 'R0'); a.rts()

    @piece
    def cs_timer(a, G):                               # main thread: 自拍档 went on or off -> the controller gets the seconds again
        a.label('cs_timer')
        a.push(7, 5); a.link(0xc)
        a.li('R0', 1); a.call(G['cs_sel']); a.li('R7', 0); a.cmp('R0', '==', OFF); a.if_cc('i_o'); a.li('R7', 1)
        a.label('i_o'); a.li('P5', G['cs_tm']); a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 'R7'); a.if_cc('i_r'); a.st32('P5', 0, 'R7')
        a.li('P0', c0.SETPTR); a.ld32('P1', 'P0', 0); a.ld32('R0', 'P1', ACTIVE); a.li('R1', SLOT); a.mul('R0', 'R1'); a.mov('P0', 'R0'); a.add('P1', 'P1', 'P0')
        a.ld32('R2', 'P1', TIMER); a.li('R1', 1); a.li('R0', sw96.BODY); a.call(WPARAM); a.cmp('R0', '<', 0); a.if_cc('i_r', neg=True)
        a.li('R0', -1); a.st32('P5', 0, 'R0')                                     # not taken: again next time
        a.label('i_r'); a.unlink(); a.pop(7, 5); a.rts()
        a.align(4); a.label('cs_tm'); a.data(bytes(4))

    # ------------------------------------------------------------ memory and file
    @piece
    def cs_getbuf(a, G):                              # -> R0 buffer or 0 (made once, under the settings lock: main and card thread)
        a.label('cs_getbuf')
        a.li('P0', X['cs_buf']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('g_new'); a.rts()
        a.label('g_new'); a.push(7); a.link(0xc); a.call(X['cs_lock'])
        a.li('P0', X['cs_buf']); a.ld32('R7', 'P0', 0); a.cmp('R7', '==', 0); a.if_cc('g_r', neg=True)
        a.li('R0', BUF); a.call(c0.MALLOC); a.mov('R7', 'R0'); a.cmp('R0', '==', 0); a.if_cc('g_r')
        a.mov('P1', 'R0'); a.li('R1', 0); a.li('R2', 2 * REC // 4)
        a.label('g_z'); a.st32('P1', 0, 'R1'); a.add7('P1', 4); a.add7('R2', -1); a.cmp('R2', '==', 0); a.if_cc('g_z', neg=True)
        a.li('P0', X['cs_buf']); a.st32('P0', 0, 'R0')
        a.label('g_r'); a.call(X['cs_unlock']); a.mov('R0', 'R7'); a.unlink(); a.pop(7); a.rts()

    @piece
    def cs_write(a, G):                               # R0 buffer -> R0 1 / 0: both records
        a.label('cs_write'); a.link(0xc); a.mov('R1', 'R0'); a.li('R0', X['s_path']); a.li('R2', 2 * REC); a.call(X['sv_file']); a.unlink(); a.rts()

    @piece
    def cs_save(a, G):                                # R0 position: the active settings become its own profile, chosen for it; sv_ok = 1 when it is on the card
        a.label('cs_save')
        a.push(6, 3); a.link(0xc + REC); a.mov('R6', 'R0'); a.li('R7', 0)
        a.call(G['cs_getbuf']); a.mov('P4', 'R0'); a.cmp('P4', '==', 0); a.if_cc('s_r')
        a.li('R1', REC); a.mul('R1', 'R6'); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0')
        a.li('R0', -REC); a.mov('R1', 'FP'); a.add('R0', 'R0', 'R1'); a.call(X['sv_fill'])                               # P5 record; the old one is on the stack now (changes P3)
        a.mov('R0', 'P4'); a.call(G['cs_write']); a.mov('R7', 'R0'); a.cmp('R0', '==', 0); a.if_cc('s_ok', neg=True)
        a.call(G['cs_undo']); a.jump_s('s_ap')
        a.label('s_ok'); a.mov('R0', 'R6'); a.mov('R1', 'R6'); a.add7('R1', OWN); a.call(G['cs_set'])
        a.label('s_ap'); a.li('P0', X['cs_last']); a.ld32('R0', 'P0', 0); a.call(G['cs_apply'])
        a.label('s_r'); a.li('P0', G['sv_ok']); a.st32('P0', 0, 'R7'); a.li('R0', 0); a.unlink(); a.pop(6, 3); a.rts()
        a.align(4); a.label('sv_ok'); a.data(bytes(4))

    @piece
    def cs_undo(a, G):                                # in cs_save's frame (no LINK of its own before FP is read): the old record back, in memory and on the card
        a.label('cs_undo')
        a.li('R1', -REC); a.mov('R0', 'FP'); a.add('R1', 'R1', 'R0'); a.mov('R0', 'P5'); a.li('R2', REC); a.link(0xc); a.call(c0.MEMCPY)
        a.li('R1', MAGIC); a.ld32('R0', 'P4', 0); a.cmp('R0', '==', 'R1'); a.if_cc('u_w'); a.ld32('R0', 'P4', REC); a.cmp('R0', '==', 'R1'); a.if_cc('u_n', neg=True)
        a.label('u_w'); a.mov('R0', 'P4'); a.call(G['cs_write'])
        a.label('u_n'); a.unlink(); a.rts()

    @piece
    def cs_mount(a, G):                               # card mount (card thread)
        a.label('cs_mount')
        a.push(7, 4); a.link(0x10)
        a.call(X['prev_mount']); a.st32('FP', -4, 'R0')
        a.call(G['cs_getbuf']); a.mov('P5', 'R0'); a.cmp('P5', '==', 0); a.if_cc('m_r')
        a.li('R1', TMP); a.add('R0', 'R0', 'R1'); a.mov('P4', 'R0'); a.call(G['cs_read'])
        a.call(X['cs_lock']); a.call(G['cs_merge']); a.mov('R7', 'R0'); a.call(X['cs_unlock'])
        a.cmp('R7', '==', 0); a.if_cc('m_ev'); a.mov('R0', 'P5'); a.call(G['cs_write'])
        a.label('m_ev'); a.li('R0', c0.EVT); a.li('R1', 0); a.li('R2', 0); a.call(c0.POST)                        # the main thread looks at the switch position again
        a.label('m_r'); a.ld32('R0', 'FP', -4); a.unlink(); a.pop(7, 4); a.rts()

    @piece
    def cs_read(a, G):                                # P4 room for the file: the records it has, the others with a wrong first word
        a.label('cs_read')
        a.push(7); a.link(0x10); a.li('R0', 0); a.st32('P4', 0, 'R0'); a.st32('P4', REC, 'R0')
        a.li('R0', X['s_path']); a.li('R1', X['s_rb']); a.call(c0.FOPEN); a.cmp('R0', '==', 0); a.if_cc('r_r')
        a.mov('R7', 'R0'); a.mov('R1', 'P4'); a.li('R2', 2 * REC); a.call(c0.FREAD); a.st32('FP', -4, 'R0'); a.mov('R0', 'R7'); a.call(c0.FCLOSE)
        a.ld32('R0', 'FP', -4); a.li('R1', REC); a.cmp('R0', '==', 'R1'); a.if_cc('r_r'); a.li('R1', 2 * REC); a.cmp('R0', '==', 'R1'); a.if_cc('r_r')
        a.li('R0', 0); a.st32('P4', 0, 'R0'); a.st32('P4', REC, 'R0')             # neither one nor two records: not ours
        a.label('r_r'); a.unlink(); a.pop(7); a.rts()

    @piece
    def cs_merge(a, G):                               # P5 buffer, P4 what was read -> R0 1 = the card lacks a record that memory has
        a.label('cs_merge')
        a.push(6); a.link(0xc); a.li('R7', 0); a.li('R6', 0)
        a.label('g_l'); a.mov('P0', 'P4'); a.mov('P1', 'R6'); a.add('P0', 'P0', 'P1'); a.ld32('R0', 'P0', 0); a.li('R1', MAGIC); a.cmp('R0', '==', 'R1'); a.if_cc('g_card')
        a.mov('P0', 'P5'); a.add('P0', 'P0', 'P1'); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R1'); a.if_cc('g_n', neg=True); a.li('R7', 1); a.jump_s('g_n')
        a.label('g_card'); a.mov('R0', 'P5'); a.add('R0', 'R0', 'R6'); a.mov('R1', 'P4'); a.add('R1', 'R1', 'R6'); a.li('R2', REC); a.call(c0.MEMCPY)
        a.label('g_n'); a.li('R0', REC); a.cmp('R6', '==', 'R0'); a.mov('R6', 'R0'); a.if_cc('g_l', neg=True)
        a.mov('R0', 'R7'); a.unlink(); a.pop(6); a.rts()

    @piece
    def cs_load(a, G):                                # CALL at DES_SITE, the settings have just been read (R4, R7 kept): nothing in use, position not known
        a.label('cs_load')
        a.li('R0', 0); a.li('P0', X['cs_in']); a.st32('P0', 0, 'R0'); a.li('R0', -1); a.li('P0', X['cs_last']); a.st32('P0', 0, 'R0'); a.jump_l(X['prev_des'])

    # ------------------------------------------------------------ the rows
    @piece
    def cs_disp(a, G):                                # R0 obj, R1 id, R2 value
        a.label('cs_disp')
        a.li('R3', ID_C); a.cmp('R1', '==', 'R3'); a.if_cc('p_us'); a.li('R3', ID_T); a.cmp('R1', '==', 'R3'); a.if_far(X['prev_disp'], neg=True)
        a.label('p_us')
        a.push(6); a.link(0x18); a.li('R7', 0); a.li('R0', ID_C); a.cmp('R1', '==', 'R0'); a.if_cc('p_c'); a.li('R7', 1)
        a.label('p_c'); a.mov('R6', 'R2'); a.cmp('R6', '==', 0); a.if_cc('p_r')
        a.mov('R0', 'R7'); a.call(G['cs_sel']); a.st32('FP', -4, 'R0'); a.li('P0', X['qk_cfg']); a.ld32('R0', 'P0', 0); a.st32('FP', -8, 'R0')
        a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(G['cs_set']); a.mov('R0', 'R7'); a.call(G['cs_sel']); a.cmp('R0', '==', 'R6'); a.if_cc('p_ok')
        a.li('P0', X['qk_cfg']); a.ld32('R0', 'FP', -8); a.st32('P0', 0, 'R0')    # 5 / 6 still empty: the active settings become it, as with the row below
        a.mov('R0', 'R7'); a.call(G['cs_save']); a.mov('R0', 'R7'); a.mov('R1', 'R7'); a.add7('R1', 2); a.call(G['qn_told']); a.jump_s('p_r')
        a.label('p_ok'); a.li('P0', X['cs_last']); a.ld32('R0', 'P0', 0); a.call(G['cs_apply'])
        a.cmp('R7', '==', 0); a.if_cc('p_r'); a.cmp('R6', '==', OFF); a.if_cc('p_r'); a.ld32('R0', 'FP', -4); a.cmp('R0', '==', OFF); a.if_cc('p_r', neg=True)
        a.li('R0', BOX['direct']); a.li('R1', 3); a.call(G['qn_note'])            # 自拍档 from the stock self-timer to a profile: say that there is no countdown
        a.label('p_r'); a.li('R0', 0); a.unlink(); a.pop(6); a.rts()

    @piece
    def cs_get(a, G):                                 # R0 obj, R1 id, R2 -> u32 out
        a.label('cs_get')
        a.li('R3', ID_C); a.cmp('R1', '==', 'R3'); a.li('R3', 0); a.if_cc('t_us'); a.li('R3', ID_T); a.cmp('R1', '==', 'R3'); a.li('R3', 1); a.if_cc('t_us')
        a.li('R3', ID_SAVET); a.cmp('R1', '==', 'R3'); a.if_far(X['prev_get'], neg=True); a.li('R0', 0); a.mov('P2', 'R2'); a.jump_s('t_st')
        a.label('t_us'); a.push(7); a.link(0xc); a.mov('R7', 'R2'); a.mov('R0', 'R3'); a.call(G['cs_sel']); a.mov('P2', 'R7'); a.unlink(); a.pop(7)
        a.label('t_st'); a.st32('P2', 0, 'R0'); a.li('R0', 0); a.rts()

    @piece
    def qn_dash(a, G):                                # value text of a card without a value: R7 item, inside infocells' text routine
        a.label('qn_dash')
        a.li('R1', q.PROFILE); a.cmp('R7', '==', 'R1'); a.if_cc('n_d', neg=True)
        a.li('P0', X['cs_in']); a.ld32('R1', 'P0', 0); a.li('R0', 15); a.and_('R1', 'R1', 'R0'); a.li('R0', OWN); a.cmp('R1', '<', 'R0'); a.if_cc('n_d')
        a.cmp('R1', '==', 'R0'); a.li('R0', G['s_p5']); a.if_cc('n_t'); a.li('R0', G['s_p6'])
        a.label('n_t'); a.jump_l(q.IC_TR)
        a.label('n_d'); a.li('R0', X['dash']); a.rts()

    @piece
    def pf_fmt(a, G):                                 # value text of the SET row 设定用户个人设定 (R0 buffer): 个人设定5 / 6 while in use, else the stock one, both in the menu language
        a.label('pf_fmt')
        a.push(7); a.link(0xc); a.mov('R7', 'R0'); a.call(PF_STOCK)
        a.li('P0', c0.SETPTR); a.ld32('P0', 'P0', 0); a.ld32('R1', 'P0', ACTIVE); a.mov('R0', 'R7'); a.cmp('R1', '==', 0); a.if_cc('b_tr', neg=True)
        a.li('P0', X['cs_in']); a.ld32('R1', 'P0', 0); a.li('R2', 15); a.and_('R1', 'R1', 'R2'); a.li('R2', OWN); a.cmp('R1', '<', 'R2'); a.if_cc('b_tr')
        a.li('R0', G['s_p5']); a.cmp('R1', '==', 'R2'); a.if_cc('b_tr'); a.li('R0', G['s_p6'])
        a.label('b_tr'); a.call(UI_TR); a.cmp('R0', '==', 'R7'); a.if_cc('b_r'); a.mov('R1', 'R0'); a.mov('R0', 'R7'); a.call(STRCPY)
        a.label('b_r'); a.li('R0', 0); a.unlink(); a.pop(7); a.rts()

    @piece
    def q_optc(a, G): a.label('o_c'); a.data(options(G['s_bur'], G['s_p5'], OWN))

    @piece
    def q_optt(a, G): a.label('o_t'); a.data(options(G['s_tim'], G['s_p6'], OWN + 1))

    @piece
    def q_hdr(a, G):                                  # label, id | action << 16, options, value-text function; id 0 = end of a page
        a.label('qn_hdr')
        for t, i, act, o, f in ((X['s_info'], q.ID_IC, 0, X['ic_opts'], q.FM_ROW), (X['s_cmode'], ID_C, 0, G['o_c'], 0), (X['t_save'], ID_SAVE, 1, 0, 0),
                                (G['s_lab'], ID_T, 0, G['o_t'], 0), (G['s_savet'], ID_SAVET, 1, 0, 0), (X['t_panel'], c1.ID_DEL, 0, X['ic_opts'], q.FM_ROW),
                                (0, 0, 0, 0, 0), (X['t_on'], q.ID_PANEL, 0, q.OFFON, 0)):
            a.data(struct.pack('<4I', t, i | act << 16, o, f))

    @piece
    def qn_tab(a, G):                                 # -> R0 row tables (built once): 快捷操作 6 rows + end, DELETE 13 rows + end; 0 = no memory
        n = NQ + 1 + c1.ND + 1
        a.label('qn_tab')
        a.li('P0', X['qk_tb']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('t_new'); a.rts()
        a.label('t_new'); a.link(0xc); a.li('R0', 32 * n); a.call(q.MALLOC); a.unlink()
        a.cmp('R0', '==', 0); a.if_cc('t_r')
        a.mov('P1', 'R0'); a.li('R1', 8 * n); a.li('R2', 0)
        a.label('t_z'); a.st32('P1', 0, 'R2'); a.add7('P1', 4); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('t_z', neg=True)
        a.mov('P0', 'R0'); a.li('P1', G['qn_hdr']); a.li('R1', NQ + 2)
        a.label('t_h')
        a.ld32('R2', 'P1', 0); a.st32('P0', 0, 'R2'); a.ldw('R2', 'P1', 4); a.st32('P0', 4, 'R2'); a.ldw('R3', 'P1', 6); a.st32('P0', 0x10, 'R3')
        a.li('R3', 6); a.cmp('R2', '==', 0); a.if_cc('t_row', neg=True); a.li('R3', 1); a.st32('P0', 8, 'R3'); a.li('R3', 0)
        a.label('t_row'); a.st32('P0', 0xc, 'R3')
        a.ld32('R2', 'P1', 8); a.st32('P0', 0x14, 'R2'); a.ld32('R2', 'P1', 12); a.st32('P0', 0x1c, 'R2')
        a.add7('P1', 16); a.add7('P0', 32); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('t_h', neg=True)
        a.jump_l(X['qn_tab2'])
        a.label('t_r'); a.rts()

    @piece
    def qn_key2(a, G):                                # R0 list, R1 key, P2 row
        old = q.OLD[q.SLOT_LKEY]
        a.label('qn_key2')
        a.li('R2', 0xff); a.and_('R3', 'R1', 'R2')
        a.li('P0', q.FM_MODE); a.ld32('P0', 'P0', 0); a.cmp('P0', '==', 3); a.if_cc('y_3'); a.li('P1', 4); a.cmp('P0', '==', 'P1'); a.if_far(X['qn_key4'])
        a.cmp('P0', '==', 0); a.if_far(old, neg=True)
        a.label('y_3')                                                            # MENU or 快捷操作: SET / right on 0x10e0 goes one page on
        a.li('R2', ord('s')); a.cmp('R3', '==', 'R2'); a.if_cc('y_o'); a.li('R2', ord('r')); a.cmp('R3', '==', 'R2'); a.if_far(old, neg=True)
        a.label('y_o')
        a.ld32('P1', 'P2', 4); a.li('P2', q.ID_QUICK); a.cmp('P1', '==', 'P2'); a.if_far(X['qn_open'])
        a.li('P2', ID_SAVE); a.cmp('P1', '==', 'P2'); a.if_cc('y_s'); a.li('P2', ID_SAVET); a.cmp('P1', '==', 'P2'); a.if_far(old, neg=True)
        a.label('y_s'); a.li('R2', ord('s')); a.cmp('R3', '==', 'R2'); a.if_far(G['qn_save'])
        a.li('R0', 0); a.rts()                                                    # right on a row that saves: nothing

    @piece
    def qn_grd(a, G):                                 # R1 row (0 saves C, 1 the self-timer; 2 / 3 = notice from 自拍档 / C 档, nothing to guard) -> R0 1: its notice came less than GUARD ticks ago (step 113)
        a.label('qn_grd')
        a.li('P0', G['qs_t']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('j_n'); a.ld32('R0', 'P0', 4); a.cmp('R0', '==', 'R1'); a.if_cc('j_n', neg=True)
        a.link(0xc); a.call(NOW); a.unlink(); a.li('P0', G['qs_t']); a.ld32('R1', 'P0', 0); a.sub('R0', 'R0', 'R1'); a.li('R1', GUARD); a.cmp('R0', '<u', 'R1'); a.if_cc('j_n', neg=True)
        a.li('R0', 1); a.rts()
        a.label('j_n'); a.li('R0', 0); a.rts()
        a.align(4); a.label('qs_t'); a.data(bytes(8))

    @piece
    def qn_save(a, G):                                # R0 list, P1 id of the row, SET: nothing for GUARD ticks after this row saved, else save, then the notice
        a.label('qn_save')
        a.push(6); a.link(0xc); a.mov('R7', 'R0')
        a.li('P0', ID_SAVE); a.li('R6', 0); a.cmp('P1', '==', 'P0'); a.if_cc('v_c'); a.li('R6', 1)
        a.label('v_c'); a.mov('R1', 'R6'); a.call(G['qn_grd']); a.cmp('R0', '==', 0); a.if_cc('v_r', neg=True)
        a.mov('R0', 'R6'); a.call(G['cs_save'])
        a.mov('R0', 'R7'); a.call(X['qn_show']); a.mov('R0', 'R6'); a.mov('R1', 'R6'); a.call(G['qn_told'])
        a.label('v_r'); a.li('R0', 0); a.unlink(); a.pop(6); a.rts()

    @piece
    def qn_told(a, G):                                # R0 position, R1 row: the notice after a save
        a.label('qn_told')
        a.li('P0', G['sv_ok']); a.ld32('R2', 'P0', 0); a.mov('R3', 'R0'); a.li('R0', BOX['bad']); a.cmp('R2', '==', 0); a.if_cc('v_n')
        a.li('R0', BOX['ok0']); a.cmp('R3', '==', 0); a.if_cc('v_n'); a.li('R0', BOX['ok1'])
        a.label('v_n'); a.jump_l(G['qn_note'])

    @piece
    def qn_note(a, G):                                # R0 box id, R1 row it belongs to: open it 0.1 s later, by the message-box timer
        a.label('qn_note')
        a.link(0x20); a.st32('SP', 0x14, 'R0'); a.li('P0', G['qs_t']); a.st32('P0', 4, 'R1'); a.call(NOW); a.li('P0', G['qs_t']); a.st32('P0', 0, 'R0')
        a.li('P2', c1.MAINOBJ); a.ld32('R0', 'P2', 0); a.li('R1', c1.TIMER_OFF); a.add('R0', 'R0', 'R1')
        a.li('R1', 1); a.st32('SP', 0xc, 'R1'); a.li('R1', 0x14); a.st32('SP', 0x10, 'R1'); a.li('R1', 0); a.st32('SP', 0x18, 'R1')
        a.li('R1', 0x4e20); a.li('R2', 10); a.call(c1.TIMER_START)
        a.unlink(); a.rts()

    @piece
    def qn_find(a, G):                                # msgbox_find_def (R1 id): our four notices, else step 14's
        a.label('qn_find')
        for i, (k, d) in enumerate((('ok0', 'qd_ok0'), ('bad', 'qd_bad'), ('ok1', 'qd_ok1'), ('direct', 'qd_direct'))):
            a.li('R3', c1.index(G[d])); a.li('R2', BOX[k]); a.cmp('R1', '==', 'R2'); a.if_cc('f_r')
        a.jump_l(X['prev_find'])                      # R0 = the box, still untouched: step 14 writes its button texts there
        a.label('f_r'); a.mov('R0', 'R3'); a.rts()

    def box(k, title, text): return struct.pack('<11I', BOX[k], 2, 0, 1, 300, 1, title, 0, 0, text, 0)                  # id, style, keys, 1, 3 s, 1, title, heading, 0, text, 0

    @piece
    def q_defs1(a, G):
        a.label('qd_ok0'); a.data(box('ok0', X['s_cmode'], G['s_ok0'])); a.label('qd_ok1'); a.data(box('ok1', G['s_lab'], G['s_ok1']))

    @piece
    def q_defs2(a, G):
        a.label('qd_bad'); a.data(box('bad', X['s_prof'], X['t_bad'])); a.label('qd_direct'); a.data(box('direct', G['s_lab'], G['s_direct']))

    for n, t in dict(s_p5=P5, s_p6=P6, s_lab=T_LAB, s_savet=T_SAVET, s_ok0=T_OK0, s_ok1=T_OK1, s_direct=T_DIRECT, s_bur=T_STOCK_C, s_tim=T_STOCK_T).items():
        M.append((n, (lambda n, t: lambda a, G: (a.label(n), a.data(t.encode() + b'\0')))(n, t)))
    return M


NQ = 6                                                          # rows of 快捷操作


def step_of(m, name):
    return next(s for s in (115, 114, 113, 111, 89) if any(p.get('note', '').startswith(f'第 {s} 步：{name}（') for p in m['patches']))


def fonts(m, base_mod, out_mod):
    """the characters of the new texts that were still Leica's 1 bit glyphs, made as in steps 98 / 116; everything else must come out as before"""
    src, dst = (os.path.dirname(os.path.abspath(x)) for x in (base_mod, out_mod)); use = aafont.chars(out_mod); new = None
    with tempfile.TemporaryDirectory() as t:
        fix98.fonts(out_mod, t)
        for n in ('FONT1', 'FONT2'):
            a, b = open(os.path.join(src, m['replace']['GUI/' + n]), 'rb').read(), open(os.path.join(t, n + '-t98'), 'rb').read()
            if n == 'FONT1': b = dotfont117.add(b)
            cnt = struct.unpack_from('<I', a, len(a) - 12)[0]; diff = {chr(c) for c in range(cnt) if glyph(a, c) != glyph(b, c)}
            assert diff <= {c for v in TEXTS.values() for t_ in v for c in t_} and all(glyph(b, ord(c)) for c in diff), (n, diff)
            left = {c for c in use if ord(c) < cnt and glyph(a, ord(c)) and not glyph(b, ord(c))}; assert not left, left
            miss = {c for v in TEXTS.values() for t_ in v for c in t_ if c > ' ' and not glyph(b, ord(c))}; assert not miss, f'no smooth glyph for {miss}'
            open(os.path.join(dst, n + '-t118'), 'wb').write(b); m['replace']['GUI/' + n] = n + '-t118'; print(n, len(a), '->', len(b), 'new:', ''.join(sorted(diff)))


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda b, x: struct.unpack_from('<I', b, x - BASE)[0]
    text = lambda x: at(img, x, 80).split(b'\0')[0].decode()
    N = lambda s, n: c1.note_addr(m, s, n)
    asm = lambda lo, f, A=bfasm.Asm: (lambda a: (f(a), a.assemble(), a.verify())[1])(A(lo))
    calls = lambda lo, k, op=0xe3: [x for x in range(lo, lo + k, 2) if img[x + 1 - BASE] == op]
    size = lambda p: len(p['new']) // 2
    # ------------------------------------------------ what stays, and where it is
    d = N(89, 'data')[0]; X = {k: d + 4 * i for i, k in enumerate(('cs_last', 'cs_buf', 'cs_in', 'cs_prev', 'cs_spf'))}
    a = bfasm.Asm(d); c0.chunks({'s_save': 0})[0][1](a); a.assemble(); X.update({k: a.addr(k) for k in ('s_path', 's_rb')})
    assert X['cs_buf'] == c1.CS_BUF and X['cs_in'] == c1.CS_IN and text(X['s_path']) == '\\CMODE.BIN' and text(X['s_rb']) == 'rb'
    X.update({n: N(89, n)[0] for n in ('cs_lock', 'cs_unlock')}); X.update({n: N(115, n)[0] for n in ('sv_file', 'sv_fill', 'sv_again')})
    X.update({n: N(111, n)[0] for n in ('qn_key4', 'qn_open', 'qn_tab2', 'qn_show', 't_save', 't_bad')})
    qd = N(100, 'q_data')[0]; X.update(qk_cfg=qd, qk_tb=qd + 8); assert word(img, qd) == q.DEFAULT and at(img, qd + 12, 12) == bytes(q.ORDER)
    h = [struct.unpack_from('<7I', img, N(111, 'q_hdr')[0] - BASE + 28 * k) for k in range(6)]
    assert [r[1] for r in h] == [q.ID_IC, ID_C, ID_SAVE, c1.ID_DEL, 0, q.ID_PANEL] and h[2][0] == X['t_save']
    X.update(s_info=h[0][0], s_cmode=h[1][0], t_panel=h[3][0], t_on=h[5][0], ic_opts=h[0][5]); assert text(X['s_cmode']) == c0.LABEL
    X['s_prof'] = word(img, q.ITEMS + 16 * q.PROFILE); assert text(X['s_prof']) == 'Profile'
    X['names'] = word(img, 0x10293c + 20); assert [word(img, 0x10293c + 20 * k) for k in range(1, 5)] == [X['names'] + 11 * k for k in range(4)]
    X['dash'] = __import__('infocells').STR_DASH
    far = lambda n: [t for t in (call_target(img, x) for x in calls(N(89, n)[0], size(N(89, n)[1]), 0xe2)) if t < 0xe3000]
    X['prev_get'] = far('cs_get')[0]; X['prev_disp'] = far('cs_disp')[0]; X['prev_find'] = [call_target(img, x) for x in calls(N(111, 'qn_find')[0], 36, 0xe2)][0]
    X['prev_mount'] = call_target(img, calls(N(89, 'cs_mount')[0], 20)[0]); print({k: hex(v) for k, v in X.items() if k.startswith('prev')})
    X['prev_des'] = call_target(img, q.DES_SITE); assert at(img, q.DES_SITE + 1, 1) == b'\xe3'
    for i in (ID_T, ID_SAVET): assert not [j for j in range(0, len(img) - 4, 2) if img[j:j + 4] == struct.pack('<I', i) and j % 4 == 0 or img[j:j + 2] == struct.pack('<H', i) and img[j - 1] == 0xe1], hex(i)
    assert call_target(img, ST_SITE) == ST_ENC and at(img, ST_SITE, 4) == at(stock, ST_SITE, 4)
    # ------------------------------------------------ out with the old pieces; everything that calls them
    old = {n: N(s, n)[0] for s, L in OUT.items() for n in L}; gone = [(N(s, n)[1], n) for s, L in OUT.items() for n in L]; inside = [(int(p['addr'], 16), int(p['addr'], 16) + size(p)) for p, _ in gone]
    out = lambda x: any(lo <= x < hi for lo, hi in inside); inv = {v: k for k, v in old.items()}
    sites = [(x, inv[call_target(img, x)], img[x + 1 - BASE] == 0xe3) for x in range(BASE, BASE + len(img) - 4, 2) if img[x + 1 - BASE] in (0xe2, 0xe3) and call_target(img, x) in inv and not out(x)]
    assert sorted({n for _, n, _ in sites}) == sorted(('cs_apply', 'cs_evt', 'cs_get', 'cs_disp', 'cs_mount', 'qn_dash', 'qn_key2', 'qn_tab', 'qn_find')), sites
    assert not [hex(i + BASE) for i in range(0, len(img) - 4, 4) if struct.unpack_from('<I', img, i)[0] in inv and not out(i + BASE)]
    for p, n in gone: lo = int(p['addr'], 16); assert p['orig'] == at(stock, lo, size(p)).hex(), n; m['patches'].remove(p)
    now = built_image(m)
    with tempfile.TemporaryDirectory() as t: tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); room = [list(r) for r in free(tm, 8)]
    # ------------------------------------------------ in with the new ones: the biggest first, each in the tightest place
    M = makers(X); names = set(); sizes = {}; where = {}
    class Any(dict):
        def __missing__(s, k): return 0x100000
    for n, mk in M: a = Asm(0x100000); mk(a, Any()); sizes[n] = len(a.assemble()); names |= {l for l in a.labels if not l.startswith('__')}
    G = {}
    for n, mk in sorted(M, key=lambda t: -sizes[t[0]]):
        r = min((r for r in room if r[1] - r[0] >= sizes[n]), key=lambda r: r[1] - r[0], default=None); assert r, (n, sizes[n], room[:3])
        where[n] = r[0]; r[0] += sizes[n] + -sizes[n] % 4
        a = Asm(where[n]); mk(a, Any()); a.assemble(); G.update({l: a.addr(l) for l in a.labels if not l.startswith('__')})
    for n, mk in M:
        lo = where[n]; a = Asm(lo); mk(a, G); code = a.assemble(); a.verify(); assert len(code) == sizes[n] and lo % 4 == 0 and at(stock, lo, len(code)) == at(now, lo, len(code)), n
        assert all(G[l] == a.addr(l) for l in a.labels if not l.startswith('__'))
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(), 'note': f'第 118 步：{n}（{len(code)} 字节，没人调用的原厂代码，tools/freespace.py）'})
    # ------------------------------------------------ the pieces that stay: calls to the new places, changed constants
    for x, n, call in sites:
        new = asm(x, lambda a: a.call(G[n]) if call else a.jump_l(G[n])); put(m, x, at(img, x, 4), new, f'第 118 步：→ 新的 {n}')

    put(m, q.DES_SITE, at(img, q.DES_SITE, 4), asm(q.DES_SITE, lambda a: a.call(G['cs_load'])), '第 118 步：读完设置后重新看一次主开关（cs_load）')
    m['patches'].append({'file': 'BF547', 'addr': hex(ST_SITE), 'orig': at(stock, ST_SITE, 4).hex(), 'new': asm(ST_SITE, lambda a: a.call(G['sw_st'])).hex(), 'note': '第 118 步：自拍档用着个人设定时不倒计时（发 0 秒），关闭时照原厂'})

    def swap(piece, was, now_, note):
        lo, p = piece; o, w = asm(lo, was), asm(lo, now_); f = [x for x in range(lo, lo + size(p), 2) if at(img, x, len(o)) == o]; assert len(f) == 1 and len(o) == len(w), (note, f)
        put(m, f[0], o, w, '第 118 步：' + note)
    swap(N(114, 'ck_swap'), lambda a: a.li('R1', c0.SNAP), lambda a: a.li('R1', SNAP), 'S 档设置在内存里的新位置')
    swap(N(111, 'qn_init'), lambda a: a.li('P1', 32 * (c1.NQ + 1)), lambda a: a.li('P1', 32 * (NQ + 1)), '快捷操作页多了两行')
    swap(N(111, 'qn_back'), lambda a: (a.li('R2', c1.NQ - 1), a.st32('P1', 0x232c, 'R2')), lambda a: (a.li('R2', NQ - 1), a.st32('P1', 0x232c, 'R2')), 'DELETE 页退回最后一行')
    swap(N(100, 'q_des'), lambda a: a.li('R2', 1 << q.OFF_BIT | (1 << len(q.ORDER)) - 1), lambda a: a.li('R2', 0x7f0000 | (1 << len(q.ORDER)) - 1), '读设置：C 档、自拍档的选择也留下')
    swap(N(100, 'q_disp'), lambda a: (a.li('R1', ID_C), a.li('R2', 2)), lambda a: (a.li('R1', ID_C), a.li('R2', 0)), '旧的「保存」入口不再有用（值 2 现在是个人设定1）')
    assert [word(img, PF_ROW + 4 * k) for k in (1, 5, 7)] == [0x400b, PF_OPTS, PF_STOCK]
    for x, v, note in [(PF_ROW + 0x1c, G['pf_fmt'], 'SET 页显示正在用的个人设定5 / 6（pf_fmt）')] + [(PF_OPTS + 20 * k + 0xc, 0x100, f'SET 页的列表也按菜单语言显示个人设定{k}') for k in range(1, 5)]:
        assert at(img, x, 4) == at(stock, x, 4); m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': at(stock, x, 4).hex(), 'new': struct.pack('<I', v).hex(), 'note': '第 118 步：' + note})
    for k, v in TEXTS.items():
        for code_, t in zip(('zh_s', 'zh'), v): assert k not in m['text_add'][code_], k; m['text_add'][code_][k] = t
    for code_ in ('zh_s', 'zh'): del m['text_add'][code_][c1.T_SAVED]
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); fonts(m, base_mod, out_mod); json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(sum(sizes.values()), 'bytes:', ', '.join(f'{n}@{where[n]:#x}/{sizes[n]}' for n, _ in M)); print('called from', [(hex(x), n) for x, n, _ in sites])


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
