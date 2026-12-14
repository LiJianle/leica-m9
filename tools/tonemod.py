#!/usr/bin/env python3
"""Make "standard contrast + a bit more shadow/highlight detail" tone tables for the M9 JPEG path.

The BF561 maps every pixel's 11-bit colour-matrix output v (0..2047) through one u8[2048] tone table
(LUTS/PROCESS/LUTS, 20 tables at 0xcf8; index = 10*family + 5*colourspace + contrast, contrast 0..4,
2 = standard). This tool takes the four standard tables (2, 7, 12, 17), changes only their two ends,
and writes the result into the four "low" contrast slots (1, 6, 11, 16). The camera's own contrast
menu then works as the on/off switch: 标准 = stock, 低 = stock look with more detail at the ends.

Shadows: new(v) = t(g(v)), and for v <= FLOOR_TO at least floor(v * FLOOR), with g(v) = v + K*v*(1 - v/V1)^2 for v < V1.
          g(0) = 0, the slope at black is 1 + K, and g joins the identity smoothly at V1.
Highlights: new(v) = t(h(v)), h(v) = v - c*(v - S)^2 for v > S, with h(2047) = the first input the
          stock table maps to 255, so the codes that were all clipped to white get distinct values.
Everything between V1 and S is byte-identical to the stock standard table.

  python3 tools/tonemod.py <stock LUTS> <out LUTS> [--strength 2] [--shoulder 215] [--width 288] [--png preview.png]

--shoulder y: highlights use the exponential shoulder from output level y instead (no kink, ends at 255
only at input 2047). 2026-12-11 user choice: --strength 1 --shoulder 215 (tools/tonesim.py "暗部×1 + 高光轻压").

--strength k scales the shadow change only: new(v) = t(v) + k * (shadow(v) - t(v)) for v < V1, so k = 2
doubles the lift measured on the real camera (v2 photos: about +6 of 255 at JPEG level 40 for k = 1).
The highlight shoulder is not scaled. The result stays monotonic and t(0) = 0.
"""
import math
import sys

K, V1, FLOOR, FLOOR_TO = 0.35, 192, 0.35, 24   # shadow lift: small on purpose (keep the M9 look)
S = 1600                           # highlight shoulder starts here
BASE = 0xcf8
STD, LOW = (2, 7, 12, 17), (1, 6, 11, 16)


def table(d, i):
    return d[BASE + 2048 * i: BASE + 2048 * (i + 1)]


def interp(t, x):
    i = min(int(x), 2046); f = x - i
    return t[i] * (1 - f) + t[i + 1] * f


def shoulder(t, y_start):
    """exponential highlight roll-off (tools/tonesim.py soft_shoulder, k matched to the stock slope):
    stock up to vs = first input with t >= y_start, then t[vs] + (255 - t[vs]) * (1 - e^(-k u)) / (1 - e^(-k))
    over u = 0..1 (vs..2047), so the curve reaches 255 only at 2047 and joins without a kink."""
    vs = next(v for v in range(2048) if t[v] >= y_start); L = 2047 - vs
    r = (t[min(vs + 8, 2047)] - t[vs - 8]) / 16 * L / (255 - t[vs])
    g = lambda k: 1.0 if abs(k) < 1e-9 else k / (1 - math.exp(-k))
    lo, hi = -60.0, 60.0
    for _ in range(100):
        k = (lo + hi) / 2
        lo, hi = (k, hi) if g(k) < r else (lo, k)
    out = {}
    for v in range(vs, 2048):
        u = (v - vs) / L
        f = u if abs(k) < 1e-9 else (1 - math.exp(-k * u)) / (1 - math.exp(-k))
        out[v] = t[vs] + (255 - t[vs]) * f
    return out


def make(t, strength=1.0, shoulder_from=None, width=None):
    """shoulder_from: None = v1 highlight change (h(v) above S); a number = exponential shoulder from
    that output level (2026-12-11 choice: 215, "高光轻压").
    width: input where the shadow lift ends (default V1 = 192); 288 also lifts the darker mid-tones
    (step 42 「开启 2x」)"""
    V1 = width or globals()['V1']
    sh = shoulder(t, shoulder_from) if shoulder_from else None
    clip = next(v for v in range(2048) if t[v] == 255)
    c = (2047 - clip) / (2047 - S) ** 2 if clip < 2047 else 0.0
    out = []
    for v in range(2048):
        if v < V1:
            g = v + K * v * (1 - v / V1) ** 2
            y = round(interp(t, g))
            if v <= FLOOR_TO:                   # only the very first codes: no flat black run
                y = max(y, int(v * FLOOR))
            y = round(t[v] + strength * (y - t[v]))
        elif sh is not None:
            y = round(sh[v]) if v in sh else t[v]
        elif v > S:
            y = round(interp(t, v - c * (v - S) ** 2))
        else:
            y = t[v]
        out.append(min(255, y))
    for v in range(1, 2048):                    # keep it monotonic
        out[v] = max(out[v], out[v - 1])
    assert out[0] == 0 and out[2047] == 255
    return bytes(out)


def main():
    args = sys.argv[1:]
    png = None
    strength = 1.0
    shoulder_from = None
    width = None
    if '--width' in args:
        i = args.index('--width'); width = int(args[i + 1]); del args[i:i + 2]
    if '--shoulder' in args:
        i = args.index('--shoulder'); shoulder_from = int(args[i + 1]); del args[i:i + 2]
    if '--strength' in args:
        i = args.index('--strength'); strength = float(args[i + 1]); del args[i:i + 2]
    if '--png' in args:
        i = args.index('--png'); png = args[i + 1]; del args[i:i + 2]
    src, dst = args
    d = bytearray(open(src, 'rb').read())
    assert int.from_bytes(d[0:4], 'little') == 13 and int.from_bytes(d[4:8], 'little') == BASE
    news = {}
    for s, l in zip(STD, LOW):
        t = table(d, s); n = make(t, strength, shoulder_from, width); news[s] = (t, n)
        d[BASE + 2048 * l: BASE + 2048 * (l + 1)] = n
        same = sum(a == b for a, b in zip(t, n))
        print(f'table {s} -> slot {l}: {same}/2048 bytes equal to stock standard;'
              f' v=8,16,32,64,128: {[t[v] for v in (8,16,32,64,128)]} -> {[n[v] for v in (8,16,32,64,128)]};'
              f' v=1900,1950,2000,2040: {[t[v] for v in (1900,1950,2000,2040)]} -> {[n[v] for v in (1900,1950,2000,2040)]}')
    open(dst, 'wb').write(d)
    if png:
        preview(news[2], png)


def preview(tn, path):
    """Two ramps (deep shadows 0..255, highlights 1792..2047), stock above new, 4x zoom."""
    from PIL import Image, ImageDraw
    t, n = tn
    W, H = 1024, 60
    img = Image.new('RGB', (W, 4 * H + 60), (40, 40, 40))
    dr = ImageDraw.Draw(img)
    rows = [('暗部 原厂', t, 0, 256), ('暗部 新', n, 0, 256), ('高光 原厂', t, 1792, 2048), ('高光 新', n, 1792, 2048)]
    for r, (label, tab, a, b) in enumerate(rows):
        y0 = 20 + r * (H + 10) + (10 if r >= 2 else 0)
        for x in range(W):
            v = a + (b - a) * x // W
            g = tab[v]
            if a == 0:                           # show the shadow ramp brightened 4x so the steps are visible
                g = min(255, g * 4)
            dr.line([(x, y0), (x, y0 + H - 1)], fill=(g, g, g))
    img.save(path)


if __name__ == '__main__':
    main()
