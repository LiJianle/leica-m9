#!/usr/bin/env python3
"""Step 29: 回放快速预览 has no switch any more, it is always on (owner, 2026-12-13: 「不用开关 默认打开就行」).

- MENU table (0x2b288): the 0x10f6 row (the last one) becomes a second terminator.
- fp_job (0xd16f4, step 19, before the stock DNG load) and fp_erase (0x4a764, the playback erase method)
  each test the switch word fastoff_on (0x2c070): "R0 = [P0]; CC = R0 == 0; IF !CC JUMP stock". The branch
  becomes a NOP, so a saved record with the switch off (persist bit 5) no longer turns it off.
  The word, its get/disp code and the persist bit stay, unused.

    python3 tools/fastalways.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import built_image, put

BASE = 0x20000
TABLE, ROW = 0x2b288, 32
ID_FAST = 0x10f6
FAST_OFF = 0x2c070
TESTS = (0xd16f4, 0x4a764)               # P0 = &fastoff_on; R0 = [P0]; CC = R0 == 0; IF !CC JUMP ...
STEP_NAME = '第 29 步：回放快速预览固定开启，菜单去掉这一行'


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)

    a = TABLE
    while struct.unpack_from('<I', img, a - BASE + 4)[0] != ID_FAST:
        a += ROW
    end = img[a - BASE + ROW:a - BASE + 2 * ROW]
    assert struct.unpack_from('<II', end) == (0, 0), 'the 回放快速预览 row is not the last one'
    put(m, a, img[a - BASE:a - BASE + ROW], end, '第 29 步：去掉 0x10f6「回放快速预览」行')

    lp = bytes.fromhex('08e1') + struct.pack('<H', FAST_OFF & 0xffff) + bytes.fromhex('48e1') + \
        struct.pack('<H', FAST_OFF >> 16) + bytes.fromhex('00e40000000c')
    for t in TESTS:
        o = t - BASE
        assert img[o:o + len(lp)] == lp, hex(t)
        br = img[o + len(lp):o + len(lp) + 2]
        assert br[1] == 0x10, (hex(t), br.hex())              # IF !CC JUMP (short)
        put(m, t + len(lp), br, b'\0\0', '第 29 步：不再看回放快速预览开关')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'removed row {a:#x}, {len(TESTS)} switch tests -> NOP; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
