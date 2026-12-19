#!/usr/bin/env python3
"""Step 85b: ISO in the middle of the playback top bar (the owner, 2026-12-19: 「回放页顶栏 iso 需要居中」).

The playback screen's top bar (step 6 hb6_draw, behind step 15's ph_head) has the stock labels: +0x110 shutter speed
(moved to x0 + 26 by step 6), +0x1d8 ISO (stock x), +0x2a0 picture counter (right edge x1 - 8). New wrapper hc in front
of the header draw slot 0xfce40: the old draw first, then on the playback screen only (same test as hb6_draw: style
+0x368 == 1, parent vtable 0xfcd3c) the ISO label's x (+0x24) = (x0 + x1 - text width) / 2, width with FONT1 through
step 6's labtext / tw. The labels draw after the bar, so the new x is used at once; every other header: unchanged.
Code in dead stock code 0x8db7c..0x8dc60 (tools/deadcode.py).

    python3 tools/isocenter85.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from filmfx import FAsm
from menupatch import FONT1, IS_VISIBLE
from pixopts import ROOT, built_image
import pinfopatch

BASE = 0x20000
SLOT, OLD = 0xfce40, 0xd3be6                  # header draw slot -> step 15 ph_head (-> step 6 hb6_draw)
VT_PLAY, ISO = 0xfcd3c, 0x1d8
REG = (0x8db7c, 0x8dc60)
STEP_NAME = '回放顶栏 ISO 居中'


def hook(a, labtext, tw):
    a.label('hc')
    a.push(4, 3); a.link(0xc)
    a.mov('P5', 'R0'); a.call(OLD); a.mov('R7', 'R0')
    a.ld32('R0', 'P5', 0x368); a.cmp('R0', '==', 1); a.if_cc('hc_r', neg=True)
    a.ld32('P1', 'P5', 0x3c); a.cmp('P1', '==', 0); a.if_cc('hc_r')
    a.ld32('R0', 'P1', 0); a.li('R1', VT_PLAY); a.cmp('R0', '==', 'R1'); a.if_cc('hc_r', neg=True)
    a.li('P4', ISO); a.add('P4', 'P4', 'P5')
    a.mov('R0', 'P4'); a.call(IS_VISIBLE); a.zb('R0', 'R0'); a.cmp('R0', '==', 0); a.if_cc('hc_r')
    a.mov('R0', 'P4'); a.call(labtext); a.li('R1', FONT1); a.call(tw)
    a.ld32('R1', 'P5', 0x14); a.ld32('R2', 'P5', 0x1c); a.add('R1', 'R1', 'R2'); a.sub('R1', 'R1', 'R0'); a.asr('R1', 1)
    a.st32('P4', 0x24, 'R1')
    a.label('hc_r')
    a.mov('R0', 'R7'); a.unlink(); a.pop(4, 3); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    L0, L6 = pinfopatch.helpers(bytearray(stock))
    labtext, tw = L6['labtext'], L6['tw']
    assert struct.unpack_from('<I', img, SLOT - BASE)[0] == OLD
    lo, hi = REG
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert at(img, lo, hi - lo) == at(stock, lo, hi - lo) and all(q <= lo or p >= hi for p, q in spans)
    assert not any(lo <= struct.unpack_from('<I', img, i)[0] < hi for i in range(0, len(img) - 4, 2))
    a = FAsm(lo); hook(a, labtext, tw); c = a.assemble(); a.verify(); assert lo + len(c) <= hi
    m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(),
                         'note': f'第 85 步：hc 回放顶栏 ISO 居中（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}，tools/deadcode.py）'})
    from pixopts import put
    put(m, SLOT, struct.pack('<I', OLD), struct.pack('<I', lo), '第 85 步：顶栏绘制先经过 hc（回放页 ISO 居中）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('hc', hex(lo), len(c), 'of', hi - lo)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
