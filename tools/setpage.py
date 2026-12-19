#!/usr/bin/env python3
"""Step 67 (the owner, 2026-12-18).

- INFO cards, wheel / up / down on a value: after the last value comes the first and the other way round (ic_opt of tools/infocells.py;
  the lens wheel 自动 + lens list is a ring too).
- 仿色: 500T is gone from the list. A stored 500T (value 4) is read back as 800T (2). Its tables stay in LUTS.
- MENU, row 固件: triangle at the right; SET opens a page with the address of the project, 开源免费 and the author. SET / MENU closes it.
- SET page: 曝光补偿 is set on a scale in the row (-3 .. +3, the part from 0 is bright, red line = the value; left / right work too);
  white balance and 分辨率 have smooth icons (tools/seticons.py), also in their lists; the value of a disabled row is readable.

    python3 tools/setpage.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aafont
import infocells as ic
import menupatch as mp
import seticons
from bfasm import Asm
from filmfx import FAsm
from infocells import RAsm, call_target
from pixopts import ROOT, built_image, put

BASE, FONT1, FONT2 = 0x20000, mp.FONT1, mp.FONT2
WHITE, SUB, RED, CARD, DIMTXT = mp.WHITE, mp.SUB, mp.RED, mp.CARD, mp.DIMTXT
ID_EV, ID_SIZE, ID_AB = 0x4001, 0x4008, 0x10f2            # 0x10f2: 「每张修复热点」, gone since step 25
FW_FMT = 0x742bc                                          # value text of the row 固件
SLOT_POP, GET_VALUE, DISPATCH = 0xfd050, 0x42530, 0x42854
# tools/deadcode.py: no caller, no pointer, never executed
REGIONS = [(0xd2474, 0xd2568), (0x475d8, 0x476c8), (0x3a64c, 0x3a734), (0xd6380, 0xd6468), (0x44580, 0x44664), (0x3bba8, 0x3bc84), (0x477a0, 0x47878),
           (0x871d0, 0x872a4), (0xca660, 0xca734), (0xd3f4c, 0xd4020), (0xa573a, 0xa5808)]
STEP_NAME = '第 67 步：INFO 卡片调值循环、去掉 500T、固件说明页、SET 页曝光补偿刻度尺和图标'
TEXTS = {'about': ('About', '关于', '關於'), 'free': ('Free, open source, unofficial', '开源免费 · 非官方固件', '開源免費 · 非官方韌體'), 'auth': ('Author', '作者', '作者')}
NAME, URL = '布乐松', 'github.com/LiJianle/leica-m9'


def bits(f): a = FAsm(0x80000); f(a); return a.assemble()


def ch_opt(a, X):
    # ic_opt(R0 item, R1 delta -1/0/+1) -> R0 option entry of the current value moved by delta (a ring), 0 = the value is not in the table
    a.label('ro_opt')
    a.push(4, 3); a.link(0xc)
    a.mov('R6', 'R0'); a.mov('R7', 'R1'); a.call(X['ic_rec']); a.mov('P3', 'P0'); a.ld32('P4', 'P3', 8); a.mov('P5', 'P4'); a.ld32('R0', 'P4', 0); a.cmp('R0', '==', 0); a.if_far('ro_none')
    a.li('R0', ic.LENS); a.cmp('R6', '==', 'R0'); a.if_cc('ro_gen', neg=True)
    a.li('R0', ic.ID_LENS_DET); a.call(X['ic_getv']); a.li('R1', ic.LENS_MANUAL); a.cmp('R0', '==', 'R1'); a.if_cc('ro_gen')
    a.li('R1', 20); a.mul('R1', 'R0'); a.li('R2', ic.DET_TAB); a.add('R1', 'R1', 'R2')
    a.cmp('R7', '<', 0); a.if_far('ro_last'); a.cmp('R7', '==', 0); a.if_cc('ro_lm')
    a.cmp('R0', '==', 0); a.if_far('ro_ret', neg=True)                                                  # 自动 -> the first lens
    a.li('R1', ic.DET_AUTO)                                                                             # 关闭 -> 自动
    a.label('ro_lm'); a.mov('P5', 'R1'); a.jump_l('ro_ret')
    a.label('ro_gen')
    a.ld32('R0', 'P3', 4); a.call(X['ic_getv']); a.mov('R5', 'R0')
    a.label('ro_find')
    a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('ro_none'); a.ld32('R0', 'P5', 4); a.cmp('R0', '==', 'R5'); a.if_cc('ro_found'); a.add7('P5', 20); a.jump_s('ro_find')
    a.label('ro_found'); a.cmp('R7', '==', 0); a.if_cc('ro_ret')
    a.label('ro_step')
    a.cmp('R7', '<', 0); a.if_cc('ro_up', neg=True)
    a.add7('P5', -20); a.cmp('P5', '<u', 'P4'); a.if_cc('ro_chk', neg=True); a.li('R0', ic.LENS); a.cmp('R6', '==', 'R0'); a.if_cc('ro_auto')
    a.label('ro_last'); a.mov('P5', 'P4')
    a.label('ro_l'); a.ld32('R0', 'P5', 20); a.cmp('R0', '==', 0); a.if_cc('ro_chk'); a.add7('P5', 20); a.jump_s('ro_l')
    a.label('ro_up')
    a.add7('P5', 20); a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('ro_chk', neg=True); a.mov('P5', 'P4'); a.li('R0', ic.LENS); a.cmp('R6', '==', 'R0'); a.if_cc('ro_auto')
    a.label('ro_chk')
    a.cmp('R6', '==', ic.WB); a.if_cc('ro_ret', neg=True); a.ld32('R0', 'P5', 4); a.li('R1', ic.WB_SKIP); a.cmp('R0', '==', 'R1'); a.if_cc('ro_step'); a.jump_s('ro_ret')
    a.label('ro_auto'); a.li('R0', ic.DET_AUTO); a.mov('P5', 'R0')
    a.label('ro_ret'); a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.rts()
    a.label('ro_none'); a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def ch_small(a, X):
    # fm_put of tools/filmmenu.py (R1 look, R2, R3 kept): 500T (4) -> 800T (2)
    a.label('sp_put'); a.la('P0', X['fm_set']); a.li('R0', 7); a.and_('R1', 'R1', 'R0'); a.li('R0', 4); a.cmp('R1', '==', 'R0'); a.li('R0', 2); a.movcc('R1', 'R0'); a.jump_l(X['put_back'])
    # value / dispatch chains: the row 固件 has one dummy option
    a.label('ab_get'); a.li('R3', ID_AB); a.cmp('R1', '==', 'R3'); a.if_far(X['old_get'], neg=True); a.mov('P0', 'R2'); a.li('R3', 0); a.st32('P0', 0, 'R3'); a.li('R0', 0); a.rts()
    a.label('ab_disp'); a.li('R3', ID_AB); a.cmp('R1', '==', 'R3'); a.if_far(X['old_disp'], neg=True); a.li('R0', 0); a.rts()
    # vr_row (tools/valright.py), R0 width kept: R7 = right end of the value; 固件: room for the triangle
    a.label('ab_mar'); a.ld32('R7', 'P5', 0x1c); a.add7('R7', -15); a.ld32('P1', 'P5', 0x48); a.ld32('R1', 'P1', 4); a.li('R2', ID_AB); a.cmp('R1', '==', 'R2'); a.if_cc('am_r', neg=True); a.add7('R7', -14)
    a.label('am_r'); a.rts()
    # fp_row (tools/filmmenu.py), P0 entry: R0 == R1 -> the row gets a triangle
    a.label('ab_tri'); a.ld32('R0', 'P0', 0x1c); a.ld32('R1', 'P0', 4); a.li('R2', ID_AB); a.cmp('R1', '==', 'R2'); a.li_addr('R1', X['fm_row']); a.movcc('R0', 'R1'); a.rts()
    # seg_mode(R0 popup): 曝光补偿 is set inside the row
    a.label('ev_seg'); a.mov('P0', 'R0'); a.ld32('R1', 'P0', 0x58); a.li('R2', ID_EV); a.cmp('R1', '==', 'R2'); a.if_cc('es_o', neg=True); a.li('R0', 1); a.rts()
    a.label('es_o'); a.push(4, 3); a.link(0xc); a.jump_l(X['seg_mode'] + 6)


def ch_icon(a, X):
    # R0 = id of the row -> R1 = the id of a row with icons (equal if it is one); remembers which
    a.label('ib_id'); a.push(None, 5); a.la('P5', 'ib_base'); a.li('R1', 0); a.st32('P5', 4, 'R1'); a.li('R1', ID_SIZE); a.cmp('R0', '==', 'R1'); a.li('R1', 10); a.if_cc('ii_s'); a.li('R1', 0)
    a.label('ii_s'); a.st32('P5', 0, 'R1'); a.cmp('R1', '==', 0); a.li('R1', mp.WB_ID); a.li('R2', ID_SIZE); a.movcc('R1', 'R2', neg=True); a.pop(None, 5); a.rts()
    # the same for a row (P2 = its entry): + disabled or not
    a.label('ib_row'); a.link(0xc); a.call('ib_id'); a.la('P0', 'ib_base'); a.ld32('R2', 'P2', 8); a.cmp('R2', '==', 2); a.li('R2', 0); a.li('R3', 1); a.movcc('R2', 'R3'); a.st32('P0', 4, 'R2'); a.unlink(); a.rts()
    # wb_icon(R0 x, R1 y of a 13 px icon, R2 value), colour R4
    a.label('ib_icon')
    a.push(4); a.link(0x10)
    a.la('P0', 'ib_base'); a.ld32('R3', 'P0', 0); a.add('R2', 'R2', 'R3'); a.ld32('R3', 'P0', 4); a.cmp('R3', '==', 0); a.if_cc('ib_c'); a.li('R4', DIMTXT)
    a.label('ib_c'); a.li('R3', 14); a.cmp('R2', '<=u', 'R3'); a.if_cc('ib_r', neg=True)
    a.shl('R2', 16); a.li('R3', X['icon_str']); a.add('R2', 'R2', 'R3'); a.st32('FP', -4, 'R2')
    a.mov('R2', 'R1'); a.add7('R2', -2); a.mov('R1', 'R0'); a.mov('R0', 'FP'); a.add7('R0', -4); a.li('R3', FONT1); a.call(X['text'])
    a.label('ib_r'); a.unlink(); a.pop(4); a.rts()
    a.align(4); a.label('ib_base'); a.data(bytes(8))


def ch_scale(a, X):
    # in front of vr_seg, inside the popup drawing p3_seg (its frame: FP-4 x0, -8 y0, -0xc x1, -0x10 y1; P5 popup, P4 row).
    # 曝光补偿: label, value and scale, then out of p3_seg
    a.label('ev_draw')
    a.ld32('R0', 'P5', 0x58); a.li('R1', ID_EV); a.cmp('R0', '==', 'R1'); a.if_far(X['vr_seg'], neg=True)
    a.ld32('P2', 'P4', 0x48); a.ld32('R0', 'P2', 0); a.call(mp.UI_TR); a.li('R1', FONT1); a.call(X['tw']); a.ld32('R5', 'FP', -4); a.add('R5', 'R5', 'R0'); a.add7('R5', 24)      # R5 = first x that is free
    a.ld32('R0', 'P5', 0x50); a.mov('R7', 'R0'); a.li('R1', 20); a.mul('R0', 'R1'); a.ld32('R1', 'P5', 0x48); a.add('R0', 'R0', 'R1'); a.call(X['optlabel']); a.mov('P3', 'R0')
    a.li('R1', FONT1); a.call(X['tw']); a.ld32('R1', 'FP', -0xc); a.add7('R1', -10); a.sub('R1', 'R1', 'R0'); a.mov('R0', 'P3'); a.ld32('R2', 'FP', -8); a.ld32('R3', 'FP', -0x10); a.li('R4', WHITE); a.call(X['vtext'])
    # pitch: 18 steps between the label and the widest value, 4 .. 8 px
    a.ld32('R6', 'FP', -0xc); a.add7('R6', -64); a.add7('R6', -10); a.sub('R0', 'R6', 'R5'); a.li('R1', 72); a.max_('R0', 'R0', 'R1'); a.li('R1', 18); a.call(mp.UDIV); a.li('R1', 8); a.min_('R0', 'R0', 'R1'); a.mov('R4', 'R0')
    a.li('R1', 18); a.mul('R1', 'R0'); a.sub('R6', 'R6', 'R1')                                              # R6 = x of -3
    a.jump_l('ev_ticks')


def ch_ticks(a, X):
    # R4 pitch, R6 x of -3, R7 value 0..18
    a.label('ev_ticks')
    a.st32('FP', -0x14, 'R4'); a.li('R5', 0); a.li('R0', 0); a.mov('P3', 'R0')                              # P3 = place within the stop
    a.ld32('R0', 'FP', -8); a.ld32('R1', 'FP', -0x10); a.add('R0', 'R0', 'R1'); a.asr('R0', 1); a.st32('FP', -0x18, 'R0')      # middle of the row
    a.label('et_l')
    a.li('R3', 5); a.cmp('P3', '==', 0); a.if_cc('et_h', neg=True); a.li('R3', 9); a.li('R0', 9); a.cmp('R5', '==', 'R0'); a.if_cc('et_h', neg=True); a.li('R3', 13)
    a.label('et_h')
    # bright from 0 to the value: (i - 9) * (i - v) <= 0
    a.li('R4', DIMTXT); a.mov('R0', 'R5'); a.add7('R0', -9); a.sub('R1', 'R5', 'R7'); a.mul('R0', 'R1'); a.cmp('R0', '<=', 0); a.if_cc('et_d', neg=True); a.li('R4', WHITE)
    a.label('et_d')
    a.mov('R0', 'R6'); a.ld32('R1', 'FP', -0x18); a.add7('R1', 7); a.sub('R1', 'R1', 'R3'); a.li('R2', 2); a.call(X['fillr'])
    a.cmp('R5', '==', 'R7'); a.if_cc('et_n', neg=True); a.st32('FP', -0x1c, 'R6')
    a.label('et_n')
    a.ld32('R0', 'FP', -0x14); a.add('R6', 'R6', 'R0'); a.add7('P3', 1); a.cmp('P3', '==', 3); a.if_cc('et_3', neg=True); a.li('R0', 0); a.mov('P3', 'R0')
    a.label('et_3'); a.add7('R5', 1); a.li('R0', 19); a.cmp('R5', '<', 'R0'); a.if_cc('et_l')
    a.li('R4', RED); a.ld32('R0', 'FP', -0x1c); a.ld32('R1', 'FP', -0x18); a.add7('R1', -8); a.li('R2', 3); a.li('R3', 17); a.call(X['fillr'])
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()                                                        # p3_seg's own exit


def ch_about(a, X):
    # popup draw (slot 0xfd050): the page of the row 固件; everything else as before
    a.label('ab_pop')
    a.mov('P0', 'R0'); a.ld32('R1', 'P0', 0x58); a.li('R2', ID_AB); a.cmp('R1', '==', 'R2'); a.if_far(X['old_pop'], neg=True)
    a.push(4, 4); a.link(0x10)
    a.li('R0', 0); a.li('R1', 0); a.li('R2', 320); a.li('R3', 240); a.li('R4', mp.BLACK); a.call(X['fillr'])
    a.la('P5', 'ab_cards'); a.li('R7', 3)
    a.label('ab_c')
    a.ldw('R1', 'P5', 0); a.ldw('R3', 'P5', 2); a.add7('P5', 4); a.li('R0', 4); a.li('R2', 312); a.li('R4', CARD); a.li('P0', X['rt5']); a.call(X['rr']); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('ab_c', neg=True)
    # texts: string, colour, x (< 0: that far from the right edge), pen y, font
    a.la('P4', 'ab_tab'); a.li('R7', len(LINES))
    a.label('ab_t')
    a.ld32('R0', 'P4', 0); a.call(X['ic_tr']); a.mov('R6', 'R0'); a.ldw('R5', 'P4', 8, signed=True); a.cmp('R5', '<', 0); a.if_cc('ab_x', neg=True)
    a.li('R1', FONT1); a.call(X['tw']); a.li('R1', 320); a.add('R5', 'R5', 'R1'); a.sub('R5', 'R5', 'R0')
    a.label('ab_x')
    a.mov('R0', 'R6'); a.mov('R1', 'R5'); a.ldw('R2', 'P4', 10); a.ld32('R3', 'P4', 12); a.ld32('R4', 'P4', 4); a.call(X['text'])
    a.add7('P4', 16); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('ab_t', neg=True)
    a.li('R0', 0); a.unlink(); a.pop(4, 4); a.rts()


# string, colour, x, top, height of the line box, font
LINES = [('a_about', WHITE, 10, 5, 20, FONT1), ('t_back', SUB, -10, 5, 20, FONT1),
         ('a_title', WHITE, 16, 46, 26, FONT2), ('a_free', SUB, 16, 76, 20, FONT1),
         ('a_auth', SUB, 16, 120, 20, FONT1), ('a_name', WHITE, -16, 120, 20, FONT1),
         ('a_hub', SUB, 16, 165, 20, FONT1), ('a_url', WHITE, 16, 191, 20, FONT1)]
CARDS = [(34, 72), (110, 40), (154, 68)]


def ch_tab(a, X):
    a.align(4); a.label('ab_tab')
    a.data(lambda: b''.join(struct.pack('<IIhhI', a.addr(s) if s in RAsm.G or s in a.labels else X[s], c, x, mp.pen(t, h, f), f) for s, c, x, t, h, f in LINES), 16 * len(LINES))
    a.label('ab_cards'); a.data(b''.join(struct.pack('<HH', *c) for c in CARDS))


def ch_str(a, X):
    for k, (en, _, _) in TEXTS.items(): a.label('a_' + k); a.data(en.encode() + b'\0')
    a.label('a_title'); a.data(b'Leica M9 Pro Max\0'); a.label('a_name'); a.data(NAME.encode() + b'\0'); a.label('a_hub'); a.data(b'GitHub\0'); a.label('a_url'); a.data(URL.encode() + b'\0')


CHUNKS = [ch_opt, ch_small, ch_icon, ch_scale, ch_ticks, ch_about, ch_tab, ch_str]


def assemble(X):
    def size(c):
        t = FAsm(0x100000); c(t, X); e = t.org
        for kind, pc, p in t._layout(): e = pc + (p if kind == 'pad' else p[1] if kind == 'data' else p[0])
        return e - t.org + 4
    RAsm.G = {}; used = [0] * len(REGIONS); place = [[] for _ in REGIONS]
    for c, n in sorted(((c, size(c)) for c in CHUNKS), key=lambda t: -t[1]):
        fit = [i for i, (lo, hi) in enumerate(REGIONS) if used[i] + n <= hi - lo]
        if not fit: raise SystemExit(f'{c.__name__} ({n} bytes) fits nowhere')
        i = min(fit, key=lambda i: REGIONS[i][1] - REGIONS[i][0] - used[i]); place[i].append(c); used[i] += n
    asms = []
    for (lo, hi), cs in zip(REGIONS, place):
        if not cs: continue
        r = FAsm(lo)
        for c in cs: r.align(4); c(r, X)
        r._layout(); RAsm.G.update(r.labels); asms.append((lo, hi, r, cs))
    out = []
    for lo, hi, r, cs in asms: code = r.assemble(); n = r.verify(); assert lo + len(code) <= hi, hex(lo); out.append((lo, hi, code, cs)); print(hex(lo), [c.__name__[3:] for c in cs], len(code), 'of', hi - lo)
    return out, dict(RAsm.G)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); d = os.path.dirname(os.path.abspath(out_mod))
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); w = lambda x: struct.unpack_from('<I', img, x - BASE)[0]; n = [0]
    L0, L6, a6, c6 = ic.helpers(stock)

    def one(pat, lo=BASE, hi=0xe3000):
        i = img.find(pat, lo - BASE, hi - BASE); assert i >= 0 and img.find(pat, i + 1, hi - BASE) < 0, pat.hex(); return i + BASE

    def site(x, k, new, note):
        """the k bytes at x become new(assembler), the rest NOP"""
        t = FAsm(x); new(t); b = t.assemble(); t.verify(); assert len(b) <= k, (note, len(b), k); put(m, x, at(img, x, k), b + bytes(k - len(b)), '第 67 步：' + note); n[0] += 1

    def s_at(t): i = img.find(t + b'\0'); assert i > 0; return i + BASE

    # font: the new texts, then the icons
    tmp = os.path.join(d, 'mod-tmp67.json'); t = json.loads(json.dumps(m))
    for c, col in (('zh_s', 1), ('zh', 2)):
        for q in (t, m):
            for v in TEXTS.values(): assert v[0] not in q['text_add'][c]; q['text_add'][c][v[0]] = v[col]
    json.dump(t, open(tmp, 'w'), ensure_ascii=False); use = aafont.chars(tmp) | set(NAME); os.remove(tmp)
    f = aafont.make_font('FONT1', open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'FONT1'), 'rb').read(), use); f, c0 = seticons.add(f, use | aafont.gb1())
    open(os.path.join(d, 'FONT1-t67'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t67'; print('icons from', hex(c0))

    # places in the code of older steps
    old_opt = one(bits(lambda a: (a.push(4, 3), a.link(0xc), a.mov('R6', 'R0'), a.mov('R7', 'R1'))), 0xca000, 0xd6000)
    ic_rec = call_target(img, old_opt + 10); x = one(Asm_bits(lambda a: (a.mov('R1', 'R0'), a.li('R0', -1), a.st32('FP', -4, 'R0')))); ic_getv = x - 4
    ic_tr = one(Asm_bits(lambda a: (a.li('P2', ic.TRANSLATOR), a.ld32('R1', 'P2', 0), a.cmp('R1', '==', 0))), 0xca000, 0xd6000)
    put_x = one(bits(lambda a: (a.li('R0', 7), a.and_('R1', 'R1', 'R0'), a.cmp('R1', '<u', 6)))) - 8
    fm_set = struct.unpack_from('<H', img, put_x + 2 - BASE)[0] | struct.unpack_from('<H', img, put_x + 6 - BASE)[0] << 16; assert at(img, put_x, 2) == b'\x08\xe1' and at(img, put_x + 4, 2) == b'\x48\xe1'
    tri = one(bits(lambda a: (a.ld32('R0', 'P0', 0x1c),))+b'\x01\xe1'); fm_row = struct.unpack_from('<H', img, tri + 4 - BASE)[0] | struct.unpack_from('<H', img, tri + 8 - BASE)[0] << 16
    X = dict(fillr=L0['fillr'], text=L0['text'], rr=L6['rr'], tw=L6['tw'], rt5=L6['rt5'], vtext=L6['vtext'], optlabel=L6['optlabel'], seg_mode=L6['seg_mode'], ic_rec=ic_rec, ic_getv=ic_getv, ic_tr=ic_tr, fm_set=fm_set, fm_row=fm_row,
             put_back=put_x + 8, old_get=call_target(img, GET_VALUE), old_disp=call_target(img, DISPATCH), old_pop=w(SLOT_POP), t_back=s_at(b'MENU: back'), icon_str=int.from_bytes(chr(c0).encode(), 'little'))
    for k in ('rr', 'tw', 'vtext', 'optlabel', 'seg_mode', 'wb_icon', 'wb_row_opt'): o = L6[k] - a6.org; assert c6[o:o + 24] == at(img, L6[k], 24), k
    vs = [x for x in range(L6['p3_list'], L6['p3_wb'], 2) if img[x + 1 - BASE] == 0xe3 and 0x89e18 <= call_target(img, x) < 0x89eec]; assert len(vs) == 1; X['vr_seg'] = call_target(img, vs[0])
    print({k: hex(v) for k, v in X.items()}); assert at(img, fm_row, 4) == bits(lambda a: (a.mov('P0', 'R0'), a.li('R1', 0)))

    # new code
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']; jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]
    out, G = assemble(X)
    for lo, hi, c, cs in out:
        assert all(q <= lo or p >= hi for p, q in spans) and at(img, lo, hi - lo) == at(stock, lo, hi - lo) and not any(lo <= t < hi and not lo <= x < hi for x, t in jumps), hex(lo)
        assert not any(lo <= struct.unpack_from('<I', img, i)[0] < hi for i in range(0, len(img) - 4, 2)), hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(), 'note': f'第 67 步：{"、".join(x.__name__[3:] for x in cs)}（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})

    site(old_opt, 6, lambda a: a.jump_l(G['ro_opt']), 'ic_opt → ro_opt（到头后循环）')
    site(put_x, 8, lambda a: a.jump_l(G['sp_put']), '存着 500T 的设置读成 800T')
    for a0, k, nm in ((GET_VALUE, 'ab_get', '取值'), (DISPATCH, 'ab_disp', '写入')): site(a0, 4, lambda a: a.jump_l(G[k]), f'「固件」行先经过 {k}（{nm}）')
    put(m, SLOT_POP, at(img, SLOT_POP, 4), struct.pack('<I', G['ab_pop']), '第 67 步：弹窗绘制先经过 ab_pop（固件说明页）')
    x = one(bits(lambda a: (a.ld32('R7', 'P5', 0x1c), a.add7('R7', -15)))); site(x, 4, lambda a: a.call(G['ab_mar']), '固件的值给三角让位')
    site(tri, 10, lambda a: a.call(G['ab_tri']), '固件行也画三角')
    site(L6['seg_mode'], 6, lambda a: a.jump_l(G['ev_seg']), '曝光补偿在行内调')
    site(vs[0], 4, lambda a: a.call(G['ev_draw']), '曝光补偿刻度尺')
    # icons
    site(L6['wb_icon'], 6, lambda a: a.jump_l(G['ib_icon']), '平滑图标')
    li = bits(lambda a: a.li('R1', mp.WB_ID)); site(one(li, L6['wb_row_opt'], L6['wb_icon']), 4, lambda a: a.call(G['ib_row']), '分辨率行也用新图标')
    site(one(li, L6['pop_draw'], L6['p3_common']), 4, lambda a: a.call(G['ib_id']), '分辨率的列表也有图标')
    x = one(bits(lambda a: a.add7('R1', mp.PANEL_ICON_TEXT_DX - 14)), L6['p3_list'], L6['p3_ret']); site(x, 2, lambda a: a.add7('R1', mp.PANEL_ICON_TEXT_DX - 10), '列表里图标和文字分开一点')
    x = one(li, 0xc4370, 0xc445c); site(x, 4, lambda a: a.call(G['ib_id']), '分辨率图标的宽度')
    # value of a disabled row: the grey of its label
    o = bits(lambda a: (a.hi('R0', 0x3232), a.lo('R0', 0x3200))); x = one(o, 0x53d38, 0x53e00); assert o == at(stock, x, 8) and not any(p < x + 8 and q > x for p, q in spans)
    m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': o.hex(), 'new': bits(lambda a: (a.hi('R0', DIMTXT >> 16), a.lo('R0', DIMTXT & 0xffff))).hex(), 'note': '第 67 步：灰掉的行，值和名称一样灰'})
    # list of looks without 500T
    s5, B = [s_at(t) for t in (b'500T', b'800T', b'5207+')], lambda x: struct.unpack_from('<5I', img, x - BASE)
    hit = [x for x in range(BASE, BASE + len(img) - 140, 4) if [B(x + 20 * i)[1] for i in range(6)] == [0, 3, 5, 1, 4, 2] and B(x + 80)[0] == s5[0] and B(x + 100)[0] == s5[1] and not any(B(x + 120))]; assert len(hit) == 1, hit
    put(m, hit[0] + 80, at(img, hit[0] + 80, 40), at(img, hit[0] + 100, 20) + bytes(20), '第 67 步：仿色去掉 500T'); n[0] += 1
    # the row 固件 of the live MENU table
    tb = [x for x in range(0x2b000, 0x2b400, 4) if w(x + 28) == FW_FMT and w(x + 36) == 0x10fb]; assert len(tb) == 1; x = tb[0]; row = list(struct.unpack_from('<8I', img, x - BASE)); assert row[1:7] == [0, 0, 6, 1, 0, 0]
    opts = w(x + 32 + 20); row[1], row[4], row[5] = ID_AB, 0, opts; put(m, x, at(img, x, 32), struct.pack('<8I', *row), '第 67 步：「固件」行能打开说明页'); n[0] += 1
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(n[0], 'places')


Asm_bits = lambda f: (lambda a: (f(a), a.assemble())[1])(Asm(0x80000))

if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
