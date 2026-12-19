#!/usr/bin/env python3
"""Step 86c: the playback protect menu (SET in playback) in the look of the step-6 delete menu (the owner, 2026-12-19:
「回放页面按 set 出来的保护的弹窗还没用上我们的 ui」).

Stock (protect dialog, vtable 0xfcddc, docs/bf547-names): grey box (upper half 0x9b9b9b 「保护」, lower half 0x767676 「未保护」),
four framed options (global labels 0x2563f8 / 0x2564d4 / 0x2565b0 / 0x25668c, table 0x103bbc: protect single / all, unprotect single
/ all), the current one black with a red frame; an option that does nothing for this picture (protect an already protected one,
unprotect one that is not protected) has white text (protdlg_update_items 0x51d64), the others black.
New: rounded panel with a 1 px outline (as the delete menu), a thin line between the two groups, titles grey on the panel; options:
current = row card + red bar, white; usable = grey (SUB), not usable = dim. Only drawing changes, keys and actions stay stock.
- pd_erase: slot 0xfcdf0 (dialog background, stock 0x51efc fills the two grey halves)
- pd_opt:   in front of the framed-text draw slot 0xfd008 (step 6's fl6_draw and what later steps put there): options whose parent
            is the protect dialog; everything else goes on to the old method.

    python3 tools/protstyle86.py BASE.json OUT.json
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
VT_PROT, SLOT_ERASE, STOCK_ERASE, SLOT_FL = 0xfcddc, 0xfcdf0, 0x51efc, 0xfd008
# tools/deadcode.py: no caller, no pointer, never executed, not called from the L1 code.
# Step 87: pd_opt moved from 0x84e04 (jpeg_dma_methods, called from the L1 JPEG code on every shot) to 0xbf8fc.
REGS = [(0xa6184, 0xa624c), (0xbf8fc, 0xbf9b4), (0x94fe4, 0x950a8), (0x6a100, 0x6a1c4)]
STEP_NAME = '第 86 步：回放页 SET 的保护菜单改成和删除菜单一样的卡片样式'


def ch_erase(a, X):
    a.label('pd_erase')
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0')
    a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c); a.ld32('R0', 'P5', 0x20); a.st32('FP', -4, 'R0')
    a.li('R4', mp.OUTLINE)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.sub('R2', 'R7', 'R5'); a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6'); a.li('P0', X['rt7']); a.call(X['rr'])
    a.li('R4', mp.CARD)
    a.mov('R0', 'R5'); a.add7('R0', 1); a.mov('R1', 'R6'); a.add7('R1', 1); a.sub('R2', 'R7', 'R5'); a.add7('R2', -2)
    a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6'); a.add7('R3', -2); a.li('P0', X['rt6']); a.call(X['rr'])
    a.jump_l('pd_tail')


def ch_tail(a, X):
    # P5 dialog, R5..R7 / FP-4 its rect: line between the groups, then the two titles drawn here (grey, centred in their halves);
    # the title labels themselves draw nothing (as the step-6 delete menu's title)
    a.label('pd_tail')
    a.li('R4', mp.OUTLINE)
    a.mov('R0', 'R5'); a.add7('R0', 8); a.ld32('R1', 'FP', -4); a.add('R1', 'R1', 'R6'); a.lsr('R1', 1)
    a.sub('R2', 'R7', 'R5'); a.add7('R2', -16); a.li('R3', 1); a.call(X['fillr'])
    for off in (0x48, 0x110):
        a.li('P4', off); a.add('P4', 'P4', 'P5')
        a.mov('R0', 'P4'); a.call(X['labtext'])
        a.li('R4', mp.SUB); a.ld32('R1', 'P4', 0x14); a.ld32('R2', 'P4', 0x18); a.ld32('R3', 'P4', 0x20); a.ld32('P2', 'P4', 0x1c)
        a.li('P0', mp.FONT1); a.li('P1', 0xf); a.call(X['vtx'])
        a.ld32('R0', 'P4', 0x24); a.st32('P4', 0x2c, 'R0')
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def ch_opt(a, X):
    a.label('pd_opt')
    a.mov('P2', 'R0'); a.ld32('P1', 'P2', 0x3c); a.cmp('P1', '==', 0); a.if_far('pd_old')
    a.ld32('R1', 'P1', 0); a.li('R2', VT_PROT); a.cmp('R1', '==', 'R2'); a.if_far('pd_old', neg=True)
    a.push(4, 3); a.link(0x28)
    a.mov('P5', 'R0')
    a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c); a.add7('R7', -6); a.ld32('R0', 'P5', 0x20); a.st32('FP', -4, 'R0')
    a.li('R4', mp.CARD)                                                       # the stock grey under the option
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.ld32('R2', 'P5', 0x1c); a.sub('R2', 'R2', 'R5'); a.add7('R2', -2); a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6')
    a.call(X['fillr'])
    a.ld32('R0', 'P5', 0xb0); a.li('R1', mp.RED_STOCK); a.cmp('R0', '==', 'R1'); a.if_far('po_plain_j', neg=True)
    a.li('R4', mp.ROW)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.add7('R1', 2); a.sub('R2', 'R7', 'R5'); a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R6'); a.add7('R3', -4)
    a.li('P0', X['rt4']); a.call(X['rr'])
    a.li('R4', mp.RED)                                                        # red bar, 16 px, centred
    a.ld32('R1', 'FP', -4); a.add('R1', 'R1', 'R6'); a.lsr('R1', 1); a.add7('R1', -8)
    a.mov('R0', 'R5'); a.li('R2', 3); a.li('R3', 16); a.call(X['fillr'])
    a.li('R4', mp.WHITE); a.jump_l('po_text')
    a.label('po_plain_j'); a.jump_l('po_plain')
    a.label('pd_old')
    a.jump_l(X['old_fl'])


def ch_text(a, X):
    a.label('po_plain')
    a.li('R4', mp.SUB); a.ld32('R0', 'P5', 0xac); a.cmp('R0', '==', 0); a.if_cc('po_text')
    a.li('R4', mp.DIMTXT)
    a.label('po_text')
    a.st32('FP', -8, 'R4'); a.mov('R0', 'P5'); a.call(X['labtext']); a.ld32('R4', 'FP', -8)
    a.mov('R1', 'R5'); a.add7('R1', 10); a.mov('R2', 'R6'); a.ld32('R3', 'FP', -4); a.mov('P2', 'R7')
    a.li('P0', mp.FONT1); a.li('P1', 7); a.call(X['vtx'])
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


CHUNKS = [(ch_erase, 0), (ch_opt, 1), (ch_text, 2), (ch_tail, 3)]


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    assert struct.unpack('<I', at(img, SLOT_ERASE, 4))[0] == STOCK_ERASE
    old_fl = struct.unpack('<I', at(img, SLOT_FL, 4))[0]
    L0, L6, a6, c6 = helpers(stock)
    X = dict(old_fl=old_fl, rr=L6['rr'], rt4=L6['rt4'], rt6=L6['rt6'], rt7=L6['rt7'], vtx=L6['vtx'], labtext=L6['labtext'], fillr=L0['fillr'] if 'fillr' in L0 else L6['fillr'])
    for k in ('rr', 'vtx', 'labtext', 'rt4', 'rt6', 'rt7'):                  # step-6 code / tables still where they were built
        o = X[k] - a6.org; assert at(img, X[k], 8) == bytes(c6[o:o + 8]), k
    print({k: hex(v) for k, v in X.items()})
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p.get('file') == 'BF547']
    jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]
    RAsm.G = {}; outs = []; asms = []
    for f, r in CHUNKS:
        a = FAsm(REGS[r][0]); f(a, X); a._layout(); RAsm.G.update(a.labels); asms.append(a)
    for (f, r), a in zip(CHUNKS, asms):
        lo, hi = REGS[r]; c = a.assemble(); print(f.__name__, len(c), 'of', hi - lo, a.verify()); assert lo + len(c) <= hi
        assert all(q <= lo or p >= hi for p, q in spans) and at(img, lo, hi - lo) == at(stock, lo, hi - lo)
        assert not any(lo <= t < hi and not lo <= x < hi for x, t in jumps if t)
        outs.append((lo, hi, c, f.__name__[3:]))
    for lo, hi, c, nm in outs:
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(),
                             'note': f'第 86 步：保护菜单 pd_{nm}（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})
    if any(p <= SLOT_ERASE < q for p, q in spans):
        put(m, SLOT_ERASE, at(img, SLOT_ERASE, 4), struct.pack('<I', RAsm.G['pd_erase']), '第 86 步：保护菜单背景（原厂 0x51efc）')
    else:
        m['patches'].append({'file': 'BF547', 'addr': hex(SLOT_ERASE), 'orig': at(stock, SLOT_ERASE, 4).hex(), 'new': struct.pack('<I', RAsm.G['pd_erase']).hex(),
                             'note': '第 86 步：保护菜单背景（原厂 0x51efc）'})
    put(m, SLOT_FL, at(img, SLOT_FL, 4), struct.pack('<I', RAsm.G['pd_opt']), '第 86 步：带框文字绘制，保护菜单的选项')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
