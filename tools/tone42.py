#!/usr/bin/env python3
"""Step 42: 暗部高光细节 curves retuned on high light ratio photos with sky (work/refset, group 天空 · 大光比).

    开启     shadows ×1 (unchanged), highlight shoulder from output 215 (was 200: highlights 6-7 levels
             darker than stock and flatter between 200 and 225)
    开启 2x  shadows ×2 with the lift reaching further into the darker mid-tones (width 288, was 192),
             highlight shoulder from 200 (was 215): highlights 5-7 levels darker, for skies in high
             light ratio scenes (the owner: 「2x 的亮部多压暗一点」)

Both curves are then made 10 % stronger (the owner: 「强度都稍微加强个 10%」): every output's distance
from the stock table ×1.1, shadow lift and highlight darkening alike, kept monotonic, 0 -> 0, 2047 -> 255.

Only the tone tables change: 1/6/11/16 (开启) and 0/5/10/15 (2x), made from the stock standard tables
2/7/12/17 by tools/tonemod.py. Every other byte of the step-32 file (header, other tables, NR rows) is kept.

    python3 tools/tone42.py LUTS-hl200-nrc-x2 LUTS-t42 [BASE.json OUT.json]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tonemod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCK = os.path.join(ROOT, 'work', 'unpacked', 'LUTS', 'PROCESS', 'LUTS')
ON = dict(slots=(1, 6, 11, 16), strength=1.0, shoulder=215, width=None)
X2 = dict(slots=(0, 5, 10, 15), strength=2.0, shoulder=200, width=288)
GAIN = 1.1
STEP_NAME = '第 42 步：暗部高光细节按天空大光比照片重调（开启：亮部从 215 起压；开启 2x：暗部提亮范围加宽、亮部从 200 起压得更暗；两档强度再加 10%）'


def boost(t, c, g=GAIN):
    """stock table t, curve c -> t + g * (c - t), rounded, clipped, monotonic, ends kept"""
    out = [min(255, max(0, round(a + g * (b - a)))) for a, b in zip(t, c)]
    for v in range(1, 2048):
        out[v] = max(out[v], out[v - 1])
    out[0], out[2047] = 0, 255
    return bytes(out)


def make(src):
    stock = open(STOCK, 'rb').read()
    d = bytearray(src)
    changed = set()
    for c in (ON, X2):
        for s, l in zip(tonemod.STD, c['slots']):
            n = boost(tonemod.table(stock, s), tonemod.make(tonemod.table(stock, s), c['strength'], c['shoulder'], c['width']))
            d[tonemod.BASE + 2048 * l:tonemod.BASE + 2048 * (l + 1)] = n
            changed.update(range(tonemod.BASE + 2048 * l, tonemod.BASE + 2048 * (l + 1)))
            t = tonemod.table(stock, s)
            print(f'  table {s} -> slot {l}: v=32,64,128,256 {[t[v] for v in (32, 64, 128, 256)]} -> '
                  f'{[n[v] for v in (32, 64, 128, 256)]}; v=1000,1400,1800 {[t[v] for v in (1000, 1400, 1800)]} -> '
                  f'{[n[v] for v in (1000, 1400, 1800)]}')
    assert len(d) == len(src) and all(d[i] == src[i] for i in range(len(d)) if i not in changed)
    return bytes(d)


def main():
    a = sys.argv[1:]
    if len(a) not in (2, 4):
        raise SystemExit(__doc__)
    out = make(open(a[0], 'rb').read())
    open(a[1], 'wb').write(out)
    if len(a) == 4:
        m = json.load(open(a[2]))
        m['replace']['LUTS/PROCESS/LUTS'] = os.path.basename(a[1])
        m['name'] += '；' + STEP_NAME
        json.dump(m, open(a[3], 'w'), ensure_ascii=False, indent=1)
        print('wrote', a[3])


if __name__ == '__main__':
    main()
