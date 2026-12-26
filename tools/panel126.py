#!/usr/bin/env python3
"""Step 126 (the owner, 2026-12-25): 「delete 快捷操作的当前参数的名字在左上角 用起来不舒服 可以在中间 大一点 两侧的稍微小一点点」, then draft A of
three (work/designs/十字菜单_名字居中_ABC.png) and 「下面的红点应该对应的是 左右切换选项对应的进度」.

The panel of step 117 with
- the name of the present function in the middle at the top, 26 px (17 before, top left); the counter of its options stays at the right
- the functions at the left and right a little smaller: icon 28 px (33), value 15 px (17)
- the dots at the bottom: one per function of the panel, the red one = the present function (before: its options)
- the cross 12 px lower, to make room for the name
Glyphs: tools/panelfont126.py. A name or value with characters that are not in it is written in FONT2 / FONT1.

pd_head + pd_num and pd_side + pd_sval are new (the old places are stock dead code again), pd_dots, pd_val and the table in pd_data are changed in place.

    python3 tools/panel126.py mods/m9-plus/mod-menu125.json mods/m9-plus/mod-menu126.json        test: tools/panel117test.py
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import infocells as ic
import panelfont126 as pf
import quick100 as q
import xpanel117 as xp
from freespace import free
from infocells import call_target
from infopatch import FONT1, FONT2
from menupatch import SUB, WHITE
from pixopts import ROOT, built_image, put
from xpanel117 import Asm, DOTC, GREY1, GREY2, PN_CT, PN_ITEM, PN_NAME, QK_N, RED, dot, utf
from xpanel92 import helpers

BASE = 0x20000
STEP_NAME = '第 126 步：DELETE 面板的功能名居中放大，两侧略小，底部红点表示第几个功能'
CY, NAME_Y, NAME_W, DOT_Y = 133, 20, 190, 226              # middle of the cross / of the name / widest name / the dots
OPT_DY = {-2: (-72, GREY2), -1: (-45, GREY1), 1: (45, GREY1), 2: (70, GREY2)}
ICON_DY, SIDE_DY, SIDE_W = -11, 18, 76
PN_POS, MAXC = 0xc3334, 48                                 # present function (tools/xpanel92.py); most glyphs of one text
SHORT = {'DNG & JPG fine': 'DNG+fine', 'DNG & JPG basic': 'DNG+bas.'}        # as ic_val writes them
BUF = (3 * MAXC + 1 + 3) & ~3


def pieces(X, G):
    P = {}

    def piece(f): P[f.__name__] = f; return f

    @piece
    def pd_set(a):                                    # the two alphabets: ASCII base, strips, list, base, strips
        a.label('pd_big'); a.data(struct.pack('<5I', *pf.BIG[:2], G['pd_han'], *pf.BIG[3:]))
        a.label('pd_sml'); a.data(struct.pack('<5I', *pf.SMALL[:2], G['pd_zh'], *pf.SMALL[3:]))

    @piece
    def pd_han(a): a.label('pd_han'); a.data(struct.pack(f'<{len(pf.HAN) + 1}H', *map(ord, pf.HAN), 0))

    @piece
    def pd_map(a):                                    # pd_map(R0 text, R1 dst, R2 alphabet) -> R0 1, P1 at the end of dst; 0: a character is missing or it is too long
        a.label('pd_map')
        a.push(4, 5); a.link(0xc); a.mov('P0', 'R0'); a.mov('P1', 'R1'); a.mov('P5', 'R2'); a.li('R7', MAXC)
        a.label('mp_l'); a.ldb('R0', 'P0', 0); a.add7('P0', 1); a.cmp('R0', '==', 0); a.if_cc('mp_e')
        a.li('R1', 0x80); a.cmp('R0', '<u', 'R1'); a.if_cc('mp_a')
        a.li('R1', 0xc2); a.cmp('R0', '==', 'R1'); a.if_cc('mp_z', neg=True)                      # plus-minus C2 B1
        a.ldb('R0', 'P0', 0); a.add7('P0', 1); a.li('R1', 0xb1); a.cmp('R0', '==', 'R1'); a.if_cc('mp_n', neg=True); a.li('R0', 0x7f)
        a.label('mp_a'); a.add7('R0', -0x20); a.cmp('R0', '<', 0); a.if_cc('mp_n')
        a.ld32('R4', 'P5', 4); a.mul('R0', 'R4'); a.ld32('R1', 'P5', 0); a.add('R0', 'R0', 'R1'); a.jump_s('mp_p')
        a.label('mp_z'); a.li('R1', 0xe0); a.cmp('R0', '<u', 'R1'); a.if_cc('mp_n')
        a.shl('R0', 28); a.lsr('R0', 16); a.ldb('R1', 'P0', 0); a.shl('R1', 26); a.lsr('R1', 20); a.add('R0', 'R0', 'R1')
        a.ldb('R1', 'P0', 1); a.shl('R1', 26); a.lsr('R1', 26); a.add('R0', 'R0', 'R1'); a.add7('P0', 2)
        a.ld32('P2', 'P5', 8); a.ld32('R2', 'P5', 0xc); a.ld32('R4', 'P5', 0x10)
        a.label('mp_s'); a.ldw('R1', 'P2', 0); a.cmp('R1', '==', 0); a.if_cc('mp_n'); a.cmp('R1', '==', 'R0'); a.if_cc('mp_h')
        a.add7('P2', 2); a.add('R2', 'R2', 'R4'); a.jump_s('mp_s')
        a.label('mp_h'); a.mov('R0', 'R2')
        a.label('mp_p'); a.sub('R7', 'R7', 'R4'); a.cmp('R7', '<', 0); a.if_cc('mp_n')
        a.label('mp_q'); a.call(G['pd_put']); a.add7('R0', 1); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('mp_q', neg=True); a.jump_s('mp_l')
        a.label('mp_e'); a.stb('P1', 0, 'R0'); a.li('R0', 1); a.jump_s('mp_r')
        a.label('mp_n'); a.li('R0', 0)
        a.label('mp_r'); a.unlink(); a.pop(4, 5); a.rts()

    @piece
    def pd_head(a):                                   # pd_head(R0 item): its name in the middle, "4/10" at the right
        a.label('pd_head')
        a.push(4, None); a.link(BUF + 0xc)
        a.call(PN_NAME); a.mov('R6', 'R0'); a.li('R5', -BUF); a.mov('R1', 'FP'); a.add('R5', 'R5', 'R1')
        a.mov('R1', 'R5'); a.li('R2', G['pd_big']); a.call(G['pd_map']); a.cmp('R0', '==', 0); a.if_cc('hd_p')
        a.mov('R0', 'R5'); a.li('R1', FONT1); a.call(X['tw']); a.li('R1', NAME_W); a.cmp('R0', '<=', 'R1'); a.if_cc('hd_p', neg=True)
        a.lsr('R0', 1); a.li('R1', 160); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'R5'); a.li('R2', NAME_Y - pf.BMID); a.li('R3', FONT1); a.li('R4', WHITE); a.call(X['text']); a.jump_s('hd_n')
        a.label('hd_p'); a.mov('R0', 'R6'); a.li('R1', 160); a.li('R2', NAME_Y - 13); a.li('R3', FONT2); a.li('P0', NAME_W); a.li('R4', WHITE); a.call(PN_CT)
        a.label('hd_n'); a.call(G['pd_num']); a.unlink(); a.pop(4, None); a.rts()

    @piece
    def pd_num(a):                                    # "4/10": the present option
        a.label('pd_num')
        a.push(4, None); a.link(0x18 + 0x14)
        a.li('P0', G['pd_cur']); a.ld32('R2', 'P0', 4); a.cmp('R2', '<', 0); a.if_cc('hd_r'); a.add7('R2', 1)
        a.ld32('R0', 'P0', 8); a.st32('SP', 0xc, 'R0'); a.mov('R7', 'FP'); a.add7('R7', -0x18); a.mov('R0', 'R7'); a.li('R1', xp.FMT_IN); a.call(ic.SPRINTF)
        a.mov('R0', 'R7'); a.li('R1', FONT1); a.call(X['tw']); a.li('R1', xp.NUM_R); a.sub('R1', 'R1', 'R0')
        a.mov('R0', 'R7'); a.li('R2', xp.NUM_PEN); a.li('R3', FONT1); a.li('R4', GREY2); a.call(X['text'])
        a.label('hd_r'); a.unlink(); a.pop(4, None); a.rts()

    @piece
    def pd_side(a):                                   # pd_side(R0 -1 / +1): the neighbour's icon and present value
        a.label('pd_side')
        a.push(5); a.link(0x10)
        a.li('R5', xp.SIDE_DX); a.mul('R5', 'R0'); a.li('R1', 160); a.add('R5', 'R5', 'R1')
        a.call(PN_ITEM); a.mov('R6', 'R0')
        a.shl('R0', 16); a.li('R1', utf(dot.ICON)); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0')
        a.mov('R0', 'FP'); a.add7('R0', -4); a.mov('R1', 'R5'); a.add7('R1', -20); a.li('R2', CY + ICON_DY - dot.MID); a.li('R3', FONT1); a.li('R4', SUB); a.call(X['text'])
        a.mov('R0', 'R6'); a.mov('R1', 'R5'); a.call(G['pd_sval']); a.unlink(); a.pop(5); a.rts()

    @piece
    def pd_sval(a):                                   # pd_sval(R0 item, R1 middle): its present value, small
        a.label('pd_sval')
        a.push(4, None); a.link(0x28 + BUF + 0xc); a.mov('R6', 'R0'); a.mov('R5', 'R1')
        a.mov('R1', 'FP'); a.add7('R1', -0x28); a.call(G['pd_short']); a.mov('R7', 'R0'); a.li('R4', WHITE)       # pd_short reads the item in R6
        a.li('R6', -(0x28 + BUF)); a.mov('R1', 'FP'); a.add('R6', 'R6', 'R1'); a.mov('R1', 'R6'); a.li('R2', G['pd_sml']); a.call(G['pd_map']); a.cmp('R0', '==', 0); a.if_cc('sd_p')
        a.label('sd_l'); a.mov('R0', 'P1'); a.st32('FP', -4, 'R0'); a.mov('R0', 'R6'); a.li('R1', FONT1); a.call(X['tw']); a.li('R1', SIDE_W); a.cmp('R0', '<=', 'R1'); a.if_cc('sd_d')
        a.ld32('P1', 'FP', -4); a.add7('P1', -3); a.li('R0', 0); a.stb('P1', 0, 'R0'); a.jump_s('sd_l')                              # too wide: without its last character
        a.label('sd_d'); a.lsr('R0', 1); a.sub('R1', 'R5', 'R0'); a.mov('R0', 'R6'); a.li('R2', CY + SIDE_DY - pf.SMID); a.li('R3', FONT1); a.call(X['text']); a.jump_s('sd_r')
        a.label('sd_p'); a.mov('R0', 'R7'); a.mov('R1', 'R5'); a.li('R2', CY + SIDE_DY - 14); a.li('R3', FONT1); a.li('P0', SIDE_W); a.call(PN_CT)
        a.label('sd_r'); a.unlink(); a.pop(4, None); a.rts()

    @piece
    def pd_dots(a):                                   # one dot per function of the panel, the present one red
        a.label('pd_dots')
        a.push(4, 5); a.link(0x14)
        a.li('P5', QK_N); a.ld32('R6', 'P5', 0); a.add7('R6', -1); a.cmp('R6', '<=', 0); a.if_cc('dt_r'); a.li('P5', PN_POS)         # R6 = functions - 1
        a.li('R5', xp.STEP); a.mul('R5', 'R6'); a.li('R0', xp.SPAN); a.cmp('R5', '<', 'R0'); a.if_cc('dt_s'); a.mov('R5', 'R0')
        a.label('dt_s'); a.li('R7', 0)
        a.label('dt_l'); a.li('R4', DOTC); a.li('R1', utf(dot.DOT)); a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 'R7'); a.if_cc('dt_n', neg=True)
        a.li('R4', RED); a.li('R1', utf(dot.DOT + 1))
        a.label('dt_n'); a.st32('FP', -4, 'R1')
        a.mov('R0', 'R5'); a.mul('R0', 'R7'); a.mov('R1', 'R6'); a.call(ic.UDIV)
        a.mov('R1', 'R5'); a.lsr('R1', 1); a.sub('R1', 'R0', 'R1'); a.li('R0', 160 - 4); a.add('R1', 'R1', 'R0')
        a.mov('R0', 'FP'); a.add7('R0', -4); a.li('R2', DOT_Y - dot.MID); a.li('R3', FONT1); a.call(X['text'])
        a.add7('R7', 1); a.cmp('R7', '<=', 'R6'); a.if_cc('dt_l')
        a.label('dt_r'); a.unlink(); a.pop(4, 5); a.rts()
    return P


def texts(m, img):
    """names of the twelve functions in every language: English and Chinese are in the large glyphs and narrow enough; values: the Chinese ones fit beside the cross"""
    from m9fw import lang_code, parse_trans
    T = {lang_code(r): dict(p) for r, p in parse_trans(open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'TRANS'), 'rb').read())[1]}; G = pf.build()
    w = lambda t, S: sum(G[ord(c)][0] for c in pf.convert(t, S)); s = lambda x: bytes(img[x - BASE:img.index(b'\0', x - BASE)]).decode(); big = small = 0
    word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    for k in q.ORDER:
        t = s(word(q.ITEMS + 16 * k)); assert t in pf.NAMES, t
        for lang in ('', 'zh_s', 'zh'):
            v = m['text_add'].get(lang, {}).get(t) or T.get(lang, {}).get(t) or t; assert v in pf.NAMES and w(v, pf.BIG) < NAME_W, (lang, v, pf.convert(v, pf.BIG) and w(v, pf.BIG)); big = max(big, w(v, pf.BIG))
        x = word(q.ITEMS + 16 * k + 8)
        while BASE <= x < BASE + len(img) and word(x):
            for lang in ('zh_s', 'zh'):
                t = SHORT.get(s(word(x)), s(word(x))); v = m['text_add'][lang].get(t) or T[lang].get(t) or t
                if v not in ('p1', 'p2', 'p3', 'p4'): assert pf.convert(v, pf.SMALL) and w(v, pf.SMALL) <= SIDE_W, (lang, v); small = max(small, w(v, pf.SMALL))
            x += 20
    print('widest name', big, 'px, widest value at the sides', small, 'px')


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); size = lambda p: len(p['new']) // 2
    X = helpers(img, stock); X['text'] = ic.helpers(stock)[0]['text']
    N = {n: c1.note_addr(m, 117, n) for n, _ in xp.makers(X)}; G = {n: a for n, (a, _) in N.items()}
    G.update(pd_cur=G['pd_data'], pd_tab=G['pd_data'] + 12, pd_short=c1.note_addr(m, 119, 'pd_short')[0]); old = dict(G); M = dict(xp.makers(X))
    texts(m, img); mark = '第 126 步'
    for n, mk in M.items():                                                   # step 117's pieces are the ones we know (119 changed one CALL in pd_side)
        b = mk(G[n], G).assemble(); assert len(b) == size(N[n][1]) and (b == at(img, G[n], len(b)) or n == 'pd_side'), n
    assert [call_target(img, x) for x in range(G['pd_side'], G['pd_side'] + size(N['pd_side'][1]), 2) if img[x + 1 - BASE] == 0xe3].count(G['pd_short']) == 1
    # ------------------------------------------------ the new and the longer pieces
    for n in ('pd_head', 'pd_side'):
        a, p = N[n]; b = struct.pack('<I', a); assert bytes(img).find(b) < 0, n; m['patches'].remove(p)
        c = [x for x in range(BASE, BASE + len(img) - 4, 2) if img[x + 1 - BASE] in (0xe2, 0xe3) and call_target(img, x) == a]; assert c and all(G['pd_draw'] <= x < G['pd_draw'] + 76 or xp.HOOK + 6 <= x < xp.HOOK_END for x in c), (n, [hex(x) for x in c])       # HOOK + 6 ..: the card of step 92, jumped over
    with tempfile.NamedTemporaryFile('w', suffix='.json', dir=os.path.dirname(os.path.abspath(base_mod))) as t: json.dump(m, t); t.flush(); room = [list(r) for r in free(t.name, 32)]
    img = built_image(m); new = ('pd_set', 'pd_han', 'pd_map', 'pd_head', 'pd_num', 'pd_side', 'pd_sval'); D = {**G, **dict.fromkeys((*new, 'pd_big', 'pd_sml'), 0x100000)}
    where = {}

    def code(n, lo, G): a = Asm(lo); pieces(X, G)[n](a); return a
    for n, k in sorted(((n, len(code(n, 0x100000, D).assemble())) for n in new), key=lambda t: -t[1]):
        r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0], default=None); assert r, (n, k, room[:3]); where[n] = r[0]; r[0] += k + -k % 4
    G.update(where); G.update(pd_big=where['pd_set'], pd_sml=where['pd_set'] + 20)
    for n in new:
        a = code(n, where[n], G); b = a.assemble(); a.verify(); assert at(img, where[n], len(b)) == at(stock, where[n], len(b))
        m['patches'].append(dict(file='BF547', addr=hex(where[n]), orig=at(stock, where[n], len(b)).hex(), new=b.hex(), note=f'{mark}：{n}（{len(b)} 字节，没人调用的原厂代码，tools/freespace.py）'))
    # ------------------------------------------------ in place
    b = M['pd_draw'](G['pd_draw'], G).assemble(); o = M['pd_draw'](old['pd_draw'], old).assemble(); put(m, G['pd_draw'], o, b, mark + '：画新的 pd_head、pd_side')
    a = code('pd_dots', G['pd_dots'], G); b = a.assemble(); a.verify(); o = at(img, G['pd_dots'], size(N['pd_dots'][1])); assert len(b) <= len(o), (len(b), len(o)); put(m, G['pd_dots'], o, b + bytes(len(o) - len(b)), mark + '：一个点是一个功能')
    o = at(img, G['pd_tab'], 40); put(m, G['pd_tab'], o, b''.join(struct.pack('<2I', *((CY + OPT_DY[k][0] - 14, OPT_DY[k][1]) if k else (0, 0))) for k in range(-2, 3)), mark + '：上下数值的位置')
    o = M['pd_val'](G['pd_val'], G).assemble(); xp.CY = CY
    try: a = M['pd_val'](G['pd_val'], G); b = a.assemble(); a.verify()
    finally: xp.CY = 121
    put(m, G['pd_val'], o, b, mark + '：当前值下移 12')
    f = pf.add(open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), m['replace']['GUI/FONT1']), 'rb').read())
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), 'FONT1-t126'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t126'
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(', '.join(f'{n}@{where[n]:#x}' for n in new), '; pd_dots', len(b))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
