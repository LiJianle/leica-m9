#!/usr/bin/env python3
"""Step 61 (the owner, 2026-12-18): 「设置里 除了按 menu 按左键也能返回上一级菜单」.

fp_key (tools/filmmenu.py, keys of the MENU list): with a page open (胶片模拟, 画质设置) and no popup, LEFT does what MENU does.
  fp_key compares the key in R5; kl_map turns 'l' into 'm' there. R7, the key handed on to the older code, stays 'l', so LEFT in the
  main list, in popups (the stock already closes them) and in the rows picked in place (previous choice) works as before.

    python3 tools/menuleft.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from filmfx import FAsm as RAsm
from pixopts import ROOT, built_image, put


def bits(fn):
    a = RAsm(0x80000); fn(a); return a.assemble()


BASE, REG = 0x20000, (0xb83d8, 0xb84fc)          # fileio_init_ctor (tools/deadcode.py: no caller; not used by steps 1-60)
STEP_NAME = '第 61 步：子页里按左键返回上一级'


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()

    key = struct.unpack_from('<I', img, 0xfcfc4 - BASE)[0]
    old = bits(lambda c: c.zb('R5', 'R7')) + bits(lambda c: c.li('R0', ord('s'))); k = img.find(old, key - BASE, key - BASE + 0x40) + BASE; assert key < k
    a = RAsm(REG[0])
    a.label('kl_map'); a.zb('R5', 'R7'); a.li('R0', ord('l')); a.cmp('R5', '==', 'R0'); a.li('R0', ord('m')); a.movcc('R5', 'R0'); a.li('R0', ord('s')); a.rts()
    c = a.assemble(); n = a.verify(); assert REG[0] + len(c) <= REG[1]
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert all(q <= REG[0] or p >= REG[1] for p, q in spans) and img[REG[0] - BASE:REG[0] - BASE + len(c)] == stock[REG[0] - BASE:REG[0] - BASE + len(c)]
    m['patches'].append({'file': 'BF547', 'addr': hex(REG[0]), 'orig': stock[REG[0] - BASE:REG[0] - BASE + len(c)].hex(), 'new': c.hex(), 'note': f'第 61 步：kl_map（{len(c)} 字节，没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）'})
    t = Asm(k); t.call(a.labels['kl_map']); nb = t.assemble(); t.verify(); put(m, k, old, nb + bytes(len(old) - 4), '第 61 步：子页里左键当 MENU 用')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(n, 'instructions verified;', len(c), 'bytes; fp_key', hex(k))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
