#!/usr/bin/env python3
"""Playback shows two pictures one after the other: the small preview, then the loaded picture. They must have the same
colours (owner, 2026-12-17: 「以后色彩相关的修改后要检查回放的缩略和结果的两个图的颜色对不对」). Run after every change of
colours, curves or looks: both are computed from the reference DNGs (work/refset, private) with the firmware's own tables.

    preview   BF547 thumb_line_to_rgb: ONE matrix per picture + the tone table; with a look (step 48) the pair, like the JPG
    JPG       BF561 colour stage: a pair of matrices chosen per pixel + the tone table
    both      from step 49 on: the look's correction table (tools/lookfix.py), in RGB for the preview, in YCbCr for the JPG
    DNG       playback render of a DNG: neutral; with 动态范围优化 增强 always the middle curve

Prints the mean colour difference (dE76, 16 x 16 px blocks) over all photos, the worst photo, and the worst of a set of warm /
saturated colours (skin, lamp light, red, leaf ...): step 47 passed on photo means of 1.3 and was plainly wrong on the camera,
because most reference photos are pale outdoor scenes. Looks: mean above 2 or a colour above 5 = fix it.
This is a model; tools/thumbpairtest.py runs the real code.

    python3 tools/playcolortest.py [LUTS file | MOD.json]      without an argument: the newest mods/m9-plus/mod-menuNN.json
"""
import glob
import json
import os
import re
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone
import filmlook as fl
import lookfix as lf

ROOT = fl.ROOT
LIMIT, LIMIT_COLOUR = 2.0, 5.0
COLOURS = np.array([[900, 560, 430], [1500, 800, 300], [700, 420, 250], [900, 200, 180], [350, 520, 200], [500, 800, 1200], [1300, 1050, 750],
                    [800, 250, 600]])[:, None] * 8         # skin, lamp, wood, red, leaf, sky, warm wall, magenta


def read_dng(p):
    d = open(p, 'rb').read(); assert d[:2] == b'II'
    def ifd(o):
        t = {}
        for i in range(struct.unpack_from('<H', d, o)[0]):
            tag, ty, c = struct.unpack_from('<HHI', d, o + 2 + 12 * i); sz = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 7: 1, 10: 8}.get(ty, 1) * c
            q = o + 10 + 12 * i if sz <= 4 else struct.unpack_from('<I', d, o + 10 + 12 * i)[0]
            if ty in (1, 3, 4): t[tag] = struct.unpack_from(f'<{c}{"BxHI"[ty - 1]}', d, q)
            elif ty == 5: t[tag] = [a / b for a, b in struct.iter_unpack('<2I', d[q:q + sz])]
        return t
    a = ifd(struct.unpack_from('<I', d, 4)[0]); s = ifd(a[330][0]); w, h = s[256][0], s[257][0]
    r = np.frombuffer(d, np.uint8 if s[258][0] == 8 else '<u2', w * h, s[273][0]).reshape(h, w)
    if s[258][0] == 8: r = np.array(s[50712], np.int64)[r]
    k = 1 / np.array(a[50728]); b = s[50714][0]
    h -= h % 16; w -= w % 16; r = np.clip(r[:h, :w].astype(float) - b, 0, None); m = lambda p: p.reshape(h // 16, 8, w // 16, 8).mean((1, 3))
    v = np.stack([m(r[0::2, 0::2]), (m(r[0::2, 1::2]) + m(r[1::2, 0::2])) / 2, m(r[1::2, 1::2])], -1)
    return np.clip(np.rint(v * (k / k.min()) * 16383 / (16383 - b)), 0, 16383).astype(np.int64)


def lab(v):
    v = v / 255.; v = np.where(v <= .04045, v / 12.92, ((v + .055) / 1.055) ** 2.4)
    v = v @ np.array([[.4124, .3576, .1805], [.2126, .7152, .0722], [.0193, .1192, .9505]]).T / [.9505, 1, 1.089]
    f = np.where(v > .008856, np.cbrt(v), 7.787 * v + 16 / 116)
    return np.stack([116 * f[..., 1] - 16, 500 * (f[..., 0] - f[..., 1]), 200 * (f[..., 1] - f[..., 2])], -1)


def stage8(x, m0, m1, t):
    return t[np.clip(np.where((x[..., 1] > x[..., 0])[..., None], x @ m1.T, x @ m0.T) >> 16, 0, 2047)]


def jpg_fix(a, table):
    a = a.astype(np.int64); c = [(a @ np.array(k) + 8192 >> 14) + o for k, o in ((lf.THY, 0), (lf.THB, 128), (lf.THR, 128))]
    d = lf.model_delta(lf.model_lookup(8 * c[0] + 4, np.stack([4 * c[1] + 2, 4 * c[2] + 2], -1), np.frombuffer(table, '<u4').astype(np.int64)))
    y, b, r = (np.clip(p + q, 0, 255) for p, q in zip(c, d)); b, r = b - 128, r - 128
    return np.clip(np.rint(np.stack([y + 1.402 * r, y - .344136 * b - .714136 * r, y + 1.772 * b], -1)), 0, 255)


def stage(x, m0, m1, t):
    v = np.where((x[..., 1] > x[..., 0])[..., None], x @ m1.T, x @ m0.T) >> 16
    return lab(t[np.clip(v, 0, 2047)])


def main():
    d = os.path.join(ROOT, 'mods', 'm9-plus'); num = lambda f: int((re.findall(r'mod-menu(\d+)\.json$', f) or [0])[0])
    f = sys.argv[1] if len(sys.argv) > 1 else max(glob.glob(os.path.join(d, 'mod-menu*.json')), key=num)
    if f.endswith('.json'): f = os.path.join(d, json.load(open(f))['replace']['LUTS/PROCESS/LUTS'])
    L = open(f, 'rb').read(); t = int((re.findall(r'-t(\d+)$', f) or [0])[0]); print(os.path.relpath(f, ROOT))
    if 64 < t < 81: raise SystemExit('builds 71-80 changed the looks one by one; their targets are not kept, test build 81 or later')
    if t == 60: import look500; look500.activate()              # the tables of the looks as they were in that step
    if t >= 62: import look800; look800.activate()
    if t >= 64: import halo; halo.activate()
    if t >= 81: import look81; look81.activate()
    mid = 42 if t >= 75 else autotone.C_MID                      # playback of a DNG with 增强: always the middle level (tools/tone75.py)
    h1, h2 = struct.unpack_from('<II', L, 4)
    T = lambda i: np.frombuffer(L, np.uint8, 2048, h1 + 2048 * i)
    M = lambda i: np.array(struct.unpack_from('<18h', L, h2 + 36 * i)).reshape(2, 3, 3)
    X = [read_dng(f) for f in sorted(glob.glob(os.path.join(ROOT, 'work', 'refset', 'pairs', '*.DNG')))]
    assert X, 'no reference photos'
    std = M(2); cases = []
    for con in range(5): cases.append((f'contrast {con - 2:+d}', 'JPG', std[0], T(con), std, T(con)))
    for sat in (0, 1, 3, 4): cases.append((f'saturation {sat - 2:+d}', 'JPG', M(sat)[0], T(2), M(sat), T(2)))
    cases.append(('monochrome', 'JPG', M(10)[0], T(2), M(10), T(2)))
    cases.append(('shadow detail on', 'JPG', std[0], T(1), std, T(1)))
    for k in range(autotone.NLEV):
        c = autotone.ck(k); cases.append((f'shadow detail 2x, level {k}', 'JPG', std[0], T(c), std, T(c)))
        if k in (0, 9): cases.append((f'shadow detail 2x, level {k}', 'DNG', std[0], T(c), std, T(mid)))
    new = len(L) > 551104; LK = lf.LOOKS if new else fl.LOOKS; FIX = {}
    for i, l in enumerate(LK):
        c = fl.con_byte(i + 1, 0, 7); s = lf.sat_byte(i + 1, 0)
        if new: FIX[l['name']] = lf.fix_table(i)
        cases.append((l['name'], 'JPG', M(s), T(c), M(s), T(c)))
        cases.append((l['name'] + ' (before step 48)', 'JPG', M(s).sum(0) // 2, T(c), M(s), T(c)))
        cases.append((l['name'] + ' (how it was before step 47)', 'DNG', M(s).sum(0) // 2, T(c), std, T(2)))
    print(len(X), 'photos'); bad = 0
    for n, kind, ms, ts, mj, tj in cases:
        ms = ms if ms.ndim == 3 else np.stack([ms, ms])
        d = lambda x: np.linalg.norm(stage(x, *ms, ts) - stage(x, *mj, tj), axis=-1)
        if FIX.get(n): d = lambda x, f=FIX[n]: np.linalg.norm(lab(lf.model_thumb(stage8(x, *ms, ts), f)) - lab(jpg_fix(stage8(x, *mj, tj), f)), axis=-1)
        e = [d(x).mean() for x in X]; w = d(COLOURS).max()
        old = 'before' in n; f = np.mean(e) > LIMIT or n in [l['name'] for l in LK] and w > LIMIT_COLOUR; bad += f and not old
        print(f'{n:42} preview -> {kind}: mean {np.mean(e):4.2f}  worst photo {max(e):4.2f}  worst colour {w:4.1f}' + ('  TOO FAR' if f else ''))
    print('OK' if not bad else f'{bad} TOO FAR'); return bad


if __name__ == '__main__':
    sys.exit(int(main() > 0))
