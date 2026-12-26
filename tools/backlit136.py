#!/usr/bin/env python3
"""Step 136 (the owner, 2026-12-26: 「把「二次测光补逆光」做进 M9 的下一版」, then from the comparison sheets: 「补一半」): 二次测光 (from step 137 on: 曝光矫正) also helps backlit scenes, in the JPG only.

Why: under a bright sky 二次测光 may not brighten (the brightest 2 % must stay below 28 % of white, step 108), so on the owner's 37
daylight shots of that day it did nothing. Now such a shot keeps its exposure and gets the regional shadow lift of 增强 (step 104) instead:
dark regions brighter, sky and highlights untouched. DNG files are not changed (their one number brightens everything).

When (二次测光 on, JPG written, 动态范围优化 标准 or 增强, no film look, 反差 标准), from the 64-bin histogram tt_cap has made of the 600
metering cells (Leica's standard curve, bins of 4 levels; before the lens-shading correction):
    n20 = cells above 20 % of white (bin 36 up)     n28 = cells above 28 % (bin 43 up)     rest = mean of the other cells, 1/16 EV below white
    k = clip((rest - 76) x 6, 0, 70)                how much darker than 4.75 EV below white (about the median of the owner's backlit shots)
    k = k / 2 x clip(n20 - 32, 0, 32) clip(n28 - 12, 0, 16) clip(Bv - 3, 0, 2) / (32 x 16 x 2)     bright area large enough; not at night;
                                                    the half: 「补一半」, so 0 .. 35
    a negative exposure compensation: 3/4 of it (the owner on step 112: 「也要提亮 …不过可以打折」)
n28 > 12 means that the global correction is 0: a shot is never brightened twice.
How: k = 0: as build 135, byte for byte. Else the weakest 标准 table (code 20) + the regional lift with strength
    标准 level L: 5 L + k      (5 L alone lifts the dark part as much as 标准 level L: 6 photos, +- 1)
    增强 level L: 22 + 10 L + k / 2     (never weaker than 标准 with the same k)
Everything after that (map, small picture, JPEG) is step 104's code, unchanged; it adds about 0.65 s per such JPG, as 增强 does.
On the owner's 459 older shots: 103 change (Bv 3 up), 356 stay byte for byte.

Code: lv_kd (step 104) is replaced by bl_kd + bl_kn / bl_kw / bl_kf + a table; the old place gets Leica's bytes back. model() is bit exact with it
(tools/backlit136test.py).

    python3 tools/backlit136.py mods/m9-plus/mod-menu135.json mods/m9-plus/mod-menu136.json
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import local104 as LL
import remjpg112 as RJ
import tone103
import tone82
import tonemod
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 136 步：二次测光补逆光（天空亮、其余暗的照片，JPG 按区域提亮暗部，天空不动；夜里不动）'
B20, B28, REF, SLOPE, KMAX = 36, 43, 76, 6, 70
N20, N28, BV0 = (32, 32), (12, 16), (3 * 256, 512)              # start, width of the three weights
STD_K = 5                                                       # strength that equals one level of 标准
BVAT, BIAS = 0x12c + 0x21, 0x3fc                                # in the record: s16 at an odd address, s32
UDIV = 0xb4a4c


def table():
    """-> brightness of the bins below B20, 1/16 EV below white"""
    import tone42
    T = np.frombuffer(tonemod.table(open(tone42.STOCK, 'rb').read(), 2), np.uint8).astype(int) >> 2; x = np.arange(2048) * 1024 / at.SCALE / 15883
    v = [int(np.rint(-16 * np.log2(np.maximum(x[T == b], 1 / 2048)).mean())) for b in range(B20)]; assert 0 < min(v) and max(v) < 256; return v


# ------------------------------------------------------------------ model
def strength(h, bv, bias=0):
    """64 bins, Bv in 1/256 EV, exposure compensation -> k"""
    clip = lambda v, lo, hi: max(lo, min(hi, v)); h = [int(v) for v in h]; dark = sum(h[:B20]); n28 = sum(h[B28:])
    if not dark: return 0
    k = clip((sum(a * b for a, b in zip(h, table())) // dark - REF) * SLOPE, 0, KMAX)
    k = k * clip(600 - dark - N20[0], 0, N20[1]) * clip(n28 - N28[0], 0, N28[1]) * clip(bv - BV0[0], 0, BV0[1]) >> 19
    return k - (k >> 2) if bias < 0 else k


def choose(C, h, on, jpg, mark, bv, bias=0):
    """C = kd's code (20 + L, 40 + L) -> code of the tone table, strength of the regional lift (None: no lift)"""
    if not jpg or mark < 20: return C, None
    k = strength(h, bv, bias) if on else 0
    if C >= 40: return LL.CODE, LL.K0 + LL.K1 * (C - 40) + (k >> 1)
    return (LL.CODE, STD_K * (C - 20) + k) if k else (C, None)


# ------------------------------------------------------------------ code
def c_tab(a, G): a.label('bl_tab'); a.data(bytes(table()))


def c_kd(a, G):
    """in tt_cap, in the place of CALL kd: P1 = histogram, R7 = 0, P4 = record -> R3 = tone table code; R0 - R2, R4 - R6, P0, P2 free"""
    a.label('bl_kd')
    a.link(0x10); a.call(tone82.KD); a.li('P0', G['lv_v']); a.st32('P0', LL.V['rec'], 'R7')
    a.ld32('R0', 'P4', 0xc); a.cmp('R0', '==', 0); a.if_cc('kd_r')                                             # no JPG
    a.ldb('R0', 'P4', 0x136, signed=True); a.li('R1', 20); a.cmp('R0', '<', 'R1'); a.if_cc('kd_r')
    a.st32('FP', -4, 'R3'); a.call(G['bl_kn']); a.ld32('R3', 'FP', -4)                                          # R0 = k
    a.mov('R1', 'R3'); a.add7('R1', -40); a.cmp('R1', '<', 0); a.if_cc('kd_s')
    a.li('R2', LL.K1); a.mul('R1', 'R2'); a.add7('R1', LL.K0); a.lsr('R0', 1); a.add('R0', 'R0', 'R1'); a.jump_s('kd_l')
    a.label('kd_s'); a.cmp('R0', '==', 0); a.if_cc('kd_r')                                                     # 标准, not backlit: kd's own table
    a.add7('R1', 20); a.li('R2', STD_K); a.mul('R1', 'R2'); a.add('R0', 'R0', 'R1')
    a.label('kd_l'); a.li('P0', G['lv_v']); a.st32('P0', LL.V['k'], 'R0'); a.mov('R0', 'P4'); a.st32('P0', LL.V['rec'], 'R0'); a.li('R3', LL.CODE)
    a.label('kd_r'); a.unlink(); a.rts()


def weight(a, r, start, width):                                # r = clip(r - start, 0, width); R1 used, R7 = 0
    a.li('R1', start); a.sub(r, r, 'R1'); a.cmp(r, '<', 'R7'); a.movcc(r, 'R7'); a.li('R1', width); a.cmp('R1', '<', r); a.movcc(r, 'R1')


def c_kn(a, G):
    """P1 = histogram, R7 = 0, P4 = record -> R0 = k; R1 - R6, P0, P2 used, P1 kept. Here: R5 = dark cells, R6 = sum, R2 = n28"""
    a.label('bl_kn')
    a.link(0x10); a.li('P0', G['rm_on']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('kn_r')
    a.li('R5', 0); a.li('R6', 0); a.mov('P0', 'P1'); a.li('P2', G['bl_tab']); a.li('R4', B20)
    a.label('kn_1'); a.ldw('R0', 'P0', 0); a.add7('P0', 2); a.add('R5', 'R5', 'R0'); a.ldb('R1', 'P2', 0); a.add7('P2', 1); a.mul('R1', 'R0'); a.add('R6', 'R6', 'R1'); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('kn_1', neg=True)
    a.mov('R0', 'R5'); a.cmp('R5', '==', 0); a.if_cc('kn_r')                                                   # all cells bright
    a.add7('P0', 2 * (B28 - B20)); a.li('R4', 64 - B28); a.li('R2', 0)
    a.label('kn_2'); a.ldw('R0', 'P0', 0); a.add7('P0', 2); a.add('R2', 'R2', 'R0'); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('kn_2', neg=True)
    a.jump_l(G['bl_kw'])
    a.label('kn_r'); a.unlink(); a.rts()


def c_kw(a, G):                                                # R4 = the three weights multiplied
    a.label('bl_kw')
    weight(a, 'R2', *N28); a.li('R4', 600); a.sub('R4', 'R4', 'R5'); weight(a, 'R4', *N20); a.mul('R4', 'R2')
    a.ldb('R0', 'P4', BVAT); a.ldb('R2', 'P4', BVAT + 1, signed=True); a.shl('R2', 8); a.or_('R2', 'R2', 'R0'); weight(a, 'R2', *BV0); a.mul('R4', 'R2')
    a.jump_l(G['bl_kf'])


def c_kf(a, G):
    a.label('bl_kf')
    a.mov('R0', 'R4'); a.cmp('R4', '==', 0); a.if_cc('kf_r')
    a.mov('R0', 'R6'); a.mov('R1', 'R5'); a.call(UDIV)
    a.li('R1', REF); a.sub('R0', 'R0', 'R1'); a.li('R1', SLOPE); a.mul('R0', 'R1'); a.cmp('R0', '<', 'R7'); a.movcc('R0', 'R7'); a.li('R1', KMAX); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')
    a.mul('R0', 'R4'); a.lsr('R0', 19)
    a.ld32('R1', 'P4', BIAS); a.cmp('R1', '<', 0); a.if_cc('kf_r', neg=True); a.mov('R1', 'R0'); a.lsr('R1', 2); a.sub('R0', 'R0', 'R1')
    a.label('kf_r'); a.unlink(); a.rts()


CHUNKS = [('bl_kn', c_kn), ('bl_kd', c_kd), ('bl_kw', c_kw), ('bl_kf', c_kf), ('bl_tab', c_tab)]


def names_on(img):
    """rm_on, the switch of 二次测光: the first address rx_meas (step 112) reads"""
    at_ = lambda p, k: bytes(img[p - BASE:p - BASE + k]); ptr = lambda p: int.from_bytes(at_(p + 2, 2), 'little') | int.from_bytes(at_(p + 6, 2), 'little') << 16
    x = call_target(img, RJ.MEAS_SITE); a = Asm(x); a.link(0x1c); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2'); pre = a.assemble()
    assert at_(x, len(pre)) == pre, 'rx_meas is not step 112 as built'; return dict(rm_on=ptr(x + len(pre)))


def old_kd(G, img):
    """step 104's lv_kd with its variables in front, as it lies in the build"""
    p = G['old'] - 24; LL.RAsm.G = {}; a = LL.LAsm(p); LL.ch_kd(a, {}); a._layout(); LL.RAsm.G.update(a.labels); a = LL.LAsm(p); LL.ch_kd(a, {}); code = a.assemble(); a.verify()
    assert a.labels['lv_kd'] == G['old'] and bytes(img[p - BASE:p - BASE + len(code)]) == code, 'lv_kd is not step 104 as built'; G['lv_v'] = a.labels['lv_v']; return p, code


def place(regions, G):
    G = dict(G, **{n: 0x90000 for n, _ in CHUNKS})
    for _ in range(4):
        rs = [list(r) for r in regions]; out = []; new = dict(G)
        for n, f in CHUNKS:
            LL.RAsm.G = {}; p = LL.LAsm(0x90000); f(p, G); k = len(p.assemble()); r = min((r for r in rs if r[0] + (-r[0]) % 4 + k <= r[1]), key=lambda r: r[1] - r[0]); lo = r[0] + (-r[0]) % 4
            LL.RAsm.G = {}; a = LL.LAsm(lo); f(a, G); b = a.assemble(); a.verify(); assert len(b) == k; out.append((lo, b, n)); r[0] = lo + k; new[n] = lo
        if new == G: return out, G
        G = new
    raise SystemExit('placement did not settle')


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    assert '第 135 步' in m['name'] and tone103.rule_of(m['name']) == tone103.RULE
    G = dict(names_on(img), old=call_target(img, LL.KD_SITE)); p, code = old_kd(G, img)
    q, = [q for q in m['patches'] if q['file'] == 'BF547' and int(q['addr'], 16) == p]; assert bytes.fromhex(q['new']) == code
    q['new'] = (bytes(24) + bytes.fromhex(q['orig'])[24:]).hex(); q['note'] += '；第 136 步：只留开头 24 字节变量，代码换新的，后面改回原厂'
    out, G = place(free(base_mod, 32), G)
    for lo, b, n in out:
        s = slice(lo - BASE, lo - BASE + len(b)); assert img[s] == stock[s], hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': stock[s].hex(), 'new': b.hex(), 'note': f'第 136 步：{n}（{len(b)} 字节，没人调用的原厂代码，tools/freespace.py）'})
    a = LL.LAsm(LL.KD_SITE); a.call(G['bl_kd']); nb = a.assemble(); a.verify(); put(m, LL.KD_SITE, img[LL.KD_SITE - BASE:LL.KD_SITE - BASE + 4], nb, '第 136 步：选色调表时也看是不是逆光（bl_kd）')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod, {k: hex(v) for k, v in G.items()}, ', '.join(f'{n} {lo:#x} {len(b)}' for lo, b, n in out)); return G


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
