#!/usr/bin/env python3
"""Step 82: 动态范围优化 level = dark area x bright area, stronger top level, 增强 +8 % (the owner, 2026-12-18, on the
public sample page: photo 7 (Half Dome, no highlights, many shadows) 「影响有点大 … 我不想被影响太多」, photos 6 and 9
(lit windows / bright pumpkins next to deep shadows) 「影响有点小」; candidate shown -> 「增强的暗部稍微再增强 8%」).

Why: step 75 looked only at the dark area, so a scene with large shadows but no highlights (photo 7, brightest cell
181 of 255) got the top level, and a real high-contrast scene with fewer dark cells (photo 6) got level 1.
Rule (n = metering cells of 600 by their stock standard level, as step 75):
      d = clip(dark - 12, 0, 24)     dark   = cells < 20     (bins 0..4)
      b = clip(bright, 3, 12)        bright = cells >= 192   (bins 48..63)
      L = ((d b + 36) x 57) >> 12    = round(4 d b / 288): 0..4; no highlights -> at most 1
      标准 code 20 + L, 增强 40 + L (same codes, same slots as step 75).
Tables (the 10 levels are replaced in place, no new ones):
      标准 level L:      lift 5.9 w, toe 0.6 w, w = 0.26 + 0.16 L    (L 0 = step 77's level 0; L 4 = 0.9 of step 75)
      增强 level 5 + L:  1.08 x (标准 lift + 0.65 (3.5 + 1.5 L / 4)), toe 1.08 x 标准 toe
Code: only kd (step 71 / 75, 0x475fc, 100 bytes) changes: it also counts the bright cells.

    python3 tools/tone82.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import tone42
import tone50
import tone75
import tonemod
from bfasm import Asm
from pixopts import built_image, put

BASE = 0x20000
KD, KD_END = tone75.KD, tone75.KD_END                 # 0x475fc .. 0x47660, 100 bytes
LUTS_IN, LUTS_OUT = 'LUTS-t81', 'LUTS-t82'
DARK, BRIGHT = 20, 192                                 # levels: dark < 20 (bins 0..4), bright >= 192 (bins 48..63)
RULE = (12, 24, 3, 12, 36, 57, 12)                       # d0, d span, b min, b max, r, m, s: L = ((d b + r) m) >> s   (step 103 has its own)
STEP_NAME = '第 82 步：动态范围优化的档位看暗部和亮部（只有暗部、没有亮部的画面提得少），最高档更强，增强暗部再加 8 %'


def level_params(i):
    L = i % 5; w = 0.26 + 0.16 * L; lift, toe = 5.9 * w, 0.6 * w
    if i < 5:
        return lift, 0.0, toe
    return 1.08 * (lift + 0.65 * (3.5 + 1.5 * L / 4)), 0.0, 1.08 * toe


def level(dark, bright, rule=RULE):
    d0, ds, b0, b1, r, m, s = rule
    return ((min(max(dark - d0, 0), ds) * min(max(bright, b0), b1) + r) * m) >> s


def model(G, black, tone, T, rule=RULE):
    """-> (C, L, dark, bright) for a shot with 标准 (tone 1) or 增强 (tone 2)"""
    lv = [T[min(2047, (max(g - black, 0) * at.SCALE) >> 10)] for g in G]
    dark = sum(1 for v in lv if v < DARK); bright = sum(1 for v in lv if v >= BRIGHT); L = level(dark, bright, rule)
    return (20 if tone == 1 else 40) + L, L, dark, bright


def kd_code(rule=RULE):
    """called by tt_cap with P1 = histogram (64 u16 bins of level >> 2), R7 = 0 -> R3 = C; R0, R1, R2, R4, P0 changed
    (tt_cap does not use R2 / R4 after the call and restores R4 itself)"""
    d0, ds, b0, b1, r, m, s = rule
    a = Asm(KD)
    a.label('kd')
    a.mov('P0', 'P1'); a.li('R0', 0); a.li('R4', DARK // 4)
    a.label('kd_a')                                        # R0 = dark cells (bins 0..4)
    a.ldw('R1', 'P0', 0); a.add('R0', 'R0', 'R1'); a.add7('P0', 2); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('kd_a', neg=True)
    a.add7('P0', 43); a.add7('P0', 43)                     # P0 = bin 48
    a.add7('R0', -d0); a.cmp('R0', '<', 0); a.movcc('R0', 'R7')
    a.li('R1', ds); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')          # d
    a.li('R2', 0); a.li('R4', 16)
    a.label('kd_b')                                        # R2 = bright cells (bins 48..63)
    a.ldw('R1', 'P0', 0); a.add('R2', 'R2', 'R1'); a.add7('P0', 2); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('kd_b', neg=True)
    a.li('R1', b0); a.cmp('R2', '<', 'R1'); a.movcc('R2', 'R1')
    a.li('R1', b1); a.cmp('R1', '<', 'R2'); a.movcc('R2', 'R1')          # b
    a.mul('R0', 'R2'); a.add7('R0', r); a.li('R1', m); a.mul('R0', 'R1'); a.lsr('R0', s)   # L
    a.li('R1', 20); a.li('P0', at.TONE); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 2); a.if_cc('kd_c', neg=True)
    a.li('R1', 40)
    a.label('kd_c')
    a.add('R3', 'R0', 'R1'); a.rts()
    return a


def make_luts(src):
    return tone75.make_luts(src, level_params)


def build(base_mod, out_mod):
    for d in range(25):
        for b in range(3, 13):
            assert ((d * b + 36) * 57) >> 12 == (4 * d * b + 144) // 288, (d, b)
    m = json.load(open(base_mod)); img = built_image(m)
    at_ = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    ok = tone75.kd_code().assemble(); ok += bytes(KD_END - KD - len(ok))
    assert at_(KD, len(ok)) == ok, 'kd is not step 75\'s'
    k = kd_code(); kc = k.assemble(); k.verify(); assert KD + len(kc) <= KD_END, len(kc)
    kc += bytes(len(ok) - len(kc))
    put(m, KD, ok, kc, '第 82 步：kd 按暗部（< 20）和亮部（≥ 192）格数分 5 级，标准 20–24、增强 40–44')
    mdir = os.path.dirname(os.path.abspath(out_mod)); assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read()
    new = make_luts(src); open(os.path.join(mdir, LUTS_OUT), 'wb').write(new); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    h1 = struct.unpack_from('<I', src, 4)[0]
    changed = [i for i in range((len(src) - h1) // 2048) if src[h1 + 2048 * i:h1 + 2048 * (i + 1)] != new[h1 + 2048 * i:h1 + 2048 * (i + 1)]]
    assert new[:h1] == src[:h1] and len(new) == len(src)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    for line in k.listing:
        print(line)
    t = tonemod.table(open(tone42.STOCK, 'rb').read(), 2); pts = [int(2047 * 2 ** -s) for s in (10, 8, 7, 6, 5, 4, 1)]
    for i in range(10):
        print(('标准' if i < 5 else '增强'), i % 5, [tone50.curve(t, *level_params(i))[p] for p in pts])
    print(f'kd {len(k.assemble())} bytes; tables changed {changed}; wrote {out_mod}, {LUTS_OUT}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
