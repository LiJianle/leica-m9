#!/usr/bin/env python3
"""Step 71: 动态范围优化「增强」no longer greys the picture (the owner, 2026-12-18: 「现在感觉增强 的强度太大了 画面会灰掉」,
「1004235 特别明显的灰」, 「中灰面积比较大 没有大面积的暗黑的时候尽量少增强点」; chose 方案 E from the comparison page
work/film-compare/公开样片_第70版/web).

Two changes:

1. The tables of the 10 levels (tools/autotone.py, C_k = 20 + 20 (k // 5) + k % 5 + 0/5/10/15) are made again:
       level j: s = 0.85 j / 9
       lift = 标准's lift + 0.6 x (7.2 + 12.8 s - (1.3 + 0.7 s / 0.85) - 标准's lift); darkening and toe = 标准's
   so black point and highlights are those of 标准 at every level, only the mid shadows get more, and level 0 IS 标准.
   (before: lift up to 16, highlights pulled down to 217 at -1 stop, deepest stops lifted to 16: grey.)
   Slot 0 (the old fixed 2x code) gets level 9.

2. tt_cap (step 44) chooses the level from the dark area too:
       n  = metering cells whose stock standard level is < 20 (histogram bins 0..4 the code already has)
       k  = round(9 c e) as in step 44 (light ratio, exposure)
       level = floor((18 x clip(n - 18, 0, 42) x (8 + k) + 714) / 1428)       = round(9 d s_44 / 0.85)
                d = clip((n / 600 - 3 %) / 7 %, 0, 1),  s_44 = 0.40 + 0.05 k
   No dark area (fewer than 18 of 600 cells): level 0 = 标准. 60 dark cells or more: the step-44 strength.
   The new part sits in a subroutine in dead stock code after step 70's hb_w (0x475fc..0x476c8, tools/deadcode.py);
   tt_cap calls it instead of its own 6-instruction C_k choice, all its labels stay where they were.
DNG playback (tt_get) keeps C_MID = level 5.

    python3 tools/tone71.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import tone42
import tone50
import tonemod
from bfasm import Asm
from pixopts import ROOT, built_image, put

BASE = 0x20000
_at_model = at.model           # kept: tests may replace at.model with model() below
KD, KD_END = 0x475fc, 0x476c8          # free: dead stock code after hb_w (step 70)
DARK_LEVEL, DARK0, DARK_W = 20, 18, 42    # cells < level 20; 18 cells = 3 %, + 42 = 10 %
LUTS_IN, LUTS_OUT = 'LUTS-t64', 'LUTS-t71'
STEP_NAME = '第 71 步：动态范围优化「增强」不再发灰（黑和高光同标准，只多提中间暗部；按暗部面积定强度，中灰为主的画面和标准一样）'


# ------------------------------------------------------------------ tables
def level_params(j):
    std = tone50.params(None); s = .85 * j / 9
    if j == 0:
        return std
    lift = 7.2 + 12.8 * s - (tone50.T_ON + (2 - tone50.T_ON) * s / .85)
    return std[0] + .6 * (lift - std[0]), std[1], std[2]


def make_luts(src):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]; stock = open(tone42.STOCK, 'rb').read(); done = set()
    for slot, j in [(0, 9)] + [(at.ck(j), j) for j in range(at.NLEV)]:
        for base, std in ((0, 2), (5, 7), (10, 12), (15, 17)):
            i = slot + base; assert i not in done; done.add(i)
            old = bytes(d[h1 + 2048 * i:h1 + 2048 * (i + 1)])
            new = tone50.curve(tonemod.table(stock, std), *level_params(j))
            sd = tone50.curve(tonemod.table(stock, std), *tone50.params(None))
            assert all(n <= o for n, o, t in zip(new, old, sd) if t < 122), (i, j)  # shadows (below mid grey) never lifted more than before
            assert all(n >= t for n, t in zip(new, sd)) and new[1024:] == sd[1024:], (i, j)   # never weaker than 标准, highlights = 标准
            d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = new
    assert len(d) == len(src) and len(done) == 44
    return bytes(d)


# ------------------------------------------------------------------ the rule in Python (bit exact with the code)
def level(k, dark):
    return (18 * min(max(dark - DARK0, 0), DARK_W) * (8 + k) + 714) // 1428


def model(G, black, tv256, iso_code, T):
    """-> (C, level, k of step 44, dark cells)"""
    C, k, spread, ev = _at_model(G, black, tv256, iso_code, T)
    dark = sum(1 for g in G if T[min(2047, (max(g - black, 0) * at.SCALE) >> 10)] < DARK_LEVEL)
    j = level(k, dark)
    return at.ck(j), j, k, dark


# ------------------------------------------------------------------ BF547 code
def kd_code():
    """R3 = k, P1 = histogram (64 u16 bins of level >> 2), R7 = 0 -> R3 = C of the level; R0, R1, P0 changed"""
    a = Asm(KD)
    a.label('kd')
    a.mov('P0', 'P1'); a.li('R0', 0)
    for i in range(DARK_LEVEL // 4):                      # bins 0..4 = levels 0..19
        a.ldw('R1', 'P0', 2 * i); a.add('R0', 'R0', 'R1')
    a.li('R1', DARK0); a.sub('R0', 'R0', 'R1'); a.cmp('R0', '<', 0); a.movcc('R0', 'R7')
    a.li('R1', DARK_W); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')
    a.add7('R3', 8); a.mul('R0', 'R3'); a.li('R1', 18); a.mul('R0', 'R1'); a.li('R1', 714); a.add('R0', 'R0', 'R1')
    a.li('R1', 1428); a.li('R3', 0)
    a.label('kd_l')
    a.cmp('R1', '<=', 'R0'); a.if_cc('kd_x', neg=True)
    a.sub('R0', 'R0', 'R1'); a.add7('R3', 1); a.jump_s('kd_l')
    a.label('kd_x')                                        # R3 = level -> C = 20 + 20 (j // 5) + j % 5
    a.li('R1', 20); a.li('R0', 5); a.cmp('R0', '<=', 'R3'); a.if_cc('kd_c', neg=True)
    a.li('R1', 35)
    a.label('kd_c')
    a.add('R3', 'R3', 'R1'); a.rts()
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    old_a = at.code(); old = old_a.assemble()
    assert bytes(img[at.REG[0] - BASE:at.REG[0] - BASE + len(old)]) == old, 'step-44 code is not what autotone.code() makes'
    k = kd_code(); kc = k.assemble(); k.verify(); assert KD + len(kc) <= KD_END
    new_a = at.code(kd=KD); new = new_a.assemble(); new_a.verify()
    for lab in ('tt_get', 'tt_cap', 'tt_add'):
        assert new_a.labels[lab] == old_a.labels[lab], lab              # the call sites stay valid
    assert len(new) <= len(old)
    new += bytes(len(old) - len(new))                                   # NOPs (0x0000) after the shorter code
    put(m, at.REG[0], old, new, '第 71 步：tt_cap 改调 kd（按暗部面积定增强的档位）')
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= KD or a0 >= KD + len(kc), f'{p["addr"]} overlaps kd'
    assert all(KD - BASE + i < len(stock) for i in range(len(kc)))
    m['patches'].append({'file': 'BF547', 'addr': f'{KD:#x}', 'orig': stock[KD - BASE:KD - BASE + len(kc)].hex(), 'new': kc.hex(),
                         'note': f'第 71 步：kd，增强的档位 = 第 44 步的 k × 暗部面积（测光格里 < 20 的格数，18–60 格从 0 到满）（{len(kc)} 字节，没人调用的原厂代码 {KD:#x}–{KD_END:#x}）'})
    mdir = os.path.dirname(os.path.abspath(out_mod))
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read()
    open(os.path.join(mdir, LUTS_OUT), 'wb').write(make_luts(src))
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    for line in k.listing:
        print(line)
    print(f'tt code {len(new) - (len(old) - len(new_a.assemble()))} of {len(old)} bytes used; kd {KD:#x}+{len(kc)}; wrote {out_mod}, {LUTS_OUT}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
