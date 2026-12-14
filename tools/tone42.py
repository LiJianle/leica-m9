#!/usr/bin/env python3
"""Step 42: 暗部高光细节 curves redesigned the way a Photoshop curve is drawn on the stock JPEG.

The owner's brief (2026-12-15): tuned on high light ratio photos with sky (work/refset, group 天空 · 大光比);
black and white stay put, the darker / brighter a tone the steeper the curve, the mid-tones as close to
stock as possible, no seams and no wiggles.

    x = stock JPEG level / 255, new = x + D(x):
    D(x) =  a x (1 - x/m)^k                       x < m   shadow lift, slope 1 + a at black
         -  b (1 - x) ((x - n) / (1 - n))^j      x > n   highlight darkening, slope 1 + b at white
    m = 120/255, k = 3: the lift peaks at JPEG 30 and is gone by about 110, so only the darker tones are
    lifted (the owner: 「中间调的靠近暗部的过渡点再靠近暗部一点 相当于更加暗的才被拉曲线多一点」);
    n = 145/255, j = 4.5: the darkening peaks at JPEG 235 and fades in slowly from 145
    (the owner's sketch, 2026-12-15: 「把高光暗部的峰值往黑白靠一点 然后和原厂的过渡更柔和一点」).
    Both parts are below 0.5 level between JPEG 110 and 170 and join the stock curve with matching slope.

    开启     lift peak +7.2, darkening peak -2.4 JPEG levels
    开启 2x  lift peak +20,  darkening peak -10   (for high light ratio scenes)

x is the stock table made continuous first (a line through the points where it steps to the next level),
so the new table has no stair-step wiggles from the 8-bit stock table.

Only the tone tables change: 1/6/11/16 (开启) and 0/5/10/15 (2x), made from the stock standard tables
2/7/12/17. Every other byte of the step-32 file (header, other tables, NR rows) is kept.

    python3 tools/tone42.py LUTS-hl200-nrc-x2 LUTS-t42 [BASE.json OUT.json]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tonemod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STOCK = os.path.join(ROOT, 'work', 'unpacked', 'LUTS', 'PROCESS', 'LUTS')
M, K, N, J = 120 / 255, 3.0, 145 / 255, 4.5
ON = dict(slots=(1, 6, 11, 16), lift=7.2, dark=2.4)
X2 = dict(slots=(0, 5, 10, 15), lift=20.0, dark=10.0)
STEP_NAME = '第 42 步：暗部高光细节曲线重做（按原厂 JPEG 亮度拉的平滑曲线：黑白不动，越暗越亮越陡，峰值靠近黑白、和中间调过渡柔和；开启暗部 +7、亮部 -2，开启 2x 暗部 +20、亮部 -10）'


def smooth_stock(t):
    """stock u8[2048] -> float levels: the level-k step starts at the first v with t[v] >= k, so the real
    curve passes k - 0.5 at v - 0.5; straight lines in between; 255 from the first 255 on"""
    xs, ys = [0.0], [0.0]
    for k in range(1, 256):
        v = next((i for i in range(2048) if t[i] >= k), None)
        if v is None:
            break
        if v > 0 and v - 0.5 > xs[-1]:
            xs.append(v - 0.5); ys.append(k - 0.5)
    clip = next(i for i in range(2048) if t[i] == 255)
    xs.append(float(clip)); ys.append(255.0)
    out, j = [], 0
    for v in range(2048):
        if v >= clip:
            out.append(255.0); continue
        while xs[j + 1] < v:
            j += 1
        x0, x1, y0, y1 = xs[j], xs[j + 1], ys[j], ys[j + 1]
        out.append(y0 + (y1 - y0) * (v - x0) / (x1 - x0))
    return out


def delta(x, a, b):
    d = 0.0
    if x < M:
        d += a * x * (1 - x / M) ** K
    if x > N:
        d -= b * (1 - x) * ((x - N) / (1 - N)) ** J
    return d


def curve(t, lift, dark):
    a = lift / 255 / (M / (K + 1) * (K / (K + 1)) ** K)          # peak of x (1 - x/m)^k is at x = m/(k+1)
    b = dark / 255 / ((1 - N) / (J + 1) * (J / (J + 1)) ** J)    # peak of (1 - x) u^j is at 1 - x = (1 - n)/(j+1)
    s = smooth_stock(t)
    out = [min(255, max(0, round(255 * (y / 255 + delta(y / 255, a, b))))) for y in s]
    for v in range(1, 2048):
        out[v] = max(out[v], out[v - 1])
    out[0] = 0
    for v in range(2048):
        if t[v] == 255:
            out[v] = 255
    return bytes(out)


def make(src):
    stock = open(STOCK, 'rb').read()
    d = bytearray(src)
    changed = set()
    for c in (ON, X2):
        for s, l in zip(tonemod.STD, c['slots']):
            t = tonemod.table(stock, s)
            n = curve(t, c['lift'], c['dark'])
            d[tonemod.BASE + 2048 * l:tonemod.BASE + 2048 * (l + 1)] = n
            changed.update(range(tonemod.BASE + 2048 * l, tonemod.BASE + 2048 * (l + 1)))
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
