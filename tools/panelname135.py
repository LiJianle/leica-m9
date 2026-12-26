#!/usr/bin/env python3
"""Step 135 (the owner, 2026-12-26): 「delete 页面顶上的文字稍微小一点点 可能 10%」, 「放大的点阵字要排版正确 对齐 现在我选到 jpg 精细 细字往上了点」.

1. The name at the top of the DELETE panel: 24 px in place of 26, capitals 16 px in place of 18 (four characters: 96 px wide in place of 106),
   and 5 px lower (「顶上的标题稍微往下一点点」): its middle at y 25.
2. The Chinese characters of the large value: all on one middle line (tools/dotfont117.py middle()). They are Leica's own 1 bit characters, which sit higher or
   lower than each other by a dot row: 精 / 细, 阴 / 影, 年 / 日, 无 / 码 ...

In FONT1 only the pictures behind the same codes change; the program centres by the widths in the font. In the program: the height of the name in pd_head, for
the large letters and for a name written in FONT2 (languages without large letters).

    python3 tools/panelname135.py mods/m9-plus/mod-menu134.json mods/m9-plus/mod-menu135.json        test: tools/panel117test.py, pick132test.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dotfont117 as dot
import panelfont126 as pf
from fix98 import holes
from infocells import BASE
from menupatch import WHITE
from panel126 import NAME_W, NAME_Y, Asm
from pixopts import built_image, put
from xpanel92 import FONT1, FONT2

MARK = '第 135 步'
DOWN = 5
STEP_NAME = MARK + '：DELETE 面板顶上的名字缩小约 10 %、往下 5 点，放大的点阵汉字对齐到同一条中线'


def large(): return {c: g for c, g in pf.build().items() if any(c in pf.codes(x, pf.BIG) for x in pf.ASC + list(pf.HAN))}


def value(): return {c: g for c, g in dot.all_glyphs().items() if dot.HAN <= c < dot.HAN + dot.CUT * len(dot.ZH)}


def fonts(src):
    """FONT1 with the large name and the characters of the value drawn again, in the same codes"""
    f = bytearray(src); cnt, tab = struct.unpack_from('<2I', f, len(f) - 12); old = {**large(), **value()}; pf.smaller(); dot.align(); G = {**large(), **value()}; assert G.keys() == old.keys(); total = 0
    same = lambda a, b: a[:3] == b[:3] and (a[3] is None) == (b[3] is None) and (a[3] is None or a[3].shape == b[3].shape and (a[3] == b[3]).all())
    for c, (adv, dx, dy, al) in old.items():                       # the font holds step 134's letters, as built
        e = tab + 12 * c; assert f[e + 2] == f[e + 3] == 1 and f[e + 4] == adv, hex(c); o = int.from_bytes(f[e + 5:e + 8], 'little')
        assert (o == 0) == (al is None) and (al is None or f[o:o + 4 + al.size] == struct.pack('<bbBB', dx, dy, al.shape[1], al.shape[0]) + al.tobytes()), hex(c)
        if same(G[c], old[c]): del G[c]; continue
        f[e + 5:e + 8] = bytes(3)
    H = holes(f)
    for c, (adv, dx, dy, al) in sorted(G.items(), key=lambda t: -(t[1][3].size if t[1][3] is not None else 0)):
        e = tab + 12 * c; assert 0 < adv < 256; f[e + 4] = adv
        if al is None: continue
        h, w = al.shape; assert -128 <= dx < 128 and 0 <= dy < 128; d = struct.pack('<bbBB', dx, dy, w, h) + al.tobytes(); k = min((x for x in H if x[1] - x[0] >= len(d)), key=lambda x: x[1] - x[0], default=None); assert k, len(d)
        o = k[0]; k[0] += len(d); f[o:o + len(d)] = d; total += len(d); f[e + 5:e + 8] = o.to_bytes(3, 'little')
    assert len(f) == len(src) and f[-20:] == src[-20:]; print(f'FONT1: {len(G)} strips, {total} bytes'); return bytes(f)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); d = os.path.dirname(os.path.abspath(base_mod)); assert '第 134 步' in m['name'] and MARK not in m['name']; pf.new_name()
    f = fonts(open(os.path.join(d, m['replace']['GUI/FONT1']), 'rb').read()); open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), 'FONT1-t135'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t135'
    img = bytes(built_image(m)); enc = lambda *f: (lambda a: ([a.li(*x) for x in f], a.assemble())[1])(Asm(0x90000))
    for pre, y, rest in (((), NAME_Y - pf.BMID, (('R3', FONT1), ('R4', WHITE))), ((('R1', 160),), NAME_Y - 13, (('R3', FONT2), ('P0', NAME_W)))):
        code = enc(*pre, ('R2', y), *rest); assert img.count(code) == 1; o, n = enc(('R2', y)), enc(('R2', y + DOWN)); assert len(o) == len(n) == 2
        put(m, img.find(code) + BASE + len(enc(*pre)) if pre else img.find(code) + BASE, o, n, f'{MARK}：DELETE 面板的名字往下 {DOWN} 点（pd_head）')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
