#!/usr/bin/env python3
"""Step 65 (the owner, 2026-12-18): 「设置里的选项右侧的值 统一右对齐吧」.

Rows of MENU, its pages (胶片模拟, 画质设置) and SET: the value ends 10 px before the right edge of the row, where the triangles of the rows
that open a page end. Also the options that are picked in the row itself (关闭 / 自动 / 手动).
- vr_row (slot 0xfcf78, in front of fp_row of tools/filmmenu.py): measures what the stock code is about to write (formatter text, else the
  option's label, with the prefix) and moves the left edge of the value part ([row + 0x24]) to the right while the older code draws.
- vr_seg: first x of the options in the row (tools/menupatch.py p3_seg).
A value that is wider than its column stays where it was.

    python3 tools/valright.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import menupatch as mp
from bfasm import Asm
from filmfx import FAsm
from infocells import RAsm, call_target, helpers
from pixopts import ROOT, built_image, put

BASE, SLOT, MARGIN = 0x20000, 0xfcf78, 10
REGS = [(0xa5ba0, 0xa5c98), (0xc4370, 0xc445c), (0x89e18, 0x89eec)]      # tools/deadcode.py: no caller, no pointer, never executed
STEP_NAME = '第 65 步：设置里右侧的值靠右对齐'


def bits(fn): a = Asm(0x80000); fn(a); return a.assemble()


def ch_row(a, X):
    a.label('vr_row')
    a.push(4, 3); a.link(0x14)
    a.mov('P5', 'R0'); a.li('R7', 0); a.ld32('R0', 'P5', 0x48); a.cmp('R0', '==', 0); a.if_far('vr_go')
    a.ld32('R0', 'P5', 0x3c); a.li('P2', mp.UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', mp.MENU_OFF); a.add('R2', 'R1', 'R2'); a.cmp('R0', '==', 'R2'); a.if_cc('vr_in')
    a.li('R2', mp.SET_OFF); a.add('R2', 'R1', 'R2'); a.cmp('R0', '==', 'R2'); a.if_far('vr_go', neg=True)
    a.label('vr_in'); a.mov('R0', 'P5'); a.call('vr_wid'); a.cmp('R0', '==', 0); a.if_cc('vr_go')
    a.ld32('R7', 'P5', 0x1c); a.add7('R7', -MARGIN - 5); a.sub('R7', 'R7', 'R0'); a.ld32('R0', 'P5', 0x24); a.sub('R7', 'R7', 'R0'); a.li('R1', 0); a.max_('R7', 'R7', 'R1')
    a.cmp('R7', '==', 0); a.if_cc('vr_go')
    a.li('R4', mp.CARD); a.ldb('R1', 'P5', 0x45); a.cmp('R1', '==', 0); a.if_cc('vr_c'); a.li('R4', mp.ROW)                                    # what an older, wider value left
    a.label('vr_c'); a.ld32('R1', 'P5', 0x18); a.add7('R1', 2); a.mov('R2', 'R7'); a.ld32('R3', 'P5', 0x20); a.sub('R3', 'R3', 'R1'); a.add7('R3', -2); a.call(X['fillr'])
    a.label('vr_go')
    a.ld32('R0', 'P5', 0x24); a.st32('FP', -4, 'R0'); a.add('R0', 'R0', 'R7'); a.st32('P5', 0x24, 'R0'); a.mov('R0', 'P5'); a.call(X['old'])
    a.ld32('R0', 'FP', -4); a.st32('P5', 0x24, 'R0'); a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def ch_wid(a, X):
    # vr_wid(R0 row) -> R0 = width of prefix and value, 0 = nothing is written there
    a.label('vr_wid')
    a.push(4, 3); a.link(0x98)                        # text buffer FP - 0x80 .. (the formatters write < 100 bytes)
    a.mov('P5', 'R0'); a.ld32('P4', 'P5', 0x48); a.li('R6', 0); a.mov('R5', 'FP'); a.li('R0', -0x80); a.add('R5', 'R5', 'R0')
    a.ld32('R0', 'P4', 0x14); a.cmp('R0', '==', 0); a.if_far('vr_no')
    a.mov('R0', 'P5'); a.li('R1', 0x50); a.add('R0', 'R0', 'R1'); a.call(mp.IS_VISIBLE); a.zb('R0', 'R0'); a.cmp('R0', '==', 0); a.if_far('vr_x', neg=True)
    a.ld32('R0', 'P5', 0xa0); a.li('R1', 20); a.mul('R0', 'R1'); a.ld32('R1', 'P4', 0x14); a.add('R0', 'R0', 'R1'); a.mov('P3', 'R0')
    a.ld32('R0', 'P4', 4); a.li('R1', mp.WB_ID); a.li('R6', mp.WB_TEXT_DX); a.cmp('R0', '==', 'R1'); a.if_cc('vr_text'); a.li('R6', 0)      # white balance: our icon in place of the prefix
    a.ld32('R1', 'P3', 8); a.cmp('R1', '==', 0); a.if_cc('vr_text')
    a.mov('P2', 'R1'); a.ldb('R0', 'P2', 0); a.li('R2', -0x56); a.add('R0', 'R0', 'R2'); a.zb('R0', 'R0'); a.li('R6', 30); a.cmp('R0', '<=u', 4); a.if_cc('vr_text')      # arrow marker
    a.li('R2', 1); a.call('vr_tw'); a.mov('R6', 'R0')
    a.label('vr_text')
    a.ld32('P1', 'P4', 0x1c); a.cmp('P1', '==', 0); a.if_cc('vr_lab'); a.mov('R0', 'R5'); a.call_p('P1'); a.cmp('R0', '<', 0); a.if_cc('vr_w', neg=True)
    a.label('vr_lab'); a.ld32('R0', 'P3', 0); a.call(mp.UI_TR); a.mov('R5', 'R0'); a.jump_s('vr_w')
    a.label('vr_no'); a.ld32('P1', 'P4', 0x1c); a.cmp('P1', '==', 0); a.if_cc('vr_x'); a.mov('R0', 'R5'); a.call_p('P1'); a.cmp('R0', '<', 0); a.if_cc('vr_x')
    a.label('vr_w')
    a.cmp('R5', '==', 0); a.if_cc('vr_x'); a.mov('P2', 'R5'); a.ldb('R0', 'P2', 0); a.cmp('R0', '==', 0); a.if_cc('vr_x')                # the width of '' is an error code
    a.mov('R1', 'R5'); a.li('R2', mp.FONT1); a.call('vr_tw'); a.add('R6', 'R6', 'R0')
    a.label('vr_x'); a.mov('R0', 'R6'); a.unlink(); a.pop(4, 3); a.rts()


def ch_seg(a, X):
    a.label('vr_tw')                                  # R1 text, R2 font -> R0 width >= 0
    a.link(0xc); a.li('P2', mp.CANVAS); a.ld32('R0', 'P2', 0); a.call(mp.TEXT_WIDTH); a.li('R1', 0); a.max_('R0', 'R0', 'R1'); a.unlink(); a.rts()
    # vr_seg: P5 popup, P4 row -> R6 = x of the first option. R0-R3, R5, R7, P0-P3 free
    a.label('vr_seg')
    a.link(0xc); a.ld32('R6', 'P4', 0x1c); a.add7('R6', mp.SEG_GAP - MARGIN); a.ld32('R7', 'P5', 0x4c); a.ld32('P3', 'P5', 0x48)
    a.label('vs_l'); a.mov('R0', 'P3'); a.call(X['optlabel']); a.mov('R1', 'R0'); a.li('R2', mp.FONT1); a.call('vr_tw')
    a.sub('R6', 'R6', 'R0'); a.add7('R6', -mp.SEG_GAP); a.add7('P3', 20); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('vs_l', neg=True)
    a.unlink(); a.rts()


CHUNKS = [(ch_row, 0), (ch_wid, 1), (ch_seg, 2)]


def assemble(X):
    RAsm.G = {}; asms = []
    for f, r in CHUNKS: a = FAsm(REGS[r][0]); f(a, X); a._layout(); RAsm.G.update(a.labels); asms.append((REGS[r], a, f.__name__[3:]))
    out = [(lo, hi, a.assemble(), nm, a) for (lo, hi), a, nm in asms]
    for lo, hi, c, nm, a in out: print(nm, len(c), 'of', hi - lo, a.verify()); assert lo + len(c) <= hi
    return out, dict(RAsm.G)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    old = struct.unpack('<I', at(img, SLOT, 4))[0]
    # p3_seg: x of the first option
    pat = bits(lambda a: (a.ld32('R6', 'FP', -4), a.li('R0', mp.SEG_X), a.add('R6', 'R6', 'R0'))); k = img.find(pat); assert k > 0 and img.find(pat, k + 2) < 0; site = BASE + k
    want = bits(lambda a: (a.link(0xc), a.mov('P2', 'R0'), a.ldb('R1', 'P2', 0xd), a.ld32('R0', 'P2', 0), a.cmp('R1', '==', 0))); optlabel = [t for t in (call_target(img, x) for x in range(site, site + 60, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)) if at(img, t, len(want)) == want][0]
    X = dict(old=old, optlabel=optlabel, fillr=helpers(stock)[0]['fillr'])
    print({q: hex(v) for q, v in X.items()}, 'p3_seg', hex(site)); out, G = assemble(X)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]
    for lo, hi, c, nm, a in out:
        assert all(q <= lo or p >= hi for p, q in spans) and at(img, lo, hi - lo) == at(stock, lo, hi - lo)
        assert not any(lo <= t < hi and not lo <= x < hi for x, t in jumps)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(), 'note': f'第 65 步：值靠右 {nm}（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})
    put(m, SLOT, at(img, SLOT, 4), struct.pack('<I', G['vr_row']), '第 65 步：菜单行绘制，值靠右')
    t = Asm(site); t.call(G['vr_seg']); nb = t.assemble(); t.verify(); put(m, site, pat, nb + bytes(len(pat) - len(nb)), '第 65 步：行内选项靠右')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
