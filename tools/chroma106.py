#!/usr/bin/env python3
"""Step 106 (2026-12-22, seen on the owner's own photos): the shadow lift of step 104 no longer turns dark areas slightly green.

Fault: the image chip rounds Cb and Cr down when it makes the JPG colours (Process_FPGA_YCrCb, `>> 14`), so grey is 127.5 on
average, not 128; checked on nine of the owner's stock JPGs: both 0.3-0.8 low. Step 104 scaled the colour around 128 and so
doubled this error in the darkest areas: -0.5 -> -1 in Cb and Cr, a green cast at brightness 15-40.

Now: colour = ((p x 128 x s) + 8192 - (16321 x s)) >> 6 (products Q14 -> / 2, rounded), s = 1..2: scaled around 127.5.
Exact grey (128: black and white, burnt-out) stays 128 for every s, s = 1 changes nothing.

lv_co (step 104) is replaced: new place in free code, the old place gets Leica's bytes back, the jump in lv_pr goes to the new one.

    python3 tools/chroma106.py BASE.json OUT.json          test: tools/local104test.py OUT.json
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import local104 as L
from bfasm import Asm, regnum
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 106 步：按区域提亮时颜色不再微微偏绿'


class CAsm(L.LAsm):
    def vasr(self, d, s, n): self._d32(0xc681, regnum(d)[1] << 9 | (-n & 0x3f) << 3 | regnum(s)[1], f'{d} = {s} >>> 0x{n:x} (V);')


def code(a):
    # R5 = factors right, left (Q14); R4 = 0x40004000; R7 = 0x00ff00ff; P2 = Cb (Cr + 64), two lines of two units
    a.label('lv_co')
    a.li('R0', 0x3fc13fc1); a.vmul('R0', 'R0', 'R5'); a.lsr('R4', 1); a.vsub('R4', 'R4', 'R0'); a.li('R2', 0); a.li('P0', 2); a.loop('pr_1', 'pr_e', 0, 'P0')
    a.label('pr_1')
    for o in (0, 64):
        a.ld32('R0', 'P2', o); a.and_('R1', 'R0', 'R7'); a.lsr('R0', 8); a.and_('R0', 'R0', 'R7')
        for r in ('R1', 'R0'): a.shl(r, 7); a.vmul(r, r, 'R5'); a.vadd(r, r, 'R4'); a.vasr(r, r, 6); a.vmax(r, r, 'R2'); a.vmin(r, r, 'R7')
        a.shl('R0', 8); a.or_('R0', 'R0', 'R1'); a.st32('P2', o, 'R0')
    a.label('pr_e'); a.add7('P2', 8)
    a.rts()


def check_model():
    s = np.arange(0x4000, 0x7fff); p = np.arange(256)
    assert (L.chroma106(np.int64(128), s) == 128).all() and (L.chroma106(p, np.int64(0x4000)) == p).all()


def build(base_mod, out_mod):
    check_model(); m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); one = lambda t: [p for p in m['patches'] if f'第 104 步：按区域提亮 {t}（' in p.get('note', '')]
    (co,), (un,) = one('co'), one('un'); old = int(co['addr'], 16); lo = int(un['addr'], 16); n = len(un['new']) // 2
    site = [x for x in range(lo, lo + n - 2, 2) if img[x + 1 - BASE] == 0xe2 and call_target(img, x) == old]; assert len(site) == 1, [hex(x) for x in site]
    a = CAsm(0x100000); code(a); size = len(a.assemble()); fit = sorted((y - x, x) for x, y in free(base_mod, 32) if y - x >= size); assert fit, size
    x = fit[0][1]; a = CAsm(x); code(a); c = a.assemble(); a.verify(); assert at(img, x, size) == at(stock, x, size)
    m['patches'].remove(co); assert at(bytes(built_image(m)), old, len(co['new']) // 2) == at(stock, old, len(co['new']) // 2)
    m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': at(stock, x, size).hex(), 'new': c.hex(), 'note': f'第 106 步：按区域提亮 co（{size} 字节，没人调用的原厂代码，tools/deadcode.py；代替第 104 步的 co，原处改回原厂）'})
    j = Asm(site[0]); j.jump_l(x); nb = j.assemble(); j.verify(); put(m, site[0], at(img, site[0], 4), nb, '第 106 步：lv_pr 跳到新的 co')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(f'co {old:#x} -> {x:#x}, {size} bytes; jump at {site[0]:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
