#!/usr/bin/env python3
"""Small glyphs (15 px, as SMALL of tools/panelfont126.py) for the characters of the twelve function names, in FONT1's unused codes after
step 126's: since step 129 the names stand below the two icons at the sides of the DELETE panel. ASCII is step 126's."""
import functools
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import panelfont126 as pf

NAME = (*pf.SMALL[:2], pf.HAN, pf.END, 3)                   # as BIG / SMALL: base and strips of ASCII; list, base and strips of the Chinese characters
END = pf.END + 3 * len(pf.HAN)


@functools.lru_cache(None)
def build():
    """-> {code: glyph}"""
    G = {}
    for c in pf.HAN:
        g = pf.one(c, 15, 10, pf.SMID); assert 0 <= g[2], c
        for k, x in zip(pf.codes(c, NAME), pf.cut(g, 3)): assert pf.END <= k < END and k not in G; G[k] = x
    return G


def width(t): G = {**pf.build(), **build()}; return sum(G[ord(c)][0] for c in pf.convert(t, NAME))


def check(m, names, limit):
    """every name, in English and Chinese, can be written and is narrow enough"""
    from m9fw import lang_code, parse_trans
    from pixopts import ROOT
    T = {lang_code(r): dict(p) for r, p in parse_trans(open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'TRANS'), 'rb').read())[1]}; w = {}
    for t in names:
        for lang in ('', 'zh_s', 'zh'): v = m['text_add'].get(lang, {}).get(t) or T.get(lang, {}).get(t) or t; assert pf.convert(v, NAME), v; w[v] = width(v)
    assert max(w.values()) <= limit, w; print('widest small name', max(w.items(), key=lambda t: t[1]), 'of', limit)


def add(src):
    """FONT1 file with these glyphs (same size, nothing else changed)"""
    from fix98 import holes
    f = bytearray(src); cnt, tab = struct.unpack_from('<2I', f, len(f) - 12); H = holes(f); G = build(); total = 0
    for cp, (adv, dx, dy, al) in sorted(G.items(), key=lambda t: -(t[1][3].size if t[1][3] is not None else 0)):
        e = tab + 12 * cp; assert cp < cnt and f[e + 2] <= 1 and f[e + 3] <= 1 and not any(f[e + 5:e + 8]), hex(cp)
        f[e + 2] = f[e + 3] = 1; assert 0 < adv < 256; f[e + 4] = adv
        if al is None: continue
        h, w = al.shape; assert -128 <= dx < 128 and 0 <= dy < 128; d = struct.pack('<bbBB', dx, dy, w, h) + al.tobytes()
        k = min((x for x in H if x[1] - x[0] >= len(d)), key=lambda x: x[1] - x[0], default=None); assert k, f'no room for {len(d)} bytes'
        o = k[0]; k[0] += len(d); f[o:o + len(d)] = d; total += len(d); f[e + 5:e + 8] = o.to_bytes(3, 'little')
    assert len(f) == len(src) and f[-20:] == src[-20:]; print(f'FONT1: {len(G)} glyphs of step 129, {total} bytes')
    return bytes(f)
