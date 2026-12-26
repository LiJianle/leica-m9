#!/usr/bin/env python3
"""Step 125 (the owner, 2026-12-25): 「我现在坏点只检测出 13 个 之前好像 50 多个」, 「比较弱的点可以忽略一下」.

1. With 坏点屏蔽 on the image chips repair the points of the present table in every picture, the DNG included: so also in the three
   lens-cap pictures of 检测坏点 (steps 14, 122). The detection then saw only the points that were NOT in the table yet, and its result
   replaces the table (step 24): 13 points in place of 52, and with 坏点屏蔽 off 70. Now the pictures that 检测坏点 takes itself are
   always sent with the repair off; the switch and all other pictures are as before.
   pix_hook (0x2bfd6, step 20; settings byte 0xd of a picture): R0 = 2 + (pix_on & 1) -> 2 + (pix_on & 1, only while au_data's state
   is 0). In place; the part for the old switch 「每张修复热点」 (gone since step 25) makes the room.
2. A point counts from T = 124 above its 8 neighbours (step 38: 96). The levels of an M9 DNG are 16 apart there, so the points come in
   groups: 99-104, 116-118, 129-134 ... on the owner's ISO 400 pictures of 2026-12-14; 124 is in a gap. 56 -> 37 points there.

    python3 tools/pixfresh125.py mods/m9-plus/mod-menu124.json mods/m9-plus/mod-menu125.json
    python3 tools/pixfresh125.py ref DNG1 DNG2 DNG3        reference result        test: tools/autoshot122test.py --only on
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pixdark as PX
import pixdetect as PD
from pixfloor import PD_INIT, T_FIX as T_OLD
from pixopts import built_image, put
from swprof118 import Asm

BASE, STEP_NAME = 0x20000, '第 125 步：检测坏点自己拍的三张不按旧表修点，忽略较弱的点'
HOOK, HOOK_END, PIX_ON, T_FIX = 0x2bfd6, 0x2c000, 0x2c008, 124


def ref(paths):
    PX.T0 = PX.TMAX = T_FIX
    return PX.ref(paths)


def hook(state):
    """R0 = 2, or 3 = repair the points of the table; R1 = 0; everything else unchanged, CC too"""
    a = Asm(HOOK); word = lambda d: a._emit(2, lambda pc: [0x9118 | int(d[1])], f'{d} = [P3];')                       # the 2-byte form
    a.push(7, 3)
    a.li('P3', state); a.mov_cc('R1'); word('R7'); a.cmp('R7', '==', 0); a.mov_cc('R7'); a.cc_mov('R1')      # R7 = 1: no pictures of 检测坏点
    a.li('P3', PIX_ON); word('R0'); a.and_('R0', 'R0', 'R7'); a.add7('R0', 2)
    a.li('R1', 0); a.pop(7, 3); a.rts(); b = a.assemble(); a.verify()
    return b


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    state = [int(q['addr'], 16) for q in m['patches'] if q.get('note', '').startswith('第 122 步：au_data')]; assert len(state) == 1
    old = img[HOOK - BASE:HOOK_END - BASE]; new = hook(state[0])
    assert old[-2:] == bytes.fromhex('1000') and old[:2] == new[:2] and b'\x0b\xe1' + PIX_ON.to_bytes(4, 'little')[:2] in old, old.hex()
    assert len(new) <= len(old), (len(new), len(old)); put(m, HOOK, old, new + bytes(len(old) - len(new)), '第 125 步：检测坏点自己拍的三张不按坏点表修点')

    def init(t): a = Asm(PD_INIT); a.st32('P5', PD.F_RI, 'R0'); a.lo('R0', t); a.st32('P5', PX.F_T, 'R0'); a.rts(); return a.assemble()
    x, y = init(T_OLD), init(T_FIX); put(m, PD_INIT, x, y, f'第 125 步：热点门限 {T_OLD} → {T_FIX}')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'pix_hook {HOOK:#x}: {len(new)} of {len(old)} bytes, state {state[0]:#x}; threshold {T_OLD} -> {T_FIX}')


if __name__ == '__main__':
    if sys.argv[1:2] == ['ref'] and len(sys.argv) == 5: r, t = ref(sys.argv[2:]); print('not OK (照片不达标)' if r is None else f'{len(r)} points')
    elif len(sys.argv) == 3: build(sys.argv[1], sys.argv[2])
    else: raise SystemExit(__doc__)
