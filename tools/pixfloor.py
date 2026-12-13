#!/usr/bin/env python3
"""Step 38: 检测坏点 skips faint hot pixels (owner, 2026-12-14: 「有些不太明显的热点可以不用处理」).

Build 37 at the guided ISO 400 / 1/30 s found 105 hot pixels on the owner's camera (all real: the same
places at ISO 160 / 400 / 800, brightness scaling with ISO; work/shots/pixiso, private). In the camera's own
JPEG of that black frame, the 49 weakest (excess over the brightest same-colour neighbour < 96) were at most
7/255 above black, i.e. invisible; 96..256 were faint (6-22), above 256 clearly visible.

Now the threshold is a fixed T = 96 (was: start 24, doubling up to 96). A frame with >= 8192 candidates at
96 is too noisy and fails with 「失败:照片不达标」 as in step 37. Owner's shots: ISO 400 -> 56 points
(ISO 160 -> 20, ISO 800 -> 130, ISO 2500 -> not OK).

One same-length patch, pd_init (step 35, 0xd6850; called only where R0 = 0, and the next instruction
reloads R0):
    [P5 + F_RI] = R0; R0 = 24; [P5 + F_T] = R0; R0 = 0; RTS
 -> [P5 + F_RI] = R0; R0.L = 96; [P5 + F_T] = R0; RTS

    python3 tools/pixfloor.py mods/m9-plus/mod-menu37.json mods/m9-plus/mod-menu38.json
    python3 tools/pixfloor.py ref DNG1 DNG2 DNG3      reference result (Python, same integer rule)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
import pixdark as PX
import pixdetect as PD

BASE = 0x20000
PD_INIT = 0xd6850
T_FIX = 96


def ref(paths):
    PX.T0 = PX.TMAX = T_FIX
    return PX.ref(paths)


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    a = Asm(PD_INIT)
    a.st32('P5', PD.F_RI, 'R0'); a.li('R0', PX.T0); a.st32('P5', PX.F_T, 'R0'); a.li('R0', 0); a.rts()
    old = a.assemble()
    assert img[PD_INIT - BASE:PD_INIT - BASE + len(old)] == old, 'pd_init not as built by step 35'
    b = Asm(PD_INIT)
    b.st32('P5', PD.F_RI, 'R0'); b.lo('R0', T_FIX); b.st32('P5', PX.F_T, 'R0'); b.rts()
    new = b.assemble()
    assert len(new) == len(old), (len(new), len(old))
    put(m, PD_INIT, old, new, f'第 38 步：检测坏点门限固定 {T_FIX}（不明显的热点不处理）')
    m['name'] += f'；第 38 步：检测坏点门限固定 {T_FIX}，不明显的热点不处理'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'pd_init {PD_INIT:#x}: T = {T_FIX} fixed')


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == 'ref':
        r, ts = ref(sys.argv[2:5])
        print('T per frame', ts, '->', 'not OK (照片不达标)' if r is None else f'{len(r)} points')
    elif len(sys.argv) == 3:
        build(sys.argv[1], sys.argv[2])
    else:
        sys.exit(__doc__)
