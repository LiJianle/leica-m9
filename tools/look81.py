#!/usr/bin/env python3
"""Step 81: 800T gets the colour of the owner's filter 500T (cube GHALF-500TV2 from a filter pack they own; the pack's name is not
written anywhere) on the neutral DNG base (the owner, 2026-12-18, after a comparison page of three other 800T-type looks:
「我选的是滤镜 500T」「改用滤镜 500T」). The name stays 800T and the red halo of steps 62/64 stays as it is (「我需要这个红晕」).
(A first version of this step used Spectral Film LUT's Vision3 500T; that was not the owner's pick.)

Target: tools/lutdng.py neutral base +0.5 EV, then -0.23 EV (on the page this matched build 79's 800T brightness), then the cube.
Fitted to the camera's colour stages like step 62 (two matrices + one tone table + the 17 x 17 x 17 correction table).
Data: tools/filmlooks81.json. The filter is third-party: fine on the owner's camera, ask its author before any public release.

Writes, for look value 2 only:
- LUTS tone tables 62 / 63: the fitted table (and its ISO-family pull, as step 62), through tools/looklat.py (KNEE51, step 59)
  and tools/hlknee78.py remap (step 78), the way every look table is made now; step 79's +0.3 EV for 800T is replaced.
- LUTS matrices (sRGB and Adobe RGB) and the correction table at look800.PLACE (the shared ends stay).
- BF547: the small picture's mean matrices (lk_mats10).
Nothing else changes: name, halo, other looks, DNG.

    python3 tools/look81.py BASE.json OUT.json
"""
import base64
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmlook as fl
import hlknee78
import hlrec
import look500 as l5
import look800 as l8
import lookfix as lf
import looklat

D81 = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'filmlooks81.json')))
VAL = l8.VAL
LUTS_IN, LUTS_OUT = 'LUTS-t79', 'LUTS-t81'
STEP_NAME = '第 81 步：800T 换成滤镜 500T 的颜色，名字和红晕不变'
BASE = 0x20000


def tables():
    """tone tables 62, 63 as written"""
    t = D81['look']['t']; out = []
    old = (hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2); hlrec.set_knee(hlrec.KNEE51)
    try:
        for b in (bytes(t), fl.pull(t, *l8.STOCK_TABS)):
            out.append(hlknee78.remap(looklat.curve(np.frombuffer(bytes(b), np.uint8)).astype(np.uint8).tobytes()))
    finally:
        hlrec.set_knee(old)
    return out


def fix_bytes(now):
    t = bytearray(base64.b85decode(D81['fix'])); n = l5.SHARE; assert len(t) == lf.FIXLEN and len(now) == lf.FIXLEN
    t[:n] = now[:n]; t[-n:] = now[-n:]; return bytes(t)


def make_luts(src):
    d = bytearray(src); h1, h2 = struct.unpack_from('<II', src, 4); t = np.array(D81['look']['t'])
    assert len(t) == 2048 and (np.diff(t) >= 0).all() and t[-1] < 256
    for fam, b in enumerate(tables()):
        i = fl.LOOK_T + 2 * (VAL - 1) + fam; d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = b
    for cs, pair in enumerate((D81['look']['m'], [fl.adobe(m) for m in D81['look']['m']])):
        for m in pair:
            for r in m: assert all(abs(v) < 32768 for v in r) and sum(v for v in r if v > 0) < 32768
        struct.pack_into('<18h', d, h2 + 36 * (l8.SAT + lf.NLOOK * cs), *[v for m in pair for r in m for v in r])
    d[l8.PLACE:l8.PLACE + lf.FIXLEN] = fix_bytes(bytes(d[l8.PLACE:l8.PLACE + lf.FIXLEN]))
    assert len(d) == len(src); return bytes(d)


def activate():
    """tests and models: look 2 = this step's data"""
    l8.activate()
    if getattr(lf, '_step81', False): return
    lf._step81 = True; lf.LOOKS[VAL - 1].update(D81['look']); f = lf.fix_table; mine = fix_bytes(f(VAL - 1))
    lf.fix_table = lambda i: mine if i == VAL - 1 else f(i)


def build(base_mod, out_mod):
    from pixopts import ROOT, built_image, put
    m = json.load(open(base_mod)); img = built_image(m); d = os.path.dirname(os.path.abspath(out_mod))
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN and '第 62 步' in m['name']
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read(); luts = make_luts(src)
    open(os.path.join(d, LUTS_OUT), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    h1 = struct.unpack_from('<I', src, 4)[0]
    changed = [i for i in range(len(src) // 2048) if src[h1 + 2048 * i:h1 + 2048 * (i + 1)] != luts[h1 + 2048 * i:h1 + 2048 * (i + 1)]]
    assert changed == [62, 63], changed
    # small picture: mean matrices of look 2 (lk_mats10, step 49 / 62)
    l8.activate(); pk = lambda p: struct.pack('<9h', *[(x + y) // 2 for ra, rb in zip(*p) for x, y in zip(ra, rb)])
    a10 = img.index(b''.join(pk(p) for p in lf.matrices())) + BASE
    om, nw = lf.LOOKS[VAL - 1]['m'], D81['look']['m']
    for i, p, q in ((VAL - 1, om, nw), (VAL - 1 + lf.NLOOK, [fl.adobe(v) for v in om], [fl.adobe(v) for v in nw])):
        put(m, a10 + 18 * i, pk(p), pk(q), '第 81 步：800T 小图平均矩阵')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'tables {changed}, lk_mats10 {a10:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
