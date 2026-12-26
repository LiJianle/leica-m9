#!/usr/bin/env python3
"""Step 90 (the owner, 2026-12-20): 白平衡偏移 panel restyle, nothing else changes.

Designs: work/designs/白平衡偏移_色块边框_4方案.png (cursor 3 「对焦角标」) and 白平衡偏移_四边线条_8方案.png (lines 1 「圆头加粗」).
- the four colour lines: 4 px thick (was 3), rounded ends, 4 px from the grid (was 2), 2 % shorter at each end;
- the cursor: a 9 x 9 square in the colour of its own position (was a red 7 x 7 square) with four white 4 px focus
  corners 15 x 15 round it. Colour = base #96969a + amber / blue part (|a| / 9)^0.6 + green / magenta part (|g| / 9)^0.6
  (tables below, the same model as the design pictures);
- the 绿 / 品红 labels 3 px further out so they clear the thicker lines.

Step 8's popup draw (tools/wbshift.py, wbs_pop at 0x2b6xx in the low code gap) is changed at three places:
- the four strip rects (0x2b73c..0x2b7c2): CALL wbs_strips, JUMP.S over the rest;
- the cursor's li R2 / R3 / R4 + CALL fillr: CALL wbs_cur (R0 / R1 = the cell marker's top-left, R6 / R7 = a / g of the caller);
- the y limits of the 绿 / 品红 text boxes.
New code in free dead code (tools/freespace.py). Saved-value ring, grid, keys, gains: unchanged.

    python3 tools/wbs90.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import infocells as ic
from infocells import call_target
from infopatch import rgb
from pixopts import ROOT, built_image, put
from freespace import free
import wbshift as w

BASE = 0x20000
STEP_NAME = '第 90 步：白平衡偏移的四条线改成圆头粗线，光标改成本位置颜色的色块加白色对焦角标'
WHITE = rgb('#ffffff')
OFF, TH = 4, 4                                   # line distance from the grid, thickness
CUT = round(0.02 * w.GW)                         # shorter at each end
BASE_RGB = (150, 150, 154)
H = lambda h: tuple(int(h[i:i + 2], 16) for i in (1, 3, 5))
BLUE, AMB, GRN, MAG = H('#3d7fe0'), H('#e8a030'), H('#3cb44b'), H('#c848a8')


def deltas(pos, neg):
    out = []
    for v in range(-w.N, w.N + 1):
        c = pos if v > 0 else neg
        f = (abs(v) / w.N) ** 0.6
        out.append(tuple(round(f * (c[i] - BASE_RGB[i])) for i in range(3)))
    return out


DA, DG = deltas(AMB, BLUE), deltas(GRN, MAG)
CORNERS = ((-4, -4, 4, 1), (-4, -4, 1, 4), (7, -4, 4, 1), (10, -4, 1, 4), (-4, 10, 4, 1), (-4, 7, 1, 4), (7, 10, 4, 1), (10, 7, 1, 4))


def colour(a, g):
    """Python model of wbs_cur's colour (canvas word 0xBBGGRR00)"""
    c = [max(0, min(255, BASE_RGB[i] + DA[a + w.N][i] + DG[g + w.N][i])) for i in range(3)]
    return (c[2] << 24) | (c[1] << 16) | (c[0] << 8)


def strips_geom():
    gx0, gy0, gx1, gy1, gw = w.GX0, w.GY0, w.GX1, w.GY1, w.GW
    L = gw - 2 * CUT
    return [(gx0 + CUT, gy0 - OFF - TH, L, TH, w.COL_GREEN), (gx0 + CUT, gy1 + OFF, L, TH, w.COL_MAG),
            (gx0 - OFF - TH, gy0 + CUT, TH, L, w.COL_BLUE), (gx1 + OFF, gy0 + CUT, TH, L, w.COL_AMBER)]


def chunks(G, X):
    def tab(a):
        a.label('tab'); a.data(b''.join(struct.pack('<4b', *d, 0) for d in DA) + b''.join(struct.pack('<4b', *d, 0) for d in DG))

    def geo(a):
        a.label('geo'); a.data(b''.join(struct.pack('<4HI', x, y, ww, hh, col) for x, y, ww, hh, col in strips_geom()))
        a.label('rt'); a.data(bytes((1, 1)))                               # geo + 48
        a.data(bytes(BASE_RGB) + bytes(1))                                  # geo + 50: base RGB
        a.data(b''.join(struct.pack('<2b2B', *c) for c in CORNERS))        # geo + 54: focus corners (dx, dy, w, h)

    def strips(a):
        a.push(7, 5); a.link(0xc)
        a.li('P5', G['geo']); a.li('R7', 4)
        a.label('st_l')
        a.ldw('R0', 'P5', 0); a.ldw('R1', 'P5', 2); a.ldw('R2', 'P5', 4); a.ldw('R3', 'P5', 6); a.ld32('R4', 'P5', 8)
        a.li('P0', G['rt']); a.call(X['rr'])
        a.add7('P5', 12); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('st_l', neg=True)
        a.unlink(); a.pop(7, 5); a.rts()

    def col(a):
        # wbs_col(R0 a, R1 g) -> R0 canvas colour word; R0-R3, P0-P2 used
        a.add7('R0', w.N); a.shl('R0', 2); a.li('P1', G['tab']); a.mov('P0', 'R0'); a.add('P1', 'P1', 'P0')            # P1 = DA[a]
        a.add7('R1', w.N); a.shl('R1', 2); a.li('R0', G['tab'] + 4 * len(DA)); a.add('R0', 'R0', 'R1'); a.mov('P2', 'R0')  # P2 = DG[g]
        a.li('P0', G['geo'] + 50); a.li('R3', 0)                                         # P0 = base RGB bytes
        for i in range(3):
            a.ldb('R0', 'P1', i, signed=True); a.ldb('R1', 'P2', i, signed=True); a.add('R0', 'R0', 'R1')
            a.ldb('R1', 'P0', i); a.add('R0', 'R0', 'R1')
            a.cmp('R0', '<', 0); a.if_cc(f'c_lo{i}', neg=True); a.li('R0', 0); a.label(f'c_lo{i}')
            a.li('R1', 255); a.cmp('R1', '<', 'R0'); a.if_cc(f'c_hi{i}', neg=True); a.mov('R0', 'R1'); a.label(f'c_hi{i}')
            a.shl('R0', (8, 16, 24)[i]); a.or_('R3', 'R3', 'R0')
        a.mov('R0', 'R3'); a.rts()

    def cur(a):
        # R0 / R1 = top-left of the 7 x 7 cell marker, R6 = a, R7 = g (caller's, kept)
        a.push(7, 3); a.link(0xc)
        a.mov('P4', 'R0'); a.mov('P5', 'R1')
        a.mov('R0', 'R6'); a.mov('R1', 'R7'); a.call(G['wbs_col']); a.mov('R4', 'R0')
        a.mov('R0', 'P4'); a.add7('R0', -1); a.mov('R1', 'P5'); a.add7('R1', -1); a.li('R2', 9); a.li('R3', 9)
        a.call(X['fillr'])
        # focus corners: 8 white bars (dx, dy, w, h) from the table after 'rt'
        a.li('P3', G['geo'] + 54); a.li('R5', 8)
        a.label('cu_l')
        a.ldb('R0', 'P3', 0, signed=True); a.mov('R1', 'P4'); a.add('R0', 'R0', 'R1')
        a.ldb('R1', 'P3', 1, signed=True); a.mov('R2', 'P5'); a.add('R1', 'R1', 'R2')
        a.ldb('R2', 'P3', 2); a.ldb('R3', 'P3', 3); a.li('R4', WHITE); a.call(X['fillr'])
        a.add7('P3', 4); a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('cu_l', neg=True)
        a.unlink(); a.pop(7, 3); a.rts()

    return [('tab', tab), ('geo', geo), ('wbs_strips', strips), ('wbs_col', col), ('wbs_cur', cur)]


def place(G0, X, regions):
    G = dict(G0); out = []
    for _ in range(2):
        rs = [list(r) for r in regions]; out = []; newG = dict(G0)
        for name, emit in chunks(G, X):
            probe = Asm(0x100000); emit(probe); n = len(probe.assemble())
            for r in sorted(rs, key=lambda r: r[1] - r[0]):              # smallest piece that fits
                lo = r[0] + (-r[0]) % 4
                if lo + n <= r[1]:
                    a = Asm(lo); emit(a); code = a.assemble(); a.verify(); assert len(code) == n, name
                    out.append((lo, code, a, name)); r[0] = lo + n
                    newG[name] = lo
                    newG.update({k: v for k, v in a.labels.items() if k in ('tab', 'rt', 'geo')})
                    break
            else:
                raise SystemExit(f'no room for {name} ({n} bytes)')
        G = newG
    return out, G


def bits(f):
    a = Asm(0x100000); f(a); return a.assemble()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])

    def find1(seq, what):
        i = img.find(seq); assert i >= 0 and img.find(seq, i + 1) < 0, what; return i + BASE

    lis = lambda x, y, ww, hh, col: bits(lambda a: (a.li('R0', x), a.li('R1', y), a.li('R2', ww), a.li('R3', hh), a.li('R4', col)))
    s0 = find1(lis(w.GX0 - 5, w.GY0, 3, w.GW, w.COL_BLUE), 'blue strip')
    s_end = find1(lis(w.GX0, w.GY0, w.GW, w.GW, w.ROW), 'grid field')
    fillr = call_target(img, s0 + len(lis(w.GX0 - 5, w.GY0, 3, w.GW, w.COL_BLUE)))
    p = s0
    for x, y, ww, hh, col in ((w.GX0 - 5, w.GY0, 3, w.GW, w.COL_BLUE), (w.GX1 + 2, w.GY0, 3, w.GW, w.COL_AMBER),
                              (w.GX0, w.GY0 - 5, w.GW, 3, w.COL_GREEN), (w.GX0, w.GY1 + 2, w.GW, 3, w.COL_MAG)):
        q = lis(x, y, ww, hh, col); assert at(img, p, len(q)) == q, hex(p); p += len(q)
        assert call_target(img, p) == fillr, hex(p); p += 4
    assert p == s_end
    red = bits(lambda a: (a.li('R2', w.CELL - 1), a.li('R3', w.CELL - 1), a.li('R4', w.RED)))
    c0 = find1(red, 'cursor'); c_end = c0 + len(red) + 4
    assert call_target(img, c0 + len(red)) == fillr
    L0, L6, _, _ = ic.helpers(stock)
    X = {'fillr': fillr, 'rr': L6['rr']}
    assert fillr == L0['fillr']
    # the 绿 / 品红 text boxes: li R1, GX0; li R2, y0; li R3, GX1; li P0, y1
    box = lambda y0, y1: bits(lambda a: (a.li('R1', w.GX0), a.li('R2', y0), a.li('R3', w.GX1), a.li('P0', y1)))
    labels = []
    for y0, y1, d in ((w.GY0 - 26, w.GY0 - 6, -3), (w.GY1 + 6, w.GY1 + 26, 3)):
        old = box(y0, y1); new = box(y0 + d, y1 + d); assert len(old) == len(new)
        labels.append((find1(old, f'label box {y0}'), old, new))

    regions = [r for r in free(base_mod, 32)]
    out, G = place({'tab': 0x100000, 'rt': 0x100000, 'geo': 0x100000, 'wbs_strips': 0x100000, 'wbs_col': 0x100000, 'wbs_cur': 0x100000}, X, regions)
    for lo, code, a, name in out:
        assert at(img, lo, len(code)) == at(stock, lo, len(code)), hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 90 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
    print('placed:', ', '.join(f'{n}@{lo:#x}+{len(c)}' for lo, c, _, n in out))

    def site(addr, emit, end, note):
        c = Asm(addr); emit(c)
        nb = c.assemble(); c.verify(); assert addr + len(nb) <= end
        put(m, addr, at(img, addr, len(nb)), nb, '第 90 步：' + note)

    site(s0, lambda c: (c.call(G['wbs_strips']), c.jump_s(s_end)), s_end, '四条颜色线：圆头粗线（wbs_strips），跳过原来的四个矩形')
    site(c0, lambda c: (c.call(G['wbs_cur']), c.jump_s(c_end)), c_end, '光标：本位置颜色的 9×9 色块 + 白色对焦角标（wbs_cur）')
    for addr, old, new in labels:
        put(m, addr, old, new, '第 90 步：「绿」「品红」两个字离格子远 3 像素，让开加粗的线')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    G = build(sys.argv[1], sys.argv[2])
    print({k: hex(v) for k, v in G.items()})
