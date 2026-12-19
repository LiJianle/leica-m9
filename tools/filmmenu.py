#!/usr/bin/env python3
"""Step 45: 胶片模拟 = film look (tools/filmlook.py) + film grain + date stamp (tools/filmfx.py), for the JPEG only,
and a tidier MENU: our rows move into two pages.

MENU, last four rows:   胶片模拟 >   画质设置 >   INFO 页自定义 >   坏点屏蔽
- 胶片模拟: 仿色 (关闭 / Vision 250D / 负片 / STV MCY / 500T), 胶片颗粒 (关闭 / 细 / 中 / 粗),
  日期印 (关闭 / 年月日 / 年月 / 月日 / 月日时), and the note 只影响 JPG, DNG 不变
- 画质设置: five older rows (自动白平衡细调, 白平衡偏移, 暗部高光细节, 高感降噪, JPEG 高画质), same code as before

How a page works: the MENU list object is built again from another row table. uiroot_build_menus 0x48cac passes
the table to menulist_init (CALL 0x48e22): fp_init puts in the table of the page that is open (fm_mode).
SET on a page row and MENU inside a page (popup closed) set fm_mode and call uiroot_build_menus, the way the
Language setting does; coming back restores the selected row and the scroll position. Pages are laid out by
fp_layout (34 px rows from y = 32; the stock layout would stretch a few rows over the whole screen), fp_draw adds
the title line and the note.

INFO page: three more items for the bottom cells (8 仿色, 9 胶片颗粒, 10 日期印).
Settings: live copy in record 0xf903 (pf_live: 8..10 look, 12..13 grain, 16..18 date; older firmware ignores
them, an older record gives 关闭 for all three). User profiles: pf_s words with magic 0x5b:
bits 0, 1, 3, 5, 6 as before, 2 and 4 grain, 8..12 / 16..20 white balance shift (5 bits), 13..15 look, 21..23 date;
words of older firmware (0x5a) are still read.
Grain on: the card-space estimate is x 1.625 like JPEG 高画质 (measured 1.2 - 1.9), and quality 99 becomes 97.

    python3 tools/filmmenu.py mods/m9-plus/mod-menu44.json mods/m9-plus/mod-menu46.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx
import filmlook
import infocells as ic
import jpegest
import menupatch
import profiles
from bfasm import Asm
from filmfx import FAsm
from infocells import RAsm, call_target, word
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = ('第 45 步：胶片模拟（仿色 Vision 250D / 负片 / STV MCY / 500T、胶片颗粒、日期印；只影响 JPG，DNG 不变）；'
             'MENU 里我们的设置收进「胶片模拟」「画质设置」两页；INFO 下面三格可选这三项')
# free code space (tools/deadcode.py, not used by steps 1-44)
REGIONS = [(0x2dab0, 0x2dd60), (0xc0f90, 0xc1218), (0x60cd0, 0x60f2c), (0xc0944, 0xc0b90), (0xbd454, 0xbd684), (0xd2024, 0xd224c),
           (0xd25ac, 0xd27c8), (0xb800c, 0xb8204), (0xc9ae0, 0xc9cc4), (0x5ae38, 0x5b018), (0xa5444, 0xa560c), (0x42338, 0x424f8),
           (0xc1668, 0xc1818), (0x93904, 0x93aa8), (0x71160, 0x712f0), (0xa02f0, 0xa0464)]
TABLE, NROOT = 0x2aec8, 30
END_ROW = struct.pack('<8I', 0, 0, 1, 0, 0, 0, 0, 0)
UIROOT, MENU_OFF, UIMSG = ic.UIROOT, ic.MENU_OFF, 0x256768
ID_LOOK, ID_GRAIN, ID_DATE, ID_FILM, ID_PICT = 0x10f8, 0x10f9, 0x10fa, 0x10fb, 0x10fc
INIT_SITE, MENU_INIT, BUILD_MENUS, SLOT_LAYOUT, SLOT_LDRAW, SLOT_RDRAW = 0x48e22, 0x54400, 0x48cac, 0xfcfb8, 0xfcfc0, 0xfcf78
STOCK_LAYOUT, STOCK_LDRAW = 0x545d4, 0x542d0
CON_SITE, SAT_SITE, CAP_SITE, MAT_SITE = 0x370a6, 0x370b2, 0xb003e, 0xb00a8
MAGIC2 = 0x5b
ROW_Y, ROW_H = 32, 34
WHITE, SUB, DIMTXT, FONT1 = ic.WHITE, ic.SUB, ic.DIMTXT, ic.FONT1
pen = menupatch.pen

# English key (program text), 简体, 繁體; None = not translated
TEXTS = {'film': ('Film simulation', '胶片模拟', '底片模擬'), 'pict': ('Image quality', '画质设置', '畫質設定'),
         'look': ('Film look', '仿色', '仿色'), 'grain': ('Film grain', '胶片颗粒', '底片顆粒'), 'date': ('Date print', '日期印', '日期印'),
         'back': ('MENU: back', 'MENU 返回', 'MENU 返回'), 'note': ('JPG only, DNG unchanged', '只影响 JPG, DNG 不变', '只影響 JPG, DNG 不變'),
         'neg': ('Negative', '负片', '負片'), 'l1': ('Vision 250D', None, None), 'l3': ('STV MCY', None, None), 'l4': ('500T', None, None),
         'g1': ('Fine', '细', '細'), 'g2': ('Medium', '中', '中'), 'g3': ('Coarse', '粗', '粗'),
         'd1': ('Y M D', '年月日', '年月日'), 'd2': ('Y M', '年月', '年月'), 'd3': ('M D', '月日', '月日'), 'd4': ('M D time', '月日时', '月日時')}


def ch_texts(a, X):
    a.align(4)
    a.label('fm_set'); a.data(bytes(12))                 # look, grain, date (0 = as before)
    a.label('fm_mode'); a.data(bytes(4))                 # open page: 0 MENU, 1 胶片模拟, 2 画质设置
    a.label('fm_sel'); a.data(bytes(8))                  # MENU: selected row and scroll position while a page is open
    for k, (en, _, _) in TEXTS.items():
        a.label('t_' + k); a.data(en.encode() + b'\0')
    a.align(4)


def _opts(a, name, labels):
    a.label(name)
    a.data(lambda: b''.join(struct.pack('<5I', a.addr(l) if isinstance(l, str) else l, i, 0, 0x100, 0) for i, l in enumerate(labels)) + bytes(20), 20 * len(labels) + 20)


def ch_opts(a, X):
    a.align(4)
    _opts(a, 'o_look', [X['off'], 't_l1', 't_neg', 't_l3', 't_l4'])
    _opts(a, 'o_grain', [X['off'], 't_g1', 't_g2', 't_g3'])
    _opts(a, 'o_date', [X['off'], 't_d1', 't_d2', 't_d3', 't_d4'])


def ch_film(a, X):
    a.align(4)
    a.label('tb_film')
    a.data(lambda: b''.join(struct.pack('<8I', a.addr('t_' + k), i, 0, 6, 0, a.addr('o_' + k), 0, 0)
                            for k, i in (('look', ID_LOOK), ('grain', ID_GRAIN), ('date', ID_DATE))) + END_ROW, 4 * 32)


def ch_tabs(a, X):
    a.align(4)
    a.label('fm_tabs'); a.data(lambda: struct.pack('<3I', TABLE, a.addr('tb_film'), a.addr('tb_pict')), 12)
    a.label('tb_pict'); a.data(X['pict_rows'] + END_ROW)
    a.label('fm_items'); a.data(lambda: X['items'] + b''.join(struct.pack('<4I', a.addr('t_' + k), i, a.addr('o_' + k), 0)
                                                             for k, i in (('look', ID_LOOK), ('grain', ID_GRAIN), ('date', ID_DATE))), 11 * 16)


def ch_vals(a, X):
    # menu_item_get_value chain: R1 id, R2 -> u32 out
    a.label('fm_get')
    a.li('R3', -ID_LOOK); a.add('R3', 'R3', 'R1'); a.cmp('R3', '<u', 5); a.if_far(X['old_get'], neg=True)
    a.mov('P0', 'R2'); a.li('R0', 0); a.st32('P0', 0, 'R0'); a.cmp('R3', '<u', 3); a.if_cc('fv_r', neg=True)
    a.mov('P1', 'R3'); a.la('P2', 'fm_set'); a.idx('P1', 'P2', 'P1', 2); a.ld32('R1', 'P1', 0); a.st32('P0', 0, 'R1')
    a.label('fv_r'); a.rts()
    # main_msg_dispatch chain: R1 id, R2 value
    a.label('fm_disp')
    a.li('R3', -ID_LOOK); a.add('R3', 'R3', 'R1'); a.cmp('R3', '<u', 5); a.if_far(X['old_disp'], neg=True)
    a.cmp('R3', '<u', 3); a.if_cc('fd_r', neg=True)
    a.mov('P1', 'R3'); a.la('P2', 'fm_set'); a.idx('P1', 'P2', 'P1', 2)
    a.li('R0', 5); a.cmp('R3', '==', 1); a.if_cc('fd_5', neg=True); a.li('R0', 4)
    a.label('fd_5')
    a.cmp('R2', '<u', 'R0'); a.if_cc('fd_r', neg=True); a.st32('P1', 0, 'R2')
    a.cmp('R3', '==', 1); a.if_far(X['je_post'])              # grain: shots left again (returns 0)
    a.label('fd_r'); a.li('R0', 0); a.rts()
    # card text (the translator call in ic_otext): Vision 250D does not fit a card, so 250D there
    a.label('fm_tr')
    a.la('R1', 't_l1'); a.cmp('R0', '==', 'R1'); a.if_far(X['ic_tr'], neg=True)
    a.add7('R0', 7); a.rts()
    # value text of a row that opens a page: none (fp_row draws a triangle at the right end)
    a.label('fm_row')
    a.mov('P0', 'R0'); a.li('R1', 0); a.stb('P0', 0, 'R1'); a.li('R0', 0); a.rts()
    # card-space estimate (je_scale of step 40): R0 = [P2]; R2 = 0 fine / 1 basic
    a.label('fm_scale')
    a.ld32('R0', 'P2', 0)
    a.la('P2', 'fm_set'); a.ld32('R1', 'P2', 4); a.cmp('R1', '==', 0); a.if_cc('fs_x', neg=True)
    a.cmp('R2', '==', 0); a.if_cc('fs_r', neg=True)
    a.li('P2', jpegest.SWITCH); a.ld32('R1', 'P2', 0); a.cmp('R1', '==', 0); a.if_cc('fs_r')
    a.label('fs_x'); a.li('R1', jpegest.NUM); a.mul('R0', 'R1'); a.lsr('R0', jpegest.SHIFT)
    a.label('fs_r'); a.rts()


def ch_page(a, X):
    # CALL 0x48e22 (menulist_init of the MENU list): R2 = row table
    a.label('fp_init')
    a.la('P0', 'fm_mode'); a.ld32('P1', 'P0', 0); a.la('P0', 'fm_tabs'); a.idx('P1', 'P0', 'P1', 2); a.ld32('R2', 'P1', 0); a.jump_l(MENU_INIT)

    # fp_is(R0 list) -> R3 = open page when it is the MENU list, else 0 (R0 kept; P0, R2 used)
    a.label('fp_is')
    a.li('P0', UIROOT); a.ld32('R3', 'P0', 0); a.li('R2', MENU_OFF); a.add('R2', 'R2', 'R3'); a.li('R3', 0)
    a.cmp('R0', '==', 'R2'); a.if_cc('fi_r', neg=True); a.la('P0', 'fm_mode'); a.ld32('R3', 'P0', 0)
    a.label('fi_r'); a.rts()

    # list on_key (slot 0xfcfc4): R0 list, R1 key
    a.label('fp_key')
    a.push(5, 4); a.link(0x10)
    a.mov('P5', 'R0'); a.mov('R7', 'R1')
    a.li('P0', UIROOT); a.ld32('R6', 'P0', 0); a.li('R2', MENU_OFF); a.add('R2', 'R2', 'R6'); a.cmp('R0', '==', 'R2'); a.if_far('fk_old', neg=True)
    a.zb('R5', 'R7')
    a.li('R0', ord('s')); a.cmp('R5', '==', 'R0'); a.if_cc('fk_go'); a.li('R0', ord('m')); a.cmp('R5', '==', 'R0'); a.if_far('fk_old', neg=True)
    a.label('fk_go')
    a.ld32('R0', 'P5', 0x2328); a.cmp('R0', '==', 0); a.if_far('fk_old')
    a.ld32('P1', 'P5', 0x232c); a.idx('P1', 'P5', 'P1', 2); a.ld32('P4', 'P1', 0x2260); a.cmp('P4', '==', 0); a.if_far('fk_old')
    a.ld32('R0', 'P4', 0x18); a.cmp('R0', '==', 0); a.if_far('fk_old')
    a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.call(ic.IS_VISIBLE); a.zb('R0', 'R0'); a.cmp('R0', '==', 0); a.if_far('fk_old', neg=True)      # a popup is open
    a.la('P1', 'fm_mode'); a.li('R0', ord('s')); a.cmp('R5', '==', 'R0'); a.if_cc('fk_m', neg=True)
    # SET: open a page
    a.ld32('R0', 'P4', 4); a.li('R1', ID_FILM - 1); a.sub('R0', 'R0', 'R1'); a.add7('R0', -1); a.cmp('R0', '<u', 2); a.if_cc('fk_old', neg=True)
    a.add7('R0', 1); a.st32('P1', 0, 'R0')
    a.ld32('R0', 'P5', 0x232c); a.st32('P1', 4, 'R0'); a.ld32('R0', 'P5', 0x48); a.st32('P1', 8, 'R0')
    a.li('R1', 0x00010001); a.jump_s('fk_b')
    # MENU: back to the main list
    a.label('fk_m')
    a.ld32('R0', 'P1', 0); a.cmp('R0', '==', 0); a.if_cc('fk_old')
    a.li('R0', 0); a.st32('P1', 0, 'R0')
    a.ld32('R0', 'P1', 4); a.st32('P5', 0x232c, 'R0'); a.ld32('R0', 'P1', 8); a.st32('P5', 0x48, 'R0')
    a.li('R1', 0x01000001)
    a.label('fk_b')
    a.mov('R0', 'R6'); a.call(BUILD_MENUS)
    a.li('R0', 0); a.unlink(); a.pop(5, 4); a.rts()
    a.label('fk_old')
    a.mov('R0', 'P5'); a.mov('R1', 'R7'); a.unlink(); a.pop(5, 4); a.jump_l(X['old_lkey'])


def ch_layout(a, X):
    # list layout (slot 0xfcfb8): pages have 34 px rows from y = 32, no scroll bar
    a.label('fp_layout')
    a.link(0xc); a.call('fp_is'); a.unlink(); a.cmp('R3', '==', 0); a.if_far(STOCK_LAYOUT)
    a.push(4, 3); a.link(0x18)
    a.mov('P5', 'R0')
    a.li('R7', ROW_Y); a.li('R0', ROW_H); a.st32('P5', 0x233c, 'R0'); a.li('R0', 0); a.st32('P5', 0x48, 'R0'); a.st32('P5', 0x28, 'R7')
    a.ld32('R0', 'P5', 0x1c); a.st32('P5', 0x2c, 'R0')
    a.mov('R6', 'P5'); a.li('R0', 0x220c); a.add('R6', 'R6', 'R0'); a.mov('R0', 'R6'); a.call(ic.IS_VISIBLE); a.zb('R0', 'R0'); a.cmp('R0', '==', 0); a.if_cc('fy_nb')
    a.mov('R0', 'R6'); a.li('R1', 0); a.call(0x5776c)
    a.label('fy_nb')
    a.li('P4', 0x2260); a.add('P4', 'P4', 'P5'); a.ld32('R6', 'P5', 0x2328)
    a.label('fy_l')
    a.cmp('R6', '==', 0); a.if_far('fy_r')
    a.ld32('P2', 'P4', 0); a.ld32('P3', 'P2', 0x18); a.ld32('R5', 'P2', 4)
    a.mov('R0', 'P3'); a.ld32('R1', 'P5', 0x2338); a.call(0x538b8)
    a.li('R0', 232); a.st32('P3', 0xcc, 'R0')                 # popups end at y = 236 at the latest = a row edge of the page
    a.ld32('R0', 'P5', 0x2c); a.st32('SP', 0xc, 'R0'); a.mov('R0', 'R7'); a.add7('R0', ROW_H); a.st32('SP', 0x10, 'R0')
    a.mov('R0', 'P3'); a.ld32('R1', 'P5', 0x24); a.mov('R2', 'R7'); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 8); a.call_p('P2')
    a.li('R1', 0); a.cmp('R5', '==', 0); a.if_cc('fy_v')
    a.li('P0', UIMSG); a.ld32('R0', 'P0', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 8); a.mov('R1', 'R5'); a.call_p('P2'); a.mov('R1', 'R0')
    a.label('fy_v')
    a.mov('R0', 'P3'); a.call(0x538e0)
    a.mov('R0', 'P3'); a.li('R1', 1); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 0x3c); a.call_p('P2')
    a.add7('R7', ROW_H); a.add7('R6', -1); a.add7('P4', 4); a.jump_l('fy_l')
    a.label('fy_r'); a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def ch_ldraw(a, X):
    # list draw (slot 0xfcfc0): black as before, then the page's title line and note
    a.label('fp_draw')
    a.push(6); a.link(0x18)
    a.mov('R7', 'R0'); a.call(STOCK_LDRAW); a.mov('R0', 'R7'); a.call('fp_is'); a.cmp('R3', '==', 0); a.if_far('fw_r')
    a.mov('R6', 'R3')
    a.la('R0', 't_film'); a.la('R1', 't_pict'); a.cmp('R3', '==', 1); a.movcc('R0', 'R1', neg=True)
    a.call(X['ic_tr']); a.li('R1', 10); a.li('R2', pen(5, 20, FONT1)); a.li('R3', FONT1); a.push(4); a.li('R4', WHITE); a.link(0xc); a.call(X['text']); a.unlink()
    a.la('R0', 't_back'); a.link(0xc); a.call(X['ic_tr']); a.mov('R7', 'R0'); a.li('R1', FONT1); a.call(X['tw'])
    a.li('R1', 310); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'R7'); a.li('R2', pen(5, 20, FONT1)); a.li('R3', FONT1); a.li('R4', SUB); a.call(X['text'])
    a.cmp('R6', '==', 1); a.if_cc('fw_n', neg=True)
    a.la('R0', 't_note'); a.call(X['ic_tr']); a.li('R1', 10); a.li('R2', pen(212, 20, FONT1)); a.li('R3', FONT1); a.li('R4', DIMTXT); a.call(X['text'])
    a.label('fw_n'); a.unlink(); a.pop(4)
    a.label('fw_r'); a.li('R0', 0); a.unlink(); a.pop(6); a.rts()


def ch_rowdraw(a, X):
    # row draw (slot 0xfcf78): as before, then a solid triangle at the right end of a row that opens a page (red when selected)
    a.label('fp_row')
    a.push(4, 5); a.link(0x10)
    a.mov('P5', 'R0'); a.call(X['old_rdraw'])
    a.ld32('P0', 'P5', 0x48); a.cmp('P0', '==', 0); a.if_cc('fr_r'); a.ld32('R0', 'P0', 0x1c); a.la('R1', 'fm_row'); a.cmp('R0', '==', 'R1'); a.if_cc('fr_r', neg=True)
    a.ldb('R0', 'P5', 0x45); a.li('R4', SUB); a.li('R1', ic.RED); a.cmp('R0', '==', 0); a.movcc('R4', 'R1', neg=True)
    a.ld32('R5', 'P5', 0x1c); a.add7('R5', -16); a.ld32('R6', 'P5', 0x18); a.add7('R6', ROW_H // 2 - 5); a.li('R7', 11)      # solid triangle, 6 x 11 px
    a.label('fr_t')
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.li('R2', 1); a.mov('R3', 'R7'); a.call(X['fillr'])
    a.add7('R5', 1); a.add7('R6', 1); a.add7('R7', -2); a.cmp('R7', '<', 0); a.if_cc('fr_t', neg=True)
    a.label('fr_r'); a.li('R0', 0); a.unlink(); a.pop(4, 5); a.rts()


def ch_save(a, X):
    # pf_pack: the settings as one word (R0); R1-R3, P0 used, P1 kept
    a.label('fm_pack')
    a.li('R0', MAGIC2 << 24)
    for addr, bit in profiles.FLAGS:
        a.li('P0', addr); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc(f'fk{bit}'); a.li('R2', 1 << bit); a.or_('R0', 'R0', 'R2')
        a.label(f'fk{bit}')
    a.li('P0', profiles.TONE); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 2); a.if_cc('fk_t', neg=True); a.li('R2', 1 << profiles.TONE2_BIT); a.or_('R0', 'R0', 'R2')
    a.label('fk_t')
    a.li('R3', 31); a.li('P0', profiles.WBS)
    for k in (0, 1):
        a.ld32('R1', 'P0', 4 * k); a.and_('R1', 'R1', 'R3'); a.shl('R1', 8 + 8 * k); a.or_('R0', 'R0', 'R1')
    a.li('R3', 7); a.la('P0', 'fm_set')
    for k, sh in ((0, 13), (2, 21)):
        a.ld32('R1', 'P0', 4 * k); a.and_('R1', 'R1', 'R3'); a.shl('R1', sh); a.or_('R0', 'R0', 'R1')
    a.ld32('R1', 'P0', 4); a.li('R3', 1); a.mov('R2', 'R1'); a.and_('R2', 'R2', 'R3'); a.shl('R2', 2); a.or_('R0', 'R0', 'R2')
    a.lsr('R1', 1); a.and_('R1', 'R1', 'R3'); a.shl('R1', 4); a.or_('R0', 'R0', 'R1')
    a.rts()

    # pf_unpack(R0 word)
    a.label('fm_unpack')
    a.mov('R1', 'R0'); a.lsr('R1', 24); a.li('R2', MAGIC2); a.cmp('R1', '==', 'R2'); a.if_cc('fu_go')
    a.li('R2', profiles.MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('fu_1'); a.rts()
    a.label('fu_1'); a.li('R2', ~(7 << 13 | 7 << 21 | 1 << 2 | 1 << 4)); a.and_('R0', 'R0', 'R2')        # older word: standard, no grain, no date
    a.label('fu_go')
    a.li('R3', 1)
    for addr, bit in profiles.FLAGS:
        a.mov('R1', 'R0')
        if bit:
            a.lsr('R1', bit)
        a.and_('R1', 'R1', 'R3'); a.li('P0', addr); a.st32('P0', 0, 'R1')
    a.li('P0', profiles.TONE); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('fu_t'); a.btst('R0', profiles.TONE2_BIT); a.if_cc('fu_t', neg=True)
    a.li('R1', 2); a.st32('P0', 0, 'R1')
    a.label('fu_t')
    a.li('P0', profiles.WBS)
    for k, sh in ((0, 19), (1, 11)):
        a.mov('R1', 'R0'); a.shl('R1', sh); a.asr('R1', 27)
        a.mov('R2', 'R1'); a.add7('R2', 9); a.li('R3', 19); a.cmp('R2', '<u', 'R3'); a.if_cc(f'fu_s{k}'); a.li('R1', 0)
        a.label(f'fu_s{k}'); a.st32('P0', 4 * k, 'R1')
    a.mov('R1', 'R0'); a.lsr('R1', 13); a.mov('R2', 'R0'); a.lsr('R2', 2); a.li('R3', 1); a.and_('R2', 'R2', 'R3')
    a.mov('R3', 'R0'); a.lsr('R3', 4); a.push(7); a.li('R7', 1); a.and_('R3', 'R3', 'R7'); a.shl('R3', 1); a.or_('R2', 'R2', 'R3'); a.pop(7)
    a.lsr('R0', 21); a.mov('R3', 'R0')
    # fm_put(R1 look, R2 grain, R3 date): low 3 bits each, out of range = 0
    a.label('fm_put')
    a.la('P0', 'fm_set'); a.li('R0', 7)
    for k, r, n in ((0, 'R1', 5), (1, 'R2', 4), (2, 'R3', 5)):
        a.and_(r, r, 'R0'); a.cmp(r, '<u', n); a.if_cc(f'fp_{k}'); a.li(r, 0)
        a.label(f'fp_{k}'); a.st32('P0', 4 * k, r)
    a.rts()


def ch_live(a, X):
    # in pf_ser: R0 = 暗部高光细节 + ours (R7 = TLV context kept)
    a.label('fm_live')
    a.li('P0', profiles.TONE); a.ld32('R0', 'P0', 0); a.la('P0', 'fm_set')
    for k, sh in ((0, 8), (1, 12), (2, 16)):
        a.ld32('R1', 'P0', 4 * k); a.shl('R1', sh); a.or_('R0', 'R0', 'R1')
    a.rts()
    # CALL 0x75030: settings record read back (R4 TLV context, R7 stock result: kept by pf_des); P2 as pf_des leaves it
    a.label('fm_des')
    a.link(0xc); a.call(X['pf_des']); a.unlink()
    a.cmp('R7', '<', 0); a.if_cc('fe_r')
    a.li('P0', X['pf_live']); a.ld32('R3', 'P0', 0); a.mov('R1', 'R3'); a.lsr('R1', 24); a.li('R2', profiles.LIVE_MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('fe_r', neg=True)
    a.mov('R1', 'R3'); a.lsr('R1', 8); a.mov('R2', 'R3'); a.lsr('R2', 12); a.lsr('R3', 16); a.jump_l('fm_put')
    a.label('fe_r'); a.rts()
    # 0x75584 settings_reset_defaults
    a.label('fm_reset')
    a.link(0xc); a.call(X['pf_reset']); a.unlink()
    a.la('P0', 'fm_set'); a.li('R0', 0); a.st32('P0', 0, 'R0'); a.st32('P0', 4, 'R0'); a.st32('P0', 8, 'R0'); a.rts()


def ch_look_set(a, X): filmlook.emit_set(a, X)
def ch_look_thumb(a, X): filmlook.emit_thumb(a, X)


CHUNKS = filmfx.CHUNKS + [ch_texts, ch_opts, ch_film, ch_tabs, ch_vals, ch_page, ch_layout, ch_ldraw, ch_rowdraw, ch_save, ch_live, ch_look_set, ch_look_thumb]


def size(c, X):
    t = FAsm(0x100000); c(t, X); e = t.org
    for kind, pc, p in t._layout():
        e = pc + (p if kind == 'pad' else p[1] if kind == 'data' else p[0])
    return e - t.org + 4


def assemble(X):
    RAsm.G = {}
    used = [0] * len(REGIONS); place = [[] for _ in REGIONS]
    for c, n in sorted(((c, size(c, X)) for c in CHUNKS), key=lambda t: -t[1]):
        fit = [i for i, (lo, hi) in enumerate(REGIONS) if used[i] + n <= hi - lo]
        if not fit:
            raise SystemExit(f'{c.__name__} ({n} bytes) fits nowhere')
        i = min(fit, key=lambda i: REGIONS[i][1] - REGIONS[i][0] - used[i] - n); place[i].append(c); used[i] += n      # best fit
    asms = []
    for (lo, hi), cs in zip(REGIONS, place):
        if cs:
            r = FAsm(lo)
            for c in cs:
                r.align(4); c(r, X)
            r._layout(); RAsm.G.update(r.labels); asms.append((lo, hi, r, cs))
    out = []
    for lo, hi, r, cs in asms:
        code = r.assemble(); r.verify(); assert lo + len(code) <= hi; out.append((lo, hi, r, code, cs))
    return out


def externals(img, stock, base_dir):
    m31 = json.load(open(os.path.join(base_dir, 'mod-menu31.json')))
    P = profiles.assemble(built_image(m31))[6]
    L0, L6, _, _ = ic.helpers(stock)
    J = jpegest.code(); jc = J.assemble()
    assert img[jpegest.REG[0] - BASE:jpegest.REG[0] - BASE + len(jc)] == jc
    for site, want in ((ic.SER_SITE, 'pf_ser'), (ic.DES_SITE, 'pf_des'), (profiles.RESET, 'pf_reset'), (CON_SITE, 'pf_tone')):
        assert call_target(img, site) == P[want], want
    row = lambda i: img[TABLE + 32 * i - BASE:TABLE + 32 * i + 32 - BASE]
    ids = [struct.unpack('<8I', row(i))[1] for i in range(NROOT, NROOT + 8)]
    assert ids == [0x10f0, 0x10f1, 0x10f3, 0x10f4, 0x10f5, 0x10f6, 0x10f7, 0], [hex(i) for i in ids]
    onoff = struct.unpack_from('<10I', img, profiles.OPTS_ONOFF - BASE)
    # ic_rec: R1 = R0; R1 <<= 4; P0 = ic_items
    rec = []
    for lo, hi in ic.REGIONS:
        for x in range(lo, hi - 12, 2):
            o = x - BASE
            if img[o:o + 4] == bytes.fromhex('0830214f') and struct.unpack_from('<H', img, o + 4)[0] == 0xe108 and struct.unpack_from('<H', img, o + 8)[0] == 0xe148:
                rec.append((x + 4, struct.unpack_from('<H', img, o + 6)[0] | struct.unpack_from('<H', img, o + 10)[0] << 16))
    assert len(rec) == 1, rec
    items = img[rec[0][1] - BASE:rec[0][1] - BASE + 128]
    assert struct.unpack_from('<I', items, 4)[0] == 0x2001 and struct.unpack_from('<I', items, 7 * 16 + 12)[0] == 3
    ic_tr = []
    t = Asm(0); t.li('P2', ic.TRANSLATOR); t.ld32('R1', 'P2', 0); t.cmp('R1', '==', 0); tb = t.assemble()
    for lo, hi in ic.REGIONS:
        ic_tr += [x for x in range(lo, hi - 20, 2) if img[x - BASE:x - BASE + len(tb)] == tb]
    assert len(ic_tr) == 1, ic_tr
    t = Asm(0); t.ld32('R1', 'FP', -4); t.cmp('R1', '==', ic.ISO); tb = t.assemble()
    tr_site = [x for lo, hi in ic.REGIONS for x in range(lo, hi - 12, 2) if img[x + 4 - BASE:x + 4 - BASE + len(tb)] == tb and call_target(img, x) == ic_tr[0]]
    assert len(tr_site) == 1, tr_site
    X = dict(tr_site=tr_site[0], old_get=call_target(img, ic.GET_VALUE), old_disp=call_target(img, ic.DISPATCH), old_lkey=word(img, ic.SLOT_LKEY), old_rdraw=word(img, SLOT_RDRAW),
             je_post=J.labels['je_post'], off=onoff[0], ic_tr=ic_tr[0], text=L0['text'], fillr=L0['fillr'], tw=L6['tw'], items=items,
             pict_rows=b''.join(row(i) for i in (30, 32, 31, 33, 35)), pf_des=P['pf_des'], pf_reset=P['pf_reset'], pf_live=P['pf_live'],
             pf_tone=P['pf_tone'], tt_cap=call_target(img, CAP_SITE), P=P, je_scale=J.labels['je_scale'], rec_site=rec[0])
    return X


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); bdir = os.path.dirname(os.path.abspath(base_mod))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    X = externals(img, stock, bdir)
    # nothing written so far in the code space, and nothing (stock or ours) calls or points into it
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    inside = lambda t: any(lo <= t < hi for lo, hi in REGIONS)
    for lo, hi in REGIONS:
        assert all(b <= lo or a0 >= hi for a0, b in spans), hex(lo)
    for a0, b in spans:
        for x in range(a0, b - 3, 2):
            h, l = struct.unpack_from('<HH', img, x - BASE)
            if h >> 8 in (0xe2, 0xe3):
                assert not inside(call_target(img, x)), f'{x:#x} calls into the free space'
            if h & 0xfff0 in (0xe100, 0xe140) and x + 8 <= b:
                h2, l2 = struct.unpack_from('<HH', img, x + 4 - BASE)
                if h2 == h ^ 0x40 and h2 & 0x40:
                    assert not inside(l2 << 16 | l), f'{x:#x} uses an address in the free space'
        for x in range(a0 & ~3, b - 3, 4):
            assert not inside(word(img, x)) or x < a0, f'{x:#x} points into the free space'
    # addresses of our own words, used by the older-style emitters: two passes
    X.update(look=0x100000, grain=0x100004, date=0x100008)
    assemble(X); G = RAsm.G; X.update(look=G['fm_set'], grain=G['fm_set'] + 4, date=G['fm_set'] + 8)
    out = assemble(X); G = RAsm.G; assert G['fm_set'] == X['look']
    n = 0
    for lo, hi, r, code, cs in out:
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': stock[lo - BASE:lo - BASE + len(code)].hex(), 'new': code.hex(),
                             'note': f'第 45 步：{", ".join(c.__name__[3:] for c in cs)}（{len(code)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})
        n += len(r.listing)

    def site(addr, emit, note, size=4):
        c = Asm(addr); emit(c); nb = c.assemble(); c.verify(); assert len(nb) == size, (hex(addr), len(nb))
        old = img[addr - BASE:addr - BASE + size]
        if any(a0 <= addr < b for a0, b in spans):
            put(m, addr, old, nb, '第 45 步：' + note)
        else:
            assert old == stock[addr - BASE:addr - BASE + size]
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 45 步：' + note})

    def slot(addr, old, new, note):
        assert word(img, addr) == old, hex(addr)
        if any(a0 <= addr < b for a0, b in spans):
            put(m, addr, struct.pack('<I', old), struct.pack('<I', new), '第 45 步：' + note)
        else:
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': struct.pack('<I', old).hex(), 'new': struct.pack('<I', new).hex(), 'note': '第 45 步：' + note})

    # film look
    site(CON_SITE, lambda c: c.call(G['lk_con']), '反差字节先经过 lk_con（仿色的色调表）')
    assert img[SAT_SITE - BASE:SAT_SITE - BASE + 4] == (lambda c: (c.ldb('R0', 'P5', 0x44c, signed=True), c.assemble())[1])(Asm(SAT_SITE))
    site(SAT_SITE, lambda c: c.call(G['lk_sat']), '饱和度字节改由 lk_sat 给（仿色的矩阵）')
    site(CAP_SITE, lambda c: c.call(G['lk_cap']), '小预览图的色调表先经过 lk_cap')
    site(MAT_SITE, lambda c: c.call(G['lk_mat']), '小预览图的矩阵先经过 lk_mat')
    # grain + date
    assert call_target(img, filmfx.SITE_OPEN) == filmfx.STOCK_SETUP
    site(filmfx.SITE_OPEN, lambda c: c.call(G['fx_open']), '开始编码 JPEG 前准备颗粒和日期印')
    slot(filmfx.SLOT_START, filmfx.STOCK_START, G['fx_start'], 'JPEG 编码器方法表：开始一遍')
    slot(filmfx.SLOT_GET, filmfx.STOCK_GET, G['fx_get'], 'JPEG 编码器方法表：取下一块像素（加日期印和颗粒）')
    # MENU
    site(INIT_SITE, lambda c: c.call(G['fp_init']), 'MENU 行表按打开的页选')
    slot(ic.SLOT_LKEY, X['old_lkey'], G['fp_key'], 'MENU 按键先经过 fp_key（进出子页）')
    slot(SLOT_LAYOUT, STOCK_LAYOUT, G['fp_layout'], 'MENU 子页的排版')
    slot(SLOT_LDRAW, STOCK_LDRAW, G['fp_draw'], 'MENU 子页的标题和说明')
    slot(SLOT_RDRAW, X['old_rdraw'], G['fp_row'], 'MENU 行绘制：能打开子页的行最右边画实心三角，选中时变红')
    site(X['tr_site'], lambda c: c.call(G['fm_tr']), 'INFO 卡片上 Vision 250D 写成 250D')
    site(ic.GET_VALUE, lambda c: c.jump_l(G['fm_get']), '先经过 fm_get（胶片三项）')
    site(ic.DISPATCH, lambda c: c.jump_l(G['fm_disp']), '先经过 fm_disp（胶片三项）')
    info = struct.unpack_from('<8I', img, TABLE + 32 * 36 - BASE)
    R = lambda label, ident, opts, fmt=0: struct.pack('<8I', label, ident, 0, 6, 0, opts, 0, fmt)
    rows = (R(G['t_film'], ID_FILM, info[5], G['fm_row']) + R(G['t_pict'], ID_PICT, info[5], G['fm_row']) + R(info[0], info[1], info[5], G['fm_row'])
            + img[TABLE + 32 * 34 - BASE:TABLE + 32 * 35 - BASE])              # 坏点屏蔽 stays in MENU
    for i in range(8):
        o = TABLE + 32 * (NROOT + i)
        put(m, o, img[o - BASE:o - BASE + 32], (rows + END_ROW * 4)[32 * i:32 * i + 32], f'第 45 步：MENU 行表第 {NROOT + i} 行')
    # INFO cells: three more items
    rs, old_items = X['rec_site']
    c = Asm(rs); c.li('P0', old_items); d = Asm(rs); d.li('P0', G['fm_items']); put(m, rs, c.assemble(), d.assemble(), '第 45 步：INFO 下面三格的项目表加到 11 项')
    patch_limits(m, img)
    # settings
    P = X['P']
    site(P['pf_pack'], lambda c: c.jump_l(G['fm_pack']), 'pf_pack → fm_pack（个人设定加上胶片三项）')
    site(P['pf_unpack'], lambda c: c.jump_l(G['fm_unpack']), 'pf_unpack → fm_unpack')
    o = Asm(P['pf_ser'] + 8); o.li('P0', profiles.TONE); o.ld32('R0', 'P0', 0); assert img[P['pf_ser'] + 8 - BASE:P['pf_ser'] + 20 - BASE] == o.assemble(), 'pf_ser'
    site(P['pf_ser'] + 8, lambda c: (c.call(G['fm_live']), c.jump_s(P['pf_ser'] + 20), c.data(bytes(6))), 'pf_ser：当前值加上胶片三项', 12)
    site(ic.DES_SITE, lambda c: c.call(G['fm_des']), '读设置时先经过 fm_des')
    site(profiles.RESET, lambda c: c.jump_l(G['fm_reset']), '恢复默认设置时胶片三项也回默认')
    site(X['je_scale'], lambda c: c.jump_l(G['fm_scale']), '剩余张数：开颗粒时也按 ×1.625 估算')
    # LUTS, texts
    assert m['replace']['LUTS/PROCESS/LUTS'] == filmlook.LUTS_IN
    luts = filmlook.make_luts(open(os.path.join(bdir, filmlook.LUTS_IN), 'rb').read())
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), filmlook.LUTS_OUT), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = filmlook.LUTS_OUT
    for code_, col in (('zh_s', 1), ('zh', 2)):
        for t in TEXTS.values():
            if t[col]:
                assert t[0] not in m['text_add'][code_], t[0]
                m['text_add'][code_][t[0]] = t[col]
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    assert filmfx.NA % 4 == 0 and filmfx.FX_END <= filmfx.BUF_END
    print(n, 'instructions verified,', sum(len(o[3]) for o in out), 'bytes:', ', '.join(f'{o[0]:#x}+{len(o[3])}' for o in out))
    print({k: hex(G[k]) for k in ('fm_set', 'fm_mode', 'fx_v', 'fx_open', 'fx_get', 'fp_key', 'fp_layout', 'lk_con', 'lk_sat', 'lk_cap', 'lk_mat', 'fm_pack', 'fm_unpack')})
    return G


def patch_limits(m, img):
    """item numbers 0-7 -> 0-10: ic_free's end test and ic_des's three range tests"""
    sites = []
    for lo, hi in ic.REGIONS:
        for x in range(lo, hi - 4, 2):
            w = struct.unpack_from('<2H', img, x - BASE)
            if w == (0x6042, 0x0890):            # R2 = 8; CC = R0 < R2          (ic_free)
                sites.append((x, 2, 'free'))
            if w == (0x6043, 0x0998):            # R3 = 8; CC = R0 < R3 (IU)     (ic_des)
                sites.append((x, 3, 'des'))
            if w == (0x6042, 0x0993):            # R2 = 8; CC = R3 < R2 (IU)     (ic_des)
                sites.append((x, 2, 'des'))
    assert [s[2] for s in sorted(sites, key=lambda s: s[2])] == ['des', 'des', 'free'], [(hex(a), b, c) for a, b, c in sites]
    for x, r, what in sites:
        c = Asm(x); c.li(f'R{r}', 8); d = Asm(x); d.li(f'R{r}', 11)
        put(m, x, c.assemble(), d.assemble(), f'第 45 步：INFO 项目数 8 → 11（ic_{what}）')
    return sites


def check_glyphs():
    from m9fw import font_has, lang_code, parse_trans
    d = os.path.join(ROOT, 'work', 'unpacked', 'GUI'); fonts = [open(os.path.join(d, f), 'rb').read() for f in ('FONT1', 'FONT2')]
    text = ''.join((s or '') + (t or '') for _, s, t in TEXTS.values())
    missing = sorted({ch for ch in text if ch != ' ' and not all(font_has(f, ord(ch)) for f in fonts)}); assert not missing, f'no glyph for {missing}'
    _, langs = parse_trans(open(os.path.join(d, 'TRANS'), 'rb').read())
    for raw, pairs in langs:
        have = {s for s, _ in pairs}; clash = [t[0] for t in TEXTS.values() if t[0] in have]; assert not clash, (lang_code(raw), clash)
        if lang_code(raw) in ('zh_s', 'zh'):
            assert 'Off' in have


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    check_glyphs(); build(sys.argv[1], sys.argv[2])
