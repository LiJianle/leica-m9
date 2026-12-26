#!/usr/bin/env python3
"""Step 105 (the owner, 2026-12-22, on the comparison picture of step 102: 「现在这个南瓜会不会太黄了」): the lowest colour
temperature AWB 增强 allows in real daylight goes from 5000 K to 4400 K.

Public photo 14 (pumpkins in the afternoon sun, Bv 6.8) has white stickers in the sun: they are neutral at 4100-4300 K. Leica
picks 3500 K (blue), step 102 gave 5000 K (yellow). 4400 K leaves a little of the warmth of the sun.
The limit only acts when Leica's own value is below it (step 102: never cooler than Leica's own value up to 5200 K), at Bv 5 and
above: 1 of the owner's 308 auto-WB shots changes, 5000 -> 4785 K.

One constant in d_lim (step 102), same length.

    python3 tools/awbsun105.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import awbday102 as D
from bfasm import Asm
from pixopts import built_image, put

BASE = 0x20000
STEP_NAME = '第 105 步：AWB 增强白天最低色温从 5000 K 降到 4400 K（下午的太阳不再偏黄）'


def load(q): a = Asm(0); a.li('R1', q); return a.assemble()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); old, new = load(D.FLOOR), load(D.FLOOR105); assert len(old) == len(new)
    lo = [int(p['addr'], 16) for p in m['patches'] if '第 102 步：d_lim' in p.get('note', '')]; assert len(lo) == 1
    body = img[lo[0] - BASE:lo[0] - BASE + 164]; assert body.count(old) == 1; x = lo[0] + body.index(old)
    put(m, x, old, new, f'第 105 步：白天最低色温 q {D.FLOOR} → {D.FLOOR105}（Q14，5000 K → 4400 K）')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(hex(x), old.hex(), '->', new.hex())


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
