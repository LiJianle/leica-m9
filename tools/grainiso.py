#!/usr/bin/env python3
"""Step 52: 胶片颗粒 gets weaker as the ISO goes up (the owner, 2026-12-17, build 50 on the camera:
「iso800 的时候轻微的胶片噪点已经非常明显了 优化一下」). The sensor's own noise grows with the ISO, the grain was added
at the same strength on top.

    ISO          <= 320   400   500   640   800   1000  1250  >= 1600
    strength / 16    16    13    11     9     7      6     5      4

How: fx_open (tools/filmfx.py) makes the noise tiles and the two strength tables (SY, SC: 256 x u32, the value in
both halves) when the grain setting changes. Its "made?" test and the call of fx_tiles become CALL gi_tiles:
the key is now  setting + 16 x ISO step  (ISO code of the shot: record + 0x135, 7 = ISO 320, one per third stop),
and after fx_tiles every table value is multiplied by the factor and shifted right by 4. ISO <= 320: factor 16,
tables untouched, files bit-identical to build 50. (Step 62, tools/look800.py: all factors x 0.85, in 1/64.)

    python3 tools/grainiso.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
from bfasm import Asm
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
REG = (0xb874c, 0xb8870)                 # fileio_init_ctor_dup (tools/deadcode.py: no caller; not used by steps 1-51)
FACT = (16, 13, 11, 9, 7, 6, 5, 4)       # ISO code 7 (320 and below), 8, 9 ... 14 and above
ISO_OFF = 0x135 - 0x360                  # info = record + 0x360
STEP_NAME = '第 52 步：胶片颗粒随 ISO 减弱（ISO 320 以下不变，800 是 7/16，1600 以上 1/4）；开颗粒时高画质按 95 存；仿色 Vision3 250D 改名 5207+'


def factor(iso_code):
    return FACT[min(max(iso_code - 7, 0), 7)]


def model_strength(kind, iso_code):
    S, C = fx.model_strength(kind); f = factor(iso_code)
    return (S * f) >> 4, (C * f) >> 4


def code(fx_tiles):
    a = Asm(REG[0])
    # in fx_open: P3 = info, P4 = fx_v, R6 = grain setting 1..3 (kept), R7 kept
    a.label('gi_tiles')
    a.link(0x10)
    a.ldb('R0', 'P3', ISO_OFF, signed=True); a.add7('R0', -7)
    a.li('R1', 0); a.cmp('R0', '<', 0); a.movcc('R0', 'R1')
    a.li('R1', 7); a.cmp('R0', '<=', 'R1'); a.movcc('R0', 'R1', neg=True)
    a.st32('FP', -4, 'R0'); a.shl('R0', 4); a.or_('R0', 'R0', 'R6'); a.st32('FP', -8, 'R0')
    a.ld32('R1', 'P4', fx.V['made']); a.cmp('R0', '==', 'R1'); a.if_cc('gi_r')
    a.mov('R0', 'R6'); a.call(fx_tiles)
    a.ld32('R0', 'FP', -4); a.la('P0', 'gi_f'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.ldb('R2', 'P0', 0)
    a.li('R1', 16); a.cmp('R2', '==', 'R1'); a.if_cc('gi_k')
    a.li('P0', fx.SY); a.li('P1', 512)
    a.label('gi_l')
    a.ldw('R0', 'P0', 0); a.mul('R0', 'R2'); a.lsr('R0', 4); a.mov('R1', 'R0'); a.shl('R1', 16); a.or_('R0', 'R0', 'R1'); a.st32('P0', 0, 'R0')
    a.add7('P0', 4); a.add7('P1', -1); a.cmp('P1', '==', 0); a.if_cc('gi_l', neg=True)
    a.label('gi_k')
    a.ld32('R0', 'FP', -8); a.st32('P4', fx.V['made'], 'R0')
    a.label('gi_r')
    a.unlink(); a.rts()
    a.label('gi_f'); a.data(bytes(FACT))
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    assert fx.SC == fx.SY + 1024
    # fx_open as built (short encodings): R0 = [P4 + made]; CC = R0 == R6; IF CC JUMP +10; R0 = R6; CALL fx_tiles; [P4 + made] = R6
    assert fx.V['made'] == 0x24
    pat = bytes.fromhex('60a2300805180630')
    hits = [i + BASE for i in range(0, len(img) - 14, 2) if img[i:i + 8] == pat and img[i + 12:i + 14] == bytes.fromhex('66b2')]
    assert len(hits) == 1, [hex(h) for h in hits]
    s = hits[0]; fx_tiles = call_target(img, s + 8); assert call_target(img, 0x39a78) <= s < call_target(img, 0x39a78) + 0x100
    old = bytes(img[s - BASE:s + 14 - BASE])
    a = code(fx_tiles); c = a.assemble(); n = a.verify(); assert REG[0] + len(c) <= REG[1], len(c)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert all(q <= REG[0] or p >= REG[1] for p, q in spans) and img[REG[0] - BASE:REG[0] - BASE + len(c)] == stock[REG[0] - BASE:REG[0] - BASE + len(c)]
    for p, q in spans:
        for x in range(p, q - 3, 2):
            assert not (struct.unpack_from('<H', img, x - BASE)[0] >> 8 in (0xe2, 0xe3) and REG[0] <= call_target(img, x) < REG[1]), hex(x)
    m['patches'].append({'file': 'BF547', 'addr': hex(REG[0]), 'orig': stock[REG[0] - BASE:REG[0] - BASE + len(c)].hex(), 'new': c.hex(),
                         'note': f'第 52 步：gi_tiles，颗粒强度按 ISO 缩小（{len(c)} 字节，没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）'})
    t = Asm(s); t.call(a.labels['gi_tiles'])
    nb = t.assemble(); t.verify(); nb += bytes(10); assert len(nb) == 14                # five NOPs (0x0000)
    put(m, s, old, nb, '第 52 步：颗粒的强度表改由 gi_tiles 准备（带 ISO）')
    # ---- JPEG 高画质 (99) under grain: step 45 used 97, now 95 (the owner: long wait after a shot). The grain covers what
    # the higher quality would keep; the file is about 30 % smaller, so encoding and writing are faster.
    q0, q1 = bytes.fromhex('02e1610042e10000'), bytes.fromhex('02e15f0042e10000')              # R2 = 97 -> R2 = 95
    f0 = call_target(img, 0x39a78) - BASE; i = img.find(q0, f0, f0 + 0x80); assert i > 0 and img.count(q0, f0, f0 + 0x100) == 1
    put(m, i + BASE, q0, q1, '第 52 步：开颗粒时高画质按 95 存（原来 97）')
    # ---- the look "Vision3 250D" is now called "5207+" (the owner, 2026-12-17). Same place, shorter text; the INFO card
    # showed the last four letters ("250D", fm_tr adds 8 to the pointer): now the whole name.
    from playjpg import bits
    old_n, new_n = b'Vision3 250D\0', b'5207+\0'.ljust(13, b'\0'); assert img.count(old_n) == 1
    x = img.find(old_n) + BASE; put(m, x, old_n, new_n, '第 52 步：仿色 Vision3 250D 改名 5207+')
    h, t2 = bits(lambda c: (c.li('R1', x), c.cmp('R0', '==', 'R1'))), bits(lambda c: (c.add7('R0', 8), c.rts()))
    assert img.count(h) == 1; i = img.find(h); j = img.find(t2, i); assert 0 < j - i < 24
    put(m, j + BASE, t2, bits(lambda c: (c.add7('R0', 0), c.rts())), '第 52 步：INFO 卡片上写整个名字 5207+')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(n, 'instructions verified; gi_tiles', hex(a.labels['gi_tiles']), len(c), 'of', REG[1] - REG[0], 'bytes; site', hex(s), 'fx_tiles', hex(fx_tiles))


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
