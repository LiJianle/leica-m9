#!/usr/bin/env python3
"""Step 97 (the owner, 2026-12-21): Latin letters and digits in the font LG1052 (「就用这个 我看过了」, after the comparison
sheet of the preview build).

LG1052 is the owner's own font file (94 characters: ASCII letters, digits, punctuation; no licence text in the file). It is
NOT in the repository: put it at work/fonts/lg1052/lg1052.TTF. Before any public release, ask the owner where the font comes
from and whether it may be distributed inside the firmware (its glyphs end up in FONT1 / FONT2).

Same as step 58 (tools/aafont.py), only the Latin source changes: a character LG1052 has is drawn with LG1052 at the size
whose capital H is as tall as Liberation Sans's at that line size (18 px -> 15, 22 px -> 19); everything else (accents,
Cyrillic, Greek, symbols LG1052 lacks) stays Liberation Sans, Chinese stays Source Han Sans. The advance widths in the font
tables are unchanged, so no page layout moves. No code changes.

    python3 tools/lgfont97.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aafont                                     # sets FREETYPE_PROPERTIES before PIL is loaded
import seticons
from PIL import Image, ImageDraw, ImageFont
import numpy as np
from pixopts import ROOT

LG = os.path.join(ROOT, 'work', 'fonts', 'lg1052', 'lg1052.TTF')
STEP_NAME = '第 97 步：英文和数字改用 LG1052（中文不变，字宽不变）'
NAME = '布乐松'                                    # tools/setpage.py: drawn from a table, not a TRANS text


def caph(path, px):
    return -ImageFont.truetype(path, px).getbbox('H', anchor='ls')[1]


def sizes():
    """line size -> LG1052 size with the same capital height as Liberation Sans"""
    out = {}
    for px in (18, 22):
        want = caph(aafont.LATIN, px)
        out[px] = min(range(px - 6, px + 10), key=lambda s: (abs(caph(LG, s) - want), s))
    return out


def install():
    if not os.path.exists(LG):
        raise SystemExit(f'font missing: {LG} (the owner\'s lg1052.TTF; not in the repository)')
    size = sizes()
    print('LG1052 sizes:', size)

    def latin(c, px, asc, desc, adv):
        path, s = (LG, size[px]) if aafont.has(LG, c) else (aafont.LATIN, px)
        im = Image.new('L', (adv + 16, asc + desc + 8), 0)
        ImageDraw.Draw(im).text((8, asc), c, font=ImageFont.truetype(path, s), fill=255, anchor='ls')
        return np.rint(np.asarray(im) / 255 * 16).astype(np.uint8)
    aafont.latin = latin


def build(base_mod, out_mod):
    install()
    m = json.load(open(base_mod)); d = os.path.dirname(os.path.abspath(out_mod))
    use = aafont.chars(base_mod) | set(NAME)
    lat = sorted(c for c in use if ord(c) < 0x3000)
    print('LG1052 draws', sum(aafont.has(LG, c) for c in lat), 'of', len(lat), 'Latin-range characters')
    src = lambda n: open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', n), 'rb').read()
    f, c0 = seticons.add(aafont.make_font('FONT1', src('FONT1'), use), use | aafont.gb1()); assert c0 == 0x502b, hex(c0)
    open(os.path.join(d, 'FONT1-t97'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t97'
    open(os.path.join(d, 'FONT2-t97'), 'wb').write(aafont.make_font('FONT2', src('FONT2'), use)); m['replace']['GUI/FONT2'] = 'FONT2-t97'
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
