#!/usr/bin/env python3
"""Step 88 (test build): the INFO page shows what the main program knows about the main switch (the owner, 2026-12-20:
「拨到 C 档时可以开启自定义的参数……其实就是个人配置」). Before C can load a profile we must know WHEN the camera learns the switch
position: the top-cover controller reports it in status message 91 (low nibble of byte 0x13, decoded by 0x3e7bc into the global
body object 0x250a00 + 0x453c: 1 single, 2 self-timer, 3 continuous, -1 unknown; 0x3fa42 resets it to -1). Byte +0x458c of the
same object is 1 while that status is valid. Nothing is changed in shooting: only the INFO page draw slot 0xfcd08 points at a
wrapper that calls the current draw and then prints, bottom right, e.g. 「SW C  V1」.

Dead code 0x8b7c0..0x8b878 (tiff_read_type8_b/c, tools/deadcode.py).

    python3 tools/swprobe88.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from filmfx import FAsm
from infocells import call_target
from infopatch import rgb
from pixopts import ROOT, built_image, put

BASE, LO, HI = 0x20000, 0x8b7c0, 0x8b878
SLOT_DRAW, CANVAS, DRAW_TEXT, SPRINTF = 0xfcd08, 0x25676c, 0x8928c, 0xc5a60
SWITCH, VALID = 0x250a00 + 0x453c, 0x250a00 + 0x458c
FONT = 2
STEP_NAME = '第 88 步（测试版）：INFO 页右下角显示主程序读到的开关位置'


def code(draw):
    a = FAsm(LO)
    a.push(6, 4); a.link(0x60)
    a.call(draw)                                    # the current INFO page, R0 = this unchanged
    a.li('P5', SWITCH); a.ld32('R7', 'P5', 0); a.ldb('R6', 'P5', VALID - SWITCH)
    a.add7('R7', 1); a.cmp('R7', '<=u', 5); a.if_cc('ok')
    a.li('R7', 0)
    a.label('ok'); a.shl('R7', 1); a.la('R2', 'names'); a.add('R2', 'R2', 'R7')
    a.st32('SP', 0xc, 'R6')
    a.mov('R0', 'FP'); a.add7('R0', -0x40); a.la('R1', 'fmt'); a.call(SPRINTF)
    a.li('R0', 226); a.st32('FP', -0x10, 'R0'); a.li('R0', 208); a.st32('FP', -0xc, 'R0')
    a.li('R0', 320); a.st32('FP', -0x8, 'R0'); a.li('R0', 240); a.st32('FP', -0x4, 'R0')
    a.li('R0', FONT); a.st32('SP', 0xc, 'R0'); a.li('R0', rgb('#ff3030')); a.st32('SP', 0x10, 'R0')
    a.li('R0', 5); a.st32('SP', 0x14, 'R0')
    a.li('P0', CANVAS); a.ld32('R0', 'P0', 0); a.mov('R1', 'FP'); a.add7('R1', -0x40)
    a.mov('R2', 'FP'); a.add7('R2', -0x10); a.call(DRAW_TEXT)
    a.unlink(); a.pop(6, 4); a.rts()
    a.align(4)
    a.label('names'); a.data(b'?\0?\0S\0T\0C\0O\0')
    a.label('fmt'); a.data(b'SW %s V%d\0')
    c = a.assemble(); print('swprobe', len(c), 'of', HI - LO, a.verify()); assert LO + len(c) <= HI
    return c


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    draw = struct.unpack_from('<I', img, SLOT_DRAW - BASE)[0]; assert draw == 0xcc9f0, hex(draw)
    assert at(img, LO, HI - LO) == at(stock, LO, HI - LO)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert all(q <= LO or p >= HI for p, q in spans)
    jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]
    assert not any(LO <= t < HI and not LO <= x < HI for x, t in jumps)
    c = code(draw)
    m['patches'].append({'file': 'BF547', 'addr': hex(LO), 'orig': at(stock, LO, len(c)).hex(), 'new': c.hex(),
                         'note': f'第 88 步（测试版）：INFO 页画完后显示开关位置（{len(c)} 字节，没人调用的原厂代码 {LO:#x}–{HI:#x}）'})
    put(m, SLOT_DRAW, at(img, SLOT_DRAW, 4), struct.pack('<I', LO), '第 88 步（测试版）：INFO 页 draw 先经过开关显示')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
