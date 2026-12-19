#!/usr/bin/env python3
"""Step 60: the look 500T gets a colour correction table like the other four (the owner, 2026-12-17: 「500t要」).

Held-out photos, mean dE to the original filter: 2.14 -> 1.10. Data: tools/filmlooks60.json. Cost: about 1 s per JPG, as for the others.

Room: the hole 0x5000..0xacf8 in LUTS holds 3 tables of 6084 bytes and 5548 bytes more, and the archive has 5160 bytes left. But
no RGB colour reaches two parts of a table: the last 4 rows of the plane Y = 256 (Cb >= 176 in near white) and the first 4 rows
of the plane Y = 0 (Cb <= 80 in near black). So neighbours overlap by these 208 bytes and 4 tables fit:
    0x5000 5207+, 0x66f4 负片, 0x7de8 STV MCY, 0x94dc 500T .. 0xaca0; 5207 stays at the file end.
Only data changes: the LUTS file and cc_place (the list of places) in the BF547.

    python3 tools/look500.py BASE.json OUT.json
"""
import base64
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lookfix as lf
from pixopts import ROOT, built_image, put

BASE = 0x20000
SHARE = 4 * 4 * lf.NC                                     # 208 bytes
IN_HOLE = (0, 1, 2, 3)                                    # looks - 1, in the order of the file
LUTS_IN, LUTS_OUT = 'LUTS-t59', 'LUTS-t60'
STEP_NAME = '第 60 步：仿色 500T 也加颜色修正表，更接近原版'
OLD_PLACES, _ = lf.fix_places()
_stock_table = lf.fix_table
_T = None


def reached():
    """nodes of a table that any RGB colour can touch (bool 9 x 13 x 13)"""
    v = np.unique(np.concatenate([np.arange(0, 256, 3), [1, 254, 255]])); c = np.stack(np.meshgrid(v, v, v, indexing='ij'), -1).reshape(-1, 3).astype(np.int64)
    y, b, r = ((c @ np.array(k) + 8192 >> 14) + o for k, o in ((lf.THY, 0), (lf.THB, 128), (lf.THR, 128)))
    q = np.clip(4 * np.stack([b, r], -1) + 2 - 4 * lf.CLO, 0, 4 * (16 * lf.NC - 16) - 1) >> 6; hit = np.zeros((lf.NY, lf.NC, lf.NC), bool)
    for d in range(8): hit[((8 * y + 4) >> 8) + (d & 1), q[:, 0] + (d >> 1 & 1), q[:, 1] + (d >> 2)] = True
    return hit


def tables():
    """look - 1 -> bytes, with the shared 208 bytes equal in neighbours"""
    global _T
    if _T is None:
        h = reached().reshape(-1); n = SHARE // 4; assert not h[:n].any() and not h[-n:].any()
        _T = {i: bytearray(_stock_table(i)) for i in (0, 1, 2, 4)}
        _T[3] = bytearray(base64.b85decode(json.load(open(os.path.join(ROOT, 'tools', 'filmlooks60.json')))['500T'])); assert len(_T[3]) == lf.FIXLEN
        for a, b in zip(IN_HOLE, IN_HOLE[1:]): _T[b][:SHARE] = _T[a][-SHARE:]
    return _T


def places():
    p = [0] * lf.NLOOK
    for k, i in enumerate(IN_HOLE): p[i] = lf.HOLE[0] + k * (lf.FIXLEN - SHARE)
    p[4] = OLD_PLACES[4]; assert p[3] + lf.FIXLEN <= lf.HOLE[1]; return p


def activate():
    """tools and tests that ask lookfix for the tables get the ones of this step"""
    lf.fix_table = lambda i: bytes(tables()[i]); lf.fix_places = lambda: (places(), None)


def make_luts(src):
    d = bytearray(src); assert all(d[o:o + lf.FIXLEN] == _stock_table(i) for i, o in enumerate(OLD_PLACES) if o)
    d[lf.HOLE[0]:lf.HOLE[1]] = bytes(lf.HOLE[1] - lf.HOLE[0])
    for i, o in enumerate(places()): d[o:o + lf.FIXLEN] = tables()[i]
    assert all(d[o:o + lf.FIXLEN] == tables()[i] for i, o in enumerate(places())) and len(d) == len(src)
    return bytes(d)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); d = os.path.dirname(os.path.abspath(out_mod)); assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    open(os.path.join(d, LUTS_OUT), 'wb').write(make_luts(open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read())); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    old, new = (struct.pack(f'<{lf.NLOOK}I', *p) for p in (OLD_PLACES, places())); assert img.count(old) == 1
    put(m, img.find(old) + BASE, old, new, STEP_NAME); m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print('cc_place', hex(img.find(old) + BASE), [hex(p) for p in OLD_PLACES], '->', [hex(p) for p in places()])


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
