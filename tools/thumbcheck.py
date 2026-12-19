#!/usr/bin/env python3
"""Compare the small picture the camera stored inside a JPG (EXIF thumbnail / preview) with the JPG itself.

    python3 tools/thumbcheck.py FILE.JPG [...]        per file: size of the embedded picture, mean and worst colour difference (dE76),
                                                      difference per colour group, and a side-by-side sheet next to the file (--sheet DIR)
"""
import io, os, sys
import numpy as np
from PIL import Image


def embedded(path):
    b = open(path, 'rb').read(); out = []; i = 2
    while True:
        i = b.find(b'\xff\xd8\xff', i)
        if i < 0: break
        try:
            im = Image.open(io.BytesIO(b[i:])); im.load(); out.append((i, im.convert('RGB')))
        except Exception:
            pass
        i += 3
    return out


def lab(rgb):
    c = rgb.astype(float) / 255; c = np.where(c > .04045, ((c + .055) / 1.055) ** 2.4, c / 12.92)
    xyz = c @ np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]]).T / np.array([.9505, 1, 1.089])
    f = np.where(xyz > .008856, np.cbrt(xyz), 7.787 * xyz + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def compare(path, sheet=None):
    main = Image.open(path).convert('RGB'); res = []
    for off, t in embedded(path):
        if t.size[0] >= main.size[0]: continue
        w, h = t.size; ar = main.size[0] / main.size[1]
        if abs(w / h - ar) > .02:                                  # letterboxed thumbnail: crop the bars
            hh = round(w / ar); y0 = (h - hh) // 2; t = t.crop((0, y0, w, y0 + hh)); w, h = t.size
        m = np.asarray(main.resize((w, h), Image.BOX)); a = np.asarray(t)
        k = 4; f = lambda x: np.asarray(Image.fromarray(x).resize((w // k, h // k), Image.BOX))
        A, M = f(a), f(m); la, lm = lab(A), lab(M); de = np.sqrt(((la - lm) ** 2).sum(-1))
        ch = np.hypot(lm[..., 1], lm[..., 2]); hue = np.degrees(np.arctan2(lm[..., 2], lm[..., 1])) % 360
        groups = {'灰': ch < 8, '红橙': (ch >= 15) & ((hue < 60) | (hue >= 330)), '黄': (ch >= 15) & (hue >= 60) & (hue < 110),
                  '绿': (ch >= 15) & (hue >= 110) & (hue < 190), '青蓝': (ch >= 15) & (hue >= 190) & (hue < 300), '暗部': lm[..., 0] < 20, '亮部': lm[..., 0] > 85}
        g = {n: (round(float(de[s].mean()), 1), [round(float(v), 1) for v in (la - lm)[s].mean(0)]) for n, s in groups.items() if s.sum() > 20}
        res.append(dict(off=off, size=(w, h), mean=round(float(de.mean()), 2), p95=round(float(np.percentile(de, 95)), 1), dLab=[round(float(v), 2) for v in (la - lm).mean((0, 1))], groups=g))
        if sheet:
            W = 640; s = Image.new('RGB', (2 * W + 10, W * h // w), (30, 30, 30)); s.paste(t.resize((W, W * h // w), Image.LANCZOS), (0, 0)); s.paste(main.resize((W, W * h // w), Image.LANCZOS), (W + 10, 0))
            s.save(os.path.join(sheet, os.path.basename(path)[:-4] + f'_{w}.jpg'), quality=92)
    return res


if __name__ == '__main__':
    a = sys.argv[1:]; sheet = None
    if '--sheet' in a: i = a.index('--sheet'); sheet = a[i + 1]; del a[i:i + 2]
    for p in a:
        for r in compare(p, sheet):
            print(os.path.basename(p), r['size'], 'mean dE', r['mean'], 'p95', r['p95'], 'mean dL,da,db (small - big)', r['dLab'])
            for n, (d, v) in r['groups'].items(): print('   ', n, d, v)
