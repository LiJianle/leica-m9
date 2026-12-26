#!/usr/bin/env python3
"""Step 104 check in the GDB Blackfin simulator: the shadow lift by region (tools/local104.py).

small   a whole small picture through Leica's code and the built mod: settings, tt_cap with a metering grid (levels 0..4), tables,
        214 lines, end of picture. 增强 + JPG must equal the same picture without lv_end + model_small, with the map of
        model_map behind it. 标准 (also its weakest level, which has the same tone code), 关闭, DNG only, looks: as build 103.
jpeg    Leica's JPEG encoder (tools/jpegencodetest.py) with a map: the same file as the one made from model_jpeg (+ date, grain).
        No mark, no preview buffer, other tone codes: the same file as without a map. Prints the cost per 16 x 8 pixels.
Counter-example: on build 103 every 增强 case must fail; `--expect106` on build 105 must fail in every lifted JPG with colour.

    python3 tools/local104test.py [mod.json] [--small | --jpeg] [--full] [--part k/n]
"""
import json
import multiprocessing
import os
import struct
import sys
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import filmfx as fx
import halo
import jpegencodetest as je
import local104 as m
import look800 as l8
import look800test as lt8
import look81
import lookfixtest as lt
import tone82
import tone103
from bfasm import Asm
from pixopts import ROOT, built_image

halo.activate(); look81.activate()
GRID, BUF = 0x700000, 0x400000
MODS = os.path.join(ROOT, 'mods', 'm9-plus')


def load(n): return json.load(open(n if n.endswith('.json') else os.path.join(MODS, f'mod-menu{n}.json')))


def ret(v): a = Asm(l8.PREVIEW); a.li('R0', v); a.rts(); return bytes(a.assemble())


def without(mod, site):
    """the build with the four bytes at a hooked place as in build 103"""
    old = bytes(built_image(load('103'))[site - 0x20000:site - 0x20000 + 4])
    for p in mod['patches']:
        o = site - int(p['addr'], 16) if p['file'] == 'BF547' else -1
        if 0 <= o < len(p['new']) // 2: n = bytearray.fromhex(p['new']); n[o:o + 4] = old; p['new'] = n.hex()
    assert bytes(built_image(mod)[site - 0x20000:site - 0x20000 + 4]) == old; return mod


def scene(seed):
    """raw small picture: smooth light and dark regions, hard edges, texture, colours, black and burnt-out patches"""
    r = np.random.default_rng(seed); yy, xx = np.mgrid[:214, :320]; ev = 3 * np.sin(xx / 41 + r.random() * 6) + 2.5 * np.cos(yy / 29 + r.random() * 6)
    for _ in range(7): y, x, h, w = r.integers(0, 180), r.integers(0, 270), r.integers(8, 90), r.integers(8, 120); ev[y:y + h, x:x + w] = r.uniform(-6, 5)
    v = 900 * 2 ** (ev + r.normal(0, .35, ev.shape))[..., None] * 2 ** (np.repeat(np.repeat(r.normal(0, .7, (14, 20, 3)), 16, 0), 16, 1)[:214])
    v[:20, :30] = 0; v[190:, 300:] = 65535; return np.clip(v, 0, 65535).astype(np.int64)


def grid(level): return ([0] * (44 + {0: 0, 1: 11, 2: 25, 3: 40, 4: 70}[level]) + [16000] * 12 + [1500] * 600)[:600]


def grid_bytes(g): return [(at.GRIDP, struct.pack('<I', (GRID - at.GRID_OFF - at.GRID_STEP * lt8.SLOT) & 0xffffffff)), (GRID, b''.join(struct.pack('<3H', v, v, v) for v in g))]


def small(a):
    mod, seed, level, tone, look, jpg = a; l8.MAGIC, l8.MARK = m.MAGIC, m.MARK
    raw = scene(seed); g = grid(level); ex = grid_bytes(g)
    if tone: L = tone82.model(g, 0, tone, m.tone(2), tone103.RULE)[1]; assert L == level, (L, level)
    p, rest, _, cyc = lt8.thumb(load(mod), raw, look, jpg, tone=tone, extra=ex); name = f'small picture: tone {tone} level {level} look {look} {"JPG" if jpg else "DNG only"}'
    if tone == 2 and jpg and not look:
        p0, *_ = lt8.thumb(without(load(mod), l8.END_SITE), raw, look, jpg, tone=tone, extra=ex); mp = m.model_map(p0, m.strength(level)); want = m.model_small(p0, mp)
        got = np.frombuffer(rest[:-4], '<i2').reshape(m.CH + 1, m.CW + 1, 2); d = p.astype(int) - p0
        ok = rest[-4:] == struct.pack('<I', m.MAGIC) and np.array_equal(got, mp) and np.array_equal(p, want)
        return ok, f'{name}: {"as the model" if ok else "DIFFERS: map %d, picture %d" % (abs(got.astype(int) - mp).max(), abs(p.astype(int) - want).max())}; lifted {(d.max(-1) > 0).mean():.0%} of the pixels, up to +{d.max()}; {cyc / 1e6:.1f} M cycles'
    if look == l8.VAL:                                         # at daylight brightness (Bv 8, parameters of the shot): step 124 changes the halo of 800T in dark scenes (haloadapt124test.py)
        ex = [*ex, (0x438000 + 0x28, struct.pack('<i', 8 << 16))]; p, rest, _, cyc = lt8.thumb(load(mod), raw, look, jpg, tone=tone, extra=ex)
    q, rest2, *_ = lt8.thumb(load('103'), raw, look, jpg, tone=tone, extra=ex); ok = np.array_equal(p, q) and rest == rest2 and (rest == b'\xa5' * len(rest) or look == l8.VAL)
    return ok, f'{name}: {"as build 103" if ok else "DIFFERS from build 103"}; {cyc / 1e6:.1f} M cycles'


def jpeg(a):
    mod, W, H, cs, g, dt, mode, quiet = a; md = load(mod); b = built_image(md); mset = je.fm_set(b); luts = open(os.path.join(MODS, md['replace']['LUTS/PROCESS/LUTS']), 'rb').read()
    sm = m.tone(m.CODE)[np.minimum(scene(W + H + cs) * 110 >> 12, 2047)]; sm = np.concatenate([sm, sm[-1:], sm[-1:]]); mp = m.model_map(sm, m.strength(4 if quiet else W % 5))
    P = lt.noise(H, W, W)
    if quiet:                                                  # a picture that fits the map: the scene itself, a little noise
        yy = np.clip(((np.arange(H) + .5) * 212 / H).astype(int), 0, 215); xx = np.clip(((np.arange(W) + .5) * 316 / W + 2).astype(int), 0, 319); s = sm.astype(int); Y = m.luma(s)
        n = np.random.default_rng(1).integers(-2, 3, (H, W)); c2 = lambda c, f: np.clip(128 + ((s[..., c] - Y) * f >> 8), 0, 255).astype(np.uint8)[yy][:, xx[::2]]
        P = np.clip(Y[yy][:, xx] + n, 0, 255).astype(np.uint8), c2(2, 144), c2(0, 183)
    con = {'old code': 40, '标准 level 1': 21}.get(mode, m.CODE); mb = mp.astype('<i2').tobytes() + struct.pack('<I', 0 if mode == 'no mark' else m.MAGIC); mono = int(mode == 'black and white')
    pre = lambda v: (l8.PREVIEW, ret(v)); ex = lt.setup(luts, con, 2, cs) + [(BUF + m.MAP, mb), pre(0 if mode == 'no buffer' else BUF)]
    if mono: P = P[0], P[1] * 0 + 128, P[2] * 0 + 128
    j, _ = je.encode(b, mset, *P, grain=g, date=dt, mono=mono, extra=ex); n = je.encode.count
    w = list(m.model_jpeg(*P, mp, W, mid='第 106 步' in md['name'] or '--expect106' in sys.argv)) if mode in ('lift', 'black and white') else list(P); plain = np.abs(w[0].astype(int) - P[0]).mean()
    share = (w[0].reshape(H // 8, 8, W // 16, 16) != P[0].reshape(H // 8, 8, W // 16, 16)).any((1, 3)).mean()
    st = fx.model_stamp(W, H, fx.date_text(je.STAMP, dt)) if dt else None
    if st: w = list(fx.model_date(*w, st, 0))
    if g: w = list(fx.model_grain(*w, g, fx.to_hash(je.STAMP, 1), None, 0))
    want, _ = je.encode(b, mset, *w, mono=mono, extra=lt.setup(luts, 2, 2) + [pre(0)]); assert je.OUT + len(want) < lt.LUTS, 'the output runs into the tables'; own = (n - je.encode.count & 0xffffffff) / (W * H / 128)
    je.encode(b, mset, *P, grain=g, date=dt, mono=mono, extra=ex[:-1] + [pre(0)]); cost = (n - je.encode.count & 0xffffffff) / (W * H / 128); ok = j == want
    return ok, f'JPG {W} x {H} cs {cs} grain {g} date {dt} {mode}: {"the same file as the model" if ok else "DIFFERS"}; {share:.0%} of the blocks lifted, mean +{plain:.1f}; {cost:.0f} instructions per 16 x 8 = {cost * 5216 * 3472 / 128 / 1e6:.0f} M for 18 MP' + ('' if g or dt else f' (our code {own:.0f} = {own * 5216 * 3472 / 128 / 1e6:.0f} M, the rest: more detail to encode)')


def run(c): return c[0](c[1])


def main():
    av = sys.argv[1:]; k, n = je.part(av); mod = next((x for x in av if x.endswith('.json')), os.path.join(MODS, 'mod-menu104.json')); C = []
    if '--jpeg' not in av:
        C += [(small, (mod, 5 + L, L, 2, 0, 1)) for L in range(5)] + [(small, (mod, 5, L, t, look, jpg)) for L, t, look, jpg in ((0, 1, 0, 1), (3, 1, 0, 1), (4, 2, 0, 0), (2, 0, 0, 1), (4, 2, l8.VAL, 1), (4, 2, 3, 1))]
    if '--small' not in av:
        C += [(jpeg, (mod, W, H, cs, g, d, 'lift', 0)) for W, H, cs, g, d in ((5216, 64, 0, 0, 0), (3840, 320, 1, 2, 1), (2592, 320, 0, 0, 1), (1728, 1152, 0, 1, 0), (1280, 848, 0, 0, 0))] + [(jpeg, (mod, 5216, 320, 0, 0, 0, 'lift', 1))]
        C += [(jpeg, (mod, 1280, 320, 0, 0, 0, mode, 0)) for mode in ('no mark', 'no buffer', 'old code', '标准 level 1', 'black and white')]
        if '--full' in av: C = [(jpeg, (mod, 5216, 3472, 0, 0, 0, 'lift', 1))]
    C = C[k::n]; bad = 0
    with ProcessPoolExecutor(int(os.environ.get('JOBS', 2)), mp_context=multiprocessing.get_context('fork')) as ex:
        for ok, text in ex.map(run, C): print('   ' if ok else 'BAD', text, flush=True); bad += not ok
    print('all OK' if not bad else f'{bad} of {len(C)} BAD'); return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
