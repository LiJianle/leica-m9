"""Step 91 二次测光: integer model of the in-camera calculation (bit-exact with the BF547 code in tools/remeter91.py).

Algorithm A 「拉齐平均」 (the owner's pick, 2026-12-20; docs/remeter-research.md):
- 600 FPGA grid cells (30 x 20, over the whole frame, each one 8 x 8 pixel patch; no centre weight), green minus black, clamped to 1..0x3fff;
- L = log2 in 1/16 EV: halve until below 64 (+16 per halving), then table LT[v] = round(16 log2 v);
- histogram of L (256 bins); P10 / P90 / P98 = bin of sorted cell 60 / 539 / 587;
- m = mean of L clamped to [P10, P90], in 1/256 EV: sum * 1748 >> 16  (1748 / 65536 = 16 / 600);
- x = T8 - m, clamped to +-384 (1.5 EV);
- brightening only while the brightest 2 % stay below 55 % of white: x <= 16 (L(0.55 (15883 - black)) - P98), not below 0;
- result c8 in 1/256 EV. The DNG BaselineExposure numerator gets + (c8 * denominator) >> 8.
"""
import math

LT = [0] + [round(16 * math.log2(v)) for v in range(1, 64)]
T8 = None          # set by calibrate() / the constant in remeter91.py
LIM8 = 384
K10, K90, K98 = 60, 539, 587


NEW = False        # step 101 rules (tools/remeter101.py)
UP34, CAP101, MID101, UPLIM8, DNLIM8 = 3, 8684, 5079, 512, -256       # 0.53 / 0.31 of white, Q14


def tune101():
    """step 101: P2 / P50 / P98, new correction rule; returns T8 = median m8 of the same 459 shots with these
    constants, on the camera's own grids (maker note 0x3903; a cell is one 8 x 8 pixel patch, black and shading corrected)"""
    global K10, K90, NEW
    K10, K90, NEW = 12, 300, True
    return 2555


def tune108():
    """step 108 (tools/remeter108.py): brighten less, the brightest 2 % stay <= 28 % of white, <= 1.2 EV"""
    global CAP101, UPLIM8
    CAP101, UPLIM8 = 4588, 307
    return tune101()


UP112 = False


def tune112():
    """step 112 (tools/remjpg112.py): a photo that is only somewhat dark is brightened by half a stop at most"""
    global UP112
    UP112 = True
    return tune108()


def up112(x):
    """x = 1/256 EV darker than normal: half of it, at most 0.5 EV; from 2 EV on slowly more (1.2 EV at 3 EV)"""
    return min(x >> 1, 128) + (max(x - 512, 0) * 180 >> 8)


def qlog(v):
    v = max(1, min(int(v), 0x3fff)); n = 0
    while v >= 64:
        v >>= 1; n += 16
    return LT[v] + n


def stats(G, black):
    h = [0] * 256
    for g in G:
        h[qlog(g - black)] += 1
    cum = 0; p10 = p90 = p98 = -1
    for b in range(256):
        cum += h[b]
        if p10 < 0 and cum > K10: p10 = b
        if p90 < 0 and cum > K90: p90 = b
        if p98 < 0 and cum > K98: p98 = b; break
    s = sum(h[b] * min(max(b, p10), p98 if NEW else p90) for b in range(256))
    return p10, p90, p98, s


def model(G, black, t8):
    p10, p90, p98, s = stats(G, black)
    m8 = (s * 1748) >> 16
    x = max(-LIM8, min(LIM8, t8 - m8))
    if x > 0:
        cap = (qlog((15883 - black) * 9011 >> 14) - p98) * 16
        x = min(x, max(cap, 0))
    return x


def shaded(G, black, shade):
    """step 101: the cells as the stock loop at 0xb014a makes them (black off, Q14 lens-shading gain, 0 .. 0x3fff)"""
    return [min(max(g - black, 0) * s >> 14, 0x3fff) for g, s in zip(G, shade)]


def model101(G, black, shade, t8):
    p2, p50, p98, s = stats(shaded(G, black, shade), 0)
    x = t8 - ((s * 1748) >> 16); w = 15883 - black
    if x > 0:                                        # brighten: 3/4 of the way (step 112: up112), brightest 2 % stay <= 53 % of white (step 108: 28 %), <= 2 EV (1.2)
        return min(up112(x) if UP112 else (x * UP34) >> 2, UPLIM8, max((qlog(w * CAP101 >> 14) - p98) * 16, 0))
    return max(x, DNLIM8, min((qlog(w * MID101 >> 14) - p50) * 16, 0))         # darken only if the median cell is above 31 % of white


def m8_of(G, black):
    return (stats(G, black)[3] * 1748) >> 16


def dng_num(num, den, c8):
    return num + ((c8 * den) >> 8)
