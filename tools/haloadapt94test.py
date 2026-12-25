#!/usr/bin/env python3
"""第 94 步检查（GDB Blackfin 模拟器）：800T 红晕暗调自适应。

暗调灯点 / 亮调 / 均匀暗场 / 暗场大片白面四类合成小图整图跑固件，
红晕图和叠加后的小图都要和 haloadapt94.model_map94 + halo.model_small 逐字节一致；
亮调还要和第 93 步的图逐字节一致（自适应不触发时零变化）；
暗调灯点另和第 93 步比，量出自适应多出了多少红晕。
其他滤镜和 DNG 与第 93 步逐字节一致、且不取红晕内存。

    python3 tools/haloadapt94test.py [mod-menu94.json] [mod-menu93.json]
"""
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import halo
import haloadapt94 as ha
import look800 as l8
import look800test as lt
from pixopts import ROOT

halo.activate()


def scene(bg, spots=(), patch=None):
    """spots: (y, x, 半径, 值)；patch: (y0, y1, x0, x1, 值)；值是 lamp 的 8 位值"""
    v = np.full((l8.H, l8.W), bg, np.int32)
    yy, xx = np.mgrid[:l8.H, :l8.W]
    if patch:
        y0, y1, x0, x1, val = patch
        v[y0:y1, x0:x1] = val
    for y, x, s, val in spots:
        v[(yy - y) ** 2 + (xx - x) ** 2 <= s * s] = val
    return np.repeat((v * 256).astype(np.uint16)[..., None], 3, axis=2)


def run(mod, raw, look=None, jpg=1):
    p, rest, calls, cyc = lt.thumb(mod, raw, l8.VAL if look is None else look, jpg)
    got = np.frombuffer(rest, '<u2', l8.HW * l8.HROWS).reshape(l8.HROWS, l8.HW)[3:-3, 4:-4]
    return p, got, rest, calls, cyc


def check(name, mod94, raw):
    lamp = l8.lamp(raw)
    mean = int(lamp.sum()) >> 16
    mp = ha.model_map94(lamp)
    p, got, rest, calls, cyc = run(mod94, raw)
    assert calls == 1 and struct.unpack_from('<I', rest, l8.MARK - l8.FIELD)[0] == l8.MAGIC, name
    assert np.array_equal(got, mp[..., 0] | mp[..., 1] << 8), (name, 'map')
    p0, _, _, _ = lt.thumb(mod94, raw, l8.VAL, 1, heap=0)
    want = np.concatenate([l8.model_small(p0[:214], mp)] + [l8.model_small(p0[213:214], mp[213:])] * 2)
    assert np.array_equal(p, want), (name, 'picture')
    lit = int((mp[..., 0] >= 16).sum())
    print(f'{name}: mean_s16={mean} {"暗调" if mean < ha.MEAN_THR else "亮调"}，'
          f'红场峰 {mp[..., 0].max()}，红值>=16 的格 {lit}，与模型逐字节一致，{cyc / 1e6:.1f} M cycles')
    return mp, got, p


def main():
    av = [x for x in sys.argv[1:] if x[0] != '-']
    load = lambda i, d: json.load(open(av[i] if len(av) > i else os.path.join(ROOT, 'mods', 'm9-plus', d)))
    mod94, mod93 = load(0, 'mod-menu94.json'), load(1, 'mod-menu93.json')
    assert '第 94 步' in mod94['name']

    dark = scene(20, [(40, 60, 2, 80), (100, 160, 2, 100), (160, 260, 3, 140),
                      (0, 0, 2, 120), (213, 319, 2, 120), (213, 0, 2, 90), (0, 319, 2, 90)])
    mp94, _, _ = check('暗调灯点', mod94, dark)
    _, got93, _, _, _ = run(mod93, dark)
    mp93 = halo.model_map(l8.lamp(dark))
    assert np.array_equal(got93, mp93[..., 0] | mp93[..., 1] << 8), '第 93 步暗调图与原模型不一致'
    print(f'  同图第 93 步：红场峰 {mp93[..., 0].max()}，红值>=16 的格 {int((mp93[..., 0] >= 16).sum())}'
          f' -> 第 94 步峰 {mp94[..., 0].max()}，格 {int((mp94[..., 0] >= 16).sum())}')

    bright = scene(140, [(60, 80, 3, 255), (150, 240, 2, 230)])
    _, g94, _ = check('亮调灯点', mod94, bright)
    _, g93, _, _, _ = run(mod93, bright)
    assert np.array_equal(g94, g93), '亮调与第 93 步不一致'
    print('  亮调红晕图与第 93 步逐字节一致（自适应不触发）')

    mp, _, p = check('均匀暗场', mod94, scene(40))
    assert not mp.any(), '均匀暗场出了红晕'
    print('  均匀暗场零红晕')

    check('暗场大片白面', mod94, scene(15, [(30, 30, 2, 110)], patch=(80, 140, 120, 200, 210)))

    for look, jpg in [(4, 1), (l8.VAL, 0)]:
        p, _, rest, calls, _ = run(mod94, dark, look, jpg)
        q, _, rest2, calls2, _ = run(mod93, dark, look, jpg)
        assert np.array_equal(p, q) and rest == rest2 and calls == calls2 == 0, (look, jpg)
    print('其他滤镜 / DNG / 无滤镜：与第 93 步逐字节一致，不取红晕内存')
    print('all OK')


if __name__ == '__main__':
    main()
