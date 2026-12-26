#!/usr/bin/env python3
"""Step 124 check in the GDB Blackfin simulator: the halo of 800T around lamps that are not burnt out, in dark scenes only (tools/haloadapt124.py).

Whole small pictures go through Leica's code and the built mod (look800test.thumb); the halo map and the picture must equal the model.
  lamps   weak lamps on black at every place where the 8 points are mirrored (edges, corners), several sizes, Bv -5
  surface a large bright surface with a lamp beside it (its edge must get nothing), Bv 1
  fade    the same lamps at Bv 1 .. 2: the gain fades out
  day     from Bv 2 on: every byte as in the build before
  bright  a picture that is bright all over, one just below the limit, a flat grey one, noise: Bv 0
  other   other looks, DNG only, no memory: as the build before, no memory taken

    python3 tools/haloadapt124test.py [mod.json] [--only lamps,...] [--base mod-menu123.json]
"""
import argparse
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import halo
import haloadapt124 as ha
import look800 as l8
import look800test as lt
import thumbpairtest as tt
from pixopts import ROOT

halo.activate()
H, W = l8.H, l8.W


def scene(bg, spots=(), patch=None):
    """8-bit cells -> raw values; spots (line, column, radius, value), patch (line 0, 1, column 0, 1, value)"""
    v = np.full((H, W), bg); yy, xx = np.mgrid[:H, :W]
    if patch: v[patch[0]:patch[1], patch[2]:patch[3]] = patch[4]
    for y, x, r, k in spots: v[(yy - y) ** 2 + (xx - x) ** 2 <= r * r] = k
    raw = np.repeat((v * 256)[..., None], 3, 2); raw[..., 1] += 77; raw[..., 2] = np.minimum(raw[..., 2] + 4000, 65535); return raw


def spots():
    r = np.random.default_rng(124); o = [(y, x, 2, k) for (y, x), k in zip([(0, 0), (0, W - 1), (H - 1, 0), (H - 1, W - 1), (0, 150), (H - 1, 90), (100, 0), (77, W - 1)], (60, 75, 90, 105, 120, 135, 150, 88))]
    o += [(y, x, 1.5, 100) for y, x in ((4, 40), (5, 70), (6, 100), (7, 130), (H - 5, 40), (H - 6, 70), (H - 7, 100), (H - 8, 130), (30, 4), (45, 5), (60, 6), (120, W - 5), (135, W - 6), (150, W - 7), (165, W - 8))]
    return o + [(int(r.integers(20, H - 20)), int(r.integers(20, W - 20)), float(r.choice([.6, 1.5, 3, 6, 9])), int(r.integers(50, 200))) for _ in range(30)]


def run(mod, raw, bv, look=l8.VAL, jpg=1, heap=lt.HEAP):
    # the scene brightness comes with the parameters of the shot (1/65536 EV); Leica's 0x37070 copies it to the record (0x37138 .. 0x3714e)
    p, rest, calls, cyc = lt.thumb(mod, raw, look, jpg, heap=heap, extra=[(tt.PARAM + 0x28, struct.pack('<i', bv << 8))]); return p, rest, calls, cyc


def field(rest): return np.frombuffer(rest, '<u2', l8.HW * l8.HROWS).reshape(l8.HROWS, l8.HW)[3:-3, 4:-4]


def check(mod, name, raw, bv, gain=None):
    v = l8.lamp(raw); mp = ha.model_map(v, bv); old = halo.model_map(v); x = ha.extra(v, bv); p, rest, calls, cyc = run(mod, raw, bv); p0, *_ = run(mod, raw, bv, heap=0)
    assert calls == 1 and struct.unpack_from('<I', rest, l8.MARK - l8.FIELD)[0] == l8.MAGIC, name; bad = field(rest) != (mp[..., 0] | mp[..., 1] << 8); assert not bad.any(), (name, 'map', int(bad.sum()), 'cells differ')
    want = np.concatenate([l8.model_small(p0[:214], mp)] + [l8.model_small(p0[213:214], mp[213:])] * 2); assert np.array_equal(p, want), (name, 'picture')
    lit = [int((q[..., 0] >= 16).sum()) for q in (old, mp)]; print(f'{name}, Bv {bv / 256:.2f}: as the model; gain {x}, cells with red light {lit[0]} -> {lit[1]}, {cyc / 1e6:.1f} M cycles', flush=True)
    if gain is not None: assert (x > 0) == gain and (lit[1] > lit[0]) == gain, (name, 'the case does not test what it should', x, lit)
    return mp, old, rest, p


def main():
    q = argparse.ArgumentParser(); q.add_argument('mod', nargs='?', default=os.path.join(ROOT, 'mods/m9-plus/mod-menu124.json')); q.add_argument('--only', default='lamps,surface,fade,day,bright,other'); q.add_argument('--base', default=os.path.join(ROOT, 'mods/m9-plus/mod-menu123.json'))
    o = q.parse_args(); mod, base = json.load(open(o.mod)), json.load(open(o.base)); on = o.only.split(',')
    if 'lamps' in on: check(mod, 'weak lamps, edges and corners', scene(9, spots()), -5 * 256, True)
    if 'surface' in on:
        raw = scene(12, [(60, 40, 2, 100)], (90, 170, 120, 220, 105)); mp, old, *_ = check(mod, 'bright surface and a lamp', raw, 256, True); d = (mp.astype(int) - old)[..., 0]
        assert d[45:75, 25:55].max() > 60 and d[85:175, 110:230].max() <= 25, ('surface', d[85:175, 110:230].max()); print(f'  red added: lamp {d[45:75, 25:55].max()}, surface and its edge {d[85:175, 110:230].max()} (its corners)')
    raw = scene(9, spots()[:30])
    if 'fade' in on:
        for bv in (-32768, 257, 390, 505, 511): check(mod, 'weak lamps', raw, bv, bv < 500 or None)
    if 'day' in on:
        for bv in (512, 32767):
            _, _, rest, p = check(mod, 'weak lamps', raw, bv, False); p1, rest1, *_ = run(base, raw, bv); assert rest == rest1 and np.array_equal(p, p1); print('  the same bytes as the build before')
    if 'bright' in on:
        lamps = [(60, 80, 3, 255), (150, 240, 2, 230)]; check(mod, 'bright all over', scene(60, lamps), 0, False); check(mod, 'just below the limit', scene(46, lamps + [(30, 200, 2, 90)]), 0, True); check(mod, 'flat grey', scene(40), 0)
        check(mod, 'noise', np.random.default_rng(5).integers(0, 30000, (H, W, 3)), 0); check(mod, 'lamps of step 62', lt.field(62), 0)
    if 'other' in on:
        raw = scene(9, spots())
        for look, jpg, heap in ((0, 1, lt.HEAP), (4, 1, lt.HEAP), (1, 1, lt.HEAP), (l8.VAL, 0, lt.HEAP), (l8.VAL, 1, 0)):
            a, b = (run(m, raw, 0, look, jpg, heap) for m in (mod, base)); assert np.array_equal(a[0], b[0]) and a[1:3] == b[1:3], (look, jpg, heap)
        print('other looks, DNG only, no memory: as the build before')
    print('all OK')


if __name__ == '__main__':
    main()
