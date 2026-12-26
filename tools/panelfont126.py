#!/usr/bin/env python3
"""Glyphs of the DELETE panel from step 126 on: the name of the present function large, both sides a little smaller.

In FONT1's unused private-use characters, as tools/dotfont117.py, so the camera draws them with its normal text function:
  BIG    26 px Source Han Sans / LG1052 with 18 px capitals: ASCII and the characters of the twelve names (HAN)
  SMALL  15 px / 10 px capitals (FONT1: 17 / 12): ASCII, plus-minus and the characters of the values (dotfont117.ZH)
  icons  the same 13 x 13 dots at pitch 2.3 px in place of 2.75, in the same slots
A character is cut into upright strips, because the free places in FONT1 are small; its first code is base + strips x its place in
the list (ASCII: character - 0x20, plus-minus at 0x7f). Drawn at pen y, the middle of the text is at y + BMID / SMID."""
import functools
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aafont
import dotfont117 as dot
import lgfont97
from PIL import Image, ImageDraw, ImageFont

BMID, SMID, P_ICON = 16, 12, 2.3
LARGE = (26, 18)                                    # Chinese size / height of capitals of BIG; step 135: (24, 16)
NAMES = getattr(dot, 'NAMES', None) or ['EV', '曝光补偿', '曝光補償', 'WB', '白平衡', 'DR', '动态优化', '動態優化', 'ISO', 'AWB+', 'AWB 矫正', 'AWB 矯正', 'Format', '压缩格式', '壓縮格式', 'Size', '分辨率',
         'Grain', '颗粒效果', '顆粒效果', 'Date print', '日期水印', 'Film look', '胶片风格', '底片風格', 'Lens', '镜头', '鏡頭', 'Profile', '个人设定', '個人設定']   # checked against the build by tools/panel126.py


def box(f): im = Image.new('L', (64, 64)); ImageDraw.Draw(im).text((8, 40), '\uffff', font=f, fill=255, anchor='ls'); return im.tobytes()       # what the font draws for a character it does not have


def latin(c, cap):
    """LG1052 with capitals of this height -> coverage, first column / first row relative to pen / baseline, advance"""
    s = min(range(8, 40), key=lambda s: (abs(lgfont97.caph(lgfont97.LG, s) - cap), s)); f = ImageFont.truetype(lgfont97.LG, s)
    im = Image.new('L', (64, 64)); ImageDraw.Draw(im).text((8, 40), c, font=f, fill=255, anchor='ls'); assert im.tobytes() != box(f), c; a = np.rint(np.asarray(im) / 255 * 16).astype(np.uint8)
    y, x = np.nonzero(a); adv = round(f.getlength(c)) - (cap < 15)
    if not len(y): return None, 0, 0, adv
    return a[y.min():y.max() + 1, x.min():x.max() + 1], x.min() - 8, y.min() - 40, max(adv, x.max() - 8 + 1)


NOT_LG = '#$<>@[\\]^_`{|}~'                           # LG1052 has no glyph for these (it would draw an empty box): Source Han Sans


def one(c, px, cap, mid):
    if c == '±':                                      # neither has LG1052 this one: its plus sign, 2 px higher, over its minus sign
        adv, dx, dy, a = one('+', px, cap, mid); m = one('-', px, cap, mid)[3]; h, w = a.shape; k = m.shape[0]; b = np.zeros((h + 1 + k, w), np.uint8); b[:h] = a; b[h + 1:, (w - min(w, m.shape[1])) // 2:][:, :m.shape[1]] = m[:, :w]
        return adv, dx, dy - 2, b
    if c in NOT_LG:
        b = aafont.fit((c, px)); y, x = np.nonzero(b); a = b[y.min():y.max() + 1, x.min():x.max() + 1]; return a.shape[1] + 2, 1, mid + round(.38 * px) + int(y.min()) - px - 4, a
    if c < '\u2000': a, dx, dy, adv = latin(c, cap)
    else:
        b = aafont.fit((c, px)); y, x = np.nonzero(b); a, dx, dy, adv = b[y.min():y.max() + 1, x.min():x.max() + 1], x.min() - 4, y.min() - px - 4, px + 1
    return adv, int(dx), mid + round(.38 * px) + int(dy), a


def cut(g, n):
    """one glyph -> n glyphs that drawn one after the other give the same picture"""
    adv, dx, dy, al = g; at = [adv * k // n for k in range(n + 1)]; out = []
    for k, (a, b) in enumerate(zip(at, at[1:])):
        lo = 0 if k == 0 else min(max(a - dx, 0), al.shape[1]); hi = al.shape[1] if k == n - 1 else min(max(b - dx, 0), al.shape[1])
        out.append((b - a, dx + lo - a, dy, al[:, lo:hi]) if hi > lo else (b - a, 0, 0, None))
    return out


HAN = ''.join(sorted({c for t in NAMES for c in t if c > '\x7f'}))
ASC = [chr(c) for c in range(0x20, 0x7f)] + ['±']
BIG = (0xe400, 4, HAN, 0xe580, 7)                    # base and strips of ASCII; list, base and strips of the Chinese characters
SMALL = (0xe740, 1, dot.ZH, 0xe7a0, 3)
END = 0xe8a0


def codes(c, S):
    b, n, L, hb, hn = S
    if c in ASC: return range(b + n * ASC.index(c), b + n * ASC.index(c) + n)
    return range(hb + hn * L.index(c), hb + hn * L.index(c) + hn) if c in L else None


def new_name():
    """step 134: 压缩格式 is called 保存格式; the new characters took the slots of the old ones (tools/saveformat134.py). For tests and later fonts."""
    global HAN, BIG
    import panelfont129 as pn
    if '压' not in HAN: return
    HAN = HAN.translate(str.maketrans(dict(zip('压缩壓', '保存儲')))); BIG = (*BIG[:2], HAN, *BIG[3:]); pn.NAME = (*pn.NAME[:2], HAN, *pn.NAME[3:]); build.cache_clear(); pn.build.cache_clear()


def smaller():
    """step 135: the large name about 10 % smaller (tools/panelname135.py). For tests and later fonts."""
    global LARGE
    LARGE = (24, 16); build.cache_clear()


@functools.lru_cache(None)
def build():
    """-> {code: glyph}"""
    G = {}
    for S, px, cap, mid in ((BIG, *LARGE, BMID), (SMALL, 15, 10, SMID)):
        for c in ASC + [c for c in S[2] if c > '\x7f']:
            k = codes(c, S); g = one(c, px, cap, mid); assert g[3] is None or 0 <= g[2], (c, g[:3]); n = len(k)
            for j, x in enumerate([(g[0] * (j + 1) // n - g[0] * j // n, 0, 0, None) for j in range(n)] if g[3] is None else cut(g, n)): assert k[j] not in G and k[j] < END; G[k[j]] = x
    for k, m in dot.ICONS.items():
        g = dot.glyph(m, P_ICON, 40 / P_ICON - 13, 13); assert g[0] == 40; G[dot.ICON + k] = g
    return G


def convert(t, S):
    """text -> the same in these glyphs, None = a character is missing"""
    k = [codes(c, S) for c in t]; return None if None in k else ''.join(chr(x) for r in k for x in r)


def add(src):
    """FONT1 file with these glyphs (same size, nothing else changed)"""
    from fix98 import holes
    f = bytearray(src); asc, desc, cnt, tab, _ = struct.unpack_from('<5I', f, len(f) - 20); G = build(); total = 0
    for k in dot.ICONS: e = tab + 12 * (dot.ICON + k); assert any(f[e + 5:e + 8]); f[e + 5:e + 8] = bytes(3)                       # their old pictures
    H = holes(f)
    for cp, (adv, dx, dy, al) in sorted(G.items(), key=lambda t: -(t[1][3].size if t[1][3] is not None else 0)):
        e = tab + 12 * cp; assert cp < cnt and f[e + 2] <= 1 and f[e + 3] <= 1 and not any(f[e + 5:e + 8]), hex(cp)
        f[e + 2] = f[e + 3] = 1; assert 0 < adv < 256; f[e + 4] = adv
        if al is None: continue
        h, w = al.shape; assert -128 <= dx < 128 and 0 <= dy < 128 and w < 256 and h < 256
        d = struct.pack('<bbBB', dx, dy, w, h) + al.tobytes()
        k = min((x for x in H if x[1] - x[0] >= len(d)), key=lambda x: x[1] - x[0], default=None); assert k, f'no room for {len(d)} bytes'
        o = k[0]; k[0] += len(d); f[o:o + len(d)] = d; total += len(d); f[e + 5:e + 8] = o.to_bytes(3, 'little')
    assert len(f) == len(src) and f[-20:] == src[-20:]
    print(f'FONT1: {len(G)} glyphs of step 126, {total} bytes, {sum(b - a for a, b in H if b - a >= 60)} left in places of 60 and more')
    return bytes(f)
