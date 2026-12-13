#!/usr/bin/env python3
"""Step 31: the three small cards at the bottom of the INFO page can show other items and change them
(design 方案 C, docs/info-edit/README.md, owner 2026-12-13).

INFO page
- Normal: as before (default cards SD卡 / 快门速度 / 镜头, drawn by step 5's info_draw).
- Any arrow key -> selection mode: the first editable card is selected (lighter card, red dot in the
  top-right corner) and turns into a "wheel": the previous value above, the next value below. Up/down
  or the thumb wheel change the value at once, through the same call the MENU / SET popups use
  (uiroot vt+0x0c (id, value, 1)), so it is stored like any stock setting. Left/right move to the next
  editable card (read-only cards are skipped). SET leaves selection mode. Any other key leaves it too
  and then does what it always does (INFO closes the page, MENU opens the menu, ...).
- Items: ISO 0x2001, 白平衡 0x4002 (grey-card "Manual" is skipped when stepping), 曝光补偿 0x4001,
  压缩格式 0x4007, 分辨率 0x4008, 镜头 0x1001 (editable only while 镜头检测 = 手动; then the card shows
  the chosen lens's full name, wrapped, without the wheel lines: the names are too long), 快门速度 and
  SD卡 (read only, from the stock INFO children as before).

Settings page (MENU, bottom row 「INFO 页三格」, id 0x10f7)
- SET opens a full-screen page (the stock option popup with one dummy option, drawn by ic_pop like the
  WB-shift panel): the three cards with their current values; the selected card shows the other items
  it can take above and below it. Left/right = card, up/down / wheel = item (items used by the other two
  cards are left out), SET saves, MENU leaves without saving.
- The choice is remembered: its own settings record entry (tag 0xf902, 4 bytes: three item numbers +
  magic 0xc5), appended / read by hooks chained in front of step 10's (ser_hook / des_hook). No entry
  (first start, or a record written by an older build) -> the default SD卡 / 快门速度 / 镜头.

Changed words (stock value in "orig"; putting them back = the stock / previous behaviour):
- INFO vtable 0xfccf0: draw 0xfcd08 (step 5 info_draw -> ic_draw, which calls info_draw first),
  on_key 0xfcd0c (0x4f028 -> ic_key), on_hide 0xfcd20 (0x4f060 -> ic_hide).
- MENU list key slot 0xfcfc4 and option popup draw slot 0xfd050 (-> ic_lkey / ic_pop, both go on to
  the previous handlers for every other row / popup).
- menu_item_get_value / main_msg_dispatch entries (-> ic_get / ic_disp, then the previous chain).
- settings_serialize / settings_deserialize hook sites (-> ic_ser / ic_des, then step 10's hooks).
- MENU table row 0x2b348 (the spare terminator copy since step 25; the real terminator follows).
Code: dead ezxml / eCos code (tools/deadcode.py; never called, no pointers, never ran in the emulator).

    python3 tools/infocells.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
import infopatch
import menupatch
from infopatch import rgb, CANVAS, FONT1, FONT2
from menupatch import UIROOT, MENU_OFF, IS_VISIBLE, UDIV, BLACK, WHITE, CARD, ROW, SUB, RED, DIMTXT

BASE = 0x20000
REGIONS = [(0xca838, 0xcae38), (0xd4ce4, 0xd52ac), (0xcf3e0, 0xcf89c), (0xcc88c, 0xccb20)]
# (0xcaf64-0xcb14c and 0xcb890-0xcba40: step 32, tools/profiles.py)
ID_IC = 0x10f7
ROW_SLOT = 0x2b348                       # spare terminator copy in the MENU table (real one at 0x2b368)
TAG, MAGIC = 0xf902, 0xc5
INFO_OFF = 0xaffc                        # INFO page object = uiroot + 0xaffc (uiroot_build 0x4949e)
SLOT_DRAW, SLOT_KEY, SLOT_HIDE = 0xfcd08, 0xfcd0c, 0xfcd20
STOCK_KEY, STOCK_HIDE = 0x4f028, 0x4f060
SLOT_LKEY, SLOT_POP = 0xfcfc4, 0xfd050
GET_VALUE, DISPATCH = 0x42530, 0x42854
SER_SITE, DES_SITE = 0x751bc, 0x75030
TLV_PUT, TLV_GET = 0x773bc, 0x77300
UI_TR, TRANSLATOR = 0x40570, 0x2adf34
SPRINTF, WB_FMT = 0xc5a60, 0x74d2c       # WB_FMT(buf): Kelvin mode -> "5600K"-style text, 0; else < 0
ID_LENS_DET, LENS_MANUAL = 0x1000, 2
DET_TAB = 0xe5c70                        # 镜头检测 options: Off 0 / Auto 1 / Manual 2 (20-byte entries)
DET_AUTO = DET_TAB + 20
STR_SHUTTER, STR_LENS, STR_SD, STR_DASH = 0xf4e3c, 0xf4e4c, 0xf3fef, 0xf2de0
FREE_MB, TOTAL_MB = infopatch.FREE_MB, menupatch.INFO_TOTAL
SHUTTER_TEXT, LENS_TEXT = infopatch.SHUTTER_TEXT, infopatch.LENS_TEXT
DIM2 = rgb('#6e6e74')
STEP_NAME = '第 31 步：INFO 页下面三格可自定义、可直接改（方案 C）+ MENU「INFO 页三格」设置页'

# item: (label key (address or own string), setting id, option table, kind)
# kind 0 = option table, 1 = lens (option table, editable only in manual lens mode; shown as the stock
# lens text), 2 = shutter speed (stock text), 3 = SD free space
ISO, WB, EV, COMP, RES, LENS, SHUT, SD = range(8)
# name keys: short English (the stock "White balance", "Exposure comp.", ... are wider than a card)
ITEMS = [('s_iso', 0x2001, 0x255678, 0), ('s_wb', 0x4002, 0xe7aa8, 0), ('s_ev', 0x4001, 0xe73e0, 0),
         ('s_fmt', 0x4007, 0xe7b84, 0), ('s_size', 0x4008, 0xe7cc4, 0), (STR_LENS, 0x1001, 0x255178, 1),
         ('s_shut', 0, 0, 2), (STR_SD, 0, 0, 3)]
# INFO page card titles: always Simplified Chinese, like step 5's (电池 / 可拍 / ...; step 26 left them so)
ZH_NAMES = ['ISO', '白平衡', '曝光补偿', '压缩格式', '分辨率', '镜头', '快门速度', 'SD卡']
DEFAULT = (SD, SHUT, LENS)
WB_SKIP = 8                              # grey-card "Manual": not reached by stepping

# English keys (the program text) -> Simplified / Traditional Chinese (GUI/TRANS)
TEXTS = {'row': ('Custom INFO', 'INFO 页自定义', 'INFO 頁自訂'),
         'title': ('INFO bottom cells', 'INFO 页下面三格', 'INFO 頁下面三格'),
         'set': ('SET to save', 'SET 确定', 'SET 確定'),
         'ro': ('View only', '只看', '只看'),
         'wb': ('WB', '白平衡', '白平衡'),
         'ev': ('EV', '曝光补偿', '曝光補償'),
         'fmt': ('Format', '压缩格式', '壓縮格式'),
         'size': ('Size', '分辨率', '分辨率'),
         'shut': ('Shutter', '快门速度', '快門速度'),
         'dnf': ('DNG+fine', 'DNG+精细', 'DNG+精細'),
         'dnb': ('DNG+bas.', 'DNG+基本', 'DNG+基本')}

# settings page geometry (docs/info-edit P1-P5)
PG_Y, PG_H = 80, 84
VAL_W = 88                               # value text: x0+10 .. x0+98 of a 100 px card
REEL = [(-2, 26, 20, DIMTXT), (-1, 50, 26, DIM2), (1, 168, 26, DIM2), (2, 198, 20, DIMTXT)]


class RAsm(Asm):
    """Asm whose label lookups fall back to labels shared by all regions (G)"""
    G = {}

    def addr(self, t):
        if isinstance(t, str):
            return self.labels[t] if t in self.labels else RAsm.G[t]
        return t

    def la(self, d, label):
        self.li_addr(d, label)

    def li_addr(self, d, label):
        from bfasm import regnum
        g, n = regnum(d)
        self._emit(4, lambda pc: [0xe100 | g << 3 | n, self.addr(label) & 0xffff],
                   lambda pc: f'{d}.L = {self.addr(label) & 0xffff:#x};')
        self._emit(4, lambda pc: [0xe140 | g << 3 | n, self.addr(label) >> 16],
                   lambda pc: f'{d}.H = {self.addr(label) >> 16:#x};')


def helpers(img):
    a0 = infopatch.build(img); a0.assemble()
    menupatch.SET_POPUP_C = True
    a6 = menupatch.patches(img, 6)[0]; c6 = a6.assemble()
    return a0.labels, a6.labels, a6, c6


# ================================================================ code chunks
# Each chunk is emit(a, X) with X = external addresses; chunks are packed into REGIONS in order.

def ch_small(a, X):
    """tr, getv, apply, rec, otext, dot, data-free leaf helpers"""
    # ic_tr(R0 key) -> R0 text (the key itself while no translator is set up)
    a.label('ic_tr')
    a.li('P2', TRANSLATOR); a.ld32('R1', 'P2', 0); a.cmp('R1', '==', 0); a.if_cc('ic_tr_r')
    a.link(0xc); a.call(UI_TR); a.unlink()
    a.label('ic_tr_r'); a.rts()

    # ic_getv(R0 id) -> R0 value (-1 when the getter does not know the id)
    a.label('ic_getv')
    a.link(0x14)
    a.mov('R1', 'R0'); a.li('R0', -1); a.st32('FP', -4, 'R0')
    a.mov('R2', 'FP'); a.add7('R2', -4)
    a.call(GET_VALUE)                        # menu_item_get_value(-, id, &out) (through the m9-plus chain)
    a.ld32('R0', 'FP', -4)
    a.unlink(); a.rts()

    # ic_apply(R0 id, R1 value): uiroot vt+0x0c (id, value, 1), as the MENU / SET popups do on SET
    a.label('ic_apply')
    a.link(0x10)
    a.mov('R2', 'R1'); a.mov('R1', 'R0')
    a.li('R0', 1); a.st32('SP', 0xc, 'R0')
    a.li('P2', UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0xc)
    a.call_p('P2')
    a.unlink(); a.rts()

    # ic_rec(R0 item) -> P0 item record {key, id, table, kind}; R1 clobbered
    a.label('ic_rec')
    a.mov('R1', 'R0'); a.shl('R1', 4); a.la('P0', 'ic_items'); a.mov('P1', 'R1'); a.add('P0', 'P0', 'P1')
    a.rts()

    # ic_edit(R0 item) -> R0 1 editable / 0 (快门速度, SD卡)
    a.label('ic_edit')
    a.link(0xc)
    a.call('ic_rec'); a.ld32('R0', 'P0', 12)
    a.cmp('R0', '<=', 1); a.if_cc('ie_no', neg=True)          # kind 0 and the lens (kind 1)
    a.label('ie_yes'); a.li('R0', 1); a.unlink(); a.rts()
    a.label('ie_no'); a.li('R0', 0); a.unlink(); a.rts()

    # ic_otext(R0 option entry, R1 item) -> R0 text: translated label; ISO drops the "ISO " prefix;
    # 压缩格式 DNG & JPG fine / basic -> "DNG+fine" / "DNG+bas." (the stock names are ~130 px wide)
    a.label('ic_otext')
    a.link(0x14); a.st32('FP', -4, 'R1')
    a.mov('P0', 'R0'); a.ld32('R0', 'P0', 0)
    a.li('R2', COMP); a.cmp('R1', '==', 'R2'); a.if_cc('io_t', neg=True)      # DNG & JPG: short names
    a.ld32('R2', 'P0', 4); a.li('R3', 6); a.cmp('R2', '==', 'R3'); a.if_cc('io_c7', neg=True)
    a.la('R0', 's_dnf'); a.jump_s('io_t')
    a.label('io_c7')
    a.li('R3', 7); a.cmp('R2', '==', 'R3'); a.if_cc('io_t', neg=True)
    a.la('R0', 's_dnb')
    a.label('io_t')
    a.call('ic_tr')
    a.ld32('R1', 'FP', -4); a.cmp('R1', '==', ISO); a.if_cc('io_r', neg=True)
    a.mov('P0', 'R0')
    a.ldb('R1', 'P0', 0); a.li('R2', ord('I')); a.cmp('R1', '==', 'R2'); a.if_cc('io_r', neg=True)
    a.ldb('R1', 'P0', 3); a.li('R2', ord(' ')); a.cmp('R1', '==', 'R2'); a.if_cc('io_r', neg=True)
    a.add7('R0', 4)
    a.label('io_r'); a.unlink(); a.rts()

    # ic_dot(R0 x, R1 y): red dot, 8 px across
    a.label('ic_dot')
    a.push(4, 5); a.link(0xc)
    a.mov('R5', 'R0'); a.mov('R6', 'R1'); a.li('R7', 0); a.li('R4', RED)
    a.la('P5', 'ic_dottab')
    a.label('id_l')
    a.ldb('R2', 'P5', 0); a.add7('P5', 1)
    a.add('R0', 'R5', 'R2'); a.add('R1', 'R6', 'R7'); a.shl('R2', 1); a.li('R3', 8); a.sub('R2', 'R3', 'R2'); a.li('R3', 1)
    a.call(X['fillr'])
    a.add7('R7', 1); a.li('R0', 8); a.cmp('R7', '<', 'R0'); a.if_cc('id_l')
    a.unlink(); a.pop(4, 5); a.rts()

    # ic_info -> P0 = INFO page object (P2 clobbered)
    a.label('ic_info')
    a.li('P2', UIROOT); a.ld32('P0', 'P2', 0); a.li('P2', INFO_OFF); a.add('P0', 'P0', 'P2')
    a.rts()

    # ic_inv(R0 widget): invalidate (vt+0x34, 1)
    a.label('ic_inv')
    a.link(0xc)
    a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x34); a.li('R1', 1); a.call_p('P2')
    a.unlink(); a.rts()


def ch_opt(a, X):
    # ic_opt(R0 item, R1 delta -1/0/+1) -> R0 option entry of the current value moved by delta, or 0
    # (value not in the table, or moved past either end). White balance skips grey-card "Manual".
    # The lens wheel is [Auto, the manual lens list]: in Auto (or Off) mode the current entry is that
    # 镜头检测 option, down goes to the first lens (Off: to Auto); in Manual mode up past the first lens is Auto.
    a.label('ic_opt')
    a.push(4, 3); a.link(0xc)
    a.mov('R6', 'R0'); a.mov('R7', 'R1')
    a.call('ic_rec'); a.mov('P3', 'P0')
    a.li('R0', LENS); a.cmp('R6', '==', 'R0'); a.if_cc('op_gen', neg=True)
    a.li('R0', ID_LENS_DET); a.call('ic_getv')
    a.li('R1', LENS_MANUAL); a.cmp('R0', '==', 'R1'); a.if_cc('op_gen')
    a.li('R1', 20); a.mul('R1', 'R0'); a.li('R2', DET_TAB); a.add('R1', 'R1', 'R2'); a.mov('P5', 'R1')
    a.cmp('R7', '==', 0); a.if_cc('op_ret')
    a.cmp('R7', '<', 0); a.if_cc('op_none')
    a.li('R1', DET_AUTO); a.mov('P5', 'R1')
    a.cmp('R0', '==', 0); a.if_cc('op_ret')                    # Off -> Auto
    a.ld32('P5', 'P3', 8); a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('op_none')
    a.jump_s('op_ret')                                          # Auto -> first lens
    a.label('op_gen')
    a.ld32('R0', 'P3', 4); a.call('ic_getv'); a.mov('R5', 'R0')
    a.ld32('P4', 'P3', 8); a.mov('P5', 'P4')
    a.label('op_find')
    a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('op_none')
    a.ld32('R0', 'P5', 4); a.cmp('R0', '==', 'R5'); a.if_cc('op_found')
    a.add7('P5', 20); a.jump_s('op_find')
    a.label('op_found')
    a.cmp('R7', '==', 0); a.if_cc('op_ret')
    a.label('op_step')
    a.cmp('R7', '<', 0); a.if_cc('op_up', neg=True)
    a.add7('P5', -20); a.cmp('P5', '<u', 'P4'); a.if_cc('op_chk', neg=True)
    a.li('R0', LENS); a.cmp('R6', '==', 'R0'); a.if_cc('op_none', neg=True)
    a.li('R0', DET_AUTO); a.mov('P5', 'R0'); a.jump_s('op_ret')      # above the first lens: Auto
    a.label('op_up')
    a.add7('P5', 20); a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('op_none')
    a.label('op_chk')
    a.cmp('R6', '==', WB); a.if_cc('op_ret', neg=True)
    a.ld32('R0', 'P5', 4); a.li('R1', WB_SKIP); a.cmp('R0', '==', 'R1'); a.if_cc('op_step')
    a.label('op_ret')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.rts()
    a.label('op_none')
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def ch_val(a, X):
    # ic_val(R0 item, R1 buf (>= 24 bytes)) -> R0 text of the current value (the card's normal line)
    a.label('ic_val')
    a.push(5, 5); a.link(0x14)
    a.mov('R7', 'R0'); a.mov('P5', 'R1')
    a.call('ic_rec'); a.ld32('R6', 'P0', 12)
    a.call('ic_info')
    a.cmp('R6', '==', 2); a.if_cc('iv_ns', neg=True)
    a.li('R0', SHUTTER_TEXT); a.jump_s('iv_info')
    a.label('iv_ns')
    a.cmp('R6', '==', 1); a.if_cc('iv_nl', neg=True)
    a.li('R0', ID_LENS_DET); a.call('ic_getv')                                          # manual lens: its name
    a.li('R1', LENS_MANUAL); a.cmp('R0', '==', 'R1'); a.if_cc('iv_ls', neg=True)
    a.mov('R0', 'R7'); a.li('R1', 0); a.call('ic_opt'); a.cmp('R0', '==', 0); a.if_cc('iv_ls')
    a.mov('R1', 'R7'); a.call('ic_otext'); a.jump_l('iv_ret')
    a.label('iv_ls')
    a.call('ic_info')
    a.li('R0', LENS_TEXT)
    a.label('iv_info')
    a.mov('R1', 'P0'); a.add('R0', 'R0', 'R1')
    a.call('ic_tr')                                     # 「Uncoded」 etc. are keys the stock card translates when drawing
    a.jump_l('iv_ret')
    a.label('iv_nl')
    a.cmp('R6', '==', 3); a.if_far('iv_opt', neg=True)
    # SD: free space in GB as on the INFO card ("3.9 GB" below 10 GB, "29 GB" above); "---" without card data
    a.li('R0', TOTAL_MB); a.mov('P1', 'R0'); a.add('P1', 'P1', 'P0'); a.ld32('R0', 'P1', 0)
    a.cmp('R0', '<=', 0); a.if_far('iv_dash')
    a.li('R0', FREE_MB); a.mov('P1', 'R0'); a.add('P1', 'P1', 'P0'); a.ld32('R5', 'P1', 0)
    a.li('R0', 10240); a.cmp('R5', '<', 'R0'); a.if_cc('iv_dec')
    a.mov('R0', 'R5'); a.li('R1', 1024); a.call(UDIV); a.mov('R2', 'R0'); a.li('R1', X['s_fmt_gb']); a.jump_s('iv_fmt')
    a.label('iv_dec')
    a.mov('R0', 'R5'); a.li('R1', 10); a.mul('R0', 'R1'); a.li('R1', 1024); a.call(UDIV); a.mov('R5', 'R0')
    a.li('R1', 10); a.call(UDIV); a.mov('R6', 'R0')
    a.li('R1', 10); a.mul('R0', 'R1'); a.sub('R0', 'R5', 'R0'); a.st32('SP', 0xc, 'R0')
    a.mov('R2', 'R6'); a.li('R1', X['s_fmt_gb1'])
    a.label('iv_fmt')
    a.mov('R0', 'P5'); a.call(SPRINTF)
    a.mov('R0', 'P5'); a.jump_s('iv_ret')
    a.label('iv_opt')
    a.cmp('R7', '==', WB); a.if_cc('iv_nwb', neg=True)
    a.li('R0', 0x4002); a.call('ic_getv'); a.li('R1', 9); a.cmp('R0', '==', 'R1'); a.if_cc('iv_nwb', neg=True)
    a.mov('R0', 'P5'); a.call(WB_FMT); a.cmp('R0', '==', 0); a.if_cc('iv_nwb', neg=True)
    a.mov('R0', 'P5'); a.jump_s('iv_ret')
    a.label('iv_nwb')
    a.mov('R0', 'R7'); a.li('R1', 0); a.call('ic_opt'); a.cmp('R0', '==', 0); a.if_cc('iv_dash')
    a.mov('R1', 'R7'); a.call('ic_otext'); a.jump_s('iv_ret')
    a.label('iv_dash')
    a.li('R0', STR_DASH)
    a.label('iv_ret')
    a.unlink(); a.pop(5, 5); a.rts()


def ch_fit(a, X):
    # ic_fit(R0 str, R1 x, R2 top, R3 first font, P0 max width), colour R4: one line in a 30 px line box
    # at top (FONT2 pen top+2, FONT1 pen top+5, as step 5's ifit). FONT2 when it fits (if R3 = FONT2),
    # else FONT1; while still too wide, drop the last character (whole UTF-8 sequence). Works on a copy
    # (max 47 bytes, stops at any control byte).
    a.label('ic_fit')
    a.push(4, 3); a.link(0x48)          # buf FP-0x30..-1, x FP-0x34, top FP-0x38, maxw FP-0x3c
    a.st32('FP', -0x34, 'R1'); a.st32('FP', -0x38, 'R2'); a.st32('FP', -0x3c, 'P0'); a.mov('R6', 'R3')
    a.mov('P3', 'R0'); a.mov('P4', 'FP'); a.add7('P4', -0x30)
    a.li('R5', 47)
    a.label('if1_copy')
    a.ldb('R0', 'P3', 0)
    a.li('R1', 0x20); a.cmp('R0', '<u', 'R1'); a.if_cc('if1_copied')
    a.cmp('R5', '==', 0); a.if_cc('if1_copied')
    a.stb('P4', 0, 'R0'); a.add7('P3', 1); a.add7('P4', 1); a.add7('R5', -1)
    a.jump_s('if1_copy')
    a.label('if1_copied')
    a.li('R0', 0); a.stb('P4', 0, 'R0')
    a.label('if1_measure')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'R6'); a.call(X['tw'])
    a.ld32('R1', 'FP', -0x3c)
    a.cmp('R0', '<=', 'R1'); a.if_cc('if1_draw')
    a.li('R0', FONT2); a.cmp('R6', '==', 'R0'); a.if_cc('if1_trim', neg=True)
    a.li('R6', FONT1)
    a.jump_s('if1_measure')
    a.label('if1_trim')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R1', '<=u', 'R0'); a.if_cc('if1_draw')
    a.label('if1_drop')
    a.add7('P4', -1)
    a.ldb('R0', 'P4', 0)
    a.li('R1', 0); a.stb('P4', 0, 'R1')
    a.li('R1', 0xc0); a.and_('R0', 'R0', 'R1')
    a.li('R1', 0x80); a.cmp('R0', '==', 'R1'); a.if_cc('if1_cont')
    a.jump_s('if1_measure')
    a.label('if1_cont')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('R1', 'P4')
    a.cmp('R0', '<u', 'R1'); a.if_cc('if1_drop')
    a.jump_s('if1_measure')
    a.label('if1_draw')
    a.ld32('R2', 'FP', -0x38)
    a.li('R0', FONT2); a.cmp('R6', '==', 'R0'); a.if_cc('if1_f1', neg=True)
    a.add7('R2', menupatch.pen(0, 30, FONT2)); a.jump_s('if1_go')
    a.label('if1_f1')
    a.add7('R2', menupatch.pen(0, 30, FONT1))
    a.label('if1_go')
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.ld32('R1', 'FP', -0x34); a.mov('R3', 'R6')
    a.call(X['text'])
    a.unlink(); a.pop(4, 3); a.rts()


def ch_cell(a, X):
    # ic_label(R0 item, R1 x, R2 pen y), colour R4: the item's translated name, FONT1
    a.label('ic_label')
    a.link(0x20); a.st32('FP', -4, 'R1'); a.st32('FP', -8, 'R2')
    a.call('ic_rec'); a.ld32('R0', 'P0', 0); a.call('ic_tr')
    a.label('ic_ltext')
    a.ld32('R1', 'FP', -4); a.ld32('R2', 'FP', -8); a.li('R3', FONT1); a.call(X['text'])
    a.unlink(); a.rts()
    # ic_zlabel: the same with the item's Chinese name (INFO page)
    a.label('ic_zlabel')
    a.link(0x20); a.st32('FP', -4, 'R1'); a.st32('FP', -8, 'R2')
    a.shl('R0', 2); a.la('P0', 'ic_zh'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ld32('R0', 'P0', 0)
    a.jump_s('ic_ltext')

    # ic_cell(R0 j, R1 item, R2 selected): one bottom card of the INFO page
    a.label('ic_cell')
    a.push(4, 3); a.link(0x40)          # value buffer FP-0x30..-1
    a.mov('R7', 'R1'); a.mov('R6', 'R2')
    a.li('R1', 104); a.mul('R0', 'R1'); a.add7('R0', 4); a.mov('R5', 'R0')
    a.li('R4', CARD); a.cmp('R6', '==', 0); a.if_cc('ic_c0')
    a.li('R4', ROW)
    a.label('ic_c0')
    a.mov('R0', 'R5'); a.li('R1', 128); a.li('R2', 100); a.li('R3', 108); a.li('P0', X['rt10']); a.call(X['rr'])
    a.cmp('R6', '==', 0); a.if_cc('ic_c1')
    a.li('R0', 86); a.add('R0', 'R0', 'R5'); a.li('R1', 134); a.call('ic_dot')
    a.label('ic_c1')
    a.li('R4', SUB); a.mov('R0', 'R7'); a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', menupatch.pen(134, 20, FONT1))
    a.call('ic_zlabel')
    a.mov('R0', 'R7'); a.call('ic_rec'); a.ld32('P4', 'P0', 12)          # P4 = kind
    a.cmp('R6', '==', 0); a.if_far('ic_plain')
    a.cmp('P4', '==', 1); a.if_far('ic_lsel')           # lens: names too long for a wheel, the full name wrapped
    # wheel: previous (pen 154) and next (pen 200) in DIM2, FONT1; current value in the normal line
    for d, pen_y, lab in ((-1, 154, 'ic_w0'), (1, 200, 'ic_w1')):
        a.mov('R0', 'R7'); a.li('R1', d); a.call('ic_opt'); a.cmp('R0', '==', 0); a.if_cc(lab)
        a.mov('R1', 'R7'); a.call('ic_otext')
        a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', pen_y - menupatch.pen(0, 30, FONT1)); a.li('R3', FONT1)
        a.li('P0', VAL_W); a.li('R4', DIM2); a.call('ic_fit')
        a.label(lab)
    a.mov('R0', 'R7'); a.mov('R1', 'FP'); a.add7('R1', -0x30); a.call('ic_val')
    a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', 172); a.li('R3', FONT2); a.li('P0', VAL_W); a.li('R4', WHITE)
    a.call('ic_fit')
    a.jump_s('ic_cret')
    # not selected: exactly as step 5 (lens wrapped over up to 3 lines, everything else one line)
    a.label('ic_lsel')                                  # selected lens: its wheel entry (自动 / the lens)
    a.mov('R0', 'R7'); a.li('R1', 0); a.call('ic_opt'); a.cmp('R0', '==', 0); a.if_cc('ic_plain')
    a.mov('R1', 'R7'); a.call('ic_otext'); a.jump_s('ic_pdraw')
    a.label('ic_plain')
    a.mov('R0', 'R7'); a.mov('R1', 'FP'); a.add7('R1', -0x30); a.call('ic_val')
    a.label('ic_pdraw')
    a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', VAL_W); a.li('R4', WHITE)
    a.cmp('P4', '==', 1); a.if_cc('ic_pf', neg=True)
    a.li('R2', 82); a.call(X['iwrap'])                  # lens: wrapped exactly as step 5; a.jump_s('ic_cret')
    a.label('ic_pf')
    a.call(X['ifit'])
    a.label('ic_cret')
    a.unlink(); a.pop(4, 3); a.rts()


def ch_draw(a, X):
    # ================================================================ INFO draw (slot 0xfcd08), R0 = INFO
    # step 5's page first; then the cards that differ from it (other item, selected, or the lens card) are drawn again
    a.label('ic_draw')
    a.push(5, 5); a.link(0xc)
    a.mov('P5', 'R0'); a.call(X['info_draw'])
    a.ld32('R0', 'P5', 0x14); a.cmp('R0', '==', 0); a.if_cc('id_r', neg=True)
    a.ld32('R0', 'P5', 0x18); a.cmp('R0', '==', 0); a.if_cc('id_r', neg=True)
    a.li('R7', 0)
    a.label('id_j')
    a.la('P0', 'ic_cfg'); a.mov('P1', 'R7'); a.add('P0', 'P0', 'P1'); a.ldb('R6', 'P0', 0)
    a.la('P0', 'ic_sel'); a.ld32('R0', 'P0', 0); a.li('R5', 0); a.cmp('R0', '==', 'R7'); a.if_cc('id_ns', neg=True)
    a.li('R5', 1); a.jump_s('id_go')
    a.label('id_ns')
    a.li('R0', LENS); a.cmp('R0', '==', 'R6'); a.if_cc('id_go')         # lens: manual mode shows the chosen lens
    a.la('P0', 'ic_def'); a.mov('P1', 'R7'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0)
    a.cmp('R0', '==', 'R6'); a.if_cc('id_n')
    a.label('id_go')
    a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.mov('R2', 'R5'); a.call('ic_cell')
    a.label('id_n')
    a.add7('R7', 1); a.cmp('R7', '<', 3); a.if_cc('id_j')
    a.label('id_r')
    a.unlink(); a.pop(5, 5); a.rts()

    # ic_hide (slot 0xfcd20): leave selection mode whenever the INFO page goes away
    a.label('ic_hide')
    a.la('P0', 'ic_sel'); a.li('R1', -1); a.st32('P0', 0, 'R1')
    a.jump_l(STOCK_HIDE)


def ch_key(a, X):
    # ================================================================ INFO keys (slot 0xfcd0c)
    # R0 = INFO, R1 = key. Returns 0 = used; everything else goes to the stock on_key (which keeps the
    # arrows to itself and passes every other key up, as before).
    def key_is(reg, chars, target, neg=False):
        for ch in chars:
            a.li('R2', ord(ch)); a.cmp(reg, '==', 'R2'); a.if_cc(target)

    a.label('ic_key')
    a.push(4, 5); a.link(0x18)
    a.mov('P5', 'R0'); a.st32('FP', -4, 'R1')
    a.li('R2', 0xff); a.and_('R7', 'R1', 'R2')
    a.la('P0', 'ic_sel'); a.ld32('R6', 'P0', 0)
    a.cmp('R6', '<', 0); a.if_far('ik_sel', neg=True)
    # not selecting: an arrow selects the first editable card
    key_is('R7', 'udlr', 'ik_enter')
    a.jump_l('ik_stock')
    a.label('ik_enter')
    a.li('R5', 0)
    a.label('ik_e')
    a.la('P0', 'ic_cfg'); a.mov('P1', 'R5'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0); a.call('ic_edit')
    a.cmp('R0', '==', 0); a.if_cc('ik_en', neg=True)
    a.add7('R5', 1); a.cmp('R5', '<', 3); a.if_cc('ik_e')
    a.jump_l('ik_used')                               # nothing editable: the arrow does nothing, as stock
    a.label('ik_en')
    a.la('P0', 'ic_sel'); a.st32('P0', 0, 'R5')
    a.jump_l('ik_inv')
    # selecting
    a.label('ik_sel')
    a.li('R2', ord('s')); a.cmp('R7', '==', 'R2'); a.if_cc('ik_ns', neg=True)
    a.la('P0', 'ic_sel'); a.li('R0', -1); a.st32('P0', 0, 'R0'); a.jump_l('ik_inv')
    a.label('ik_ns')
    a.li('R5', -1); key_is('R7', 'l', 'ik_move')
    a.li('R5', 1); key_is('R7', 'r', 'ik_move')
    a.li('R5', -1); key_is('R7', 'uc', 'ik_chg')
    a.li('R5', 1); key_is('R7', 'dw', 'ik_chg')
    # any other key: leave selection mode, then the stock handling
    a.la('P0', 'ic_sel'); a.li('R0', -1); a.st32('P0', 0, 'R0')
    a.mov('R0', 'P5'); a.call('ic_inv')
    a.jump_l('ik_stock')
    # left / right: next editable card that way (wrapping), the selection stays if there is none
    a.label('ik_move')
    a.li('R4', 2)                                     # tries
    a.label('ik_m')
    a.add('R6', 'R6', 'R5')
    a.cmp('R6', '<', 0); a.if_cc('ik_m0', neg=True); a.li('R6', 2)
    a.label('ik_m0')
    a.cmp('R6', '<=', 2); a.if_cc('ik_m1'); a.li('R6', 0)
    a.label('ik_m1')
    a.la('P0', 'ic_cfg'); a.mov('P1', 'R6'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0); a.call('ic_edit')
    a.cmp('R0', '==', 0); a.if_cc('ik_mok', neg=True)
    a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('ik_m', neg=True)
    a.jump_l('ik_used')
    a.label('ik_mok')
    a.la('P0', 'ic_sel'); a.st32('P0', 0, 'R6')
    a.jump_l('ik_inv')
    # up / down / wheel: previous / next value, applied at once
    a.label('ik_chg')
    a.la('P0', 'ic_cfg'); a.mov('P1', 'R6'); a.add('P0', 'P0', 'P1'); a.ldb('R6', 'P0', 0)
    a.mov('R0', 'R6'); a.call('ic_edit'); a.cmp('R0', '==', 0); a.if_far('ik_used')
    a.mov('R0', 'R6'); a.mov('R1', 'R5'); a.call('ic_opt'); a.cmp('R0', '==', 0); a.if_far('ik_used')
    a.mov('P1', 'R0'); a.ld32('R5', 'P1', 4)
    a.li('R1', LENS); a.cmp('R6', '==', 'R1'); a.if_cc('ik_ap', neg=True)
    a.li('R1', DET_TAB + 60); a.cmp('R0', '<u', 'R1'); a.if_cc('ik_lm', neg=True)
    a.li('R0', ID_LENS_DET); a.mov('R1', 'R5'); a.call('ic_apply'); a.jump_s('ik_inv')     # 自动 (or 关闭)
    a.label('ik_lm')                                                                     # a lens: Manual first
    a.li('R0', ID_LENS_DET); a.call('ic_getv'); a.li('R1', LENS_MANUAL); a.cmp('R0', '==', 'R1'); a.if_cc('ik_ap')
    a.li('R0', ID_LENS_DET); a.li('R1', LENS_MANUAL); a.call('ic_apply')
    a.label('ik_ap')
    a.mov('R0', 'R6'); a.call('ic_rec'); a.ld32('R0', 'P0', 4); a.mov('R1', 'R5'); a.call('ic_apply')
    a.label('ik_inv')
    a.mov('R0', 'P5'); a.call('ic_inv')
    a.label('ik_used')
    a.li('R0', 0); a.unlink(); a.pop(4, 5); a.rts()
    a.label('ik_stock')
    a.mov('R0', 'P5'); a.ld32('R1', 'FP', -4); a.unlink(); a.pop(4, 5)
    a.jump_l(STOCK_KEY)


def ch_menu(a, X):
    # ================================================================ MENU row value hooks
    a.label('ic_get')                        # R0 obj, R1 id, R2 -> u32 out: the dummy option 0
    a.li('R3', ID_IC); a.cmp('R1', '==', 'R3'); a.if_far(X['old_get'], neg=True)
    a.mov('P0', 'R2'); a.li('R3', 0); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()
    a.label('ic_disp')                       # the page's SET posts the dummy option; ic_lkey stores the choice
    a.li('R3', ID_IC); a.cmp('R1', '==', 'R3'); a.if_far(X['old_disp'], neg=True)
    a.li('R0', 0); a.rts()
    a.label('ic_row')                        # row value text: none
    a.mov('P0', 'R0'); a.li('R1', 0); a.stb('P0', 0, 'R1'); a.li('R0', 0); a.rts()

    # ic_free(R0 buf) -> R0 count: the items the selected page card can take (not used by the other two)
    a.label('ic_free')
    a.mov('P1', 'R0'); a.mov('P0', 'R0')
    a.la('P2', 'ic_pcol'); a.ld32('R3', 'P2', 0)
    a.la('P2', 'ic_tmp')
    a.li('R0', 0)
    a.label('fr_k')
    for jj in range(3):
        a.cmp('R3', '==', jj); a.if_cc(f'fr_s{jj}')
        a.ldb('R2', 'P2', jj); a.cmp('R2', '==', 'R0'); a.if_cc('fr_n')
        a.label(f'fr_s{jj}')
    a.stb('P0', 0, 'R0'); a.add7('P0', 1)
    a.label('fr_n')
    a.add7('R0', 1); a.li('R2', 8); a.cmp('R0', '<', 'R2'); a.if_cc('fr_k')
    a.mov('R0', 'P0'); a.mov('R1', 'P1'); a.sub('R0', 'R0', 'R1')
    a.rts()

    # ic_fpos(R0 buf, R1 n, R2 item) -> R0 index of item in buf (0 if absent)
    a.label('ic_fpos')
    a.mov('P0', 'R0'); a.li('R0', 0)
    a.label('fp_l')
    a.cmp('R0', '<', 'R1'); a.if_cc('fp_no', neg=True)
    a.ldb('R3', 'P0', 0); a.cmp('R3', '==', 'R2'); a.if_cc('fp_r')
    a.add7('P0', 1); a.add7('R0', 1); a.jump_s('fp_l')
    a.label('fp_no'); a.li('R0', 0)
    a.label('fp_r'); a.rts()


def ch_lkey(a, X):
    # ================================================================ MENU list keys (slot 0xfcfc4)
    # Only our row in the MAIN MENU. Page closed + SET: start from the saved choice (then the stock opens
    # the popup). Page open: left / right card, up / down / wheel item, SET saves (then the stock closes
    # it), MENU and every other key -> stock (cancel). Everything else -> the previous handler.
    a.label('ic_lkey')
    a.push(4, 3); a.link(0x20)               # free list FP-0x10..-9
    a.mov('P5', 'R0'); a.mov('R7', 'R1')
    a.li('P2', UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', MENU_OFF); a.add('R2', 'R1', 'R2')
    a.cmp('R0', '==', 'R2'); a.if_far('lk_stock', neg=True)
    a.ld32('R0', 'P5', 0x2328); a.cmp('R0', '==', 0); a.if_far('lk_stock')
    a.ld32('R0', 'P5', 0x232c); a.shl('R0', 2); a.li('R1', 0x2260); a.add('R0', 'R0', 'R1')
    a.mov('P2', 'R0'); a.add('P2', 'P2', 'P5'); a.ld32('P2', 'P2', 0)
    a.cmp('P2', '==', 0); a.if_far('lk_stock')
    a.ld32('R0', 'P2', 4); a.li('R1', ID_IC); a.cmp('R0', '==', 'R1'); a.if_far('lk_stock', neg=True)
    a.ld32('R0', 'P2', 0x18); a.cmp('R0', '==', 0); a.if_far('lk_stock')
    a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.mov('P4', 'R0')
    a.call(IS_VISIBLE)
    a.li('R2', 0xff); a.and_('R6', 'R7', 'R2')
    a.cmp('R0', '==', 0); a.if_far('lk_closed')
    a.la('P3', 'ic_pcol'); a.ld32('R5', 'P3', 0)
    a.li('R2', ord('l')); a.cmp('R6', '==', 'R2'); a.if_cc('lk_nl', neg=True)
    a.add7('R5', -1); a.cmp('R5', '<', 0); a.if_cc('lk_col', neg=True); a.li('R5', 2); a.jump_s('lk_col')
    a.label('lk_nl')
    a.li('R2', ord('r')); a.cmp('R6', '==', 'R2'); a.if_cc('lk_nr', neg=True)
    a.add7('R5', 1); a.cmp('R5', '<=', 2); a.if_cc('lk_col'); a.li('R5', 0)
    a.label('lk_col')
    a.st32('P3', 0, 'R5'); a.jump_l('lk_inv')
    a.label('lk_nr')
    a.li('R4', -1)
    for ch in 'uc':
        a.li('R2', ord(ch)); a.cmp('R6', '==', 'R2'); a.if_cc('lk_chg')
    a.li('R4', 1)
    for ch in 'dw':
        a.li('R2', ord(ch)); a.cmp('R6', '==', 'R2'); a.if_cc('lk_chg')
    a.li('R2', ord('s')); a.cmp('R6', '==', 'R2'); a.if_far('lk_stock', neg=True)
    a.la('P0', 'ic_tmp'); a.ld32('R0', 'P0', 0); a.la('P0', 'ic_cfg'); a.st32('P0', 0, 'R0')
    a.jump_l('lk_stock')
    a.label('lk_chg')
    a.mov('R0', 'FP'); a.add7('R0', -0x10); a.call('ic_free'); a.mov('R6', 'R0')
    a.la('P0', 'ic_tmp'); a.mov('P1', 'R5'); a.add('P0', 'P0', 'P1'); a.mov('P3', 'P0'); a.ldb('R2', 'P3', 0)
    a.mov('R0', 'FP'); a.add7('R0', -0x10); a.mov('R1', 'R6'); a.call('ic_fpos')
    a.add('R0', 'R0', 'R4')
    a.cmp('R0', '<', 0); a.if_cc('lk_c0', neg=True); a.add('R0', 'R0', 'R6')
    a.label('lk_c0')
    a.cmp('R0', '<', 'R6'); a.if_cc('lk_c1'); a.sub('R0', 'R0', 'R6')
    a.label('lk_c1')
    a.mov('P0', 'FP'); a.add7('P0', -0x10); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0)
    a.stb('P3', 0, 'R0')
    a.label('lk_inv')
    a.mov('R0', 'P4'); a.call('ic_inv')
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()
    a.label('lk_closed')
    a.li('R2', ord('s')); a.cmp('R6', '==', 'R2'); a.if_cc('lk_stock', neg=True)
    a.la('P0', 'ic_cfg'); a.ld32('R0', 'P0', 0); a.la('P0', 'ic_tmp'); a.st32('P0', 0, 'R0')
    a.la('P0', 'ic_pcol'); a.li('R0', 0); a.st32('P0', 0, 'R0')
    a.label('lk_stock')
    a.mov('R0', 'P5'); a.mov('R1', 'R7'); a.unlink(); a.pop(4, 3); a.jump_l(X['old_lkey'])


def ch_pop(a, X):
    # ================================================================ settings page (popup draw slot 0xfd050)
    def txt(key_lab, x, pen_y, col):
        a.la('R0', key_lab); a.call('ic_tr'); a.li('R1', x); a.li('R2', pen_y); a.li('R3', FONT1); a.li('R4', col)
        a.call(X['text'])

    a.label('ic_pop')
    a.mov('P0', 'R0'); a.ld32('R1', 'P0', 0x58); a.li('R2', ID_IC); a.cmp('R1', '==', 'R2')
    a.if_far(X['old_pop'], neg=True)
    a.push(4, 3); a.link(0x68)                # value buffer FP-0x30..-1, free list FP-0x40..-0x39
    a.li('R0', 0); a.li('R1', 0); a.li('R2', 320); a.li('R3', 240); a.li('R4', BLACK); a.call(X['fillr'])
    txt('s_title', 10, menupatch.pen(2, 20, FONT1), WHITE)
    a.la('R0', 's_set'); a.call('ic_tr'); a.mov('R6', 'R0'); a.li('R1', FONT1); a.call(X['tw'])
    a.li('R1', 310); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'R6'); a.li('R2', menupatch.pen(2, 20, FONT1)); a.li('R3', FONT1)
    a.li('R4', SUB); a.call(X['text'])
    a.li('R7', 0)
    a.label('pp_j')
    a.li('R0', 104); a.mul('R0', 'R7'); a.add7('R0', 4); a.mov('R5', 'R0')
    a.la('P0', 'ic_tmp'); a.mov('P1', 'R7'); a.add('P0', 'P0', 'P1'); a.ldb('R6', 'P0', 0)
    a.la('P0', 'ic_pcol'); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R7')
    a.li('R4', CARD); a.if_cc('pp_c', neg=True)
    a.li('R4', ROW)
    a.label('pp_c')
    a.mov('R0', 'R5'); a.li('R1', PG_Y); a.li('R2', 100); a.li('R3', PG_H); a.li('P0', X['rt10']); a.call(X['rr'])
    a.la('P0', 'ic_pcol'); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R7'); a.if_cc('pp_nd', neg=True)
    a.li('R0', 86); a.add('R0', 'R0', 'R5'); a.li('R1', PG_Y + 6); a.call('ic_dot')
    a.label('pp_nd')
    a.li('R4', SUB); a.mov('R0', 'R6'); a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', menupatch.pen(PG_Y + 4, 20, FONT1))
    a.call('ic_label')
    a.mov('R0', 'R6'); a.mov('R1', 'FP'); a.add7('R1', -0x30); a.call('ic_val')
    a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', PG_Y + 28); a.li('R3', FONT2); a.li('P0', VAL_W); a.li('R4', WHITE)
    a.call('ic_fit')
    a.mov('R0', 'R6'); a.call('ic_rec'); a.ld32('R0', 'P0', 12); a.cmp('R0', '<', 2); a.if_cc('pp_nro')
    a.la('R0', 's_ro'); a.call('ic_tr'); a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', menupatch.pen(PG_Y + 60, 18, FONT1))
    a.li('R3', FONT1); a.li('R4', DIM2); a.call(X['text'])
    a.label('pp_nro')
    a.la('P0', 'ic_pcol'); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R7'); a.if_far('pp_next', neg=True)
    # the reel: two items above and two below the card, from the items this card can take
    a.mov('R0', 'FP'); a.add7('R0', -0x40); a.call('ic_free'); a.mov('R4', 'R0')
    a.mov('R1', 'R0'); a.mov('R0', 'FP'); a.add7('R0', -0x40); a.mov('R2', 'R6'); a.call('ic_fpos')
    a.st32('FP', -0x44, 'R0')
    for i, (d, y, h, col) in enumerate(REEL):
        a.ld32('R0', 'FP', -0x44); a.add7('R0', d)
        a.cmp('R0', '<', 0); a.if_cc(f'pp_r{i}a', neg=True); a.add('R0', 'R0', 'R4')
        a.label(f'pp_r{i}a')
        a.cmp('R0', '<', 'R4'); a.if_cc(f'pp_r{i}b'); a.sub('R0', 'R0', 'R4')
        a.label(f'pp_r{i}b')
        a.mov('P0', 'FP'); a.add7('P0', -0x40); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0)
        a.st32('FP', -0x48, 'R0')
        a.st32('FP', -0x4c, 'R4')
        a.mov('R0', 'R5'); a.add7('R0', 6); a.li('R1', y); a.li('R2', 88); a.li('R3', h); a.li('R4', CARD); a.la('P0', 'ic_rt4')
        a.call(X['rr'])
        a.ld32('R0', 'FP', -0x48); a.mov('R1', 'R5'); a.add7('R1', 16); a.li('R2', y + (h - 16) // 2 - 2); a.li('R4', col)
        a.call('ic_label')
        a.ld32('R4', 'FP', -0x4c)
    a.label('pp_next')
    a.add7('R7', 1); a.cmp('R7', '<', 3); a.if_far('pp_j')
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def ch_persist(a, X):
    # ================================================================ settings record (tag 0xf902)
    # serialise: CALL at 0x751bc, R0 = R4 = TLV context; then on to step 10's ser_hook (-> finalise)
    a.label('ic_ser')
    a.push(7); a.link(0x14)
    a.mov('R7', 'R0')
    a.la('P0', 'ic_cfg'); a.ld32('R1', 'P0', 0); a.li('R2', 0xffffff); a.and_('R1', 'R1', 'R2')
    a.li('R2', MAGIC << 24); a.or_('R1', 'R1', 'R2'); a.st32('SP', 0x10, 'R1')
    a.mov('R0', 'SP'); a.add7('R0', 0x10); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R7'); a.li('R1', TAG); a.li('R2', 4)
    a.call(TLV_PUT)                          # no room -> the record is written without it, as before
    a.mov('R0', 'R7')
    a.unlink(); a.pop(7)
    a.jump_l(X['old_ser'])

    # deserialise: CALL at 0x75030, R4 = TLV context, R7 = result of the stock part (kept); then step 10's
    a.label('ic_des')
    a.cmp('R7', '<', 0); a.if_far(X['old_des'])
    a.link(0x14)
    a.mov('R0', 'SP'); a.add7('R0', 0x10); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R4'); a.li('R1', TAG); a.li('R2', 4)
    a.call(TLV_GET)
    a.cmp('R0', '==', 0); a.if_cc('ds_r', neg=True)
    a.ld32('R1', 'SP', 0x10)
    a.mov('R0', 'R1'); a.lsr('R0', 24); a.li('R2', MAGIC); a.cmp('R0', '==', 'R2'); a.if_cc('ds_r', neg=True)
    # three different items, each < 8
    a.li('R3', 0xff)
    a.mov('R0', 'R1'); a.and_('R0', 'R0', 'R3')
    a.mov('R2', 'R1'); a.lsr('R2', 8); a.and_('R2', 'R2', 'R3')
    a.mov('P0', 'R0')                            # b0
    a.mov('R0', 'R1'); a.lsr('R0', 16); a.and_('R0', 'R0', 'R3')   # b2 in R0, b1 in R2
    a.li('R3', 8)
    a.cmp('R0', '<u', 'R3'); a.if_cc('ds_r', neg=True)
    a.cmp('R2', '<u', 'R3'); a.if_cc('ds_r', neg=True)
    a.cmp('R0', '==', 'R2'); a.if_cc('ds_r')
    a.mov('R3', 'P0')
    a.cmp('R3', '==', 'R0'); a.if_cc('ds_r')
    a.cmp('R3', '==', 'R2'); a.if_cc('ds_r')
    a.li('R2', 8); a.cmp('R3', '<u', 'R2'); a.if_cc('ds_r', neg=True)
    a.li('R2', 0xffffff); a.and_('R1', 'R1', 'R2')
    a.la('P0', 'ic_cfg'); a.st32('P0', 0, 'R1')
    a.label('ds_r')
    a.unlink()
    a.jump_l(X['old_des'])


def ch_data(a, X):
    a.align(4)
    a.label('ic_cfg'); a.data(bytes(DEFAULT) + b'\0')       # RAM: the chosen items (default until loaded)
    a.label('ic_def'); a.data(bytes(DEFAULT) + b'\0')
    a.label('ic_tmp'); a.data(bytes(DEFAULT) + b'\0')       # the page's working copy
    a.label('ic_sel'); a.data(struct.pack('<i', -1))         # INFO: selected card, -1 = none
    a.label('ic_pcol'); a.data(struct.pack('<i', 0))         # page: selected card
    a.label('ic_items')
    for key, ident, table, kind in ITEMS:
        a.data((lambda key=key, ident=ident, table=table, kind=kind:
                struct.pack('<4I', a.addr(key) if isinstance(key, str) else key, ident, table, kind)), 16)
    a.label('ic_opts'); a.data(lambda: struct.pack('<5I', a.addr('s_row'), 0, 0, 0x100, 0) + bytes(20), 40)
    a.label('ic_dottab'); a.data(bytes((2, 1, 0, 0, 0, 0, 1, 2)))
    a.label('ic_rt4'); a.data(bytes((4, 3, 2, 1, 1)))
    a.label('s_iso'); a.data(b'ISO\0')
    a.align(4)
    a.label('ic_zh'); a.data(lambda: b''.join(struct.pack('<I', a.addr(f'z_{i}')) for i in range(8)), 32)
    for i, zs in enumerate(ZH_NAMES):
        a.label(f'z_{i}'); a.data(zs.encode() + b'\0')
    for k, (en, _, _) in TEXTS.items():
        a.label('s_' + k); a.data(en.encode() + b'\0')
    a.align(4)


CHUNKS = [ch_data, ch_small, ch_opt, ch_val, ch_fit, ch_cell, ch_draw, ch_key, ch_menu, ch_lkey, ch_pop, ch_persist]


def call_target(img, site):
    h, l = struct.unpack_from('<HH', img, site - BASE)
    assert h >> 8 in (0xe2, 0xe3), hex(site)
    off = ((h & 0xff) << 16) | l
    if off & 0x800000:
        off -= 1 << 24
    return site + 2 * off


def word(img, addr):
    return struct.unpack_from('<I', img, addr - BASE)[0]


def assemble(img, X):
    """pack the chunks into REGIONS (first fit, biggest first) -> [(lo, hi, asm, code)]"""
    sizes = []
    RAsm.G = {}
    probe = dict(X)
    for ch in CHUNKS:
        t = RAsm(0x100000)
        t.align(4); ch(t, probe)
        lay = t._layout()
        end = t.org
        for kind, pc, p in lay:
            end = pc + (p if kind == 'pad' else p[1] if kind == 'data' else p[0])
        sizes.append(end - t.org + 4)
    place = [[] for _ in REGIONS]
    used = [0] * len(REGIONS)
    for ch, n in sorted(zip(CHUNKS, sizes), key=lambda t: -t[1]):            # first fit, biggest first
        for i, (lo, hi) in enumerate(REGIONS):
            if used[i] + n <= hi - lo:
                place[i].append(ch); used[i] += n
                break
        else:
            raise SystemExit(f'{ch.__name__} ({n} bytes) fits nowhere; used {used}')
    asms = []
    for (lo, hi), chs in zip(REGIONS, place):
        if not chs:
            continue
        r = RAsm(lo)
        for ch in chs:
            r.align(4); ch(r, X)
        r._layout()
        RAsm.G.update(r.labels)
        asms.append((lo, hi, r))
    out = []
    for lo, hi, r in asms:
        code = r.assemble(); r.verify()
        assert lo + len(code) <= hi, f'{lo:#x}: {len(code)} > {hi - lo}'
        out.append((lo, hi, r, code))
    return out, sizes


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    L0, L6, a6, c6 = helpers(stock)
    for k in ('rr', 'tw', 'info_draw', 'ifit', 'iwrap'):                       # step-6 helpers unchanged
        o = L6[k] - a6.org
        assert c6[o:o + 32] == img[L6[k] - BASE:L6[k] - BASE + 32], k
    for k in ('fillr', 'text'):
        assert img[L0[k] - BASE:L0[k] - BASE + 16] == infopatch.build(stock).assemble()[L0[k] - infopatch.ORG:L0[k] - infopatch.ORG + 16]
    assert word(img, SLOT_DRAW) == L6['info_draw'] and word(img, SLOT_KEY) == STOCK_KEY and word(img, SLOT_HIDE) == STOCK_HIDE
    assert img[ROW_SLOT - BASE:ROW_SLOT - BASE + 32] == struct.pack('<8I', 0, 0, 1, 0, 0, 0, 0, 0) == \
        img[ROW_SLOT + 32 - BASE:ROW_SLOT + 64 - BASE]
    assert struct.unpack_from('<I', img, ROW_SLOT - 32 - BASE + 4)[0] == 0x10f6
    X = {'fillr': L0['fillr'], 'text': L0['text'], 'rr': L6['rr'], 'tw': L6['tw'], 'rt10': L6['rt10'],
         'info_draw': L6['info_draw'], 'ifit': L6['ifit'], 'iwrap': L6['iwrap'],
         's_fmt_gb': L6['s_fmt_gb'], 's_fmt_gb1': L6['s_fmt_gb1'],
         'old_get': call_target(img, GET_VALUE), 'old_disp': call_target(img, DISPATCH),
         'old_ser': call_target(img, SER_SITE), 'old_des': call_target(img, DES_SITE),
         'old_lkey': word(img, SLOT_LKEY), 'old_pop': word(img, SLOT_POP)}
    for p in m['patches']:                                                     # the dead regions are untouched
        if p['file'] != 'BF547':
            continue
        a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
        for lo, hi in REGIONS:
            assert a1 <= lo or a0 >= hi, f'{p["addr"]} overlaps {lo:#x}'
    regs, sizes = assemble(stock, X)
    L = RAsm.G
    n_ins = 0
    for lo, hi, r, code in regs:
        assert img[lo - BASE:lo - BASE + len(code)] == stock[lo - BASE:lo - BASE + len(code)]
        m['patches'].append({"file": "BF547", "addr": hex(lo), "orig": stock[lo - BASE:lo - BASE + len(code)].hex(),
                             "new": code.hex(),
                             "note": f"INFO 页三格：新代码（{len(code)} 字节，放在没人调用的原厂代码 {lo:#x}–{hi:#x}，tools/deadcode.py）"})
        n_ins += len(r.listing)

    def setword(addr, new, note):
        hit = [p for p in m['patches'] if p['file'] == 'BF547' and p['addr'] == hex(addr) and len(p['new']) == 8]
        assert len(hit) <= 1, hex(addr)
        if hit:
            hit[0]['new'] = struct.pack('<I', new).hex(); hit[0]['note'] += '；' + note
        else:
            m['patches'].append({"file": "BF547", "addr": hex(addr), "orig": stock[addr - BASE:addr - BASE + 4].hex(),
                                 "new": struct.pack('<I', new).hex(), "note": note})

    setword(SLOT_DRAW, L['ic_draw'], '第 31 步：→ ic_draw（先画第 5 步的 INFO 页，再画自定义 / 选中的格子）')
    setword(SLOT_KEY, L['ic_key'], f'INFO 按键方法槽 → ic_key（方向键选格改值；改回 {STOCK_KEY:#x} 即原厂）')
    setword(SLOT_HIDE, L['ic_hide'], f'INFO 隐藏方法槽 → ic_hide（退出选择模式；改回 {STOCK_HIDE:#x} 即原厂）')
    setword(SLOT_LKEY, L['ic_lkey'], '第 31 步：→ ic_lkey（「INFO 页三格」设置页按键，其他行接着走原来的代码）')
    setword(SLOT_POP, L['ic_pop'], '第 31 步：→ ic_pop（「INFO 页三格」设置页，其他弹窗接着走原来的代码）')

    def resite(site, emit_new, note):
        hit = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) <= site < int(p['addr'], 16) + len(p['new']) // 2]
        assert len(hit) == 1, hex(site)
        c = Asm(site); emit_new(c); nb = c.assemble(); c.verify()
        put(m, site, img[site - BASE:site - BASE + len(nb)], nb, note)

    resite(GET_VALUE, lambda c: c.jump_l(L['ic_get']), '第 31 步：先经过 ic_get（「INFO 页三格」行）')
    resite(DISPATCH, lambda c: c.jump_l(L['ic_disp']), '第 31 步：先经过 ic_disp（「INFO 页三格」行）')
    resite(SER_SITE, lambda c: c.call(L['ic_ser']), '第 31 步：先追加「INFO 页三格」记录（标签 0xf902）')
    resite(DES_SITE, lambda c: c.call(L['ic_des']), '第 31 步：先读回「INFO 页三格」记录（没有就用默认）')

    row = struct.pack('<8I', L['s_row'], ID_IC, 0, 6, 0, L['ic_opts'], 0, L['ic_row'])
    put(m, ROW_SLOT, img[ROW_SLOT - BASE:ROW_SLOT - BASE + 32], row, '第 31 步：MENU 最下面一行「INFO 页三格」')
    for code, col in (('zh_s', 1), ('zh', 2)):
        t = m['text_add'][code]
        for en, s, tt in TEXTS.values():
            assert en not in t
            t[en] = (s, tt)[col - 1]
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'{n_ins} instructions verified; regions: ' +
          ', '.join(f'{lo:#x}+{len(code)}/{hi - lo}' for lo, hi, r, code in regs))
    for k in ('ic_draw', 'ic_key', 'ic_hide', 'ic_lkey', 'ic_pop', 'ic_get', 'ic_disp', 'ic_ser', 'ic_des', 'ic_cfg', 'ic_sel', 'ic_row'):
        print(f'  {k:8s} {L[k]:#x}')
    print('wrote', out_mod)


def check_glyphs(fw_dir):
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    text = ''.join(s + t for _, s, t in TEXTS.values()) + ''.join(ZH_NAMES)
    missing = sorted({ch for ch in text if ch != ' ' and not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    check_glyphs(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked'))
    build(sys.argv[1], sys.argv[2])
