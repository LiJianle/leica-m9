#!/usr/bin/env python3
"""Step 86b: right-aligned values ignore trailing spaces (the owner, 2026-12-19: 「set 页面的最后一个 用户个人设定的名字要右对齐
现在好像是因为预设的长度右边空了一些没有右对齐」).

A profile name always has 10 characters; unused ones are spaces ('Profile 1 '). Step 65's vr_wid measured them too, so the visible
name ended one space short of the right margin. Now the value width is measured by vr_tw2: the width of the text minus the width
of its trailing spaces (the trailing part is itself a string of spaces, measured as it is). Only that one call in vr_wid changes.
Dead code 0xc209c..0xc2180 (tools/deadcode.py).

    python3 tools/profright86.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from filmfx import FAsm
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE, LO, HI = 0x20000, 0xc209c, 0xc2180
VR_TW, CALL_SITE = 0x89e18, 0xc4428               # step 65: vr_tw, its call for the value text in vr_wid
STEP_NAME = '第 86 步：右对齐的值不算末尾空格（个人设定名字靠右）'


def code():
    a = FAsm(LO)
    # vr_tw2(R1 text, R2 font) -> R0 width without trailing spaces
    a.push(6, 3); a.link(0xc)
    a.mov('P5', 'R1'); a.mov('R7', 'R2'); a.call(VR_TW); a.mov('R6', 'R0')
    a.mov('P4', 'P5')
    a.label('t_end'); a.ldb('R0', 'P4', 0); a.cmp('R0', '==', 0); a.if_cc('t_back'); a.add7('P4', 1); a.jump_s('t_end')
    a.label('t_back'); a.mov('P3', 'P4')
    a.label('t_sp'); a.cmp('P3', '==', 'P5'); a.if_cc('t_cut'); a.ldb('R0', 'P3', -1); a.li('R1', 32); a.cmp('R0', '==', 'R1'); a.if_cc('t_cut', neg=True)
    a.add7('P3', -1); a.jump_s('t_sp')
    a.label('t_cut'); a.cmp('P3', '==', 'P4'); a.if_cc('t_ret')            # no trailing spaces
    a.mov('R1', 'P3'); a.mov('R2', 'R7'); a.call(VR_TW); a.sub('R6', 'R6', 'R0'); a.li('R0', 0); a.max_('R6', 'R6', 'R0')
    a.label('t_ret'); a.mov('R0', 'R6'); a.unlink(); a.pop(6, 3); a.rts()
    c = a.assemble(); print('vr_tw2', len(c), 'of', HI - LO, a.verify()); assert LO + len(c) <= HI
    return c


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    assert call_target(img, CALL_SITE) == VR_TW, hex(call_target(img, CALL_SITE) or 0)
    assert at(img, LO, HI - LO) == at(stock, LO, HI - LO)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert all(q <= LO or p >= HI for p, q in spans)
    jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]
    assert not any(LO <= t < HI and not LO <= x < HI for x, t in jumps)
    c = code()
    m['patches'].append({'file': 'BF547', 'addr': hex(LO), 'orig': at(stock, LO, len(c)).hex(), 'new': c.hex(),
                         'note': f'第 86 步：vr_tw2 量宽度时去掉末尾空格（{len(c)} 字节，没人调用的原厂代码 {LO:#x}–{HI:#x}）'})
    t = Asm(CALL_SITE); t.call(LO); nb = t.assemble(); t.verify()
    put(m, CALL_SITE, at(img, CALL_SITE, len(nb)), nb, '第 86 步：值的宽度不算末尾空格')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
