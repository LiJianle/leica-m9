#!/usr/bin/env python3
"""Step 107 (the owner, 2026-12-22, on the pictures of the woods L1000684 / L1000689: 「这俩感觉好像不如原图」): in daylight
AWB 增强 no longer makes a photo cooler than Leica does, and keeps Leica's green / magenta balance.

Fault: warm evening light and leaves fill the picture, so the search for grey surfaces calls them a colour cast: 5969 -> 4739 K,
5661 -> 4654 K, and because leaves are green, up to 0.09 EV too magenta (purple tree trunks). Step 102 only stopped values that
cannot exist at that brightness (low limit 5200 K at Bv 4.5).

Now, with Bv = the camera's own scene brightness and f = "not lamp light" (step 102: 0 up to 3800 K of Leica, 1 from 4600 K):
    low limit    2600 K at Bv 2 -> Leica's own value at Bv 3.5 (was 2600 K at Bv 3 -> 5200 K at 4.5)
    tint         back to Leica's own by f x (0 at Bv 2 -> 1 at Bv 3.5)
Photos may still become warmer than Leica's (shade, blue sky). Lamps, night (Bv <= 2) and the 4400 K floor in the sun: as before.
Of the owner's 308 auto-WB shots 63 change by more than 2 mired.

Code: the four pieces of step 102 are replaced: same frame, new places, the old places get Leica's bytes back.

    python3 tools/awbwarm107.py BASE.json OUT.json          test: tools/awbday102test.py OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import awbday102 as D
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 107 步：AWB 增强在白天不再比原厂偏冷，绿紫倾向按原厂（傍晚的树林保住暖色）'


def chunk(name, G, cap=False):                             # cap: with the limits of step 109 (tools/awbcap109.py)
    def lim(a):                                            # R6 = the limited ratio, FP - 0x14 = weight of Leica's tint
        a.label('d_lim')
        a.li('P0', G['d_tab'])
        a.call(G['d_ramp']); a.mov('R4', 'R0')                                                   # low
        a.ld32('R0', 'FP', -0x14); a.call(G['d_ramp']); a.mov('R5', 'R0')
        a.ld32('R0', 'FP', -0x14); a.call(G['d_ramp']); a.add('R5', 'R5', 'R0')                  # high
        a.ld32('R0', 'FP', -0x14); a.call(G['d_ramp']); a.st32('FP', -0x18, 'R0'); a.mov('R7', 'R0')
        a.ld32('R0', 'FP', -0x10); a.call(G['d_ramp']); a.cmp('R7', '<', 'R0'); a.movcc('R7', 'R0')    # f
        a.ld32('R0', 'FP', -0x14); a.call(G['d_ramp']); a.mul('R0', 'R7'); a.asr('R0', 8)
        if cap: a.li('R1', D.TINT109); a.cmp('R0', '<', 'R1'); a.movcc('R0', 'R1')
        a.st32('FP', -0x14, 'R0')
        a.ld32('R0', 'FP', -0x10)
        a.cmp('R0', '<', 'R4'); a.movcc('R4', 'R0'); a.cmp('R5', '<', 'R0'); a.movcc('R5', 'R0')
        a.ld32('R6', 'FP', -0xc)
        a.cmp('R5', '<', 'R6'); a.if_cc('d_lo', neg=True)
        a.mov('R6', 'R5'); a.jump_s('d_fl')
        a.label('d_lo')
        a.cmp('R6', '<', 'R4'); a.if_cc('d_fl', neg=True)
        a.sub('R0', 'R4', 'R6'); a.mul('R0', 'R7'); a.asr('R0', 8); a.add('R6', 'R6', 'R0')
        a.label('d_fl')
        if cap: a.call(G['d_cap'])
        a.ld32('R0', 'FP', -0x18); a.li('R1', D.FLOOR105); a.mul('R0', 'R1'); a.asr('R0', 8)
        a.cmp('R6', '<', 'R0'); a.movcc('R6', 'R0')
        a.jump_l(G['d_app'])

    def capped(a):                                         # step 109: not further from Leica's own ratio than COOL109 / WARM109
        a.label('d_cap')
        a.ld32('R0', 'FP', -0x10)
        a.li('R1', D.COOL109); a.mul('R1', 'R0'); a.asr('R1', 8); a.sub('R1', 'R0', 'R1'); a.cmp('R6', '<', 'R1'); a.movcc('R6', 'R1')
        a.li('R1', D.WARM109); a.mul('R1', 'R0'); a.asr('R1', 8); a.add('R1', 'R1', 'R0'); a.cmp('R1', '<', 'R6'); a.movcc('R6', 'R1')
        a.rts()

    def app(a):                                            # gains moved to Leica's by the weight, then gR * s, gB / s with s = sqrt(R6 / q)
        a.label('d_app')
        a.ld32('P0', 'FP', 0); a.ld32('R3', 'FP', -0x14)
        for r, own in ((-4, -0x14), (-8, -0x18)):
            a.ld32('R1', 'FP', r); a.ld32('R0', 'P0', own); a.sub('R0', 'R0', 'R1'); a.mul('R0', 'R3'); a.asr('R0', 8); a.add('R0', 'R0', 'R1'); a.st32('FP', r, 'R0')
        a.ld32('R0', 'FP', -4); a.shl('R0', 14); a.ld32('R1', 'FP', -8); a.call(D.UDIV)
        a.cmp('R0', '==', 0); a.if_cc('d_k')
        a.mov('R1', 'R0'); a.cmp('R6', '==', 'R1'); a.if_cc('d_k')
        a.mov('R0', 'R6'); a.shl('R0', 14); a.call(D.UDIV)
        a.li('R1', 0x10000); a.cmp('R1', '<u', 'R0'); a.movcc('R0', 'R1')
        a.li('R1', 0x1000); a.cmp('R0', '<u', 'R1'); a.movcc('R0', 'R1')
        a.shl('R0', 14)                                                                         # n = t << 14
        a.li('R1', 0); a.li('R2', 0x8000)
        a.label('d_sq')
        a.or_('R3', 'R1', 'R2'); a.mov('R4', 'R3'); a.mul('R4', 'R3'); a.cmp('R4', '<=u', 'R0'); a.movcc('R1', 'R3')
        a.lsr('R2', 1); a.cmp('R2', '==', 0); a.if_cc('d_sq', neg=True)
        a.ld32('R6', 'FP', -4); a.mul('R6', 'R1'); a.lsr('R6', 14)
        a.ld32('R0', 'FP', -8); a.shl('R0', 14); a.call(D.UDIV); a.mov('R7', 'R0')
        a.jump_l(G['d_ret'])
        a.label('d_k')
        a.jump_l(G['d_keep'])

    def ramps(a):
        old = Asm(0); D.chunk('d_ramp', G)(old); code = old.assemble(); tab = b''.join(struct.pack('<4i', *r) for r in D.RAMPS)
        assert code.endswith(tab); a.label('d_ramp'); a.data(code[:-len(tab)]); a.label('d_tab'); a.data(b''.join(struct.pack('<4i', *r) for r in D.RAMPS107))
    return dict(awb_day=D.chunk('awb_day', G), d_lim=lim, d_app=app, d_ramp=ramps, d_cap=capped)[name]


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); old = {}
    for n in D.CHUNKS:
        (old[n],) = [p for p in m['patches'] if p.get('note', '').startswith(f'第 102 步：{n}（')]
    lo = int(old['awb_day']['addr'], 16); a0 = D.awb_addr(img)
    site = [x for x in range(a0, a0 + 0x800, 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == lo]; assert len(site) == 1, [hex(x) for x in site]
    out, G = D.place(free(base_mod, 32), chunk)                # the old pieces are still taken here, so new and old never overlap
    for p in old.values(): m['patches'].remove(p)
    back = bytes(built_image(m))
    for p in old.values(): x, k = int(p['addr'], 16), len(p['new']) // 2; assert at(back, x, k) == at(stock, x, k)
    for name, x, code, _ in out:
        assert at(img, x, len(code)) == at(stock, x, len(code))
        m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': at(stock, x, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 107 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py；代替第 102 步的同名段）'})
        print(name, hex(int(old[name]['addr'], 16)), '->', hex(x), len(code))
    c = Asm(site[0]); c.call(G['awb_day']); nb = c.assemble(); c.verify(); put(m, site[0], at(img, site[0], 4), nb, '第 107 步：CALL 新的 awb_day')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(f'call at {site[0]:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
