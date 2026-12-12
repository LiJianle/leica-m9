#!/usr/bin/env python3
"""Step 25: MENU 「每张修复热点」 removed (owner, 2026-12-12: 坏点屏蔽 makes it unnecessary).

- MENU table (relocated m9-plus copy at 0x2b288): the 0x10f2 row is taken out, the rows after it move up
  one slot (32 B), the last slot becomes a second terminator. Nothing refers to a row by address or index
  (checked: no word / immediate in the image points at 0x2b2c8..0x2b368 except the hot row's own label).
- The switch is forced off: pix_hook (step 20, 0x2bfd6) builds settings byte 0xd = 2 + 4 x hot_on + pix;
  its "R0 = [P3]" (hot_on) -> "R0 = 0", so byte 0xd is 2 / 3 and the BF561 hot-pixel pass (step 7) never
  runs, even if a saved record still has the bit set. Its BF561 code stays in place, unused.

    python3 tools/hotoff.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put

TABLE, ROW = 0x2b288, 32
ID_HOT = 0x10f2
HOOK_LD = 0x2bfe0                      # R0 = [P3 + 0x0]  (P3 = hot_on)
STEP_NAME = '第 25 步：去掉「每张修复热点」（开关固定为关）'


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    rows = []
    a = TABLE
    while True:
        r = img[a - 0x20000:a - 0x20000 + ROW]
        rows.append((a, r))
        if struct.unpack_from('<I', r, 0)[0] == 0 and struct.unpack_from('<I', r, 4)[0] == 0:
            break
        a += ROW
    ids = [struct.unpack_from('<I', r, 4)[0] for _, r in rows]
    k = ids.index(ID_HOT)
    assert ids[k + 1:] == [0x10f3, 0x10f4, 0x10f5, 0x10f6, 0], [hex(i) for i in ids[k:]]
    lo = rows[k][0]; hi = rows[-1][0] + ROW
    old = img[lo - 0x20000:hi - 0x20000]
    new = old[ROW:] + old[-ROW:]                      # move up, terminator twice
    put(m, lo, old, new, '第 25 步：去掉 0x10f2「每张修复热点」行，后面的行上移')

    c = Asm(HOOK_LD); c.li('R0', 0); c.nop(); ld = c.assemble(); c.verify()
    put(m, HOOK_LD, bytes.fromhex('18e40000'), ld, '第 25 步：热点开关固定为关（字节 0xd = 2 + 坏点屏蔽）')

    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'removed row {lo:#x} ({len(ids) - 1} rows before, {len(ids) - 2} after), hot_on load {HOOK_LD:#x} -> 0; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
