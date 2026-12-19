#!/usr/bin/env python3
"""Step 48: the small picture gets exactly the colours of the JPG (owner, 2026-12-17: 「回放里 现在缩略图和最终加载出来的图
颜色很明显不一样」「感觉缩略图的颜色变化很大 放大后变化小一点」).

Cause: a film look has two colour matrices; the image chip picks one per pixel (G <= R: the first, else the second).
The small picture (BF547 thumb_line_to_rgb 0xafa24) has room for one, step 45 gave it the mean of the two. Neutral
and pale colours agree, saturated and warm ones do not: lamp orange dE 5-20, red 22-36, leaves up to 10.

Fix: with a look on, the line is rendered by lt_line: the same gains and shading as the stock loop, then the matrix
of the pair per pixel, read from the same LUTS entry that the image chip reads. No look, monochrome, DNG only:
lt_cur = 0 and the stock loop runs.
    0xb00a8  CALL lk_mat -> CALL lt_mat (finds the pair of this shot, then lk_mat as before)
    0xafa24  first 4 bytes -> JUMP.L lt_line
Code: 0x91570 (memdma_drv_ctor2) and 0x90450 (gptimer_ctor2 / _dtor2); tools/deadcode.py: no caller, no pointer, never run.

Also: the look is called "Vision3 250D" (owner, 2026-12-17). The string is one byte longer than the old one, so it is a
new string in REG2; the option table and fm_tr (tools/filmmenu.py: 250D on the INFO card) point to it.

    python3 tools/thumbpair.py mods/m9-plus/mod-menu47.json mods/m9-plus/mod-menu48.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmlook as fl
from bfasm import Asm
from infocells import call_target
from pixopts import ROOT, built_image, put
from playjpg import bits

BASE = 0x20000
REG = (0x91570, 0x916ac)          # lt_line
REG2 = (0x90450, 0x90580)         # lt_cur, lt_mat
LINE, MAT = 0xafa24, 0xb00a8
HDR2 = 0xb44
OLDNAME, NAME, CARD = b'Vision 250D', b'Vision3 250D', b'250D'
STEP_NAME = '第 48 步：缩略图按像素选仿色矩阵，颜色和 JPG 一致；Vision 250D 改名 Vision3 250D'


def code(lk_is, lk_mat):
    a = Asm(REG2[0])
    a.label('lt_cur'); a.data(bytes(4))                           # matrix pair of the picture being made, 0 = stock
    # CALL at 0xb00a8 (R0 obj, R1 cs, R2 saturation, caller [SP+0xc]: all kept for lk_mat), P3 = thumbproc
    a.label('lt_mat')
    a.link(0x1c); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2')
    a.call(lk_is); a.mov('R0', 'R3'); a.cmp('R0', '==', 0); a.if_cc('lt_set')
    a.ld32('R0', 'FP', -4); a.li('R1', 0); a.li('R2', 0); a.st32('SP', 0xc, 'R1'); a.call(fl.GET)      # = LUTS + hdr[1]
    a.cmp('R0', '==', 0); a.if_cc('lt_set')
    a.ld32('P0', 'P3', 0x4200)
    a.ldb('R1', 'P0', 0x13a, signed=True); a.mov('R2', 'R1'); a.shl('R2', 2); a.add('R1', 'R1', 'R2')
    a.ldb('R2', 'P0', 0x137, signed=True); a.add('R1', 'R1', 'R2'); a.li('R2', 36); a.mul('R1', 'R2')
    a.add('R0', 'R0', 'R1'); a.li('R1', HDR2 - fl.TABS); a.add('R0', 'R0', 'R1')
    a.label('lt_set')
    a.la('P1', 'lt_cur'); a.st32('P1', 0, 'R0')
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -12)
    a.unlink(); a.jump_l(lk_mat)

    a.align(4); a.label('lt_name'); a.data(NAME + b'\0')
    b = a; b.assemble(); cur = b.labels['lt_cur']; a = Asm(REG[0])
    # entry of thumb_line_to_rgb (R0 obj, R1 line): 320 pixels R,G,B u16 -> u8 in place
    a.label('lt_line')
    a.li('P0', cur); a.ld32('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_cc('ll_new', neg=True)
    a.mov('P1', 'R0'); a.push(4, 3); a.jump_l(LINE + 4)
    a.label('ll_new')
    a.push(4, 3); a.link(0x10)
    a.mov('P1', 'R0'); a.mov('P3', 'R3')                          # P3 = pair
    a.li('R2', 1920); a.mul('R1', 'R2'); a.ld32('R2', 'P1', 0x4208); a.add('R1', 'R1', 'R2')
    a.mov('P4', 'R1'); a.mov('P0', 'R1')                          # source, output
    a.li('R0', 0x2580); a.add('R0', 'R0', 'R2'); a.mov('P5', 'R0')          # shading, u8 per channel
    a.li('R0', 0x2940); a.add('R0', 'R0', 'R2'); a.st32('FP', -4, 'R0')     # tone table
    a.li('R0', 320); a.st32('FP', -8, 'R0')
    a.label('ll_px')
    for i, r in enumerate(('R4', 'R5', 'R6')):                    # v = min(raw * gain >> 14) * shade >> 6, 0xffff)
        a.ldw(r, 'P4', 2 * i); a.ld32('R0', 'P1', 0x42b0 + 4 * i); a.mul(r, 'R0'); a.lsr(r, 14)
        a.ldb('R0', 'P5', i); a.mul(r, 'R0'); a.asr(r, 6)
        a.li('R0', 0xffff); a.cmp(r, '<=', 'R0'); a.movcc(r, 'R0', neg=True)
    a.mov('P2', 'P3'); a.cmp('R5', '<=', 'R4'); a.if_cc('ll_m'); a.add7('P2', 18)
    a.label('ll_m')
    a.li('R7', 3)
    a.label('ll_ch')
    a.ldw('R1', 'P2', 0, signed=True); a.mul('R1', 'R4')
    a.ldw('R0', 'P2', 2, signed=True); a.mul('R0', 'R5'); a.add('R1', 'R1', 'R0')
    a.ldw('R0', 'P2', 4, signed=True); a.mul('R0', 'R6'); a.add('R1', 'R1', 'R0')
    a.add7('P2', 6); a.asr('R1', 18)
    a.li('R0', 0); a.cmp('R1', '<', 0); a.movcc('R1', 'R0')
    a.li('R0', 2047); a.cmp('R1', '<=', 'R0'); a.movcc('R1', 'R0', neg=True)
    a.ld32('R0', 'FP', -4); a.add('R1', 'R1', 'R0'); a.mov('R3', 'P2'); a.mov('P2', 'R1'); a.ldb('R1', 'P2', 0); a.mov('P2', 'R3')
    a.stb('P0', 0, 'R1'); a.add7('P0', 1)
    a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('ll_ch', neg=True)
    a.add7('P4', 6); a.add7('P5', 3)
    a.ld32('R0', 'FP', -8); a.add7('R0', -1); a.st32('FP', -8, 'R0'); a.cmp('R0', '==', 0); a.if_far('ll_px', neg=True)
    a.unlink(); a.pop(4, 3); a.rts()
    return b, a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    lk_mat = call_target(img, MAT); lk_is = call_target(img, lk_mat + 4)
    assert at(LINE, 4).hex() == '0832e305'                        # P1 = R0; [--SP] = (R7:4, P5:3)
    # the matrix pair sits where the image chip looks for it: hdr[2] + 36 (5 cs + saturation byte)
    luts = open(os.path.join(ROOT, 'mods', 'm9-plus', fl.LUTS_OUT), 'rb').read()
    assert struct.unpack_from('<II', luts, 4) == (fl.TABS, HDR2)
    out = []; L = {}; n = 0
    for (lo, hi), a in zip((REG2, REG), code(lk_is, lk_mat)):
        new = a.assemble(); n += a.verify(); L.update(a.labels); assert lo + len(new) <= hi, len(new); out.append((lo, hi, new))
    for p in m['patches']:
        if p['file'] == 'BF547':
            x = int(p['addr'], 16); e = x + len(p['new']) // 2
            assert all(e <= lo or x >= hi for lo, hi in (REG, REG2, (LINE, LINE + 4))), hex(x)

    def add(addr, b, note):
        m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': at(addr, len(b)).hex(), 'new': b.hex(), 'note': '第 48 步：' + note})
    for lo, hi, new in out:
        add(lo, new, f'新代码（{len(new)} / {hi - lo} 字节，没人调用的原厂代码）')
    c = Asm(LINE); c.jump_l(L['lt_line']); b = c.assemble(); c.verify(); add(LINE, b, '缩略图逐行上色：有仿色时按像素选矩阵')
    c = Asm(MAT); c.call(L['lt_mat']); b = c.assemble(); c.verify()
    hit = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) <= MAT < int(p['addr'], 16) + len(p['new']) // 2]
    assert len(hit) == 1; p = hit[0]; o = 2 * (MAT - int(p['addr'], 16)); p['new'] = p['new'][:o] + b.hex() + p['new'][o + 8:]
    p['note'] += '；第 48 步：先找这张照片的一对矩阵'

    # ---- the name
    def inside(addr, old, b, note):
        assert len(old) == len(b) and at(addr, len(old)) == old, hex(addr); put(m, addr, old, b, '第 48 步：' + note)
    old = img.find(OLDNAME + b'\0') + BASE; new = L['lt_name']; assert img.count(OLDNAME) == 1
    w = struct.pack('<I', old); assert img.count(w) == 1
    inside(img.find(w) + BASE, w, struct.pack('<I', new), '名字改成 Vision3 250D')
    h, t = bits(lambda a: (a.li('R1', old), a.cmp('R0', '==', 'R1'))), bits(lambda a: (a.add7('R0', OLDNAME.index(CARD)), a.rts()))
    assert img.count(h) == 1; x = img.find(h); y = img.find(t, x); assert 0 < y - x < 24
    inside(x + BASE, h, bits(lambda a: (a.li('R1', new), a.cmp('R0', '==', 'R1'))), 'INFO 卡片上仍写 250D')
    inside(y + BASE, t, bits(lambda a: (a.add7('R0', NAME.index(CARD)), a.rts())), 'INFO 卡片上仍写 250D')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(n, 'instructions verified,', [(hex(lo), len(b), 'of', hi - lo) for lo, hi, b in out], {k: hex(v) for k, v in L.items() if k.startswith('lt_')}, 'lk_is', hex(lk_is), 'lk_mat', hex(lk_mat))
    return L


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
