#!/usr/bin/env python3
"""Step 27: the pixel-mapping dialogs left the stock question boxes with empty buttons (bug since
tools/pixguide.py, i.e. in every build that has 检测坏点, the camera's build 21 included).

Our three boxes (guide / busy / result) borrow the stock question box object: pg_save keeps its two
button labels (text + translate flag) before we write ours, pg_restore puts them back when a stock box
opens (msgbox_open, return address 0x40f40). The guard that makes each run once had the condition the
wrong way round (pixguide.py: if_far(..., neg=not to_save), should be neg=to_save):
  - pg_save ran only when something was already saved, so it never ran ("saved" starts at 0);
  - pg_restore ran when nothing was saved, i.e. every time, copying the all-zero save area over the
    labels: after the first 检测坏点 dialog, 传感器清洁 / 格式化 / ... showed blank buttons until power off.
    (Buttons still worked; only their text was gone.)
The fix flips the two short branches (IF !CC <-> IF CC) in the built code. pixguide.py itself is left as it
was, so the earlier steps rebuild byte for byte; it carries a note pointing here.

    python3 tools/pgfix.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import built_image, put

# (address of the short branch after "CC = R0 == 0" on "saved", old, new)
SITES = ((0xd2c68, '0310', '0318', 'pg_save：只有还没存过（saved = 0）才存'),
         (0xd2d10, '0318', '0310', 'pg_restore：只有存过（saved ≠ 0）才还原'))
STEP_NAME = '第 27 步：修好坏点检测对话框之后原厂确认框按钮变空白'


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    for addr, old, new, note in SITES:
        assert img[addr - 2 - 0x20000:addr - 0x20000] == bytes.fromhex('000c'), hex(addr)   # CC = R0 == 0
        put(m, addr, bytes.fromhex(old), bytes.fromhex(new), '第 27 步：' + note)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'flipped {len(SITES)} branches; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
