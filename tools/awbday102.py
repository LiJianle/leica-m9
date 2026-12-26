#!/usr/bin/env python3
"""Step 102 (the owner, 2026-12-22: 「123 做了」, item 1 of the audit at the end of step 101): AWB 增强 no longer over-corrects
in daylight.

Fault: the refinement (steps 11 and 33) looks for grey surfaces and edges only. A picture full of one colour (pumpkins,
a dusk sky, a sunset) pulls it to a light that cannot exist at that brightness: public photo 14, pumpkins in full sun
(Bv 6.8), Leica 3489 K, refined 2771 K; the owner's dusk sky 8197 -> 13100 K, sunset 5235 -> 4322 K.

Rule, on the warm/cool ratio q = gR / gB of the refined gains (grows with the colour temperature; the green/magenta part
is not touched), with Bv = the camera's own scene brightness (settings bytes 0x21/0x22, s16, 1/256 EV):
    low limit    2600 K at Bv 3 -> 5200 K at Bv 4.5        not above Leica's own value
    high limit  13000 K at Bv 3 -> 9500 K at 4.5 -> 7500 K at 6   not below Leica's own value
    above the high limit: set to it
    below the low limit: moved to it by the larger of
        "not lamp light": 0 when Leica's own value is 3800 K or less, 1 from 4600 K   (indoor lamps stay corrected)
        "real daylight" : 0 at Bv 5, 1 from Bv 6                                      (no lamp is that bright)
    and in real daylight never below 5000 K, even when Leica's own value is
Dark scenes (Bv <= 3) and flash shots in the dark are exactly as before. Off with AWB 增强, and in every WB mode but Auto.

On the owner's 308 auto-WB shots, with the grids the camera stored (maker note 0x3903), 10 change noticeably (> 8 mired).
The limits in q are for the owner's calibration (maker note 0x3902); other bodies seen differ by up to 6 % (~300 K).

Code: `CALL awb_edge; NOP; NOP` (step 33) becomes `CALL awb_edge; CALL awb_day`; awb_day goes to free dead code.

    python3 tools/awbday102.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import awbedge
import awbpatch
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
UDIV = awbpatch.UDIV
STEP_NAME = '第 102 步：AWB 增强按现场亮度限制色温（白天的蓝天、夕阳、大片单色不再校正过头）'
Q = {2600: 0.586, 3800: 1.043, 4600: 1.326, 5000: 1.454, 5200: 1.518, 7500: 2.080, 9500: 2.391, 13000: 2.723}   # gR / gB
q14 = {k: round(v * 16384) for k, v in Q.items()}
EV = lambda x: round(x * 256)


def _ramp(x0, x1, y0, y1):
    return x0, x1 - x0, y0, round((y1 - y0) * 4096 / (x1 - x0))


RAMPS = (_ramp(EV(3), EV(4.5), q14[2600], q14[5200]),             # low limit
         _ramp(EV(3), EV(4.5), q14[13000], q14[9500]),            # high limit, first part
         _ramp(EV(4.5), EV(6), 0, q14[7500] - q14[9500]),         # high limit, second part (added)
         _ramp(EV(5), EV(6), 0, 256),                             # real daylight, 0..256
         _ramp(q14[3800], q14[4600], 0, 256))                     # Leica's own value is not lamp light, 0..256
FLOOR = q14[5000]
FLOOR105 = round(1.258 * 16384)                                # 4400 K, from step 105 on (tools/awbsun105.py)
RAMPS107 = (_ramp(EV(2), EV(3.5), q14[2600], q14[13000]),) + RAMPS[1:] + (_ramp(EV(2), EV(3.5), 0, 256),)   # step 107 (tools/awbwarm107.py)
RAMPS109 = (_ramp(EV(1), EV(2.5), q14[2600], q14[13000]),) + RAMPS107[1:5] + (_ramp(EV(1), EV(2.5), 0, 256),)   # step 109 (tools/awbcap109.py)
COOL109, WARM109, TINT109 = 16, 29, 128                       # / 256 of Leica's own ratio: 12 mired cooler, 20 warmer; at least half of Leica's tint


def ramp(x, r):
    return r[2] + ((min(max(x - r[0], 0), r[1]) * r[3]) >> 12)


def isqrt(n):
    s = 0
    for i in range(15, -1, -1):
        c = s | 1 << i
        if c * c <= n:
            s = c
    return s


def day_model(gR, gB, rs, bs, bv, floor=None, warm=False, cap=False):   # warm: rule of step 107; cap: with the limits of step 109
    if gB == 0:
        return gR, gB
    q = (gR << 14) // gB
    if q == 0 or bs == 0:
        return gR, gB
    qs = (rs << 14) // bs
    lo, h1, h2, day, lamp = [ramp(v, r) for v, r in zip((bv, bv, bv, bv, qs), RAMPS109 if cap else RAMPS107 if warm else RAMPS)]
    lo, hi, f = min(lo, qs), max(h1 + h2, qs), max(lamp, day)
    x = q
    if x > hi:
        x = hi
    elif x < lo:
        x += ((lo - x) * f) >> 8
    if cap:
        x = min(max(x, qs - ((qs * COOL109) >> 8)), qs + ((qs * WARM109) >> 8))
    x = max(x, ((floor or FLOOR) * day) >> 8)
    if warm:                                                   # green / magenta moves back to Leica's own, then the ratio is set
        w = (ramp(bv, (RAMPS109 if cap else RAMPS107)[5]) * f) >> 8
        if cap:
            w = max(w, TINT109)
        gR += ((rs - gR) * w) >> 8; gB += ((bs - gB) * w) >> 8; q = (gR << 14) // gB
        if q == 0:
            return gR, gB
    if x == q:
        return gR, gB
    t = max(min((x << 14) // q, 0x10000), 0x1000)
    s = isqrt(t << 14)
    return (gR * s) >> 14, (gB << 14) // s


def model(sb_gains, iso_idx, grid, bv, floor=None, warm=False, cap=False):
    """the whole refinement (steps 11 + 33 + 102): gains the camera stores"""
    sR, sG, sB = sb_gains
    if sG == 0:
        return sb_gains
    rs, bs = (sR << 14) // sG, (sB << 14) // sG
    return awbpatch.model(sb_gains, iso_idx, grid, edge=lambda r, b, g, thr: day_model(*awbedge.edge_model(r, b, g, thr), rs, bs, bv, floor, warm, cap))


CHUNKS = ('awb_day', 'd_lim', 'd_app', 'd_ramp')             # one function in four pieces: no free place holds it whole


def chunk(name, G):
    """awb_day: called inside `awb` right after awb_edge (awb's FP frame: rs -0x14, bs -0x18; P5 = settings bytes);
    R6 / R7 = gains in and out, returns R5 = 0x4000. Clobbers R0-R4, P0, P1. The pieces share one stack frame."""
    # locals: gR -4, gB -8, q -0xc, qs -0x10, bv -0x14, day -0x18
    def start(a):
        a.label('awb_day')
        a.link(0x18)
        a.st32('FP', -4, 'R6'); a.st32('FP', -8, 'R7')
        a.cmp('R7', '==', 0); a.if_cc('d_keep')
        a.mov('R0', 'R6'); a.shl('R0', 14); a.mov('R1', 'R7'); a.call(UDIV); a.st32('FP', -0xc, 'R0')
        a.cmp('R0', '==', 0); a.if_cc('d_keep')
        a.ld32('P0', 'FP', 0); a.ld32('R0', 'P0', -0x14); a.shl('R0', 14); a.ld32('R1', 'P0', -0x18)
        a.cmp('R1', '==', 0); a.if_cc('d_keep')
        a.call(UDIV); a.st32('FP', -0x10, 'R0')
        a.ldb('R0', 'P5', 0x21); a.ldb('R1', 'P5', 0x22); a.shl('R1', 8); a.or_('R0', 'R0', 'R1'); a.shl('R0', 16); a.asr('R0', 16)
        a.st32('FP', -0x14, 'R0')
        a.jump_l(G['d_lim'])
        a.label('d_keep')
        a.ld32('R6', 'FP', -4); a.ld32('R7', 'FP', -8)
        a.label('d_ret')
        a.li('R5', 0x4000)
        a.unlink(); a.rts()

    def lim(a):                                            # R6 = the limited ratio
        a.label('d_lim')
        a.li('P0', G['d_tab'])
        a.call(G['d_ramp']); a.mov('R4', 'R0')                                                   # low
        a.ld32('R0', 'FP', -0x14); a.call(G['d_ramp']); a.mov('R5', 'R0')
        a.ld32('R0', 'FP', -0x14); a.call(G['d_ramp']); a.add('R5', 'R5', 'R0')                  # high
        a.ld32('R0', 'FP', -0x14); a.call(G['d_ramp']); a.st32('FP', -0x18, 'R0'); a.mov('R7', 'R0')
        a.ld32('R0', 'FP', -0x10); a.call(G['d_ramp']); a.cmp('R7', '<', 'R0'); a.movcc('R7', 'R0')    # f
        a.ld32('R0', 'FP', -0x10)
        a.cmp('R0', '<', 'R4'); a.movcc('R4', 'R0'); a.cmp('R5', '<', 'R0'); a.movcc('R5', 'R0')
        a.ld32('R6', 'FP', -0xc)
        a.cmp('R5', '<', 'R6'); a.if_cc('d_lo', neg=True)
        a.mov('R6', 'R5'); a.jump_s('d_fl')
        a.label('d_lo')
        a.cmp('R6', '<', 'R4'); a.if_cc('d_fl', neg=True)
        a.sub('R0', 'R4', 'R6'); a.mul('R0', 'R7'); a.asr('R0', 8); a.add('R6', 'R6', 'R0')
        a.label('d_fl')
        a.ld32('R0', 'FP', -0x18); a.li('R1', FLOOR); a.mul('R0', 'R1'); a.asr('R0', 8)
        a.cmp('R6', '<', 'R0'); a.movcc('R6', 'R0')
        a.jump_l(G['d_app'])

    def app(a):                                            # gR * s, gB / s with s = sqrt(R6 / q)
        a.label('d_app')
        a.ld32('R1', 'FP', -0xc); a.cmp('R6', '==', 'R1'); a.if_cc('d_k')
        a.mov('R0', 'R6'); a.shl('R0', 14); a.call(UDIV)
        a.li('R1', 0x10000); a.cmp('R1', '<u', 'R0'); a.movcc('R0', 'R1')
        a.li('R1', 0x1000); a.cmp('R0', '<u', 'R1'); a.movcc('R0', 'R1')
        a.shl('R0', 14)                                                                         # n = t << 14
        a.li('R1', 0); a.li('R2', 0x8000)
        a.label('d_sq')
        a.or_('R3', 'R1', 'R2'); a.mov('R4', 'R3'); a.mul('R4', 'R3'); a.cmp('R4', '<=u', 'R0'); a.movcc('R1', 'R3')
        a.lsr('R2', 1); a.cmp('R2', '==', 0); a.if_cc('d_sq', neg=True)
        a.ld32('R6', 'FP', -4); a.mul('R6', 'R1'); a.lsr('R6', 14)
        a.ld32('R0', 'FP', -8); a.shl('R0', 14); a.call(UDIV); a.mov('R7', 'R0')
        a.jump_l(G['d_ret'])
        a.label('d_k')
        a.jump_l(G['d_keep'])

    def ramps(a):                                          # R0 = x, P0 -> {x0, span, y0, slope Q12}; P0 += 16; uses R1
        a.label('d_ramp')
        a.ld32('R1', 'P0', 0); a.sub('R0', 'R0', 'R1')
        a.li('R1', 0); a.cmp('R0', '<', 'R1'); a.movcc('R0', 'R1')
        a.ld32('R1', 'P0', 4); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')
        a.ld32('R1', 'P0', 0xc); a.mul('R0', 'R1'); a.asr('R0', 12); a.ld32('R1', 'P0', 8); a.add('R0', 'R0', 'R1')
        a.add7('P0', 16); a.rts()
        a.align(4)
        a.label('d_tab'); a.data(b''.join(struct.pack('<4i', *r) for r in RAMPS))
    return dict(awb_day=start, d_lim=lim, d_app=app, d_ramp=ramps)[name]


def place(regions, chunk=None):
    chunk = chunk or globals()['chunk']
    G = {k: 0x100000 for k in CHUNKS + ('d_keep', 'd_ret', 'd_tab')}
    for _ in range(3):
        rs = [list(r) for r in regions]; out = []; new = dict(G)
        for name in CHUNKS:
            p = Asm(0x100000); chunk(name, G)(p); n = len(p.assemble())
            r = min((r for r in rs if r[1] - r[0] >= n), key=lambda r: r[1] - r[0]); lo = r[0]; r[0] = (lo + n + 3) & ~3
            a = Asm(lo); chunk(name, G)(a); code = a.assemble(); assert len(code) == n and lo % 4 == 0
            out.append((name, lo, code, a)); new.update({k: v for k, v in a.labels.items() if k in G})
        if new == G:
            for _, _, _, a in out:
                a.verify()
            return out, G
        G = new
    raise SystemExit('placement does not settle')


def awb_addr(img):
    return call_target(img, awbpatch.AWB_CALL_SITE)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    awb = awb_addr(img); probe = Asm(awb); awbpatch.emit(probe, edge=True); probe.label('awb_on'); probe.label('awb_edge'); n = len(probe.assemble())
    sites = [x for x in range(awb, awb + n, 2) if at(img, x + 4, 4) == bytes(4) and img[x + 1 - BASE] == 0xe3 and call_target(img, x) == awbedge.REG[0]]
    assert len(sites) == 1, [hex(x) for x in sites]
    out, G = place(free(base_mod, 32)); lo = G['awb_day']
    for name, x, code, _ in out:
        assert at(img, x, len(code)) == at(stock, x, len(code))
        m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': at(stock, x, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 102 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
        print(name, hex(x), len(code))
    c = Asm(sites[0] + 4); c.call(lo); nb = c.assemble(); c.verify(); assert len(nb) == 4
    put(m, sites[0] + 4, bytes(4), nb, f'第 102 步：{sites[0] + 4:#x} NOP; NOP → CALL awb_day（灰边缘估计之后按现场亮度限制色温）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'awb {awb:#x}, site {sites[0] + 4:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
