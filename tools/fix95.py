#!/usr/bin/env python3
"""Step 95 (the owner, 2026-12-21, after flashing build 94):

1. 「SW ? V0 去掉」: the step-88 switch probe is removed. The owner's camera test with it (2026-12-21): switch S -> C,
   half-press: still 「SW ? V0」; after one shot: 「SW C V1」. So the main program learns the switch position only after a
   shot (status message 91 comes with the shot); that result is all the probe was for. Step 92's pn_draw was the only
   caller of the probe (three JUMP.L 0x8b7c0 = its "previous draw"); they now jump to what the probe itself called first
   (0xcc9f0, step 31's INFO draw chain), and the probe's 174 bytes at 0x8b7c0 go back to the stock bytes (the patch is
   dropped).
2. DELETE right after power-on showed the stock INFO page (rows of the MENU showing through) instead of the panel; after
   one INFO-key open it worked. pn_draw (step 92) drew the panel only when the INFO widget's +0x14 / +0x18 were 0 (the
   check copied from step 5's info_draw, which falls back to the stock draw too), so on that first open they were not 0
   (not reproduced in the emulator, where the first DELETE works). The panel now ignores them: while the panel is on it
   always paints the whole screen (it fills 0,0,320,240 itself and never used the widget's rectangle). The INFO page
   itself is unchanged (the owner: opening it first with INFO always looks right).

    python3 tools/fix95.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 95 步：去掉开关测试文字；DELETE 面板不再看 INFO 页位置'
PROBE, PROBE_LEN, PROBE_DRAW = 0x8b7c0, 174, 0xcc9f0
PN_DRAW = 0xc20ec
SITES = [(0xc20fc, PROBE_DRAW, 'pn_draw 面板关着：直接画 INFO 页（原来经过开关测试）'),
         (0xc210a, 0xc210e, 'pn_draw 不再看 +0x14'),
         (0xc2116, 0xc211a, 'pn_draw 不再看 +0x18')]


def jl(at, to):
    a = Asm(at); a.jump_l(to); b = a.assemble(); a.verify(); return b


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    # the probe: the one patch at 0x8b7c0, starting with its own CALL 0xcc9f0; nothing but pn_draw jumps to it
    probe = [p for p in m['patches'] if p['file'] == 'BF547' and p.get('addr') == hex(PROBE)]
    assert len(probe) == 1 and len(probe[0]['new']) // 2 == PROBE_LEN, probe
    pb = bytes.fromhex(probe[0]['new'])
    a = Asm(PROBE + 6); a.call(PROBE_DRAW); assert pb[6:10] == a.assemble(), 'probe does not start with CALL 0xcc9f0'
    for at, _, _ in SITES:
        assert img[at - BASE:at - BASE + 4] == jl(at, PROBE), f'{at:#x} is not JUMP.L {PROBE:#x}'
    # every 32-bit JUMP.L / CALL (first halfword 0xe2xx / 0xe3xx) whose target is the probe, other than the three sites
    sites = {s[0] for s in SITES}
    others = []
    for i in range(0, len(img) - 3, 2):
        h0 = img[i] | img[i + 1] << 8
        if h0 >> 9 != 0xe2 >> 1:
            continue
        off = ((h0 & 0xff) << 16) | (img[i + 2] | img[i + 3] << 8)
        off -= (1 << 24) if off & (1 << 23) else 0
        if i + BASE + 2 * off == PROBE and i + BASE not in sites:
            others.append(hex(i + BASE))
    assert not others, ('other jumps / calls to the probe', others)
    for at, to, what in SITES:
        put(m, at, img[at - BASE:at - BASE + 4], jl(at, to), f'{STEP_NAME}：{what}')
    m['patches'].remove(probe[0])
    after = built_image(m)
    assert after[PROBE - BASE:PROBE - BASE + PROBE_LEN] == stock[PROBE - BASE:PROBE - BASE + PROBE_LEN]
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
