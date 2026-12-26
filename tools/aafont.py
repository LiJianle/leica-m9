#!/usr/bin/env python3
"""Step 58: smooth text on every page (the owner, 2026-12-17: 「我想给中文字体换成好看的等线 类似苹方体」, 「文字边缘…清晰一点」,
「数字和英文也优化一下 然后所有页面都优化」).

Stock: FONT1 / FONT2 are 1 bit per pixel; Chinese characters are drawn twice, one pixel apart (faux bold). All text goes
through gfx_draw_char 0x88ee0.

New glyphs: 8 bit coverage (0..16), made here on the computer:
- Chinese, Japanese, full-width forms: Source Han Sans CN Medium (SIL OFL 1.1), 17 / 21 px. Every glyph is fitted to the
  pixel grid: scale 0.95..1.06 and a shift below one pixel, separately for x and y, are chosen so that the strokes cover
  whole pixels; then the edge is made steeper (coverage .25...70 -> 0..1).
- Latin, Greek, Cyrillic, digits: Liberation Sans Regular (SIL OFL 1.1), 18 / 22 px with its own hinting. It has the widths of
  Arial, which the stock fonts are made from. The widths in the font table are NOT changed, so no page layout moves.

Font file: 12-byte glyph entry = x, y, w, h, advance (stock, unchanged), 3 unused bytes (all 0 in stock), u32 bitmap. The 3 bytes
now hold the place of the new glyph, counted from the bitmap base: s8 x, s8 y (from the top of the line), u8 w, u8 h, w * h bytes.
0 = the stock way. The 4 MB font buffer has only 18 KB left (tools/filmfx.py uses its end), so the files keep their size:
the new glyphs lie in the place of bitmaps of Chinese characters outside GB2312 level 1 that no text uses; their entries
become empty (blank).

Code (BF547): gfx_draw_char 0x88f30 -> aa_char: entry with a new glyph and the LCD canvas (vtable 0xfc5d8, RGB888 in the order
R, B, G) -> d += (colour - d) * coverage >> 4; else the stock code. Dead code 0x8683c (dcf_debug_list_files).

    python3 tools/aafont.py BASE.json OUT.json          (fonts: work/fonts, not in the repository)
"""
import functools
import json
import os
import struct
import sys
from multiprocessing import Pool

os.environ['FREETYPE_PROPERTIES'] = 'truetype:interpreter-version=35'          # full hinting, as on the screens these fonts were made for
import numpy as np
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m9fw
from bfasm import Asm
from pixopts import ROOT, built_image

BASE = 0x20000
HAN = os.path.join(ROOT, 'work', 'fonts', 'shs', 'SourceHanSansCN-Medium.otf')
LATIN = os.path.join(ROOT, 'work', 'fonts', 'liberation', 'LiberationSans-Regular.ttf')
SITE, NEXT, DONE, REG = 0x88f30, 0x88f34, 0x88f22, (0x8683c, 0x86954)
VTABLE = 0xfc5d8
SIZES = {'FONT1': (18, 17), 'FONT2': (22, 21)}                                  # Latin px, Chinese px
LO, HI, SS = .25, .70, 16
STEP_NAME = '第 58 步：所有页面的文字改成平滑字体（中文思源黑体，英文数字 Liberation Sans，字宽不变）'


# ------------------------------------------------------------------ glyphs
def fit(args):
    """Chinese glyph fitted to the pixel grid -> coverage (size + 8) square, baseline at row size + 4, pen at column 4"""
    c, size = args
    f = ImageFont.truetype(HAN, size * SS); n = size + 8
    im = Image.new('L', (n * SS, n * SS), 0); ImageDraw.Draw(im).text((4 * SS, (size + 4) * SS), c, font=f, fill=255, anchor='ls')
    C = np.pad((np.asarray(im).astype(np.float64) / 255).cumsum(0).cumsum(1), ((1, 0), (1, 0))); cy, cx = size + 4 - size * .38, 4 + size / 2

    def ren(sx, dx, sy, dy):
        ex = np.clip((np.arange(n + 1) - cx - dx) / sx + cx, 0, n) * SS; ey = np.clip((np.arange(n + 1) - cy - dy) / sy + cy, 0, n) * SS
        ix, iy = np.minimum(ex.astype(int), n * SS - 1), np.minimum(ey.astype(int), n * SS - 1); fx, fy = ex - ix, ey - iy
        A = C[iy] * (1 - fy)[:, None] + C[iy + 1] * fy[:, None]; A = A[:, ix] * (1 - fx) + A[:, ix + 1] * fx
        return np.clip(np.diff(np.diff(A, axis=0), axis=1) / np.maximum(np.diff(ex)[None] * np.diff(ey)[:, None], 1e-6), 0, 1)

    def score(a): return (a * (1 - a)).sum() / max(a.sum(), 1)
    S, O = np.arange(.95, 1.061, .01), np.arange(-.5, .51, .1); b = (9, 1, 0, 1, 0)
    for _ in range(2):
        b = min((score(ren(s, o, b[3], b[4])), s, o, b[3], b[4]) for s in S for o in O)
        b = min((score(ren(b[1], b[2], s, o)), b[1], b[2], s, o) for s in S for o in O)
    return np.rint(np.clip((ren(*b[1:]) - LO) / (HI - LO), 0, 1) * 16).astype(np.uint8)


def latin(c, px, asc, desc, adv):
    f = ImageFont.truetype(LATIN, px); im = Image.new('L', (adv + 16, asc + desc + 8), 0)
    ImageDraw.Draw(im).text((8, asc), c, font=f, fill=255, anchor='ls'); return np.rint(np.asarray(im) / 255 * 16).astype(np.uint8)


def has(path, c):
    @functools.lru_cache(None)
    def nd(p): return bytes(ImageFont.truetype(p, 40).getmask('\U000f1234'))
    return bytes(ImageFont.truetype(path, 40).getmask(c)) != nd(path)


def chars(mod_json):
    """every character of every text in the built firmware, and the usual Latin / Cyrillic / punctuation ranges"""
    m = json.load(open(mod_json)); fw = m9fw.Firmware.load(os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(mod_json)), m['base'])))
    m9fw.apply_mod(fw, m, os.path.dirname(os.path.abspath(mod_json)))
    _, langs = m9fw.parse_trans(m9fw.find(fw.tree, 'GUI/TRANS').data); s = set()
    for raw, pairs in langs:
        for a, b in pairs: s |= set(a) | set(b)
    img = m9fw.find(fw.tree, 'BF547').data; i = 0                               # UTF-8 runs in the program
    while i < len(img) - 3:
        if 0xe3 <= img[i] <= 0xe9 and all(0x80 <= x < 0xc0 for x in img[i + 1:i + 3]):
            j = i
            while 0xe3 <= img[j] <= 0xe9 and all(0x80 <= x < 0xc0 for x in img[j + 1:j + 3]): j += 3
            if img[j] < 0x80 and (j - i >= 6): s |= set(img[i:j].decode('utf-8', 'ignore'))
            i = j
        else: i += 1
    s |= {chr(x) for r in ((0x20, 0x7f), (0xa1, 0x180), (0x400, 0x460), (0x2010, 0x2027), (0x3041, 0x3097), (0x30a1, 0x30fd)) for x in range(*r)} | set('€™±×°→←↑↓')
    return {c for c in s if ord(c) >= 0x20}


def gb1():
    return {bytes((a, b)).decode('gb2312') for a in range(0xb0, 0xd8) for b in range(0xa1, 0xff) if not (a == 0xd7 and b > 0xf9)}


def make_font(name, src, use):
    f = bytearray(src); asc, desc, cnt, tab, bm = struct.unpack_from('<5I', f, len(f) - 20); assert bm == 0 and tab + 12 * cnt + 20 == len(f)
    lp, hp = SIZES[name]; ent = lambda c: tab + 12 * c
    G = {}; wide = []
    for c in sorted(use):
        o = ord(c)
        if o >= cnt or not any(f[ent(o):ent(o) + 5]): continue
        adv = f[ent(o) + 4]
        if has(LATIN, c) and adv < hp: G[c] = latin(c, lp, asc, desc, adv), -8, 0
        elif has(HAN, c): wide.append((c, adv))
    with Pool() as p: R = p.map(fit, [(c, hp) for c, _ in wide], chunksize=8)
    for (c, adv), a in zip(wide, R): G[c] = a, (adv - hp) // 2 - 4, asc - (hp + 4)
    # free bitmap bytes: Chinese characters that no text uses and that are not in GB2312 level 1
    keep = {ord(c) for c in use | gb1()}; drop = [c for c in range(0x4e00, 0x9fa6) if c < cnt and c not in keep]
    busy = np.zeros(tab + 1, np.uint8); size = lambda e: ((f[e + 2] + 7) // 8) * f[e + 3]
    ds = set(drop)
    for c in range(cnt):
        if c not in ds:
            e = ent(c); o = struct.unpack_from('<I', f, e + 8)[0]; busy[o:o + size(e)] = 1
    busy[:16] = 1; busy[tab:] = 1
    for c in drop: f[ent(c) + 2] = 0; f[ent(c) + 3] = 0                        # empty: nothing is drawn, the advance stays
    edge = np.flatnonzero(np.diff(np.concatenate(([1], busy)))); holes = [[int(a), int(b)] for a, b in zip(edge[::2], edge[1::2])]
    total = 0
    for c, (a, x, y) in sorted(G.items(), key=lambda t: -t[1][0].size):
        ys, xs = np.nonzero(a); adv = f[ent(ord(c)) + 4]
        if len(ys) == 0: continue
        y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1
        assert 0 <= y + y0 and y + y1 <= asc + desc + 1, (name, c, y + y0, y + y1)
        if x + x0 < -2: x0 = -2 - x
        if x + x1 > adv + 2: x1 = adv + 2 - x
        d = struct.pack('<bbBB', x + x0, y + y0, x1 - x0, y1 - y0) + a[y0:y1, x0:x1].tobytes(); total += len(d)
        h = next(h for h in holes if h[1] - h[0] >= len(d)); o = h[0]; h[0] += len(d)
        f[o:o + len(d)] = d; assert 0 < o < 1 << 24; f[ent(ord(c)) + 5:ent(ord(c)) + 8] = o.to_bytes(3, 'little')
    print(f'{name}: {len(G)} new glyphs ({len(wide)} wide), {total} bytes, {len(drop)} unused characters emptied, {sum(b - a for a, b in holes)} bytes of holes left')
    missing = [c for c in use if c not in G and ord(c) < cnt and any(f[ent(ord(c)):ent(ord(c)) + 5])]
    print('   stay 1 bit:', ''.join(sorted(missing))[:80])
    assert len(f) == len(src) and f[-20:] == src[-20:]
    return bytes(f)


def model(font, text, x, y, canvas, colour):
    """what the camera draws: canvas H x W x 3 (R, G, B); new glyphs only"""
    asc, desc, cnt, tab, _ = struct.unpack_from('<5I', font, len(font) - 20)
    for ch in text:
        e = tab + 12 * ord(ch); o = int.from_bytes(font[e + 5:e + 8], 'little')
        if o:
            gx, gy, w, h = struct.unpack_from('<bbBB', font, o); a = np.frombuffer(font, np.uint8, w * h, o + 4).reshape(h, w).astype(int)[..., None]
            d = canvas[y + gy:y + gy + h, x + gx:x + gx + w].astype(int); canvas[y + gy:y + gy + h, x + gx:x + gx + w] = d + ((np.array(colour) - d) * a >> 4)
        x += font[e + 4]
    return x


# ------------------------------------------------------------------ code
def code():
    a = Asm(REG[0])
    # at 0x88f30: R4 y, R5 x, R7 canvas, P3 colour word (byte 1 R, 2 G, 3 B), P4 glyph entry, P5 font; R4-R7, P3-P5 kept
    a.label('aa_char')
    a.ldw('R1', 'P4', 6); a.ldb('R0', 'P4', 5); a.shl('R1', 8); a.or_('R1', 'R1', 'R0'); a.cmp('R1', '==', 0); a.if_cc('stock')
    a.mov('P0', 'R7'); a.ld32('R0', 'P0', 0); a.li('R2', VTABLE); a.cmp('R0', '==', 'R2'); a.if_cc('new')
    a.label('stock'); a.ldb('R0', 'P4', 3, signed=True); a.jump_l(NEXT)
    a.label('new')
    a.push(4, 3); a.link(0x14)
    a.ld32('R0', 'P5', 0x10); a.add('R1', 'R1', 'R0'); a.mov('P2', 'R1')         # P2 = new glyph
    a.ldb('R0', 'P2', 0, signed=True); a.add('R5', 'R5', 'R0'); a.ldb('R0', 'P2', 1, signed=True); a.add('R4', 'R4', 'R0')
    a.mov('R3', 'P3'); a.lsr('R3', 8)
    a.li('R6', 0xff); a.and_('R0', 'R3', 'R6'); a.st32('FP', -4, 'R0'); a.lsr('R3', 8); a.and_('R0', 'R3', 'R6'); a.st32('FP', -12, 'R0'); a.lsr('R3', 8); a.st32('FP', -8, 'R3')
    a.ld32('R6', 'P0', 0xec); a.mul('R4', 'R6'); a.add('R4', 'R4', 'R5'); a.mov('R0', 'R4'); a.shl('R0', 1); a.add('R4', 'R4', 'R0')
    a.ld32('R0', 'P0', 0xe8); a.add('R4', 'R4', 'R0')                            # R4 = first pixel of the line
    a.mov('R0', 'R6'); a.shl('R0', 1); a.add('R6', 'R6', 'R0')                   # R6 = bytes per line
    a.ldb('R5', 'P2', 2); a.ldb('R7', 'P2', 3); a.add7('P2', 4)
    a.cmp('R5', '==', 0); a.if_cc('end')
    a.label('row')
    a.cmp('R7', '==', 0); a.if_cc('end')
    a.mov('P0', 'R4'); a.mov('P1', 'R5')
    a.label('px')
    a.ldb('R0', 'P2', 0); a.add7('P2', 1); a.cmp('R0', '==', 0); a.if_cc('skip')
    for i, o in enumerate((-4, -8, -12)):                                        # R, B, G
        a.ldb('R1', 'P0', i); a.ld32('R2', 'FP', o); a.sub('R2', 'R2', 'R1'); a.mul('R2', 'R0'); a.asr('R2', 4); a.add('R1', 'R1', 'R2'); a.stb('P0', i, 'R1')
    a.label('skip')
    a.add7('P0', 3); a.add7('P1', -1); a.cmp('P1', '==', 0); a.if_cc('px', neg=True)
    a.add('R4', 'R4', 'R6'); a.add7('R7', -1); a.jump_s('row')
    a.label('end'); a.unlink(); a.pop(4, 3); a.jump_l(DONE)
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); d = os.path.dirname(os.path.abspath(out_mod))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    use = chars(base_mod); print(len(use), 'characters')
    for n in ('FONT1', 'FONT2'):
        src = open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', n), 'rb').read()
        open(os.path.join(d, n + '-aa'), 'wb').write(make_font(n, src, use)); m['replace']['GUI/' + n] = n + '-aa'
    a = code(); c = a.assemble(); k = a.verify(); assert REG[0] + len(c) <= REG[1], len(c)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert all(q <= REG[0] or p >= REG[1] for p, q in spans) and all(q <= SITE or p >= SITE + 4 for p, q in spans)
    t = Asm(SITE); t.ldb('R0', 'P4', 3, signed=True); assert t.assemble() == at(img, SITE, 4) == at(stock, SITE, 4)
    t = Asm(SITE); t.jump_l(a.labels['aa_char']); nb = t.assemble(); t.verify()
    m['patches'] += [{'file': 'BF547', 'addr': hex(REG[0]), 'orig': at(stock, REG[0], len(c)).hex(), 'new': c.hex(), 'note': f'第 58 步：aa_char，带灰度画字（{len(c)} 字节，没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）'},
                     {'file': 'BF547', 'addr': hex(SITE), 'orig': at(stock, SITE, 4).hex(), 'new': nb.hex(), 'note': '第 58 步：gfx_draw_char 画点阵前先到 aa_char'}]
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(k, 'instructions verified;', len(c), 'of', REG[1] - REG[0], 'bytes')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
