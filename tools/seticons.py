#!/usr/bin/env python3
"""Icons of the SET page (step 67): smooth, 17 x 17, drawn here with Pillow and put into FONT1 as 15 extra characters.

0-9 = white balance value (Auto, Tungsten, Fluorescent 1 / 2, Daylight, Flash, Cloudy, Shade, grey card, Kelvin),
10-14 = resolution value (18, 10, 4.5, 2, 1 MP: the filled part of the frame has the share of the pixels).
add(font) uses characters the font file no longer draws (tools/aafont.py emptied them).

    python3 tools/seticons.py OUT.png        (preview, 8 x)
"""
import math
import os
import struct
import sys

import numpy as np
from PIL import Image, ImageDraw, ImageFont

N, SS = 17, 16
MP = (18, 10, 4.5, 2, 1)


def canvas(): im = Image.new('L', (N * SS, N * SS), 0); return im, ImageDraw.Draw(im)
def S(*v): return [x * SS for x in v]


def line(d, pts, w=1.5, fill=255):
    p = [(x * SS, y * SS) for x, y in pts]; d.line(p, fill=fill, width=round(w * SS), joint='curve'); r = w * SS / 2
    for x, y in (p[0], p[-1]): d.ellipse((x - r, y - r, x + r, y + r), fill=fill)


def frame(d, x0, y0, x1, y1, r=3., w=1.):
    d.rounded_rectangle(S(x0, y0, x1, y1), S(r)[0], fill=255); d.rounded_rectangle(S(x0 + w, y0 + w, x1 - w, y1 - w), S(max(r - w, .5))[0], fill=0)


def letter(c, scale):
    im, d = canvas(); frame(d, 1, 1, 16, 16, 3.5); f = ImageFont.truetype(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'fonts', 'liberation', 'LiberationSans-Regular.ttf'), round(scale * SS))
    b = d.textbbox((0, 0), c, font=f); d.text((8.5 * SS - (b[0] + b[2]) / 2, 8.5 * SS - (b[1] + b[3]) / 2), c, font=f, fill=255, stroke_width=round(.15 * SS), stroke_fill=255); return im


def bulb():
    im, d = canvas(); d.ellipse(S(3, 1, 14, 12), fill=255); d.polygon([tuple(S(5, 10)), tuple(S(12, 10)), tuple(S(11, 13)), tuple(S(6, 13))], fill=255)
    d.ellipse(S(4.2, 2.2, 12.8, 10.8), fill=0); d.polygon([tuple(S(6, 9)), tuple(S(11, 9)), tuple(S(10, 12)), tuple(S(7, 12))], fill=0)
    line(d, [(7, 7), (8.5, 8.6), (10, 7)], 1.); line(d, [(8.5, 8.6), (8.5, 12)], 1.); d.rectangle(S(6, 12, 11, 13), fill=255); d.rectangle(S(6, 14, 11, 15), fill=255); d.rectangle(S(7, 16, 10, 17), fill=255); return im


def tube(k):
    """one or two tubes with light above and below"""
    im, d = canvas()
    for y in ((7,) if k == 1 else (4, 10)): frame(d, 1, y, 16, y + 3 + (k == 1), 1.5)
    for x in (3, 8, 13):
        for y0, y1 in (((2, 5), (13, 16)) if k == 1 else ((0, 2), (15, 17))): d.rectangle((x * SS, y0 * SS, (x + 1) * SS - 1, y1 * SS - 1), fill=255)
    return im


def sun():
    im, d = canvas(); d.ellipse(S(5, 5, 12, 12), fill=255)
    for k in range(8): a = k * math.pi / 4; line(d, [(8.5 + 5.6 * math.cos(a), 8.5 + 5.6 * math.sin(a)), (8.5 + 7.3 * math.cos(a), 8.5 + 7.3 * math.sin(a))], 1.3)
    return im


def bolt():
    im, d = canvas(); d.polygon([tuple(S(x, y)) for x, y in ((10.5, .5), (3.5, 9.5), (7.8, 9.5), (6.2, 16.5), (13.5, 6.8), (9.2, 6.8))], fill=255); return im


def cloud():
    im, d = canvas()
    for x, y, r in ((5, 10, 3.6), (9.2, 7.6, 4.6), (12.8, 10.4, 3.2)): d.ellipse(S(x - r, y - r, x + r, y + r), fill=255)
    d.rectangle(S(5, 10, 13, 13.6), fill=255); return im


def house():
    im, d = canvas(); d.rectangle(S(3, 7, 14, 16), fill=255); d.rectangle(S(4, 8, 13, 15), fill=0)
    for k in range(-2, 12, 3): line(d, [(4 + k, 15), (4 + k + 8, 7)], 1.)
    d.rectangle(S(0, 0, 3, 17), fill=0); d.rectangle(S(14, 0, 17, 17), fill=0); d.rectangle(S(0, 16, 17, 17), fill=0)
    d.rectangle(S(3, 7, 4, 16), fill=255); d.rectangle(S(13, 7, 14, 16), fill=255); d.rectangle(S(3, 15, 14, 16), fill=255)
    d.polygon([tuple(S(0, 0)), tuple(S(17, 0)), tuple(S(17, 8)), tuple(S(8.5, 1.2)), tuple(S(0, 8))], fill=0); line(d, [(1.2, 7.8), (8.5, 1.8), (15.8, 7.8)], 1.4); return im


def card():
    im, d = canvas(); d.rounded_rectangle(S(2, 1, 15, 10), S(1.5)[0], fill=255); d.polygon([tuple(S(8.5, 11.5)), tuple(S(4, 16)), tuple(S(13, 16))], fill=255); return im


def size(mp):
    im, d = canvas(); frame(d, 0, 3, 17, 14, 1.5); k = math.sqrt(mp / 18); w, h = max(round(13 * k), 3), max(round(7 * k), 2); d.rectangle(S(2, 12 - h, 2 + w, 12), fill=255); return im


def icons():
    r = [letter('A', 12), bulb(), tube(1), tube(2), sun(), bolt(), cloud(), house(), card(), letter('K', 12)] + [size(m) for m in MP]
    out = []
    for im in r:
        a = np.asarray(im).reshape(N, SS, N, SS).mean((1, 3)) / 255; out.append(np.rint(a * 16).astype(np.uint8))
    return out


def add(font, used):
    """-> (new font bytes, first character): 15 characters in a row that draw nothing now and that no text uses"""
    f = bytearray(font); asc, desc, cnt, tab, _ = struct.unpack_from('<5I', f, len(f) - 20); ent = lambda c: tab + 12 * c; I = icons()
    free = lambda c: c not in used and f[ent(c) + 2] == 0 and f[ent(c) + 3] == 0 and f[ent(c) + 5:ent(c) + 8] == b'\0\0\0'
    c0 = next(c for c in range(0x4e00, 0x9fa6) if (c & 63) + len(I) <= 64 and all(free(c + k) for k in range(len(I))))
    busy = np.zeros(tab + 1, np.uint8); busy[:16] = 1; busy[tab:] = 1
    for c in range(cnt):
        e = ent(c); n = ((f[e + 2] + 7) // 8) * f[e + 3]
        if n: o = struct.unpack_from('<I', f, e + 8)[0]; busy[o:o + n] = 1
        o = int.from_bytes(f[e + 5:e + 8], 'little')
        if o: busy[o:o + 4 + f[o + 2] * f[o + 3]] = 1
    edge = np.flatnonzero(np.diff(np.concatenate(([1], busy)))); holes = [[int(a), int(b)] for a, b in zip(edge[::2], edge[1::2])]
    for k, a in enumerate(I):
        ys, xs = np.nonzero(a); y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        d = struct.pack('<bbBB', x0, y0, x1 - x0, y1 - y0) + a[y0:y1, x0:x1].tobytes(); h = next(h for h in holes if h[1] - h[0] >= len(d)); o = h[0]; h[0] += len(d)
        f[o:o + len(d)] = d; e = ent(c0 + k); f[e + 4] = 20; f[e + 5:e + 8] = o.to_bytes(3, 'little')
    assert len(f) == len(font) and f[-20:] == font[-20:]; return bytes(f), c0


if __name__ == '__main__':
    I = icons(); im = Image.new('L', (len(I) * 21 + 4, 25), 0x1c)
    for k, a in enumerate(I): im.paste(Image.fromarray((0x1c + (0xff - 0x1c) * (a.astype(int)) // 16).astype(np.uint8)), (4 + 21 * k, 4))
    w = im.resize((im.width * 6, im.height * 6), Image.NEAREST); o = Image.new('L', (w.width, w.height + 60), 0x1c); o.paste(w, (0, 0)); o.paste(im.resize((im.width * 2, 50), Image.NEAREST), (0, w.height)); o.save(sys.argv[1])
