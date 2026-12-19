#!/usr/bin/env python3
"""Step 86d: the profile name page (MENU > 保存用户个人设定 > 保存为 n) in our look, design 方案 B (the owner, 2026-12-19:
「保存个人设定 修改名称的页面没有用我们的 ui」, picked 「用方案 B」; mock-up docs/profile-name-designs.png).

Stock: profile-name dialog (vtable 0xfcd88, init 0x51af8): grey screen (messagebox_draw 0x4d5b0 through 0x51a68), black header bar,
ten character spinners (+0x48c + k * 0xdc, framed-text class: draw slot 0xfd008), the current one black with a red frame
(profname_focus_spinner 0x517b0 sets its frame colour [+0xb0] to 0xff00).
New:
- page black; one card behind the ten characters; two lines of help at the bottom (keys as they work there: up / down and the wheel
  change the character, left / right move, SET saves, MENU goes back without saving)
- header: step 4's header card ("保存用户个人设定 › 个人设定名称"): hb_ours also says yes for this dialog
- characters: large font (FONT2), white; the current one on a lighter rounded card with a red underline and a red triangle above
  and below the card (up / down change it)
Only drawing changes; keys, the character set and saving stay stock.

    python3 tools/pnstyle86.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import menupatch as mp
from filmfx import FAsm
from infocells import RAsm, call_target, helpers
from pixopts import ROOT, built_image, put

BASE = 0x20000
VT_PN, SLOT_DRAW, STOCK_DRAW, SLOT_FL = 0xfcd88, 0xfcda0, 0x51a68, 0xfd008
SP0, SP_STEP, N = 0x48c, 0xdc, 10
HALF_H, COL = 24, 12                       # card: centre +- 24 px; a character column: centre +- 12 px
REGS = [(0xc0140, 0xc0200), (0xbf7b0, 0xbf86c), (0x69a28, 0x69ae4), (0x37eb8, 0x37f74), (0x6dcf0, 0x6dda8)]
HINT1, HINT2 = 'Up/down, wheel: letter   L/R: move', 'SET: save   MENU: cancel'
TEXT = {'zh_s': {HINT1: '上下键或滚轮 换字符  左右键 移动', HINT2: 'SET 保存  MENU 取消'},
        'zh': {HINT1: '上下鍵或滾輪 換字符  左右鍵 移動', HINT2: 'SET 儲存  MENU 取消'}}
STEP_NAME = '第 86 步：保存个人设定的改名页改成我们的样式（方案 B：一张大卡片，当前字符上下红三角）'


def card_y(a, dlg, reg):
    """reg = vertical centre of the characters (from spinner 0 of dialog register dlg)"""
    a.li('P0', SP0); a.add('P0', 'P0', dlg)
    a.ld32(reg, 'P0', 0x18); a.ld32('R0', 'P0', 0x20); a.add(reg, reg, 'R0'); a.lsr(reg, 1)


def ch_draw(a, X):
    # ================================================================ page (slot 0xfcda0)
    a.label('pn_draw')
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0')
    a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c); a.ld32('R0', 'P5', 0x20); a.st32('FP', -4, 'R0')
    a.li('R4', mp.BLACK)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.sub('R2', 'R7', 'R5'); a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6'); a.call(X['fillr'])
    card_y(a, 'P5', 'R6')
    a.li('P0', SP0); a.add('P0', 'P0', 'P5'); a.ld32('R0', 'P0', 0x14); a.add7('R0', -14); a.st32('FP', -8, 'R0')
    a.li('P0', SP0 + (N - 1) * SP_STEP); a.add('P0', 'P0', 'P5'); a.ld32('R2', 'P0', 0x1c); a.add7('R2', 14); a.ld32('R0', 'FP', -8); a.sub('R2', 'R2', 'R0')
    a.mov('R1', 'R6'); a.add7('R1', -HALF_H); a.li('R3', 2 * HALF_H); a.li('R4', mp.CARD); a.li('P0', X['rt6']); a.call(X['rr'])
    a.li('P2', 0x3c4); a.add('P2', 'P2', 'P5')                               # the stock caption label (empty): black on black
    a.li('R0', mp.BLACK); a.st32('P2', 0xb8, 'R0'); a.st32('P2', 0xb0, 'R0'); a.li('R0', mp.SUB); a.st32('P2', 0xac, 'R0')
    a.jump_l('pn_hint')


def ch_hint(a, X):
    # P5 dialog, R5 / R7 its x0 / x1, FP-4 its y1
    a.label('pn_hint')
    for lab, dy in (('s_h1', -62), ('s_h2', -36)):
        a.la('R0', lab); a.call(mp.UI_TR)
        a.li('R4', mp.SUB); a.mov('R1', 'R5'); a.ld32('R2', 'FP', -4); a.add7('R2', dy); a.mov('R3', 'R2'); a.add7('R3', 24); a.mov('P2', 'R7')
        a.li('P0', mp.FONT1); a.li('P1', 0xf); a.call(X['vtx'])
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()
    # ------------------------------------------------ pn_any(R0 parent of a header): this page, else what hb_ours asked before
    a.label('pn_any')
    a.mov('P2', 'R0'); a.cmp('P2', '==', 0); a.if_cc('pa_old')
    a.ld32('R1', 'P2', 0); a.li('R2', VT_PN); a.cmp('R1', '==', 'R2'); a.if_cc('pa_old', neg=True)
    a.li('R0', 1); a.rts()
    a.label('pa_old'); a.jump_l(X['old_any'])
    a.align(2)
    a.label('s_h1'); a.data(HINT1.encode() + b'\0')
    a.label('s_h2'); a.data(HINT2.encode() + b'\0')


def ch_char(a, X):
    # ================================================================ character (in front of the framed-text draw, slot 0xfd008)
    a.label('pn_opt')
    a.mov('P2', 'R0'); a.ld32('P1', 'P2', 0x3c); a.cmp('P1', '==', 0); a.if_far('pn_old')
    a.ld32('R1', 'P1', 0); a.li('R2', VT_PN); a.cmp('R1', '==', 'R2'); a.if_far('pn_old', neg=True)
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0'); a.mov('P4', 'P1')
    a.ld32('R7', 'P5', 0x14); a.ld32('R0', 'P5', 0x1c); a.add('R7', 'R7', 'R0'); a.lsr('R7', 1)   # R7 = column centre x
    card_y(a, 'P4', 'R6')                                                                      # R6 = centre y
    a.mov('R5', 'R7'); a.add7('R5', -COL)                                                      # R5 = column x0
    a.li('R4', mp.CARD)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.add7('R1', -HALF_H); a.li('R2', 2 * COL); a.li('R3', 2 * HALF_H); a.call(X['fillr'])
    a.li('R4', mp.BLACK)                                                                       # where the triangles of an earlier current go
    for dy in (-HALF_H - 10, HALF_H + 1):
        a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.add7('R1', dy); a.li('R2', 2 * COL); a.li('R3', 9); a.call(X['fillr'])
    a.ld32('R0', 'P5', 0xb0); a.li('R1', mp.RED_STOCK); a.cmp('R0', '==', 'R1'); a.if_far('pn_text', neg=True)
    a.li('R4', mp.ROW)
    a.mov('R0', 'R5'); a.add7('R0', 1); a.mov('R1', 'R6'); a.add7('R1', -HALF_H + 4); a.li('R2', 2 * COL - 2); a.li('R3', 2 * HALF_H - 8)
    a.li('P0', X['rt4']); a.call(X['rr'])
    a.jump_l('pn_marks')
    a.label('pn_old'); a.jump_l(X['old_fl'])


def ch_marks(a, X):
    # R7 centre x, R6 centre y: red triangles above / below the card, red underline
    a.label('pn_marks')
    a.li('R4', mp.RED)
    for k in range(5):
        for dy in (-HALF_H - 8 + k, HALF_H + 7 - k):
            a.mov('R0', 'R7'); a.add7('R0', -k); a.mov('R1', 'R6'); a.add7('R1', dy); a.li('R2', 2 * k + 1); a.li('R3', 1); a.call(X['fillr'])
    a.mov('R0', 'R7'); a.add7('R0', -6); a.mov('R1', 'R6'); a.add7('R1', 13); a.li('R2', 12); a.li('R3', 2); a.call(X['fillr'])
    a.jump_l('pn_text')


def ch_text(a, X):
    a.label('pn_text')
    a.mov('R0', 'P5'); a.call(X['labtext'])
    a.li('R4', mp.WHITE); a.mov('R1', 'R5'); a.mov('R2', 'R6'); a.add7('R2', -HALF_H); a.mov('R3', 'R6'); a.add7('R3', HALF_H - 4)
    a.mov('P2', 'R5'); a.add7('P2', 2 * COL); a.li('P0', mp.FONT2); a.li('P1', 0xf); a.call(X['vtx'])
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


CHUNKS = [(ch_draw, 0), (ch_hint, 1), (ch_char, 2), (ch_marks, 3), (ch_text, 4)]


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    assert struct.unpack('<I', at(img, SLOT_DRAW, 4))[0] == STOCK_DRAW
    old_fl = struct.unpack('<I', at(img, SLOT_FL, 4))[0]
    L0, L6, a6, c6 = helpers(stock)
    for k in ('rr', 'vtx', 'labtext', 'rt4', 'rt6'):
        o = L6[k] - a6.org; assert at(img, L6[k], 8) == bytes(c6[o:o + 8]), k
    hb_call = [x for x in range(L6['hb_ours'], L6['dot'], 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x)]
    hb_call = [x for x in hb_call if call_target(img, x) not in (mp.IS_VIS,)]
    assert len(hb_call) == 1, [hex(x) for x in hb_call]; hb_call = hb_call[0]
    X = dict(old_fl=old_fl, old_any=call_target(img, hb_call), rr=L6['rr'], rt4=L6['rt4'], rt6=L6['rt6'], vtx=L6['vtx'], labtext=L6['labtext'],
             fillr=L0['fillr'] if 'fillr' in L0 else L6['fillr'])
    print({k: hex(v) for k, v in X.items()}, 'hb_ours call', hex(hb_call))
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p.get('file') == 'BF547']
    jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]
    RAsm.G = {}; asms = []
    for f, r in CHUNKS:
        a = FAsm(REGS[r][0]); f(a, X); a._layout(); RAsm.G.update(a.labels); asms.append(a)
    for (f, r), a in zip(CHUNKS, asms):
        lo, hi = REGS[r]; c = a.assemble(); print(f.__name__, len(c), 'of', hi - lo, a.verify()); assert lo + len(c) <= hi
        assert all(q <= lo or p >= hi for p, q in spans) and at(img, lo, hi - lo) == at(stock, lo, hi - lo)
        assert not any(lo <= t < hi and not lo <= x < hi for x, t in jumps if t)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(),
                             'note': f'第 86 步：改名页 {f.__name__[3:]}（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})
    G = RAsm.G
    if any(p <= SLOT_DRAW < q for p, q in spans):
        put(m, SLOT_DRAW, at(img, SLOT_DRAW, 4), struct.pack('<I', G['pn_draw']), '第 86 步：改名页绘制（原厂 0x51a68）')
    else:
        m['patches'].append({'file': 'BF547', 'addr': hex(SLOT_DRAW), 'orig': at(stock, SLOT_DRAW, 4).hex(), 'new': struct.pack('<I', G['pn_draw']).hex(),
                             'note': '第 86 步：改名页绘制（原厂 0x51a68）'})
    put(m, SLOT_FL, at(img, SLOT_FL, 4), struct.pack('<I', G['pn_opt']), '第 86 步：带框文字绘制，改名页的字符')
    from bfasm import Asm
    t = Asm(hb_call); t.call(G['pn_any']); nb = t.assemble(); t.verify()
    put(m, hb_call, at(img, hb_call, 4), nb, '第 86 步：hb_ours 也认改名页（顶栏卡片）')
    for code, tab in TEXT.items():
        m.setdefault('text_add', {}).setdefault(code, {}).update(tab)
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
