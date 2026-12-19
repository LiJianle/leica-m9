#!/usr/bin/env python3
"""Step 57: in the 仿色 list "5207+" comes after "5207" (the owner, 2026-12-17).

Only the rows of the option list (tools/lookfix.py o_look6: text, value, 0, 0x100, 0) change places. The stored values
keep their meaning (1 = 5207+, 5 = 5207), menu, INFO card wheel and settings look an entry up by its value.

Also: the red lines at the end of the battery and shots-left gauges on the INFO page are 3 pixels wide, not 2
(the owner: 「这两个竖线再粗一点点」; tools/menupatch.py info_draw: R1 = 96; R2 = 2; R3 = 20 before the two fill calls).

    python3 tools/lookorder.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import built_image, put

BASE, ORDER = 0x20000, (0, 2, 3, 4, 5, 1)
STEP_NAME = '第 57 步：仿色菜单里 5207+ 排在 5207 下面；INFO 页两条红竖线加粗到 3 像素'


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    s = lambda t: img[t - BASE:img.index(b'\0', t - BASE)]
    hits = []
    for x in range(0, len(img) - 140, 4):
        w = struct.unpack_from('<35I', img, x)
        if all(w[5 * i + 1] == i and w[5 * i + 2:5 * i + 5] == (0, 0x100, 0) and BASE < w[5 * i] < BASE + len(img) for i in range(6)) and not any(w[30:]):
            if s(w[5]) == b'5207+' and s(w[25]) == b'5207': hits.append(x + BASE)
    assert len(hits) == 1, [hex(h) for h in hits]
    a = hits[0]; old = bytes(img[a - BASE:a - BASE + 120]); rows = [old[20 * i:20 * i + 20] for i in range(6)]
    put(m, a, old, b''.join(rows[i] for i in ORDER), STEP_NAME)
    from bfasm import Asm
    def line(w):
        c = Asm(0x80000); c.li('R1', 96); c.li('R2', w); c.li('R3', 20); return c.assemble()
    old, new = line(2), line(3); n = 0; x = img.find(old)
    while x >= 0:
        put(m, x + BASE, old, new, STEP_NAME); n += 1; x = img.find(old, x + 1)
    assert n == 2, n
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('list at', hex(a), [s(struct.unpack_from('<I', rows[i])[0]).decode() for i in ORDER])


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
