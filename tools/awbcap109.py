#!/usr/bin/env python3
"""Step 109 (the owner, 2026-12-22: 「可以白平衡的调整也有个度 不要调太多」): AWB 增强 has a limit on how far it moves a photo
away from Leica's own white balance.

Brightness cannot tell dusk from a night scene, so an evening garden (L1000743) still went from 5949 to 4663 K. Now:
    cooler than Leica    at most 16/256 of the warm / cool ratio = 12 mired (5500 -> 5160 K)
    warmer than Leica    at most 29/256 = 20 mired (5500 -> 6180 K, 3900 -> 4230 K)
    green / magenta      at least half of Leica's own, everywhere
    daylight rule of step 107 (not cooler at all, Leica's tint)   from Bv 1 -> 2.5 instead of 2 -> 3.5
The 4400 K floor in the sun (step 105, the pumpkins) comes after the limits and may still move a photo further.
Owner's 308 auto-WB shots: before, 43 were more than 12 mired cooler than Leica and 27 more than 20 mired warmer.

Code: d_lim of step 107 is replaced (new place, the old one gets Leica's bytes back) and calls the new d_cap; two ramps in the
table change.

    python3 tools/awbcap109.py BASE.json OUT.json          test: tools/awbday102test.py OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import awbday102 as D
import awbwarm107 as W
from bfasm import Asm
from freespace import free
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 109 步：AWB 增强的校正有上限（最多冷 12、暖 20 mired，绿紫只调一半）'


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); old = {}
    for n in D.CHUNKS:
        (old[n],) = [p for p in m['patches'] if p.get('note', '').startswith(f'第 107 步：{n}（')]
    tab = lambda r: b''.join(struct.pack('<4i', *x) for x in r); ta, tb = tab(D.RAMPS107), tab(D.RAMPS109)
    G = {k: int(p['addr'], 16) for k, p in old.items()}; G.update(d_keep=0x100000, d_ret=0x100000, d_tab=G['d_ramp'] + len(old['d_ramp']['new']) // 2 - len(ta))
    day = Asm(G['awb_day']); W.chunk('awb_day', G)(day); c0 = day.assemble(); assert at(img, G['awb_day'], len(c0)) == c0
    lim = Asm(G['d_lim']); W.chunk('d_lim', G)(lim); k = len(lim.assemble()); assert at(img, G['d_lim'], k) == lim.assemble()

    new = []; rs = [list(r) for r in free(base_mod, 32)]                            # the old d_lim still counts as taken here
    for name in ('d_cap', 'd_lim'):
        G.setdefault('d_cap', 0x100000); probe = Asm(0x100000); W.chunk(name, G, True)(probe); n = len(probe.assemble())
        r = min((r for r in rs if r[1] - r[0] >= n), key=lambda r: r[1] - r[0]); lo = r[0]; r[0] = (lo + n + 3) & ~3
        a = Asm(lo); W.chunk(name, G, True)(a); code = a.assemble(); a.verify(); assert len(code) == n and at(img, lo, n) == at(stock, lo, n)
        new.append((name, lo, code)); G[name + '_old'] = G[name]; G[name] = lo
    m['patches'].remove(old['d_lim']); assert at(bytes(built_image(m)), G['d_lim_old'], k) == at(stock, G['d_lim_old'], k)
    for name, lo, code in new:
        n = len(code); m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, n).hex(), 'new': code.hex(),
                                            'note': f'第 109 步：{name}（{n} 字节，没人调用的原厂代码，tools/deadcode.py）'})
        print(name, hex(lo), n)
    day = Asm(G['awb_day']); W.chunk('awb_day', G)(day); c1 = day.assemble(); day.verify(); assert len(c1) == len(c0)
    put(m, G['awb_day'], c0, c1, '第 109 步：跳到新的 d_lim')
    put(m, G['d_tab'], ta, tb, '第 109 步：白天从 Bv 1 → 2.5 算起（以前 2 → 3.5）')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
