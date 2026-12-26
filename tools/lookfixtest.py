#!/usr/bin/env python3
"""Step 49 check, with Leica's own JPEG encoder in the GDB Blackfin simulator (tools/jpegencodetest.py): a picture goes in
as the image chip delivers it, the JPG file that comes out must be the same, byte for byte, as the file made from
tools/lookfix.py model_jpeg (+ date, grain) with the correction off.

Cases: every look, both colour spaces, monochrome, no look, an unknown byte, the menu changed after the shot, date + grain
on top. Pictures: noise over all colours (every table node), and a photo if one is given.

    python3 tools/lookfixtest.py [mod.json] [photo.jpg] [--part k/n]     # --part: only every n-th case (tools/alltests.py)
"""
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
import jpegencodetest as je
import lookfix as lf
from pixopts import ROOT, built_image

REC, LUTS, OBJ = je.INFO - 0x360, 0x1850000, 0x1900000


def setup(luts, con, sat, cs=0):
    h1 = struct.unpack_from('<I', luts, 4)[0]
    from look800 import PREVIEW                              # step 62: the halo map of 800T; none here (tools/look800test.py)
    return [(PREVIEW, bytes.fromhex('00601000')), (REC + 0x136, struct.pack('<bb', con, sat)), (REC + 0x13a, bytes([cs])), (LUTS, luts), (lf.OBJ_PTR, struct.pack('<I', OBJ)), (OBJ + 0x5d7d, b'\1'),
            (OBJ + 0x5f2c, b''.join(struct.pack('<I', LUTS + h1 + 2048 * i) for i in range(20)))]


def noise(h, w, seed):
    """blocks of 4 x 2 pixels near one colour (all colours), so that the averages reach every corner of the table"""
    r = np.random.default_rng(seed); up = lambda v, a, b: v.repeat(a, 0).repeat(b, 1)
    g = r.integers(0, 256, (3, h // 2, w // 4)); g[:, ::3] = np.where(g[:, ::3] < 128, 0, 255)
    f = lambda v, a, b, hh, ww: np.clip(up(v, a, b) + r.integers(-20, 21, (hh, ww)), 0, 255).astype(np.uint8)
    return f(g[0], 2, 4, h, w), f(g[1], 2, 2, h, w // 2), f(g[2], 2, 2, h, w // 2)


def main():
    av = sys.argv[1:]; k, n_ = je.part(av); d = os.path.join(ROOT, 'mods', 'm9-plus')
    m = json.load(open(av[0] if av else os.path.join(d, 'mod-menu49.json'))); b = built_image(m); mset = je.fm_set(b)
    luts = open(os.path.join(d, m['replace']['LUTS/PROCESS/LUTS']), 'rb').read(); bad = 0
    if '第 62 步' in m['name']:
        import look800; look800.activate()
        if '第 81 步' in m['name']: import look81; look81.activate()
    elif '第 60 步' in m['name']: import look500; look500.activate()
    pics = [('noise', noise(640, 960, 1))]
    if len(av) > 1:
        from PIL import Image
        im = Image.open(av[1]).convert('RGB').resize((1728, 1152), Image.LANCZOS); Y, Cb, Cr = (np.asarray(p) for p in im.convert('YCbCr').split())
        pics.append(('photo', (Y, *(((p[:, ::2].astype(int) + p[:, 1::2] + 1) >> 1).astype(np.uint8) for p in (Cb, Cr)))))
    for nm, P in pics:
        H, W = P[0].shape; used = set()
        off, _ = je.encode(b, mset, *P, extra=setup(luts, 2, 2))
        n_off = count()
        cases = [(lk, cs, 0, 0, 0, None) for lk in range(1, lf.NLOOK + 1) for cs in (0, 1)] + [
            (0, 0, 0, 0, 0, (2, 2)), (0, 0, 0, 0, 0, (40, 2)), (0, 0, 0, 0, 1, (2, 5)), (0, 0, 0, 0, 0, (60, 40)), (0, 0, 0, 0, 0, (60, -3)), (5, 0, 2, 1, 0, None), (1, 1, 3, 4, 0, None)]
        for lk, cs, g, dt, mono, raw in (cases if nm == 'noise' else cases[:1] + cases[8:9])[k::n_]:
            con, sat = raw or (lf.con_byte(lk, cs, 7), lf.sat_byte(lk, cs)); tab = lf.fix_table(lk - 1) if lk else None
            menu = (lk + 2) % 6                                       # the menu shows another look by now
            j, _ = je.encode(b, mset, *P, look=menu, grain=g, date=dt, mono=mono, extra=setup(luts, con, sat, cs)); n = count()
            w = list(lf.model_jpeg(*P, tab))
            if dt: w = list(fx.model_date(*w, fx.model_stamp(W, H, fx.date_text(je.STAMP, dt)), mono))
            if g: w = list(fx.model_grain(*w, g, fx.to_hash(je.STAMP, 1), None, mono))
            want, _ = je.encode(b, mset, *w, mono=mono, extra=setup(luts, 2, 2)); same = j == want; bad += not same
            ch = np.abs(w[0].astype(int) - P[0]).mean(), np.abs(w[1].astype(int) - P[1]).mean()
            cost = f', {(n - count()) / (W * H / 128):.0f} cycles per 16 x 8'
            print(f'{nm}: look {lk} cs {cs} grain {g} date {dt} mono {mono} bytes {con} {sat}: {"the same file as the model" if same else "DIFFERS"}; mean change Y {ch[0]:.1f} Cb {ch[1]:.1f}{cost}', flush=True)
            if not tab and not g and not dt and not mono: assert j == off, 'not the same as without a look'
    print('all OK' if not bad else f'{bad} BAD'); return bad


def count(): return je.encode.count


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
