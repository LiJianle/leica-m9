#!/usr/bin/env python3
"""Step 100 (the owner, 2026-12-21): 「快捷操作」 page.

The owner: 「现在我 c 档用不明白 保存当前配置和开关应该分开 然后和 delete 快捷菜单可以放到一个菜单里 比如 快捷操作里
delete 菜单可以设置出现哪些参数 源头和 info 下的三个卡片一样」, 「c 档和 info 页面和 delete 的相关设置收进在一个快捷操作的
设置项里面」.

MENU (main list): the INFO layout row (0x10f7) becomes 「快捷操作 / Quick controls」 (opens a page, like 胶片模拟 / 画质设置),
the C mode row (0x10fd) leaves the main list (二次测光 moves up one row). The page (fm_mode 3 of step 45), 16 rows, scrolls:
  INFO 页布局                 the step-31 row, unchanged (its own full-screen editor)
  C 档                        关闭 / 开启 (id 0x10fd, step 89's switch; 保存 no longer in this list)
  存为 C 档                    triangle, SET -> 取消 / 保存; 保存 = step 89's 「保存当前设置」 (id 0x10fd value 2; it also
                              switches C mode on, as before)
  DELETE 快调面板              关闭 / 开启: off -> DELETE does what it did before step 92 (on the shooting screen and the
                              INFO page)
  面板：曝光补偿 … 面板：个人设定  隐藏 / 显示, one per INFO card item that can be changed (the INFO cards' list without
                              快门速度 / SD 卡), in the panel's ring order; the ten of step 92 shown, 镜头 / 个人设定 hidden
The panel's ring (step 92's pn_ring, 12 bytes) is rebuilt from the shown items (pn_item / pn_mv count it instead of 10;
position back to the first). Kept at power-off: settings record entry 0xf904 (4 bytes: bit k = k-th item shown, bit 16 =
panel off, byte 3 = 0xa7). Not touched by 「重设」 (like the INFO layout). No entry = as step 99.
Row table: built once in malloc'ed memory (17 rows x 32 bytes; no free block is that big).
Also: DELETE panel from the dark shooting screen showed the stock INFO page through it (step 98 hid the page's children
only when the page was not at (0, 0)); pn_draw now always goes through pn_kids.

Hooks (each goes on to the previous one): MENU list init CALL 0x48e22, list key / layout / draw slots 0xfcfc4 / 0xfcfb8 /
0xfcfc0, get / dispatch 0x42530 / 0x42854, settings write / read 0x751bc / 0x75030, root DELETE entry 0xe8b54, INFO page key
slot 0xfcd0c, pn_item / pn_mv entries (JUMP.L).

    python3 tools/quick100.py BASE.json OUT.json
"""
import json
import os
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from freespace import free
from infocells import call_target
import infocells as ic
from infopatch import FONT1
from menupatch import WHITE, SUB, pen
from m9fw import parse_trans, lang_code
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 100 步：快捷操作页（C 档开关 / 保存分开，INFO 页布局，DELETE 面板开关和显示哪些项目）'
# MENU (tools/filmmenu.py, step 45)
TABLE = 0x2aec8
INIT_SITE, FP_INIT, MENU_INIT, BUILD_MENUS = 0x48e22, 0xd2024, 0x54400, 0x48cac
SLOT_LKEY, SLOT_LAYOUT, SLOT_LDRAW = 0xfcfc4, 0xfcfb8, 0xfcfc0
OLD = {SLOT_LKEY: 0xd6380, SLOT_LAYOUT: 0xd2164, SLOT_LDRAW: 0x60cd0}
FM_MODE, FM_ROW, T_BACK = 0xc0a78, 0x60e0a, 0xc0ac2
UIROOT, MENU_OFF = ic.UIROOT, ic.MENU_OFF
STOCK_LDRAW, IS_VISIBLE, SET_VIS = 0x542d0, 0x57800, 0x5776c
ROW_Y, ROW_H, ROWS_END = 32, 34, 236                  # 6 rows: 32 .. 236
TEXT, TW, IC_TR, MALLOC = 0x2744c, 0x291d8, 0xcf3e0, 0xc5540
# get / dispatch / settings record (chains)
GET_SITE, DISP_SITE = 0x42530, 0x42854
OLD_GET, OLD_DISP = 0x96d48, 0x96d6e
SER_SITE, DES_SITE, OLD_SER, OLD_DES = ic.SER_SITE, ic.DES_SITE, 0xcb8ee, 0x89e90
TLV_PUT, TLV_GET = ic.TLV_PUT, ic.TLV_GET
TAG, MAGIC = 0xf904, 0xa7
# panel (tools/xpanel92.py, step 92)
ROOT_X, PN_ROOT, STOCK_X = 0xe8b54, 0xa7ea8, 0x499de
SLOT_IKEY, PN_KEY, OLD_IKEY = 0xfcd0c, 0x8dbe0, 0xcabac
PN_ON, PN_POS, PN_RING, PN_ITEM, PN_MV = 0xc3324, 0xc3334, 0xc3340, 0x2d9be, 0x2d9ee
ISO, WB, EV, FMT, SIZE, LENS = 0, 1, 2, 3, 4, 5
FILM, GRAIN, DATE, DR, AWB, PROFILE = 8, 9, 10, 11, 12, 13
ORDER = [EV, WB, DR, ISO, AWB, FMT, SIZE, GRAIN, DATE, FILM, LENS, PROFILE]      # step 92's ring + 镜头, 个人设定
DEFAULT = (1 << 10) - 1                               # the ten of step 92
OFF_BIT = 16
KIDS_IF = 0xc2108                                     # pn_draw: IF CC JUMP (+0x14 == 0) over JUMP.L pn_kids
ITEMS = 0xd2474                                       # INFO card items, 16 bytes each (title, id, ...)
# ids (nothing in the firmware uses 0x10e0 - 0x10ee)
ID_QUICK, ID_SAVE, ID_PANEL, ID_PK0 = 0x10e0, 0x10e1, 0x10e2, 0x10e3
N_ID = 3 + len(ORDER)
ID_C, ID_IC = 0x10fd, 0x10f7
OFFON = 0x27e04                                       # Off / On (translated), as 二次测光
NROWS = 4 + len(ORDER)

T_QUICK, T_SAVE, T_PANEL = 'Quick controls', 'Save as C mode', 'DELETE panel'
TEXTS = {T_QUICK: ('快捷操作', '快捷操作'), T_SAVE: ('存为 C 档', '存為 C 檔'),
         T_PANEL: ('DELETE 快调面板', 'DELETE 快調面板'),
         'Cancel': ('取消', '取消'), 'Save': ('保存', '儲存'), 'Hide': ('隐藏', '隱藏'), 'Show': ('显示', '顯示')}
PANEL_EN, PANEL_ZH = 'Panel: ', ('面板：', '面板：')


def item_texts(m, img):
    """the 12 row titles: 'Panel: EV' ... with their translations"""
    _, langs = parse_trans(open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'TRANS'), 'rb').read())
    T = {lang_code(r): dict(p) for r, p in langs}
    s = lambda a: img[a - BASE:img.index(b'\0', a - BASE)].decode()
    ids = [0x2001, 0x4002, 0x4001, 0x4007, 0x4008, 0x1001, 0, 0, 0x10f8, 0x10f9, 0x10fa, 0x10f1, 0x10f0, 0x400b]
    out = []
    for k in ORDER:
        title, ident = struct.unpack_from('<2I', img, ITEMS + 16 * k - BASE)
        assert ident == ids[k], (k, hex(ident))
        t = s(title)
        zh = [m['text_add'][c].get(t) or T[c].get(t) or t for c in ('zh_s', 'zh')]
        out.append((PANEL_EN + t, PANEL_ZH[0] + zh[0], PANEL_ZH[1] + zh[1]))
    return out


def opts(labels, G):
    return b''.join(struct.pack('<5I', G[l], v, 0, 0x100, 0) for v, l in enumerate(labels)) + bytes(20)


def makers(names):
    """(name, make(org, G) -> Asm); every reference between pieces goes through G (fixed-size loads / long jumps)"""
    M = []

    def piece(fn):
        M.append((fn.__name__, fn)); return fn

    @piece
    def q_data(o, G):                                 # qk_cfg, qk_n, qk_tb, qk_ord + qk_build (leaf)
        a = Asm(o)
        a.label('qk_cfg'); a.data(struct.pack('<I', DEFAULT))
        a.label('qk_n'); a.data(struct.pack('<I', 10))
        a.label('qk_tb'); a.data(bytes(4))
        a.label('qk_ord'); a.data(bytes(ORDER))
        a.label('qk_build')                           # ring = shown items in ORDER; n; position 0
        a.la('P0', 'qk_cfg'); a.ld32('R2', 'P0', 0); a.la('P1', 'qk_ord'); a.li('P2', PN_RING); a.li('R3', 0); a.li('R1', len(ORDER))
        a.label('b_l'); a.btst('R2', 0); a.if_cc('b_s', neg=True)
        a.ldb('R0', 'P1', 0); a.stb('P2', 0, 'R0'); a.add7('P2', 1); a.add7('R3', 1)
        a.label('b_s'); a.add7('P1', 1); a.lsr('R2', 1); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('b_l', neg=True)
        a.la('P0', 'qk_n'); a.st32('P0', 0, 'R3'); a.li('P0', PN_POS); a.li('R0', 0); a.st32('P0', 0, 'R0'); a.rts()
        return a

    @piece
    def q_item(o, G):                                 # pn_item / pn_mv with the counted ring; leaves (R0, R1, P0, P1)
        a = Asm(o)
        for name, store in (('qk_item', False), ('qk_mv', True)):
            a.label(name)
            a.li('P0', PN_POS); a.ld32('R1', 'P0', 0); a.add('R1', 'R1', 'R0')
            a.li('P0', G['qk_n']); a.ld32('R0', 'P0', 0); a.cmp('R0', '<=', 0); a.if_cc(f'{name}_n', neg=True)
            if store:
                a.rts()
            else:
                a.li('R0', EV); a.rts()
            a.label(f'{name}_n')
            a.label(f'{name}_a'); a.cmp('R1', '<', 0); a.if_cc(f'{name}_b', neg=True); a.add('R1', 'R1', 'R0'); a.jump_s(f'{name}_a')
            a.label(f'{name}_b'); a.cmp('R1', '<', 'R0'); a.if_cc(f'{name}_c'); a.sub('R1', 'R1', 'R0'); a.jump_s(f'{name}_b')
            a.label(f'{name}_c')
            if store:
                a.li('P0', PN_POS); a.st32('P0', 0, 'R1'); a.rts()
            else:
                a.li('P0', PN_RING); a.mov('P1', 'R1'); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0); a.rts()
        return a

    @piece
    def q_get(o, G):                                  # R0 obj, R1 id, R2 -> u32 out
        a = Asm(o)
        a.label('qk_get')
        a.mov('P1', 'R0'); a.li('R0', ID_QUICK); a.sub('R3', 'R1', 'R0'); a.li('R0', N_ID); a.cmp('R3', '<u', 'R0'); a.mov('R0', 'P1')
        a.if_far(OLD_GET, neg=True)
        a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.li('R1', 0)
        a.cmp('R3', '<u', 2); a.if_cc('g_st')
        a.cmp('R3', '==', 2); a.if_cc('g_it', neg=True)
        a.lsr('R0', OFF_BIT); a.li('R1', 1); a.and_('R0', 'R0', 'R1'); a.sub('R1', 'R1', 'R0'); a.jump_s('g_st')
        a.label('g_it'); a.add7('R3', -3); a.lsr_r('R0', 'R3'); a.li('R1', 1); a.and_('R1', 'R0', 'R1')
        a.label('g_st'); a.mov('P0', 'R2'); a.st32('P0', 0, 'R1'); a.li('R0', 0); a.rts()
        return a

    @piece
    def q_disp(o, G):                                 # R0 obj, R1 id, R2 value
        a = Asm(o)
        a.label('qk_disp')
        a.mov('P1', 'R0'); a.li('R0', ID_QUICK); a.sub('R3', 'R1', 'R0'); a.li('R0', N_ID); a.cmp('R3', '<u', 'R0'); a.mov('R0', 'P1')
        a.if_far(OLD_DISP, neg=True)
        a.cmp('R3', '==', 1); a.if_cc('d_ns', neg=True)
        a.cmp('R2', '==', 1); a.if_cc('d_r', neg=True)
        a.li('R1', ID_C); a.li('R2', 2); a.jump_l(OLD_DISP)             # 保存 = step 89's 「保存当前设置」
        a.label('d_ns'); a.cmp('R3', '<u', 2); a.if_cc('d_r')
        a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0)
        a.cmp('R3', '==', 2); a.if_cc('d_it', neg=True)
        a.li('R1', 1 << OFF_BIT); a.or_('R0', 'R0', 'R1'); a.cmp('R2', '==', 0); a.if_cc('d_put'); a.sub('R0', 'R0', 'R1'); a.jump_s('d_put')
        a.label('d_it'); a.add7('R3', -3); a.li('R1', 1)
        a.label('d_sh'); a.cmp('R3', '==', 0); a.if_cc('d_set'); a.shl('R1', 1); a.add7('R3', -1); a.jump_s('d_sh')
        a.label('d_set'); a.or_('R0', 'R0', 'R1'); a.cmp('R2', '==', 0); a.if_cc('d_put', neg=True); a.sub('R0', 'R0', 'R1')
        a.label('d_put'); a.st32('P0', 0, 'R0')
        a.link(0xc); a.call(G['qk_build']); a.unlink()
        a.label('d_r'); a.li('R0', 0); a.rts()
        return a

    @piece
    def q_rec(o, G):                                  # settings record entry 0xf904
        a = Asm(o)
        a.label('qk_ser')                             # CALL at 0x751bc, R0 = TLV context
        a.push(7); a.link(0x14); a.mov('R7', 'R0')
        a.li('P0', G['qk_cfg']); a.ld32('R1', 'P0', 0); a.li('R2', 0xffffff); a.and_('R1', 'R1', 'R2')
        a.li('R2', MAGIC << 24); a.or_('R1', 'R1', 'R2'); a.st32('SP', 0x10, 'R1')
        a.mov('R0', 'SP'); a.add7('R0', 0x10); a.st32('SP', 0xc, 'R0')
        a.mov('R0', 'R7'); a.li('R1', TAG); a.li('R2', 4); a.call(TLV_PUT)
        a.mov('R0', 'R7'); a.unlink(); a.pop(7); a.jump_l(OLD_SER)
        return a

    @piece
    def q_des(o, G):
        a = Asm(o)
        a.label('qk_des')                             # CALL at 0x75030, R4 = TLV context, R7 = stock result (kept)
        a.cmp('R7', '<', 0); a.if_far(OLD_DES)
        a.link(0x14)
        a.mov('R0', 'SP'); a.add7('R0', 0x10); a.st32('SP', 0xc, 'R0')
        a.mov('R0', 'R4'); a.li('R1', TAG); a.li('R2', 4); a.call(TLV_GET)
        a.cmp('R0', '==', 0); a.if_cc('ds_r', neg=True)
        a.ld32('R1', 'SP', 0x10); a.mov('R0', 'R1'); a.lsr('R0', 24); a.li('R2', MAGIC); a.cmp('R0', '==', 'R2'); a.if_cc('ds_r', neg=True)
        a.li('R2', (1 << OFF_BIT) | ((1 << len(ORDER)) - 1)); a.and_('R1', 'R1', 'R2')
        a.li('P0', G['qk_cfg']); a.st32('P0', 0, 'R1'); a.call(G['qk_build'])
        a.label('ds_r'); a.unlink(); a.jump_l(OLD_DES)
        return a

    @piece
    def q_keys(o, G):
        a = Asm(o)
        # root key entry for DELETE (a case of the root key switch, R6 / R7 live): panel off or nothing shown -> stock
        a.label('qk_root')
        a.li('P0', G['qk_cfg']); a.ld32('R0', 'P0', 0); a.li('R1', 1 << OFF_BIT); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0)
        a.if_far(STOCK_X, neg=True)
        a.li('P0', G['qk_n']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_far(STOCK_X)
        a.jump_l(PN_ROOT)
        # INFO page key (R0 page, R1 key): DELETE while the panel is closed and off -> as before step 92
        a.label('qk_ikey')
        a.li('R2', 0xff); a.and_('R2', 'R1', 'R2'); a.li('R3', ord('x')); a.cmp('R2', '==', 'R3'); a.if_far(PN_KEY, neg=True)
        a.li('P0', PN_ON); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_far(PN_KEY, neg=True)
        a.li('P0', G['qk_cfg']); a.ld32('R2', 'P0', 0); a.li('R3', 1 << OFF_BIT); a.and_('R2', 'R2', 'R3'); a.cmp('R2', '==', 0)
        a.if_far(OLD_IKEY, neg=True)
        a.li('P0', G['qk_n']); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_far(OLD_IKEY)
        a.jump_l(PN_KEY)
        return a

    @piece
    def q_init(o, G):
        a = Asm(o)
        # CALL 0x48e22 (list init of the MENU list, R2 = row table): page 3 -> our table
        a.label('qk_init')
        a.li('P0', FM_MODE); a.ld32('P1', 'P0', 0); a.cmp('P1', '==', 3); a.if_far(FP_INIT, neg=True)
        a.link(0x18); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R3')
        a.call(G['qk_tab']); a.mov('R2', 'R0')
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R3', 'FP', -0xc); a.unlink()
        a.cmp('R2', '==', 0); a.if_far(MENU_INIT, neg=True)
        a.li('P0', FM_MODE); a.st32('P0', 0, 'R2'); a.jump_l(FP_INIT)                # no memory: the main list
        # qk_is(R0 list) -> R3 = 3 when it is the MENU list on page 3, else 0 (R0, R1 kept; R2, P0 used)
        a.label('qk_is')
        a.li('P0', UIROOT); a.ld32('R3', 'P0', 0); a.li('R2', MENU_OFF); a.add('R2', 'R2', 'R3'); a.li('R3', 0)
        a.cmp('R0', '==', 'R2'); a.if_cc('is_r', neg=True)
        a.li('P0', FM_MODE); a.ld32('R2', 'P0', 0); a.li('R3', 3); a.cmp('R2', '==', 'R3'); a.if_cc('is_r'); a.li('R3', 0)
        a.label('is_r'); a.rts()
        return a

    @piece
    def q_key(o, G):
        a = Asm(o)
        # list key slot (R0 list, R1 key): SET on 快捷操作 in the main list -> page 3
        a.label('qk_key')
        a.li('R2', 0xff); a.and_('R2', 'R1', 'R2'); a.li('R3', ord('s')); a.cmp('R2', '==', 'R3'); a.if_far(OLD[SLOT_LKEY], neg=True)
        a.li('P0', UIROOT); a.ld32('R3', 'P0', 0); a.li('R2', MENU_OFF); a.add('R2', 'R2', 'R3'); a.cmp('R0', '==', 'R2')
        a.if_far(OLD[SLOT_LKEY], neg=True)
        a.li('P0', FM_MODE); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_far(OLD[SLOT_LKEY], neg=True)
        a.mov('P1', 'R0'); a.ld32('R2', 'P1', 0x2328); a.cmp('R2', '==', 0); a.if_far(OLD[SLOT_LKEY])
        a.ld32('R2', 'P1', 0x232c); a.shl('R2', 2); a.mov('P2', 'R2'); a.add('P2', 'P2', 'P1'); a.ld32('P2', 'P2', 0x2260)
        a.cmp('P2', '==', 0); a.if_far(OLD[SLOT_LKEY])
        a.ld32('R2', 'P2', 4); a.li('R3', ID_QUICK); a.cmp('R2', '==', 'R3'); a.if_far(G['qk_key2'])
        a.jump_l(OLD[SLOT_LKEY])
        return a

    @piece
    def q_key2(o, G):                                 # the 快捷操作 row selected (P2 row): no popup open -> open the page
        a = Asm(o)
        a.label('qk_key2')
        a.ld32('R2', 'P2', 0x18); a.cmp('R2', '==', 0); a.if_far(OLD[SLOT_LKEY])
        a.link(0x14); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.li('R0', 0x50); a.add('R0', 'R0', 'R2'); a.call(IS_VISIBLE); a.li('R2', 0xff); a.and_('R2', 'R0', 'R2')   # a popup open?
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.unlink(); a.cmp('R2', '==', 0); a.if_far(G['qk_open'])
        a.jump_l(OLD[SLOT_LKEY])
        return a

    @piece
    def q_open(o, G):                                 # open page 3 (R0 list)
        a = Asm(o)
        a.label('qk_open')
        a.link(0xc)
        a.mov('P1', 'R0'); a.li('P0', FM_MODE); a.li('R2', 3); a.st32('P0', 0, 'R2')
        a.ld32('R2', 'P1', 0x232c); a.st32('P0', 4, 'R2'); a.ld32('R2', 'P1', 0x48); a.st32('P0', 8, 'R2')
        a.li('R2', 0); a.st32('P1', 0x48, 'R2')
        a.li('P0', UIROOT); a.ld32('R0', 'P0', 0); a.li('R1', 0x00010001); a.call(BUILD_MENUS)
        a.unlink(); a.li('R0', 0); a.rts()
        return a

    @piece
    def q_tab(o, G):                                  # -> R0 row table of page 3 (built once), 0 = no memory; leaf + MALLOC
        a = Asm(o)
        a.label('qk_tab')
        a.li('P0', G['qk_tb']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('t_new'); a.rts()
        a.label('t_new'); a.link(0xc); a.li('R0', 32 * (NROWS + 1)); a.call(MALLOC); a.unlink()
        a.cmp('R0', '==', 0); a.if_cc('t_r')
        a.mov('P1', 'R0'); a.li('R1', 8 * (NROWS + 1)); a.li('R2', 0)
        a.label('t_z'); a.st32('P1', 0, 'R2'); a.add7('P1', 4); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('t_z', neg=True)
        a.mov('P0', 'R0'); a.li('P1', G['qk_hdr']); a.li('R1', 4); a.li('R3', 6)
        a.label('t_h')
        for s, d in ((0, 0), (4, 4), (8, 0x14), (12, 0x1c)):
            a.ld32('R2', 'P1', s); a.st32('P0', d, 'R2')
        a.st32('P0', 0xc, 'R3'); a.add7('P1', 16); a.add7('P0', 32); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('t_h', neg=True)
        a.jump_l(G['qk_tab2'])
        a.label('t_r'); a.rts()
        return a

    @piece
    def q_tab2(o, G):
        a = Asm(o)
        a.label('qk_tab2')
        a.li('P1', G['qk_lab']); a.li('R1', ID_PK0)
        a.label('t_i')
        a.ld32('R2', 'P1', 0); a.st32('P0', 0, 'R2'); a.st32('P0', 4, 'R1'); a.st32('P0', 0xc, 'R3')
        a.li('R2', G['o_show']); a.st32('P0', 0x14, 'R2')
        a.add7('P1', 4); a.add7('P0', 32); a.add7('R1', 1); a.li('R2', ID_PK0 + len(ORDER)); a.cmp('R1', '==', 'R2'); a.if_cc('t_i', neg=True)
        a.li('R2', 1); a.st32('P0', 8, 'R2')
        a.li('P0', G['qk_tb']); a.st32('P0', 0, 'R0'); a.rts()
        return a

    @piece
    def q_hdr(o, G):                                  # page rows 0-3: label, id, options, value-text function
        a = Asm(o)
        a.label('qk_hdr')
        a.data(struct.pack('<16I', G['s_info'], ID_IC, G['ic_opts'], FM_ROW,
                           G['s_cmode'], ID_C, OFFON, 0,
                           G['t_save'], ID_SAVE, G['o_save'], FM_ROW,
                           G['t_panel'], ID_PANEL, OFFON, 0))
        a.label('qk_lab'); a.data(b''.join(struct.pack('<I', G[f't_pk{k}']) for k in range(len(ORDER))))
        return a

    @piece
    def q_opts(o, G):
        a = Asm(o)
        a.label('o_save'); a.data(opts(('t_cancel', 't_dosave'), G))
        a.label('o_show'); a.data(opts(('t_hide', 't_show'), G))
        return a

    @piece
    def q_layout(o, G):                               # layout slot: page 3 = 34 px rows from y 32, scrolled by +0x48, 6 shown
        a = Asm(o)
        a.label('qk_layout')
        a.link(0xc); a.call(G['qk_is']); a.unlink(); a.cmp('R3', '==', 0); a.if_far(OLD[SLOT_LAYOUT])
        a.push(4, 3); a.link(0x18); a.mov('P5', 'R0')
        a.li('R0', ROW_H); a.st32('P5', 0x233c, 'R0'); a.li('R0', ROW_Y); a.st32('P5', 0x28, 'R0')
        a.ld32('R0', 'P5', 0x1c); a.st32('P5', 0x2c, 'R0')
        a.call(G['qk_nobar'])
        a.li('P4', 0x2260); a.add('P4', 'P4', 'P5'); a.ld32('R6', 'P5', 0x2328); a.ld32('R7', 'P5', 0x48); a.add7('R7', ROW_Y)
        a.label('y_l')
        a.cmp('R6', '==', 0); a.if_cc('y_r')
        a.ld32('P2', 'P4', 0); a.ld32('P3', 'P2', 0x18); a.ld32('R5', 'P2', 4)
        a.mov('R0', 'P3'); a.ld32('R1', 'P5', 0x2338); a.call(0x538b8)
        a.li('R0', 232); a.st32('P3', 0xcc, 'R0')                 # popups end at y = 236 at the latest
        a.call(G['qk_rowp'])
        a.add7('R7', ROW_H); a.add7('R6', -1); a.add7('P4', 4); a.jump_s('y_l')
        a.label('y_r'); a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()
        return a

    @piece
    def q_nobar(o, G):                                # hide the scroll bar of list P5
        a = Asm(o)
        a.label('qk_nobar')
        a.link(0x10); a.st32('FP', -4, 'R6')
        a.mov('R6', 'P5'); a.li('R0', 0x220c); a.add('R6', 'R6', 'R0'); a.mov('R0', 'R6'); a.call(IS_VISIBLE); a.li('R1', 0xff)
        a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0); a.if_cc('nb_r')
        a.mov('R0', 'R6'); a.li('R1', 0); a.call(SET_VIS)
        a.label('nb_r'); a.ld32('R6', 'FP', -4); a.unlink(); a.rts()
        return a

    @piece
    def q_rowp(o, G):                                 # one row of qk_layout: P5 list, P3 row widget, R7 top, R5 (row +4)
        a = Asm(o)
        a.label('qk_rowp')
        a.link(0x18)
        a.li('R0', ROW_Y); a.cmp('R7', '<', 'R0'); a.if_cc('p_hide')
        a.mov('R0', 'R7'); a.add7('R0', ROW_H); a.li('R1', ROWS_END); a.cmp('R1', '<', 'R0'); a.if_cc('p_hide')
        a.ld32('R1', 'P5', 0x2c); a.st32('SP', 0xc, 'R1'); a.st32('SP', 0x10, 'R0')
        a.mov('R0', 'P3'); a.ld32('R1', 'P5', 0x24); a.mov('R2', 'R7'); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 8); a.call_p('P2')
        a.li('R1', 0); a.cmp('R5', '==', 0); a.if_cc('p_v')
        a.li('P0', UIROOT); a.ld32('R0', 'P0', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 8); a.mov('R1', 'R5'); a.call_p('P2'); a.mov('R1', 'R0')
        a.label('p_v')
        a.mov('R0', 'P3'); a.call(0x538e0)
        a.li('R1', 1); a.jump_s('p_set')
        a.label('p_hide'); a.li('R1', 0)
        a.label('p_set'); a.mov('R0', 'P3'); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 0x3c); a.call_p('P2')
        a.unlink(); a.rts()
        return a

    @piece
    def q_draw(o, G):                                 # draw slot: page 3 title + 「MENU 返回」
        a = Asm(o)
        a.label('qk_draw')
        a.link(0xc); a.call(G['qk_is']); a.unlink(); a.cmp('R3', '==', 0); a.if_far(OLD[SLOT_LDRAW])
        a.push(4); a.link(0x10)
        a.call(STOCK_LDRAW)
        a.li('R0', G['t_quick']); a.call(IC_TR); a.li('R1', 10); a.li('R2', pen(5, 20, FONT1)); a.li('R3', FONT1); a.li('R4', WHITE); a.call(TEXT)
        a.li('R0', T_BACK); a.call(IC_TR); a.mov('R7', 'R0'); a.li('R1', FONT1); a.call(TW)
        a.li('R1', 310); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'R7'); a.li('R2', pen(5, 20, FONT1)); a.li('R3', FONT1); a.li('R4', SUB); a.call(TEXT)
        a.li('R0', 0); a.unlink(); a.pop(4); a.rts()
        return a

    for n in names:                                   # strings, one piece each
        M.append((n, None))
    return M


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    s = lambda x: img[x - BASE:img.index(b'\0', x - BASE)].decode()
    # what we chain onto
    for k, v in OLD.items():
        assert word(k) == v, hex(k)
    assert word(ROOT_X) == PN_ROOT and word(SLOT_IKEY) == PN_KEY
    for site_, old in ((INIT_SITE, FP_INIT), (GET_SITE, OLD_GET), (DISP_SITE, OLD_DISP), (SER_SITE, OLD_SER), (DES_SITE, OLD_DES)):
        assert call_target(img, site_) == old, hex(site_)
    c = Asm(FP_INIT); c.li('P0', FM_MODE); assert at(FP_INIT, 8) == c.assemble()
    c = Asm(PN_KEY + 10); c.li('P0', PN_ON); assert at(PN_KEY + 10, 8) == c.assemble()
    assert s(T_BACK) == 'MENU: back' and s(word(OFFON)) == 'Off' and s(word(OFFON + 20)) == 'On' and word(OFFON + 40) == 0
    rows = [struct.unpack_from('<8I', img, TABLE + 32 * i - BASE) for i in range(37)]
    assert [r[1] for r in rows[29:37]] == [0x10f2, 0x10fb, 0x10fc, ID_IC, 0x10f5, ID_C, 0x10fe, 0] and rows[36][2] == 1
    assert rows[30][7] == FM_ROW and rows[32][7] == FM_ROW and s(rows[34][0]) == 'C mode'
    # pn_item / pn_mv of step 92 (N = 10)
    for addr, st in ((PN_ITEM, False), (PN_MV, True)):
        c = Asm(addr); c.li('P0', PN_POS); c.ld32('R1', 'P0', 0); c.add('R1', 'R1', 'R0')
        c.cmp('R1', '<', 0); c.if_cc('a', neg=True); c.li('R0', 10); c.add('R1', 'R1', 'R0')
        c.label('a'); c.li('R0', 10); c.cmp('R1', '<', 'R0'); c.if_cc('b'); c.sub('R1', 'R1', 'R0')
        c.label('b')
        if st:
            c.st32('P0', 0, 'R1')
        else:
            c.li('P0', PN_RING); c.mov('P1', 'R1'); c.add('P0', 'P0', 'P1'); c.ldb('R0', 'P0', 0)
        c.rts(); code = c.assemble(); assert at(addr, len(code)) == code, hex(addr)
    assert list(at(PN_RING, 10)) == ORDER[:10]
    # texts
    pk = item_texts(m, img)
    strings = {'t_quick': T_QUICK, 't_save': T_SAVE, 't_panel': T_PANEL, 't_cancel': 'Cancel', 't_dosave': 'Save',
               't_hide': 'Hide', 't_show': 'Show'}
    strings.update({f't_pk{k}': pk[k][0] for k in range(len(ORDER))})
    ext = {'s_info': rows[32][0], 'ic_opts': rows[32][5], 's_cmode': rows[34][0]}
    # place every piece (smallest block that fits)
    regions = sorted(free(base_mod, 16), key=lambda t: t[1] - t[0])
    M = makers(list(strings))
    dummy = {k: 0x100000 for k in ('qk_cfg', 'qk_n', 'qk_tb', 'qk_build', 'qk_tab', 'qk_hdr', 'qk_lab', 'o_save', 'o_show',
                                   'qk_is', 'qk_rowp', 'qk_open', 'qk_key2', 'qk_tab2', 'qk_nobar', *strings)}
    dummy.update(ext)
    G = dict(ext); place = {}
    for name, make in M:
        n = len(strings[name].encode()) + 1 if make is None else len(make(0x100000, dummy).assemble())
        i = next(i for i, (lo, hi) in enumerate(regions) if hi - lo >= n); lo = regions[i][0]
        regions[i] = (lo + n + (-(lo + n)) % 4, regions[i][1]); place[name] = lo
        if make is None:
            G[name] = lo
    for name, make in M:                             # labels of every piece
        if make is not None:
            a = make(place[name], dict(dummy, **{k: v for k, v in G.items()})); a.assemble()
            for lab in a.labels:
                if not lab.startswith('__'):
                    G.setdefault(lab, a.addr(lab))
    out = []
    for name, make in M:
        lo = place[name]
        if make is None:
            code = strings[name].encode() + b'\0'
        else:
            a = make(lo, G); code = a.assemble(); a.verify()
            for lab in a.labels:
                if not lab.startswith('__'):
                    assert G[lab] == a.addr(lab), (name, lab)
        assert stock[lo - BASE:lo - BASE + len(code)] == img[lo - BASE:lo - BASE + len(code)]
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': stock[lo - BASE:lo - BASE + len(code)].hex(), 'new': code.hex(),
                             'note': f'第 100 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/freespace.py）'})
        out.append((name, lo, len(code)))
    # hooks
    def jl(addr, target, note, call=False):
        c = Asm(addr); (c.call if call else c.jump_l)(target); nb = c.assemble(); put(m, addr, at(addr, 4), nb, '第 100 步：' + note)

    def slot(addr, new, note):
        put(m, addr, at(addr, 4), struct.pack('<I', new), '第 100 步：' + note)
    jl(INIT_SITE, G['qk_init'], 'MENU 行表：快捷操作页用 qk_tab 的表', call=True)
    slot(SLOT_LKEY, G['qk_key'], 'MENU 按键先经过 qk_key（SET 打开快捷操作页）')
    slot(SLOT_LAYOUT, G['qk_layout'], '快捷操作页的排版（可翻页）')
    slot(SLOT_LDRAW, G['qk_draw'], '快捷操作页的标题')
    jl(GET_SITE, G['qk_get'], '取值先经过 qk_get（快捷操作页）')
    jl(DISP_SITE, G['qk_disp'], '设值先经过 qk_disp（快捷操作页）')
    jl(SER_SITE, G['qk_ser'], '先追加快捷操作记录（标签 0xf904）', call=True)
    jl(DES_SITE, G['qk_des'], '读设置时先经过 qk_des', call=True)
    slot(ROOT_X, G['qk_root'], '根按键表 DELETE → qk_root（面板关掉时照原厂）')
    slot(SLOT_IKEY, G['qk_ikey'], 'INFO 页按键先经过 qk_ikey（面板关掉时 DELETE 照第 92 步以前）')
    jl(PN_ITEM, G['qk_item'], 'pn_item → qk_item（面板项目数可变）')
    jl(PN_MV, G['qk_mv'], 'pn_mv → qk_mv')
    # pn_draw: always through step 98's pn_kids (from the dark shooting screen the page is at (0, 0) and the stock
    # children were still drawn over the panel); IF CC JUMP over the first JUMP.L pn_kids -> NOP
    assert at(KIDS_IF, 2) == bytes.fromhex('0318') and call_target(img, KIDS_IF + 2) == call_target(img, KIDS_IF + 14)
    put(m, KIDS_IF, at(KIDS_IF, 2), bytes(2), '第 100 步：面板每次都先藏起原厂 INFO 子元素（黑屏时按 DELETE 也会透出）')
    # main MENU: INFO layout row -> 快捷操作; C mode row out (二次测光 up one row)
    quick = struct.pack('<8I', G['t_quick'], ID_QUICK, 0, 6, 0, rows[32][5], 0, FM_ROW)
    for i, new in ((32, quick), (34, struct.pack('<8I', *rows[35])), (35, struct.pack('<8I', *rows[36]))):
        o = TABLE + 32 * i; put(m, o, at(o, 32), new, f'第 100 步：MENU 行表第 {i} 行')
    # texts
    for k, (zs, zt) in list(TEXTS.items()) + [(e, (a_, b_)) for e, a_, b_ in pk]:
        for code_, t in (('zh_s', zs), ('zh', zt)):
            assert k not in m['text_add'][code_], k
            m['text_add'][code_][k] = t
    # fonts again (new characters)
    import fix98
    d = os.path.dirname(os.path.abspath(out_mod))
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    with tempfile.TemporaryDirectory() as t:
        fix98.fonts(out_mod, t)
        for f in ('FONT1', 'FONT2'):
            shutil.copy(os.path.join(t, f'{f}-t98'), os.path.join(d, f'{f}-t100'))
    m['replace']['GUI/FONT1'] = 'FONT1-t100'; m['replace']['GUI/FONT2'] = 'FONT2-t100'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    for name, lo, n in out:
        print(f'{name:10s} {lo:#x} {n}')
    print({k: hex(G[k]) for k in ('qk_cfg', 'qk_n', 'qk_tb', 'qk_build', 'qk_init', 'qk_key', 'qk_layout', 'qk_draw', 'qk_get', 'qk_disp')})
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
