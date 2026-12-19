#!/usr/bin/env python3
"""Step 84: right key opens, and the SET page's 曝光补偿 is set without SET (the owner, 2026-12-19).

- 「set 页里选项到曝光补偿的时候不用按确定直接出现那个标尺 左右按就调节 上下就继续跳到其他选项 曝光补偿左右按过之后就自动保存好」
  SET page, 曝光补偿 row selected (popup closed): the row shows step 67's scale at once; left / right move the value
  one step (-3 .. +3, stops at the ends) and store it right away, through the same call as SET in the popup
  (optsel_set_index(popup, index, commit 1, post 1) -> uiroot vt+0x0c); SET on this row does nothing; up / down /
  wheel move to the other rows as before. Disabled row: as before.
- 「有次级菜单的按右键可以进入或者调出来 比如画质设置」
  MENU (also its pages) and SET page, popup closed: right on a row that opens something = SET (pages 胶片模拟 /
  画质设置, INFO 页布局, 固件, every option list). Not on action rows (复位, 传感器清洁: entry byte +0x10), disabled
  rows (entry +8 == 2), and not on 格式化 SD 卡 (id 0x1021), so right never starts those.
  With a popup open, keys go on as before (row popups: left / right pick; panels: as stock).

Two hooks, both in dead stock code (tools/deadcode.py; unchanged by all earlier steps):
- list on_key slot 0xfcfc4 -> rk_key (0xd6380..0xd6468) + its 曝光补偿 part ev_key (0x6b860..0x6b928), ending in
  the old handler (step 45's fp_key);
- row draw slot 0xfcf78 -> ev_row (0xb30c0..0xb3188): the old row draw, then, for the selected SET 曝光补偿 row with
  its popup closed, the popup's own draw (slot 0xfd050: steps 7 / 67 draw the whole row with the scale), the same
  picture as with the popup open.

    python3 tools/setkeys84.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from filmfx import FAsm
from menupatch import UIROOT, MENU_OFF, SET_OFF, IS_VISIBLE
from pixopts import ROOT, built_image, put

BASE = 0x20000
KEY_SLOT, ROW_SLOT, POP_SLOT = 0xfcfc4, 0xfcf78, 0xfd050
KEY_OLD, ROW_OLD = 0xd2064, 0xa5ba0          # step 45's fp_key, the row draw of the steps before
REG_K, REG_E, REG_R = (0xd6380, 0xd6468), (0x6b860, 0x6b928), (0xb30c0, 0xb3188)
SET_INDEX = 0x54bc8                           # optsel_set_index(R0 popup, R1 index, R2 commit, [SP+0xc] post)
ID_EV, ID_FORMAT = 0x4001, 0x1021
STEP_NAME = '第 84 步：SET 页曝光补偿选中就显示标尺、左右直接调并保存；MENU / SET 右键进入子页或打开选项'


def key_code(a):
    # rk_key(R0 list, R1 key) -> 0 used, else the old handler's result
    a.label('rk_key')
    a.push(4, 3); a.link(0x10)
    a.mov('P5', 'R0'); a.mov('R7', 'R1'); a.zb('R5', 'R7')
    a.li('P0', UIROOT); a.ld32('R6', 'P0', 0)
    a.li('R4', 0); a.li('R2', MENU_OFF); a.add('R2', 'R2', 'R6'); a.cmp('R0', '==', 'R2'); a.if_cc('rk_list')
    a.li('R4', 1); a.li('R2', SET_OFF); a.add('R2', 'R2', 'R6'); a.cmp('R0', '==', 'R2'); a.if_far('rk_old', neg=True)
    a.label('rk_list')
    a.ld32('R0', 'P5', 0x2328); a.cmp('R0', '==', 0); a.if_far('rk_old')
    a.ld32('P1', 'P5', 0x232c); a.idx('P1', 'P5', 'P1', 2); a.ld32('P4', 'P1', 0x2260); a.cmp('P4', '==', 0); a.if_far('rk_old')
    a.ld32('R0', 'P4', 0x18); a.cmp('R0', '==', 0); a.if_far('rk_old')
    a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.mov('P3', 'R0')
    a.call(IS_VISIBLE); a.zb('R0', 'R0'); a.cmp('R0', '==', 0); a.if_far('rk_old', neg=True)          # a popup is open
    a.ld32('R0', 'P4', 8); a.cmp('R0', '==', 2); a.if_far('rk_old')                                   # disabled row
    a.cmp('R4', '==', 0); a.if_cc('rk_r')
    a.ld32('R0', 'P4', 4); a.li('R1', ID_EV); a.cmp('R0', '==', 'R1'); a.if_cc('rk_r', neg=True)
    a.jump_l(REG_E[0])                                                                               # SET page, 曝光补偿: ev_key
    a.label('rk_done')
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()
    # right = SET on a row that opens something
    a.label('rk_r')
    a.li('R0', ord('r')); a.cmp('R5', '==', 'R0'); a.if_cc('rk_old', neg=True)
    a.ld32('R0', 'P4', 4); a.li('R1', ID_FORMAT); a.cmp('R0', '==', 'R1'); a.if_cc('rk_old')
    a.ldb('R0', 'P4', 0x10); a.cmp('R0', '==', 0); a.if_cc('rk_old', neg=True)                       # action row
    a.add7('R7', 1)                                                                                  # 'r' + 1 = 's'
    a.label('rk_old')
    a.mov('R0', 'P5'); a.mov('R1', 'R7'); a.unlink(); a.pop(4, 3); a.jump_l(KEY_OLD)


def ev_code(a, K):
    # ev_key: rk_key's frame and registers (P3 popup, P4 entry, R5 key byte, R7 key); ends in rk_done / rk_old
    a.label('ev_key')
    # SET page, 曝光补偿
    a.li('R0', ord('s')); a.cmp('R5', '==', 'R0'); a.if_far(K['rk_done'])
    a.li('R1', -1); a.li('R0', ord('l')); a.cmp('R5', '==', 'R0'); a.if_cc('rk_ev')
    a.li('R1', 1); a.li('R0', ord('r')); a.cmp('R5', '==', 'R0'); a.if_far(K['rk_old'], neg=True)
    a.label('rk_ev')
    a.ld32('R0', 'P3', 0x50); a.add('R1', 'R1', 'R0'); a.ld32('R2', 'P3', 0x4c); a.cmp('R1', '<u', 'R2'); a.if_far(K['rk_done'], neg=True)
    a.li('R0', 1); a.st32('SP', 0xc, 'R0'); a.mov('R0', 'P3'); a.li('R2', 1); a.call(SET_INDEX)
    a.ld32('R0', 'P4', 0x18); a.mov('P0', 'R0'); a.ld32('P2', 'P0', 0); a.ld32('P2', 'P2', 0x34); a.li('R1', 1); a.call_p('P2')   # repaint the row
    a.jump_l(K['rk_done'])


def row_code(a):
    # ev_row(R0 row): the old draw, then the scale for the selected SET 曝光补偿 row with its popup closed
    a.label('ev_row')
    a.push(4, 3); a.link(0xc)
    a.mov('P5', 'R0'); a.call(ROW_OLD); a.mov('R7', 'R0')
    a.ld32('P4', 'P5', 0x48); a.cmp('P4', '==', 0); a.if_cc('er_r')
    a.ld32('R0', 'P4', 4); a.li('R1', ID_EV); a.cmp('R0', '==', 'R1'); a.if_cc('er_r', neg=True)
    a.ld32('R0', 'P4', 8); a.cmp('R0', '==', 2); a.if_cc('er_r')
    a.ldb('R0', 'P5', 0x45); a.cmp('R0', '==', 0); a.if_cc('er_r')
    a.li('P0', UIROOT); a.ld32('R1', 'P0', 0); a.li('R2', SET_OFF); a.add('R1', 'R1', 'R2'); a.ld32('R0', 'P5', 0x3c); a.cmp('R0', '==', 'R1'); a.if_cc('er_r', neg=True)
    a.mov('R0', 'P5'); a.li('R1', 0x50); a.add('R6', 'R0', 'R1'); a.mov('R0', 'R6'); a.call(IS_VISIBLE); a.zb('R0', 'R0'); a.cmp('R0', '==', 0); a.if_cc('er_r', neg=True)
    a.li('P2', POP_SLOT); a.ld32('P2', 'P2', 0); a.mov('R0', 'R6'); a.call_p('P2')
    a.label('er_r')
    a.mov('R0', 'R7'); a.unlink(); a.pop(4, 3); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); w = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    assert w(KEY_SLOT) == KEY_OLD and w(ROW_SLOT) == ROW_OLD, (hex(w(KEY_SLOT)), hex(w(ROW_SLOT)))
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    k = FAsm(REG_K[0]); key_code(k); k.assemble(); K = {n: k.addr(n) for n in ('rk_done', 'rk_old')}
    for f, (lo, hi), what in ((key_code, REG_K, 'rk_key'), (lambda a: ev_code(a, K), REG_E, 'ev_key'), (row_code, REG_R, 'ev_row')):
        a = FAsm(lo); f(a); c = a.assemble(); a.verify()
        assert lo + len(c) <= hi and at(img, lo, hi - lo) == at(stock, lo, hi - lo) and all(q <= lo or p >= hi for p, q in spans), hex(lo)
        assert not any(lo <= struct.unpack_from('<I', img, i)[0] < hi for i in range(0, len(img) - 4, 2)), hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(),
                             'note': f'第 84 步：{what}（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}，tools/deadcode.py）'})
        print(what, hex(lo), len(c), 'of', hi - lo)
    put(m, KEY_SLOT, struct.pack('<I', KEY_OLD), struct.pack('<I', REG_K[0]), '第 84 步：菜单列表按键先经过 rk_key（右键进入 / 打开，SET 页曝光补偿左右直接调）')
    put(m, ROW_SLOT, struct.pack('<I', ROW_OLD), struct.pack('<I', REG_R[0]), '第 84 步：菜单行绘制先经过 ev_row（SET 页曝光补偿选中就画刻度尺）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
