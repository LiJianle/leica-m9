#!/usr/bin/env python3
"""Step 128 (the owner, 2026-12-26): 「自拍档选择的时候不要弹窗提示 然后快捷操作这一页 delete 放在 info 下面 c 档和自拍档设置看看能不能成组之类的 看起来是一块设置
不是和 info 平级的」.

MENU -> 快捷操作:
- order: INFO 页布局, DELETE 快调面板, then the four rows of the main switch: C 档, 当前配置存 C 档, 自拍档, 当前配置存自拍档.
- these four are one block: a wider gap above it (10 px, 4 between the others), no gaps inside, a thin line between the rows, a brighter one between C and 自拍档.
  qk_layout calls the new gr_rowp (the first two rows 34 px as before, the block 4 x 32 px from y 108 to 236), the row erase and
  draw slots go through gr_draw, which fills what the rounded cards leave open inside the block and draws the lines.
- leaving the DELETE page selects its row again, now the second one (qn_back).
- choosing in the lists of C 档 / 自拍档 never opens a notice any more (step 118 did when 自拍档 left 原厂自拍 for a profile, and when an empty 个人设定5 / 6
  took the active settings). Only when the active settings could not be written to the card it still says so. The two rows that save keep their notice.
  The box 「按快门直接拍 不倒计时」 and its text are taken out.

    python3 tools/quickgroup128.py mods/m9-plus/mod-menu127.json mods/m9-plus/mod-menu128.json        test: tools/uitest.py --only quick, tools/swproftest.py --only page
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import quick100 as q
import swprof118 as s1
from freespace import free
from infocells import call_target
from menupatch import CARD, ROW, rgb
from pixopts import ROOT, built_image, put
from swprof118 import ID_C, ID_SAVE, ID_SAVET, ID_T, NQ
from xpanel117 import Asm

BASE = 0x20000
STEP_NAME = '第 128 步：快捷操作页 DELETE 移到 INFO 下面，C 档和自拍档四行连成一块；选档位不弹提示'
ERASE_SLOT, DRAW_SLOT, FILLR = 0xfcf74, 0xfcf78, 0x27418    # a row of MENU / SET: card and name; value, which paints the right part of the card anew (not while a list is open); fill(R0 x, R1 y, R2 w, R3 h, R4 colour)
TOP, PITCH, END, FIRST = 108, 32, 236, q.ROW_Y + 2 * q.ROW_H     # the block; FIRST = top of its first row in the old even layout
LINE, MID = rgb('#2a2a2e'), rgb('#4a4a50')
ORDER = (0, 5, 1, 2, 3, 4)                                  # rows of step 118 in the new order
DELETE_ROW = 1
assert TOP + 4 * PITCH == END


def gr_rowp(a, X):                                          # as qk_rowp of step 100: P5 list, P3 row widget, R7 top, R5 value id; page 3: the block from its third row on
    a.label('gr_rowp')
    a.link(0x18)
    a.mov('R2', 'R7'); a.mov('R0', 'R7'); a.add7('R0', q.ROW_H)
    a.li('P0', q.FM_MODE); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 3); a.if_cc('g_1', neg=True)
    a.mov('R1', 'R7'); a.li('R3', -FIRST); a.add('R1', 'R1', 'R3'); a.cmp('R1', '<', 0); a.if_cc('g_1')
    a.lsr('R1', 5); a.shl('R1', 1); a.add7('R2', TOP - FIRST); a.sub('R2', 'R2', 'R1'); a.mov('R0', 'R2'); a.add7('R0', PITCH)      # 34 k >> 5 = k for k < 16
    a.label('g_1')
    a.li('R1', q.ROW_Y); a.cmp('R2', '<', 'R1'); a.if_cc('p_hide'); a.li('R1', q.ROWS_END); a.cmp('R1', '<', 'R0'); a.if_cc('p_hide')
    a.ld32('R1', 'P5', 0x2c); a.st32('SP', 0xc, 'R1'); a.st32('SP', 0x10, 'R0')
    a.mov('R0', 'P3'); a.ld32('R1', 'P5', 0x24); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 8); a.call_p('P2')
    a.li('R1', 0); a.cmp('R5', '==', 0); a.if_cc('p_v')
    a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 8); a.mov('R1', 'R5'); a.call_p('P2'); a.mov('R1', 'R0')
    a.label('p_v')
    a.mov('R0', 'P3'); a.call(0x538e0)
    a.li('R1', 1); a.jump_s('p_set')
    a.label('p_hide'); a.li('R1', 0)
    a.label('p_set'); a.mov('R0', 'P3'); a.ld32('P2', 'P3', 0); a.ld32('P2', 'P2', 0x3c); a.call_p('P2')
    a.unlink(); a.rts()


def gr_draw(a, X):                                          # row erase (first entry), row draw (second one), R0 row: as before, then a row of the block joins its neighbours
    a.push(4, 5); a.link(0xc); a.mov('P5', 'R0'); a.call(X['old_erase']); a.jump_s('e_j')
    a.label('gr_draw'); a.push(4, 5); a.link(0xc); a.mov('P5', 'R0'); a.call(X['old_draw'])
    a.label('e_j')
    a.ld32('R0', 'P5', 0x3c); a.call(X['qn_is']); a.cmp('R3', '==', 3); a.if_cc('e_r', neg=True)
    a.ld32('R5', 'P5', 0x18); a.li('R0', TOP); a.cmp('R5', '<', 'R0'); a.if_cc('e_r')
    a.li('R4', CARD); a.ldb('R1', 'P5', 0x45); a.cmp('R1', '==', 0); a.if_cc('e_c'); a.li('R4', ROW)
    a.label('e_c'); a.cmp('R5', '==', 'R0'); a.if_cc('e_t'); a.call(X['gr_strip'])      # not the first: its upper 4 px
    a.label('e_t')
    a.ld32('R5', 'P5', 0x20); a.li('R0', END); a.cmp('R5', '==', 'R0'); a.if_cc('e_r')      # not the last: its lower 4 px and the line
    a.add7('R5', -4); a.call(X['gr_strip'])
    a.li('R4', LINE); a.li('R0', TOP + 2 * PITCH - 4); a.cmp('R5', '==', 'R0'); a.if_cc('e_l', neg=True); a.li('R4', MID)
    a.label('e_l'); a.ld32('R0', 'P5', 0x14); a.add7('R0', 10); a.mov('R1', 'R5'); a.add7('R1', 3); a.ld32('R2', 'P5', 0x1c); a.sub('R2', 'R2', 'R0'); a.add7('R2', -10); a.li('R3', 1); a.call(FILLR)
    a.label('e_r'); a.li('R0', 0); a.unlink(); a.pop(4, 5); a.rts()


def gr_strip(a, X):                                         # 4 px from y R5, as wide as the card, colour R4 (P5 row)
    a.label('gr_strip')
    a.link(0xc); a.ld32('R0', 'P5', 0x14); a.add7('R0', 2); a.mov('R1', 'R5'); a.ld32('R2', 'P5', 0x1c); a.sub('R2', 'R2', 'R0'); a.add7('R2', -2); a.li('R3', 4); a.call(FILLR); a.unlink(); a.rts()


def cs_disp(a, X, G):                                       # as in step 118 without the notices: R0 obj, R1 id, R2 value
    a.label('cs_disp')
    a.li('R3', ID_C); a.cmp('R1', '==', 'R3'); a.if_cc('p_us'); a.li('R3', ID_T); a.cmp('R1', '==', 'R3'); a.if_far(X['prev_disp'], neg=True)
    a.label('p_us')
    a.push(6); a.link(0x18); a.li('R7', 0); a.li('R0', ID_C); a.cmp('R1', '==', 'R0'); a.if_cc('p_c'); a.li('R7', 1)
    a.label('p_c'); a.mov('R6', 'R2'); a.cmp('R6', '==', 0); a.if_cc('p_r')
    a.li('P0', X['qk_cfg']); a.ld32('R0', 'P0', 0); a.st32('FP', -8, 'R0')
    a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(G['cs_set']); a.mov('R0', 'R7'); a.call(G['cs_sel']); a.cmp('R0', '==', 'R6'); a.if_cc('p_ok')
    a.li('P0', X['qk_cfg']); a.ld32('R0', 'FP', -8); a.st32('P0', 0, 'R0')           # 5 / 6 still empty: the active settings become it
    a.mov('R0', 'R7'); a.call(G['cs_save']); a.li('P0', G['sv_ok']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('p_r', neg=True)
    a.mov('R0', 'R7'); a.mov('R1', 'R7'); a.add7('R1', 2); a.call(G['qn_told']); a.jump_s('p_r')      # not written: say so
    a.label('p_ok'); a.li('P0', X['cs_last']); a.ld32('R0', 'P0', 0); a.call(G['cs_apply'])
    a.label('p_r'); a.li('R0', 0); a.unlink(); a.pop(6); a.rts()


def qn_find(a, X, G):                                       # msgbox_find_def (R1 id): our three notices, else step 14's (R0 = the box, untouched)
    a.label('qn_find')
    for k, d in (('ok0', 'qd_ok0'), ('bad', 'qd_bad'), ('ok1', 'qd_ok1')):
        a.li('R3', c1.index(G[d])); a.li('R2', s1.BOX[k]); a.cmp('R1', '==', 'R2'); a.if_cc('f_r')
    a.jump_l(X['prev_find'])
    a.label('f_r'); a.mov('R0', 'R3'); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    N = lambda s, n: c1.note_addr(m, s, n); size = lambda p: len(p['new']) // 2
    asm = lambda lo, f: (lambda a: (f(a), a.assemble(), a.verify())[1])(Asm(lo))
    calls = lambda lo, k, op: [x for x in range(lo, lo + k, 2) if img[x + 1 - BASE] == op]
    callers = lambda t: [x for x in range(BASE, BASE + len(img) - 4, 2) if img[x + 1 - BASE] in (0xe2, 0xe3) and call_target(img, x) == t]
    # ------------------------------------------------ the pieces of step 118 as they are: made again and compared, so every address is right
    G = {n: N(118, n)[0] for n in ('cs_set', 'cs_sel', 'cs_save', 'cs_apply', 'qn_told', 'qn_note', 's_direct', 's_lab')}
    d = N(89, 'data')[0]; X = dict(cs_last=d, qk_cfg=N(100, 'q_data')[0], qn_is=N(111, 'qn_is')[0])
    lo, p = N(118, 'cs_disp'); X['prev_disp'] = [t for t in (call_target(img, x) for x in calls(lo, size(p), 0xe2)) if not lo <= t < lo + size(p)][0]
    lo, p = N(118, 'qn_find'); X['prev_find'] = [call_target(img, x) for x in calls(lo, size(p), 0xe2)][0]
    lo, p = N(118, 'cs_save'); G['sv_ok'] = lo + size(p) - 4; assert word(G['sv_ok']) == 0
    lo, p = N(118, 'q_defs1'); G['qd_ok0'], G['qd_ok1'] = lo, lo + 44; defs, pd = N(118, 'q_defs2'); G['qd_bad'], G['qd_direct'] = defs, defs + 44
    for k, n in (('ok0', 'qd_ok0'), ('ok1', 'qd_ok1'), ('bad', 'qd_bad'), ('direct', 'qd_direct')): assert word(G[n]) == s1.BOX[k], n
    assert word(G['qd_direct'] + 36) == G['s_direct'] and callers(G['qn_note']) and len(callers(G['s_direct'])) == 0
    old = dict(s1.makers(X)); same = lambda n: asm(N(118, n)[0], lambda a: old[n](a, G)) == at(img, N(118, n)[0], size(N(118, n)[1]))
    assert same('cs_disp') and same('qn_find'), 'step 118 is not as expected'

    def shrink(n, f, note):                                 # a piece of step 118 written anew at its place
        lo, p = N(118, n); k = size(p); c = asm(lo, f); assert len(c) <= k, (n, len(c), k); put(m, lo, at(img, lo, k), c + bytes(k - len(c)), '第 128 步：' + note); print(n, k, '->', len(c))
    shrink('cs_disp', lambda a: cs_disp(a, X, G), '选 C 档 / 自拍档不弹提示，存卡失败才弹'); shrink('qn_find', lambda a: qn_find(a, X, G), '去掉「不倒计时」提示框')
    lo, p = N(118, 's_direct'); m['patches'].remove(p)      # the text and the box: stock code again
    pd['new'], pd['orig'] = pd['new'][:88], pd['orig'][:88]; pd['note'] = pd['note'].replace('q_defs2（88 字节', 'q_defs2（44 字节') + '；第 128 步：只留保存失败的提示框'; assert '（44 ' in pd['note']
    for lang in ('zh_s', 'zh'): del m['text_add'][lang][s1.T_DIRECT]
    # ------------------------------------------------ order of the rows
    lo, p = N(118, 'q_hdr'); rows = [at(img, lo + 16 * k, 16) for k in range(NQ)]; ident = [struct.unpack_from('<I', r, 4)[0] & 0xffff for r in rows]
    assert ident == [q.ID_IC, ID_C, ID_SAVE, ID_T, ID_SAVET, c1.ID_DEL]; put(m, lo, b''.join(rows), b''.join(rows[k] for k in ORDER), '第 128 步：DELETE 在 INFO 下面')
    lo, p = N(111, 'qn_back'); row = lambda v: asm(lo, lambda a: (a.li('R2', v), a.st32('P1', 0x232c, 'R2'))); o = row(NQ - 1); f = [x for x in range(lo, lo + size(p), 2) if at(img, x, len(o)) == o]
    assert len(f) == 1; put(m, f[0], o, row(DELETE_ROW), '第 128 步：DELETE 页退回第 2 行')
    # ------------------------------------------------ the block
    rowp, p = N(100, 'q_rowp'); layout, pl = N(100, 'q_layout'); site, = callers(rowp); assert layout <= site < layout + size(pl); m['patches'].remove(p)
    X['old_erase'], X['old_draw'] = word(ERASE_SLOT), word(DRAW_SLOT)
    with tempfile.TemporaryDirectory() as t: tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); room = [list(r) for r in free(tm, 8)]
    now = built_image(m); W = {}
    X['gr_strip'] = 0x100000
    for name, f in (('gr_strip', gr_strip), ('gr_draw', gr_draw), ('gr_rowp', gr_rowp)):
        n = len(asm(0x100000, lambda a: f(a, dict.fromkeys(X, 0x100000)))); r = min((r for r in room if r[1] - r[0] >= n), key=lambda r: r[1] - r[0], default=None); assert r, (name, n)
        lo = W[name] = X[name] = r[0]; r[0] += n + -n % 4; c = asm(lo, lambda a: f(a, X)); assert len(c) == n and lo % 4 == 0 and at(stock, lo, n) == at(now, lo, n); print(name, hex(lo), n, 'bytes')
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, n).hex(), 'new': c.hex(), 'note': f'第 128 步：{name}（{n} 字节，没人调用的原厂代码，tools/freespace.py）'})
    put(m, site, at(img, site, 4), asm(site, lambda a: a.call(W['gr_rowp'])), '第 128 步：→ gr_rowp')
    a = Asm(W['gr_draw']); gr_draw(a, X); a.assemble(); note = '第 128 步：菜单行画完后经过 gr_draw（快捷操作页的四行连成一块）'
    put(m, ERASE_SLOT, at(img, ERASE_SLOT, 4), struct.pack('<I', W['gr_draw']), note); put(m, DRAW_SLOT, at(img, DRAW_SLOT, 4), struct.pack('<I', a.addr('gr_draw')), note)
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
