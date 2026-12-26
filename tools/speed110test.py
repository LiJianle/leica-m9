#!/usr/bin/env python3
"""Step 110 (faster JPEG, GitHub PR #5): Leica's encoder from two builds must write the same file, byte for byte.

Whole encoder in the simulator (tools/jpegencodetest.py), old build against new build:
  * real photos (crops of JPGs), quality 95 / 97 / 99, grain, date, black and white (the film looks and the red halo go
    through the same encoder in tools/lookfixtest.py and tools/look800test.py, against a model);
  * pictures made to hit the rare paths: noise at quality 100 (longest codes, 0xff stuffing), single coefficients
    (long zero runs), grey (the skip for neutral colour), extreme 0 / 255 blocks (largest DCT values).
It also prints how many instructions each build needs. A 16 x 8 block of more than 319 bytes (only the noise pictures at
quality 99 / 100; the owner's real photos stay below 262) can overrun Leica's bit buffer while the DMA empties it, so
the stock encoder itself then gives a different file from run to run: a difference only counts if the old build repeats.

    python3 tools/speed110test.py OLD.json NEW.json [--part k/n]
"""
import glob
import json
import os
import sys
from multiprocessing import get_context

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jpegencodetest as je
from pixopts import ROOT, built_image


def split(im):
    Y, Cb, Cr = (np.asarray(p) for p in im.convert('YCbCr').split())
    return Y, *(((p[:, ::2].astype(int) + p[:, 1::2] + 1) >> 1).astype(np.uint8) for p in (Cb, Cr))


def photos():
    fs = sorted(glob.glob(os.path.join(ROOT, 'work/refset/pairs/*.JPG')))[::7] or sorted(glob.glob(os.path.join(ROOT, 'work/public-dng/**/*.jpg'), recursive=True))[:6]
    for f in fs[:6]:
        im = Image.open(f).convert('RGB'); x, y = (im.width // 2 - 160) // 16 * 16, (im.height // 2 - 96) // 16 * 16
        yield os.path.basename(f), split(im.crop((x, y, x + 320, y + 192)))


def made(seed=1, H=96, W=160):
    r = np.random.default_rng(seed); u = lambda a: np.clip(a, 0, 255).astype(np.uint8); g = np.full((H, W // 2), 128, np.uint8)
    yield 'noise', (u(r.integers(0, 256, (H, W))), *(u(r.integers(0, 256, (H, W // 2))) for _ in range(2)))
    b = lambda w: u(255 * r.integers(0, 2, (H, w)))
    yield 'black / white noise', (b(W), b(W // 2), b(W // 2))
    k = lambda w: u(np.kron(255 * r.integers(0, 2, (H // 8, w // 8)), np.ones((8, 8))))
    yield 'black / white blocks', (k(W), k(W // 2), k(W // 2))
    yield 'grey', (u(r.integers(0, 256, (H, W))), g, g)
    one = g.copy(); one[::8, 7::8] = 129; yield 'grey but one pixel', (u(r.integers(0, 256, (H, W))), one, g)
    def waves(w):                                                  # one or two DCT terms per block: long runs of zeros
        o = np.zeros((H, w)); n = np.arange(8)
        for i in range(0, H, 8):
            for j in range(0, w, 8):
                for _ in range(r.integers(1, 3)):
                    p, q = r.integers(0, 8, 2); o[i:i + 8, j:j + 8] += r.choice([3, 9, 30, 100]) * np.outer(np.cos((2 * n + 1) * p * np.pi / 16), np.cos((2 * n + 1) * q * np.pi / 16))
        return u(128 + o)
    yield 'waves', (waves(W), waves(W // 2), waves(W // 2))
    yield 'soft', (u(128 + r.normal(0, 3, (H, W))), u(128 + r.normal(0, 1, (H, W // 2))), u(128 + r.normal(0, 1, (H, W // 2))))


def cases():
    out = []
    for i, (n, p) in enumerate(photos()):
        for kw in ({}, {'q': 97}, {'q': 99}, {'grain': 2}, {'date': 1}, {'mono': 1}, {'q': 99, 'grain': 3, 'date': 4}, {'mono': 1, 'grain': 1}): out.append((n, p, kw))
    for s in (1, 2, 3):
        for n, p in made(s):
            for q in (100, 99, 95, 80, 40, 5): out.append((f'{n} {s}', p, {'q': q}))
    return out


def one(a):
    n, p, kw = a; r = []
    for b, s in B:
        j, rc = je.encode(b, s, *p, **kw); r.append((j, rc, je.encode.count))
    ok = r[0][:2] == r[1][:2]
    if not ok and any(je.encode(*B[0], *p, **kw) != r[0][:2] for _ in range(4)): ok = None
    return n, kw, ok, len(r[0][0]), r[0][2], r[1][2]


def main():
    global B
    k, n = je.part(sys.argv); mods = sys.argv[1:3]
    B = [(b, je.fm_set(b)) for b in (built_image(json.load(open(m))) for m in mods)]; C = cases()[k::n]; bad = 0; T = {}
    with get_context('fork').Pool(3 if n > 1 else 6) as P:
        for nm, kw, ok, size, a, b in P.imap(one, C):
            bad += ok is False; T.setdefault(str(kw) if nm.startswith('L1') else 'made', []).append((a, b))
            if ok is False: print('DIFFERENT', nm, kw)
            if ok is None: print('skipped (the old build does not repeat itself either):', nm, kw)
    for key, v in T.items(): a, b = np.sum(v, 0); print(f'{key:45} {len(v):3} pictures, instructions {a / 1e6:8.1f} M -> {b / 1e6:8.1f} M  ({b / a * 100 - 100:+.1f} %)')
    print(f'{len(C)} files compared, {bad} different'); print('all OK' if not bad else f'{bad} BAD'); sys.exit(int(bad > 0))


if __name__ == '__main__':
    main()
