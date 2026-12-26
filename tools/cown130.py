#!/usr/bin/env python3
"""Step 130 (the owner, 2026-12-26): 「选择c 档设置的时候 可选择 关 当前配置 个人配置 选择当前配置就直接把当前存为只有 c 档能看到能用的配置 这样设置项也可以从之前的
4 变成 2 更简洁」, 「关闭 / 使用当前配置 / 个人设定」, 「6 个设定有点多 还是原厂的 4 个吧」.

MENU -> 快捷操作 has four rows: INFO 页布局, DELETE 快调面板, and one block of two, C 档 and 自拍档.
- both lists read 关闭 / 使用当前配置 / 个人设定1-4. 使用当前配置 stores the active settings as the set that only this position uses (every time it is chosen) and says
  so in a notice; nothing is stored when the card does not take it, the notice says that too. The rows 当前配置存… are gone, and so are the names 个人设定5 / 6:
  the row says 已存配置, the INFO card, the DELETE panel and SET -> 设定用户个人设定 say C 档 / 自拍档 while such a set is in use.
- the profiles of the camera stay the four of Leica. Where the two sets are kept (\\CMODE.BIN) and how a choice is kept (qk_cfg) does not change:
  what was chosen with an older build stays chosen.

Most pieces of step 118 / 128 / 129 are written anew at their places; two texts and cs_fmt (the value text of the two rows) are new.

    python3 tools/cown130.py mods/m9-plus/mod-menu129.json mods/m9-plus/mod-menu130.json        test: tools/swproftest.py, tools/quickgroup128test.py
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import menu119
import quick100 as q
import quickgroup128 as g8
import swprof118 as s1
from freespace import free
from infocells import STR_DASH, call_target
from menupatch import CARD, ROW
from panel3_129 import inside
from pixopts import ROOT, built_image, put
from swprof118 import ID_C, ID_SAVE, ID_SAVET, ID_T, NQ, OFF, OWN, STRCPY, UI_TR
from xpanel117 import Asm

BASE = 0x20000
MARK = '第 130 步'
STEP_NAME = MARK + '：C 档和自拍档各一行（关闭 / 使用当前配置 / 个人设定 1–4），不再叫个人设定 5 / 6'
TOP = g8.TOP                                                # the block: two rows of 32 px as in step 128 (with 34 px the list of six lines ends below the screen)
T_USE, T_OWN, T_TMR = 'Use current', 'Saved settings', 'Timer'      # English: a list has 112 px for a line, an INFO card less
T_OK0, T_OK1 = 'C mode saved\nUsed when the switch is at C', 'Self-timer saved\nUsed at the self-timer position\nReleases at once, no countdown'
TEXTS = {T_USE: ('使用当前配置', '使用目前設定'), T_TMR: ('自拍档', '自拍檔'), T_OWN: ('已存配置', '已存設定'), T_OK0: ('已存为 C 档\n拨到 C 就用这套设置', '已存為 C 檔\n撥到 C 就用這套設定'),
         T_OK1: ('已存为自拍档\n拨到自拍档就用这套设置\n按快门直接拍 不倒计时', '已存為自拍檔\n撥到自拍檔就用這套設定\n按快門直接拍 不倒計時')}
OLD_TEXTS = (s1.P5, s1.P6, s1.T_SAVET, s1.T_OK0, s1.T_OK1, s1.T_STOCK_C, s1.T_STOCK_T, 'Save as C mode')


def options(X, G, own):                                     # 关闭, 使用当前配置, 1-4 with their names: line 0, 1, choice for 2-5 (cs_fmt)
    rows = [(X['off'], OFF), (G['s_use'], own)] + [(X['names'] + 11 * k, 2 + k) for k in range(4)]
    return b''.join(struct.pack('<5I', t, v, 0, 0x100, 0) for t, v in rows) + bytes(20)


def q_optc(a, X, G): a.label('o_c'); a.data(options(X, G, OWN))
def q_optt(a, X, G): a.label('o_t'); a.data(options(X, G, OWN + 1))


def cs_disp(a, X, G):                                       # R0 obj, R1 id, R2 value
    a.label('cs_disp')
    a.li('R3', ID_C); a.cmp('R1', '==', 'R3'); a.if_cc('p_us'); a.li('R3', ID_T); a.cmp('R1', '==', 'R3'); a.if_far(X['prev_disp'], neg=True)
    a.label('p_us')
    a.push(6); a.link(0xc); a.li('R7', 0); a.li('R0', ID_C); a.cmp('R1', '==', 'R0'); a.if_cc('p_c'); a.li('R7', 1)
    a.label('p_c'); a.mov('R6', 'R2'); a.cmp('R6', '==', 0); a.if_cc('p_r'); a.li('R0', OWN); a.cmp('R6', '<', 'R0'); a.if_cc('p_ch')
    a.mov('R0', 'R7'); a.call(G['cs_save']); a.mov('R0', 'R7'); a.call(G['qn_told']); a.jump_s('p_r')
    a.label('p_ch'); a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(G['cs_set']); a.li('P0', X['cs_last']); a.ld32('R0', 'P0', 0); a.call(G['cs_apply'])
    a.label('p_r'); a.li('R0', 0); a.unlink(); a.pop(6); a.rts()


def cs_get(a, X, G):                                        # R0 obj, R1 id, R2 -> u32 out
    a.label('cs_get')
    a.li('R3', ID_C); a.cmp('R1', '==', 'R3'); a.li('R3', 0); a.if_cc('t_us'); a.li('R3', ID_T); a.cmp('R1', '==', 'R3'); a.li('R3', 1); a.if_far(X['prev_get'], neg=True)
    a.label('t_us'); a.push(7); a.link(0xc); a.mov('R7', 'R2'); a.mov('R0', 'R3'); a.call(G['cs_sel']); a.mov('P2', 'R7'); a.st32('P2', 0, 'R0')
    a.li('R0', 0); a.unlink(); a.pop(7); a.rts()


def cs_fmt(a, X, G):                                        # value text of the two rows (R0 buffer), cs_fmt C 档, cs_fmt1 自拍档: 已存配置, else the line of the list
    a.label('cs_fmt'); a.li('R1', 0); a.jump_s('f_go')
    a.label('cs_fmt1'); a.li('R1', 1)
    a.label('f_go'); a.push(7); a.link(0xc); a.mov('R7', 'R0'); a.mov('R0', 'R1'); a.call(G['cs_sel'])
    a.li('R1', OWN); a.cmp('R0', '<', 'R1'); a.li('R1', G['s_own']); a.if_cc('f_tr', neg=True)
    a.cmp('R0', '==', OFF); a.if_cc('f_ln', neg=True); a.li('R0', 0)
    a.label('f_ln'); a.li('R1', 20); a.mul('R0', 'R1'); a.li('P0', G['o_c']); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ld32('R1', 'P0', 0)
    a.label('f_tr'); a.mov('R0', 'R1'); a.call(UI_TR); a.mov('R1', 'R0'); a.mov('R0', 'R7'); a.call(STRCPY)
    a.li('R0', 0); a.unlink(); a.pop(7); a.rts()


def qn_dash(a, X, G):                                       # value text of a card without a value: R7 item, inside infocells' text routine
    a.label('qn_dash')
    a.li('R1', q.PROFILE); a.cmp('R7', '==', 'R1'); a.if_cc('n_d', neg=True)
    a.li('P0', X['cs_in']); a.ld32('R1', 'P0', 0); a.li('R0', 15); a.and_('R1', 'R1', 'R0'); a.li('R0', OWN); a.cmp('R1', '<', 'R0'); a.if_cc('n_d')
    a.cmp('R1', '==', 'R0'); a.li('R0', X['s_cmode']); a.if_cc('n_t'); a.li('R0', G['s_tmr'])
    a.label('n_t'); a.jump_l(q.IC_TR)
    a.label('n_d'); a.li('R0', STR_DASH); a.rts()


def pf_fmt(a, X, G):                                        # value text of the SET row 设定用户个人设定 (R0 buffer): C 档 / 自拍档 while its own set is in use, else the stock text
    a.label('pf_fmt')
    a.push(7); a.link(0xc); a.mov('R7', 'R0'); a.call(s1.PF_STOCK)
    a.li('P0', s1.c0.SETPTR); a.ld32('P0', 'P0', 0); a.ld32('R1', 'P0', s1.ACTIVE); a.mov('R0', 'R7'); a.cmp('R1', '==', 0); a.if_cc('b_tr', neg=True)
    a.li('P0', X['cs_in']); a.ld32('R1', 'P0', 0); a.li('R2', 15); a.and_('R1', 'R1', 'R2'); a.li('R2', OWN); a.cmp('R1', '<', 'R2'); a.if_cc('b_tr')
    a.li('R0', X['s_cmode']); a.cmp('R1', '==', 'R2'); a.if_cc('b_tr'); a.li('R0', G['s_tmr'])
    a.label('b_tr'); a.call(UI_TR); a.cmp('R0', '==', 'R7'); a.if_cc('b_r'); a.mov('R1', 'R0'); a.mov('R0', 'R7'); a.call(STRCPY)
    a.label('b_r'); a.li('R0', 0); a.unlink(); a.pop(7); a.rts()


def qn_note(a, X, G):                                       # R0 box id: open it 0.1 s later, by the message-box timer
    a.label('qn_note')
    a.link(0x20); a.st32('SP', 0x14, 'R0'); a.li('P2', c1.MAINOBJ); a.ld32('R0', 'P2', 0); a.li('R1', c1.TIMER_OFF); a.add('R0', 'R0', 'R1')
    a.li('R1', 1); a.st32('SP', 0xc, 'R1'); a.li('R1', 0x14); a.st32('SP', 0x10, 'R1'); a.li('R1', 0); a.st32('SP', 0x18, 'R1')
    a.li('R1', 0x4e20); a.li('R2', 10); a.call(c1.TIMER_START); a.unlink(); a.rts()


def gr_draw(a, X, G):                                       # row erase (first entry), row draw (second one), R0 row: as before, then the two rows of the block become one card
    a.push(4, 5); a.link(0xc); a.mov('P5', 'R0'); a.call(X['old_erase']); a.jump_s('e_j')
    a.label('gr_draw'); a.push(4, 5); a.link(0xc); a.mov('P5', 'R0'); a.call(X['old_draw'])
    a.label('e_j')
    a.ld32('R0', 'P5', 0x3c); a.call(X['qn_is']); a.cmp('R3', '==', 3); a.if_cc('e_r', neg=True)
    a.ld32('R5', 'P5', 0x18); a.li('R0', TOP); a.cmp('R5', '<', 'R0'); a.if_cc('e_r')
    a.li('R4', CARD); a.ldb('R1', 'P5', 0x45); a.cmp('R1', '==', 0); a.if_cc('e_c'); a.li('R4', ROW)
    a.label('e_c'); a.cmp('R5', '==', 'R0'); a.if_cc('e_t'); a.call(G['gr_strip']); a.jump_s('e_r')                # the second one: its upper 4 px
    a.label('e_t'); a.ld32('R5', 'P5', 0x20); a.add7('R5', -4); a.call(G['gr_strip'])                                 # the first one: its lower 4 px and the line
    a.li('R4', g8.LINE); a.ld32('R0', 'P5', 0x14); a.add7('R0', 10); a.mov('R1', 'R5'); a.add7('R1', 3); a.ld32('R2', 'P5', 0x1c); a.sub('R2', 'R2', 'R0'); a.add7('R2', -10); a.li('R3', 1); a.call(g8.FILLR)
    a.label('e_r'); a.li('R0', 0); a.unlink(); a.pop(4, 5); a.rts()


def string(name, t):
    f = lambda a, X, G: (a.label(name), a.data(t.encode() + b'\0')); f.__name__ = name; return f


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]; text = lambda x: at(img, x, 90).split(b'\0')[0].decode()
    N = lambda s, n: c1.note_addr(m, s, n); size = lambda p: len(p['new']) // 2

    def asm(lo, f, *x): a = Asm(lo); f(a, *x); b = a.assemble(); a.verify(); return b, {k: a.addr(k) for k in a.labels if not k.startswith('__')}
    jumps = lambda lo, p: [t for t in (call_target(img, x) for x in range(lo, lo + size(p), 2) if img[x + 1 - BASE] == 0xe2) if not lo <= t < lo + size(p)]
    d = N(89, 'data')[0]; X = dict(cs_last=d, cs_in=d + 8, qn_is=N(111, 'qn_is')[0], off=word(q.OFFON), names=word(s1.PF_OPTS + 20)); assert X['cs_in'] == c1.CS_IN and text(X['off']) == 'Off'
    G = {n: N(118, n)[0] for n in ('cs_set', 'cs_sel', 'cs_save', 'cs_apply', 'qn_told', 'qn_note', 's_lab')}; G.update(gr_strip=N(128, 'gr_strip')[0], o_c=N(118, 'q_optc')[0], o_t=N(118, 'q_optt')[0])
    X['prev_disp'], = jumps(*N(118, 'cs_disp')); X['prev_get'], = jumps(*N(118, 'cs_get'))
    hdr = N(118, 'q_hdr')[0]; rows = [struct.unpack_from('<4I', img, hdr - BASE + 16 * k) for k in range(NQ + 2)]; assert [r[1] & 0xffff for r in rows] == [q.ID_IC, c1.ID_DEL, ID_C, ID_SAVE, ID_T, ID_SAVET, 0, q.ID_PANEL]
    X['s_cmode'] = rows[2][0]; assert text(X['s_cmode']) == s1.c0.LABEL and text(G['s_lab']) == s1.T_LAB and (rows[2][2], rows[4][2]) == (G['o_c'], G['o_t'])
    lo, p = N(128, 'gr_draw'); a = [call_target(img, x) for x in range(lo, lo + 24, 2) if img[x + 1 - BASE] == 0xe3]; X['old_erase'], X['old_draw'] = a[:2]; assert word(g8.ERASE_SLOT) == lo
    assert at(img, lo, size(p))[:len(asm(lo, g8.gr_draw, {**X, 'gr_strip': G['gr_strip']})[0])] == asm(lo, g8.gr_draw, {**X, 'gr_strip': G['gr_strip']})[0]
    # ------------------------------------------------ what is not needed any more
    gone = {n: N(s, n) for s, n in ((111, 't_save'), (118, 's_savet'), (118, 's_p5'), (118, 's_p6'), (118, 's_bur'), (118, 's_tim'), (118, 'qn_save'), (118, 'qn_grd'))}
    for lo, p in gone.values(): m['patches'].remove(p)
    for k, lang in enumerate(('zh_s', 'zh')):
        T = m['text_add'][lang]
        for t in OLD_TEXTS: del T[t]
        for t, v in TEXTS.items(): assert t not in T, t; T[t] = v[k]
    # ------------------------------------------------ the new pieces
    with tempfile.TemporaryDirectory() as t: tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); room = [list(r) for r in free(tm, 8)]
    now = built_image(m); NEW = [cs_fmt, string('s_use', T_USE), string('s_own', T_OWN), string('s_tmr', T_TMR)]
    for f in NEW:
        k = len(asm(0x100000, f, X, {**G, 's_own': 0x100000})[0]); r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0]); G[f.__name__] = r[0]; r[0] += k + -k % 4
    for f in NEW:
        lo = G[f.__name__]; c, l = asm(lo, f, X, G); G.update(l); k = len(c); assert lo % 4 == 0 and at(stock, lo, k) == at(now, lo, k); print(f.__name__, hex(lo), k)
        m['patches'].append(dict(file='BF547', addr=hex(lo), orig=at(stock, lo, k).hex(), new=c.hex(), note=f'{MARK}：{f.__name__}（{k} 字节，没人调用的原厂代码，tools/freespace.py）'))

    # ------------------------------------------------ in place
    def anew(s, n, f, note):
        lo, p = N(s, n); k = size(p); c, l = asm(lo, f, X, G); assert len(c) <= k, (n, len(c), k); bad = inside(now, lo, k) - set(l.values()); assert not bad, f'{n}: entered at {[hex(b) for b in bad]}, no label there: {l}'
        put(m, lo, at(now, lo, k), c + bytes(k - len(c)), f'{MARK}：{note}'); print(n, k, '->', len(c)); return l
    anew(118, 'q_optc', q_optc, 'C 档的选项：关闭 / 使用当前配置 / 个人设定 1–4'); anew(118, 'q_optt', q_optt, '自拍档的选项：同上'); anew(118, 'cs_disp', cs_disp, '选「使用当前配置」就存一次并提示'); anew(118, 'cs_get', cs_get, '没有「存」那一行了')
    anew(118, 'qn_dash', qn_dash, 'INFO 卡片写 C 档 / 自拍档'); anew(118, 'pf_fmt', pf_fmt, 'SET 页写 C 档 / 自拍档'); anew(118, 'qn_note', qn_note, '不用再防 SET 连按')
    l = anew(128, 'gr_draw', gr_draw, '两行连成一块'); put(m, g8.DRAW_SLOT, struct.pack('<I', word(g8.DRAW_SLOT)), struct.pack('<I', l['gr_draw']), MARK + '：→ gr_draw') if l['gr_draw'] != word(g8.DRAW_SLOT) else None
    anew(118, 's_ok0', string('s_ok0', T_OK0), '「已存为 C 档」'); anew(118, 's_ok1', string('s_ok1', T_OK1), '「已存为自拍档」')
    R = lambda r, f: struct.pack('<4I', r[0], r[1], r[2], f); new = b''.join(struct.pack('<4I', *r) for r in rows[:2]) + R(rows[2], G['cs_fmt']) + R(rows[4], G['cs_fmt1']) + bytes(48)
    put(m, hdr, at(now, hdr, 112), new, f'{MARK}：4 行（INFO 页布局、DELETE 快调面板、C 档、自拍档）')
    lo, p = N(118, 'qn_key2'); o, w = asm(lo, lambda a: (a.li('P2', ID_SAVE), a.cmp('P1', '==', 'P2')))[0], size(p); f = [x for x in range(lo, lo + w, 2) if at(now, x, len(o)) == o]; assert len(f) == 1 and not {t for t in inside(now, lo, w) if t > f[0]}
    c = asm(f[0], lambda a: a.jump_l(q.OLD[q.SLOT_LKEY]))[0]; k = lo + w - f[0]; put(m, f[0], at(now, f[0], k), c + bytes(k - len(c)), MARK + '：没有「存」那两行了')
    # ------------------------------------------------ nobody calls the places given back
    after = built_image(m); used = {int(p['addr'], 16) for p in m['patches'] if 'addr' in p}
    for n, (lo, p) in gone.items():
        if lo in used: continue
        assert after.find(struct.pack('<I', lo)) < 0 and not [x for x in range(BASE, BASE + len(after) - 4, 2) if after[x + 1 - BASE] in (0xe2, 0xe3) and lo <= call_target(after, x) < lo + size(p) and not lo <= x < lo + size(p) and at(after, x, 4) != at(stock, x, 4)], n
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); menu119.fonts(m, base_mod, out_mod, (TEXTS,), 't130'); json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
