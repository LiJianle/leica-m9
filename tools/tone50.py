#!/usr/bin/env python3
"""Step 50: 暗部高光细节 also opens the deepest shadows (the owner, 2026-12-17: 「阴影也要提升宽容度」,
「用轻和强 直接融合到现在的高光阴影优化的两个档位里 对应 1x 和 2x … 之前的曲线可能要削弱一点」).

Measured on the owner's stock DNG + JPG pairs: where the stock JPG is dead black (<= 3) the raw sits 7.7 to 8.6
stops below clipping, with a signal of 7 to 13 times the noise at ISO 160-200. The step-42 lift peaks at JPEG 30
and is zero at black, so that last stop stayed black (2x: -8 stops = 3, -9 stops = 1).

New table = step-42 curve (weakened) + toe:
    toe(v) = T x interp(stops below the 11-bit top, -12..-4 -> 0 1 2 4 7 5 2 1 0)   JPEG levels
    开启      T = 1.3 (轻 was 1.0; the owner: 「第一档的暗部宽容度再高一点点」)   lift 7.2 -> 5.9
    开启 2x   T = 1.3 + 0.7 k/9 (强 = 2 at k = 9)  lift 7.2 + 12.8 s -> that - T      (k = scene level of step 44, s = 0.40 + 0.05 k)
The lift is reduced by what the toe adds at its peak (JPEG 30: one level per T), so the mid shadows keep their
brightness and only the deepest stop opens. Dark scenes (small k) get the small toe: no grey night pictures.
2x is never weaker than 开启 (T >= 1, lift larger at every k). The highlight part is unchanged.

Only tone tables are replaced, in place (same file size): 1/6/11/16, 0/5/10/15 and the 40 tables of the 10 levels.

    python3 tools/tone50.py BASE.json OUT.json
"""
import json
import math
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone
import tone42
import tonemod

LUTS_IN, LUTS_OUT = 'LUTS-t49', 'LUTS-t50'
T_ON = 1.3                                      # 开启: the owner asked for a little more than 轻 (1.0), 2026-12-17
PTS = ((-12, 0), (-11, 1), (-10, 2), (-9, 4), (-8, 7), (-7, 5), (-6, 2), (-5, 1), (-4, 0))
STEP_NAME = '第 50 步：暗部高光细节把最暗的一档也打开（开启 = 轻，开启 2x = 强并跟着场景走；原来的暗部提亮相应减一点）'


def toe(v):
    if v == 0:
        return 0.0
    s = math.log2(v / 2047)
    if s <= PTS[0][0] or s >= PTS[-1][0]:
        return 0.0
    for (s0, d0), (s1, d1) in zip(PTS, PTS[1:]):
        if s <= s1:
            return d0 + (d1 - d0) * (s - s0) / (s1 - s0)


def curve(t, lift, dark, T):
    """t: stock standard table -> new table"""
    a = lift / 255 / (tone42.M / (tone42.K + 1) * (tone42.K / (tone42.K + 1)) ** tone42.K)
    b = dark / 255 / ((1 - tone42.N) / (tone42.J + 1) * (tone42.J / (tone42.J + 1)) ** tone42.J)
    s = tone42.smooth_stock(t)
    out = [min(255, max(0, round(255 * (y / 255 + tone42.delta(y / 255, a, b)) + T * toe(v)))) for v, y in enumerate(s)]
    for v in range(1, 2048):
        out[v] = max(out[v], out[v - 1])
    out[0] = 0
    for v in range(2048):
        if t[v] == 255:
            out[v] = 255
    return bytes(out)


def params(k=None):
    """k = None: 开启; k = 0..9: the 2x level -> (lift, dark, T)"""
    if k is None:
        return 7.2 - T_ON, 2.4, T_ON
    s, T = autotone.strength(k), T_ON + (2 - T_ON) * k / 9
    return 7.2 + 12.8 * s - T, 2.4 + 7.6 * s, T


def make_luts(src):
    d = bytearray(src)
    h1 = struct.unpack_from('<I', d, 4)[0]
    stock = open(tone42.STOCK, 'rb').read()
    jobs = [(1, None), (0, 9)] + [(autotone.ck(k), k) for k in range(autotone.NLEV)]
    done = set()
    for slot, k in jobs:
        for base, std in ((0, 2), (5, 7), (10, 12), (15, 17)):
            i = slot + base
            assert i not in done
            done.add(i)
            old = bytes(d[h1 + 2048 * i:h1 + 2048 * (i + 1)])
            new = curve(tonemod.table(stock, std), *params(k))
            assert all(n >= o - 2 for n, o in zip(new[:64], old[:64])) and new[1024:] == old[1024:] or slot == 0, (i, k)
            d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = new
    assert len(d) == len(src) and len(done) == 48
    return bytes(d)


def main():
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    m = json.load(open(sys.argv[1]))
    dd = os.path.dirname(os.path.abspath(sys.argv[1]))
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    open(os.path.join(dd, LUTS_OUT), 'wb').write(make_luts(open(os.path.join(dd, LUTS_IN), 'rb').read()))
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(sys.argv[2], 'w'), ensure_ascii=False, indent=1)
    print('wrote', sys.argv[2], LUTS_OUT)


if __name__ == '__main__':
    main()
