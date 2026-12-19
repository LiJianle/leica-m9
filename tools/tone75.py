#!/usr/bin/env python3
"""Step 75: 动态范围优化「标准」also adapts to the scene, like 增强 (the owner, 2026-12-18, on the public sample page:
「标准和增强在 L1004235 上的表现感觉不是很好 得再弱一点 这种低对比场景加多了很灰」 -> 「新方案可以的 按新方案来」).

Rule: n = metering cells (of 600) whose stock standard level is < 20 (the dark area, as in step 71)
      L = (clip(n - 18, 0, 42) x 4 + 21) // 42                       0..4 (fewer than 18 cells: 0, 60 and more: 4)
      标准 uses level L, 增强 level 5 + L.  The light ratio / exposure of step 44 is no longer used.
Tables (no new ones: the PROCESS archive is ~1.5 KB under its 4 MiB limit; the 10 levels of step 44 are shared):
      w = 0.4 + 0.6 L / 4
      level L     (codes 20..24)  标准:  lift 5.9 w, highlights not pulled down, toe 0.6 w
      level 5 + L (codes 40..44)  增强:  标准 + mid-shadow lift 3.5 + 1.5 L / 4
      L = 4 is step 74's 标准 / strongest 增强; low-contrast scenes (L = 0) get 40 % of it.
      slot 1 (DNG playback with 标准) = level 2, slot 0 = level 9; DNG playback with 增强: C_MID = level 7 (42).
Code:
- pf_tone: 标准 sends code 22 (level 2) instead of table 1, 增强 42 (level 7) instead of 40; tt_cap then writes the level
  of this shot (it writes only when the byte is >= 20, so other contrast settings stay as they are).
- tt_cap (step 44): goes on for TONE 1 too ("TONE == 0 -> stock" instead of "TONE != 2 -> stock").
- kd (step 71, 0x475fc): the new rule. Shots with a film look never get here (step 45's lk_cap takes them first).
- hl_c (step 51) already treats codes 20..44 as 暗部高光细节 tables, so highlight reconstruction stays on for 标准.

    python3 tools/tone75.py BASE.json OUT.json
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
import tone71
from bfasm import Asm
from pixopts import ROOT, built_image, put

BASE = 0x20000
KD, KD_END = tone71.KD, 0x47660                       # step 73's sp_put2 starts at 0x47660
PF_STD, PF_2X = 0xcb126, at.PF_TONE_2X                 # pf_tone: "R0 = 1" (开启 / 标准) and "R0 = 40" (2x / 增强)
C_STD, C_ENH = at.ck(2), at.ck(7)                      # 22, 42
LUTS_IN, LUTS_OUT = 'LUTS-t74', 'LUTS-t75'
STEP_NAME = '第 75 步：动态范围优化「标准」也按暗部面积自动变（暗部少的画面提得少），增强始终比标准强一点'


def level_params(i):
    L = i % 5; w = 0.4 + 0.6 * L / 4
    lift, toe = 5.9 * w, 0.6 * w
    return (lift, 0.0, toe) if i < 5 else (lift + 3.5 + 1.5 * L / 4, 0.0, toe)


def make_luts(src, level_params=level_params):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]; stock = open(tone42.STOCK, 'rb').read(); done = set()
    for slot, i in [(1, 2), (0, 9)] + [(at.ck(i), i) for i in range(10)]:
        for base, std in ((0, 2), (5, 7), (10, 12), (15, 17)):
            n = slot + base; assert n not in done; done.add(n)
            t = tonemod.table(stock, std); new = tone50.curve(t, *level_params(i))
            assert all(abs(a - b) <= 1 for a, b in zip(new[1024:], t[1024:])), (n, i)          # upper half = stock
            assert all(a >= b - 1 for a, b in zip(new, t)), (n, i)                              # never darker than stock (1 level of rounding)
            if i % 5:
                lower = tone50.curve(t, *level_params(i - 1)); assert all(a >= b for a, b in zip(new, lower)), (n, i)
            if i >= 5:
                s = tone50.curve(t, *level_params(i - 5)); assert all(a >= b for a, b in zip(new, s)), (n, i)   # 增强 >= 标准
            d[h1 + 2048 * n:h1 + 2048 * (n + 1)] = new
    assert len(d) == len(src) and len(done) == 48
    return bytes(d)


# ------------------------------------------------------------------ the rule in Python (bit exact with the code)
def level(dark, tone):
    L = (min(max(dark - 18, 0), 42) * 4 + 21) // 42
    return L + (5 if tone == 2 else 0)


def model(G, black, tone, T):
    """-> (C, level, dark cells) for a shot with 标准 (tone 1) or 增强 (tone 2)"""
    dark = sum(1 for g in G if T[min(2047, (max(g - black, 0) * at.SCALE) >> 10)] < tone71.DARK_LEVEL)
    i = level(dark, tone)
    return at.ck(i), i, dark


# ------------------------------------------------------------------ BF547 code
def kd_code():
    """called by tt_cap with P1 = histogram (64 u16 bins of level >> 2), R7 = 0 -> R3 = C; R0, R1, P0 changed"""
    a = Asm(KD)
    a.label('kd')
    a.mov('P0', 'P1'); a.li('R0', 0)
    for i in range(tone71.DARK_LEVEL // 4):
        a.ldw('R1', 'P0', 2 * i); a.add('R0', 'R0', 'R1')
    a.li('R1', 18); a.sub('R0', 'R0', 'R1'); a.cmp('R0', '<', 0); a.movcc('R0', 'R7')
    a.li('R1', 42); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')
    a.shl('R0', 2); a.add7('R0', 21)
    a.li('R3', 0)
    a.label('kd_l')
    a.cmp('R1', '<=', 'R0'); a.if_cc('kd_x', neg=True)
    a.sub('R0', 'R0', 'R1'); a.add7('R3', 1); a.jump_s('kd_l')
    a.label('kd_x')                                        # R3 = L (0..4); 增强: + 20 -> C = 20 + L or 40 + L
    a.li('R1', 20); a.li('P0', at.TONE); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 2); a.if_cc('kd_c', neg=True)
    a.li('R1', 40)
    a.label('kd_c')
    a.add('R3', 'R3', 'R1'); a.rts()
    return a


def put_any(m, img, stock, addr, old, new, note):
    try:
        put(m, addr, old, new, note)
    except SystemExit:
        assert bytes(img[addr - BASE:addr - BASE + len(old)]) == old == stock[addr - BASE:addr - BASE + len(old)]
        m['patches'].append({'file': 'BF547', 'addr': f'{addr:#x}', 'orig': old.hex(), 'new': new.hex(), 'note': note})


def li_r0(v, x):
    a = Asm(x); a.li('R0', v); return a.assemble()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at_ = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    # tt code (step 44 / 71) -> both = True, C_MID = 42
    old = at.code(kd=KD).assemble(); assert at_(at.REG[0], len(old)) == old
    c_mid = at.C_MID; at.C_MID = C_ENH
    try:
        a = at.code(kd=KD, both=True); new = a.assemble(); a.verify()
    finally:
        at.C_MID = c_mid
    o = at.code(kd=KD); o.assemble()
    assert len(new) == len(old) and all(a.labels[x] == o.labels[x] for x in ('tt_get', 'tt_cap', 'tt_add'))
    put(m, at.REG[0], old, new, '第 75 步：tt_cap 对标准也按画面算档位；DNG 回放的增强用 42 号（7 档）')
    # kd
    k = kd_code(); kc = k.assemble(); k.verify(); assert KD + len(kc) <= KD_END
    ok = tone71.kd_code().assemble(); assert at_(KD, len(ok)) == ok
    kc += bytes(len(ok) - len(kc)) if len(kc) < len(ok) else b''
    assert len(kc) == len(ok), (len(kc), len(ok))
    put(m, KD, ok, kc, '第 75 步：kd 只按暗部面积分 5 级，标准 20–24、增强 40–44')
    # pf_tone
    assert at_(PF_STD, 2) == li_r0(1, PF_STD) and at_(PF_2X, 2) == li_r0(at.C_MID, PF_2X)
    put_any(m, img, stock, PF_STD, li_r0(1, PF_STD), li_r0(C_STD, PF_STD), f'第 75 步：pf_tone 标准先送 {C_STD}，tt_cap 再按画面改')
    put(m, PF_2X, li_r0(at.C_MID, PF_2X), li_r0(C_ENH, PF_2X), f'第 75 步：pf_tone 增强先送 {C_ENH}')
    # LUTS
    mdir = os.path.dirname(os.path.abspath(out_mod)); assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read()
    open(os.path.join(mdir, LUTS_OUT), 'wb').write(make_luts(src)); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    for line in k.listing:
        print(line)
    t = tonemod.table(open(tone42.STOCK, 'rb').read(), 2); pts = [int(2047 * 2 ** -s) for s in (10, 8, 7, 6, 5, 4, 1)]
    for i in range(10):
        print(('标准' if i < 5 else '增强'), i % 5, [tone50.curve(t, *level_params(i))[p] for p in pts])
    print(f'kd {len(k.assemble())} bytes; wrote {out_mod}, {LUTS_OUT}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
