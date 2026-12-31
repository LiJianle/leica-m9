#!/usr/bin/env python3
"""Step 145 (PR): all-UI smooth font with open-source F5.6 + Noto Sans / Noto Sans CJK.

Replaces tools/lgfont97.py (which needs the private, unlicensed lg1052.TTF) with a fully reproducible OFL 1.1 chain:
- Latin / digits / punctuation -> F5.6-Regular.otf (Sora Sagano / dot colon, SIL OFL 1.1, Leica-lens-inspired)
- accents, Cyrillic, Greek and any glyph F5.6 lacks -> NotoSans-Regular.ttf (SIL OFL 1.1)
- Japanese kana -> NotoSansCJKjp-Regular.otf, Hanzi & full-width forms -> NotoSansCJKsc-Regular.otf (SIL OFL 1.1)
Run `python3 tools/getfonts.py` first to fetch these into work/fonts/.

As in step 58, glyphs are 4-bit coverage blobs stored in the free space of unused non-GB2312-level-1 Hanzi slots;
FONT1 / FONT2 keep their exact size and 20-byte trailer, so the 4 MB font buffer and 0x0175b000 film-grain/date
buffer stay untouched. Latin/Cyrillic advances are tightened by up to ~12% (never exceeding the stock advance) so
German, French, Spanish and Russian rows no longer crowd on the 320x240 LCD. Step 144's GUI/TRANS strings are
used to decide which glyphs must be generated.

    python3 tools/getfonts.py
    python3 tools/openfont.py mods/m9-plus/mod-menu144.json mods/m9-plus/mod-menu145.json
"""
import functools
import json
import os
import re
import struct
import sys
from multiprocessing import Pool

os.environ['FREETYPE_PROPERTIES'] = 'truetype:interpreter-version=35'
import numpy as np  # noqa: E402
from PIL import Image, ImageDraw, ImageFont  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m9fw  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
F56 = os.path.join(ROOT, 'work', 'fonts', 'f56', 'F5.6-Regular.otf')
NOTO_LATIN = os.path.join(ROOT, 'work', 'fonts', 'noto', 'NotoSans-Regular.ttf')
NOTO_JP = os.path.join(ROOT, 'work', 'fonts', 'noto', 'NotoSansCJKjp-Regular.otf')
NOTO_SC = os.path.join(ROOT, 'work', 'fonts', 'noto', 'NotoSansCJKsc-Regular.otf')

SIZES = {'FONT1': (15, 15, 17), 'FONT2': (19, 19, 21)}  # (F5.6, Noto Latin, CJK) px
LO, HI, SS = 0.10, 0.88, 16
STEP_NAME = '第 145 步：界面字体改用全开源 F5.6 + Noto Sans / Noto Sans CJK，收紧拉丁字距（PR：多语言优化）'


@functools.lru_cache(None)
def _notdef_bytes(path):
    f = ImageFont.truetype(path, 40)
    return bytes(f.getmask('\U000f1234'))


@functools.lru_cache(None)
def _font_obj(path, px):
    return ImageFont.truetype(path, px)


def has_glyph(path, c):
    m = bytes(_font_obj(path, 40).getmask(c))
    return len(m) > 0 and m != _notdef_bytes(path)


def is_kana(c):
    o = ord(c)
    return 0x3040 <= o <= 0x30FF or 0x31F0 <= o <= 0x31FF


def render_cjk_task(args):
    """CJK / kana glyph fitted cleanly with LO=0.10..HI=0.88."""
    c, font_path, size, is_k = args
    f = _font_obj(font_path, size * SS)
    n = size + 8
    im = Image.new('L', (n * SS, n * SS), 0)
    ImageDraw.Draw(im).text((4 * SS, (size + 4) * SS), c, font=f, fill=255, anchor='ls')
    arr = np.asarray(im, dtype=np.float64) / 255.0
    if is_k:
        a = arr.reshape(n, SS, n, SS).mean(axis=(1, 3))
        return np.rint(np.clip((a - LO) / (HI - LO), 0.0, 1.0) * 16.0).astype(np.uint8)
    C = np.pad(arr.cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    cy, cx = size + 4 - size * 0.38, 4 + size / 2.0

    def ren(sx, dx, sy, dy):
        ex = np.clip((np.arange(n + 1) - cx - dx) / sx + cx, 0, n) * SS
        ey = np.clip((np.arange(n + 1) - cy - dy) / sy + cy, 0, n) * SS
        ix = np.minimum(ex.astype(int), n * SS - 1)
        iy = np.minimum(ey.astype(int), n * SS - 1)
        fx, fy = ex - ix, ey - iy
        A = C[iy] * (1 - fy)[:, None] + C[iy + 1] * fy[:, None]
        A = A[:, ix] * (1 - fx) + A[:, ix + 1] * fx
        denom = np.maximum(np.diff(ex)[None] * np.diff(ey)[:, None], 1e-6)
        return np.clip(np.diff(np.diff(A, axis=0), axis=1) / denom, 0.0, 1.0)

    def score(a):
        return (a * (1.0 - a)).sum() / max(a.sum(), 1.0)

    S = (0.98, 1.00, 1.02)
    O = np.arange(-0.4, 0.41, 0.2)
    b = (9.0, 1.0, 0.0, 1.0, 0.0)
    for s in S:
        for o in O:
            r = ren(s, o, 1.0, 0.0)
            sc = score(r)
            if sc < b[0]:
                b = (sc, s, o, 1.0, 0.0)
    for s in S:
        for o in O:
            r = ren(b[1], b[2], s, o)
            sc = score(r)
            if sc < b[0]:
                b = (sc, b[1], b[2], s, o)
    a = ren(*b[1:])
    return np.rint(np.clip((a - LO) / (HI - LO), 0.0, 1.0) * 16.0).astype(np.uint8)


def render_latin(c, font_path, px, asc, desc, stock_adv):
    """Render Latin/digit/Cyrillic with proportional advance <= stock_adv."""
    f = _font_obj(font_path, px)
    nat_adv = f.getlength(c)
    if c == ' ':
        new_adv = max(3, min(stock_adv, int(round(stock_adv * 0.88))))
        return np.zeros((1, 1), dtype=np.uint8), 0, 0, new_adv
    im = Image.new('L', (stock_adv + 20, asc + desc + 10), 0)
    ImageDraw.Draw(im).text((8, asc), c, font=f, fill=255, anchor='ls')
    a = np.asarray(im, dtype=np.float64) / 255.0
    cov = np.rint(np.clip((a - 0.06) / 0.88, 0.0, 1.0) * 16.0).astype(np.uint8)
    new_adv = max(3, min(stock_adv, int(round(nat_adv))))
    return cov, -8, 0, new_adv


def collect_chars(fw, mod):
    """All glyphs in stock GUI/TRANS + mod's text/text_add (all 8 languages) + BF547 + script ranges."""
    s = set()
    if mod:
        # text / text_add only: apply_mod on a copy without replace/patches so no data files are needed
        t = {k: v for k, v in mod.items() if k not in ('replace', 'patches')}
        m9fw.apply_mod(fw, t, ROOT)
    _, langs = m9fw.parse_trans(m9fw.find(fw.tree, 'GUI/TRANS').data)
    for _, pairs in langs:
        for a, b in pairs:
            s |= set(a) | set(b)

    img = m9fw.find(fw.tree, 'BF547').data
    i = 0
    while i < len(img) - 3:
        if 0xE3 <= img[i] <= 0xE9 and all(0x80 <= x < 0xC0 for x in img[i + 1:i + 3]):
            j = i
            while j + 3 <= len(img) and 0xE3 <= img[j] <= 0xE9 and all(0x80 <= x < 0xC0 for x in img[j + 1:j + 3]):
                j += 3
            if j < len(img) and img[j] < 0x80 and (j - i >= 6):
                s |= set(img[i:j].decode('utf-8', 'ignore'))
            i = j
        else:
            i += 1

    for lo, hi in ((0x20, 0x7F), (0xA0, 0x180), (0x400, 0x460), (0x2010, 0x2027),
                   (0x3000, 0x3040), (0x3041, 0x3097), (0x3099, 0x3100)):
        s |= {chr(x) for x in range(lo, hi)}
    s |= set('€™±×°→←↑↓·…—–「」『』（）【】、。，：；！？¥￥')
    return {c for c in s if ord(c) >= 0x20}


def gb1():
    return {
        bytes((a, b)).decode('gb2312')
        for a in range(0xB0, 0xD8)
        for b in range(0xA1, 0xFF)
        if not (a == 0xD7 and b > 0xF9)
    }


def make_font(name, src, use):
    f = bytearray(src)
    asc, desc, cnt, tab, bm = struct.unpack_from('<5I', f, len(f) - 20)
    assert bm == 0 and tab + 12 * cnt + 20 == len(f)
    f56_px, nl_px, cjk_px = SIZES[name]
    ent = lambda c: tab + 12 * c

    G, cjk_jobs, cjk_meta = {}, [], []
    stats = {'f56': 0, 'noto_latin': 0, 'noto_jp': 0, 'noto_sc': 0}
    latin_adv_old = latin_adv_new = 0

    for c in sorted(use):
        o = ord(c)
        if o >= cnt or not any(f[ent(o):ent(o) + 5]):
            continue
        stock_adv = f[ent(o) + 4]
        if o < 0x3000 and stock_adv < cjk_px:
            if has_glyph(F56, c) and 0x20 <= o < 0x80:
                cov, x, y, new_adv = render_latin(c, F56, f56_px, asc, desc, stock_adv)
                G[c] = (cov, x, y, new_adv)
                stats['f56'] += 1
                latin_adv_old += stock_adv
                latin_adv_new += new_adv
            elif has_glyph(NOTO_LATIN, c):
                cov, x, y, new_adv = render_latin(c, NOTO_LATIN, nl_px, asc, desc, stock_adv)
                G[c] = (cov, x, y, new_adv)
                stats['noto_latin'] += 1
                latin_adv_old += stock_adv
                latin_adv_new += new_adv
            elif has_glyph(NOTO_SC, c):
                cjk_jobs.append((c, NOTO_SC, cjk_px, False))
                cjk_meta.append((c, stock_adv))
                stats['noto_sc'] += 1
        elif is_kana(c) and has_glyph(NOTO_JP, c):
            cjk_jobs.append((c, NOTO_JP, cjk_px, True))
            cjk_meta.append((c, stock_adv))
            stats['noto_jp'] += 1
        elif has_glyph(NOTO_SC, c):
            cjk_jobs.append((c, NOTO_SC, cjk_px, False))
            cjk_meta.append((c, stock_adv))
            stats['noto_sc'] += 1
        elif has_glyph(NOTO_LATIN, c):
            cov, x, y, new_adv = render_latin(c, NOTO_LATIN, nl_px, asc, desc, stock_adv)
            G[c] = (cov, x, y, new_adv)
            stats['noto_latin'] += 1

    with Pool() as pool:
        results = pool.map(render_cjk_task, cjk_jobs, chunksize=8)
    for (c, stock_adv), cov in zip(cjk_meta, results):
        G[c] = (cov, (stock_adv - cjk_px) // 2 - 4, asc - (cjk_px + 4), stock_adv)

    # Free space in unused non-GB2312-level-1 Hanzi outside our character set
    keep = {ord(c) for c in use | gb1()}
    drop = [c for c in range(0x4E00, 0x9FA6) if c < cnt and c not in keep]
    busy = np.zeros(tab + 1, np.uint8)
    gsize = lambda e: ((f[e + 2] + 7) // 8) * f[e + 3]
    ds = set(drop)
    for c in range(cnt):
        if c not in ds:
            e = ent(c)
            off = struct.unpack_from('<I', f, e + 8)[0]
            busy[off:off + gsize(e)] = 1
    busy[:16] = 1
    busy[tab:] = 1
    for c in drop:
        f[ent(c) + 2] = 0
        f[ent(c) + 3] = 0
    edge = np.flatnonzero(np.diff(np.concatenate(([1], busy))))
    holes = [[int(a), int(b)] for a, b in zip(edge[::2], edge[1::2])]

    total = skipped = 0
    for c, (cov, x, y, new_adv) in sorted(G.items(), key=lambda t: -t[1][0].size):
        o = ord(c)
        e = ent(o)
        f[e + 4] = new_adv
        if c == ' ':
            f[e + 2] = f[e + 3] = 0
            continue
        ys, xs = np.nonzero(cov)
        if len(ys) == 0:
            continue
        y0, y1, x0, x1 = int(ys.min()), int(ys.max()) + 1, int(xs.min()), int(xs.max()) + 1
        if y + y0 < 0:
            y0 = -y
        if y + y1 > asc + desc:
            y1 = asc + desc - y
        if y1 <= y0:
            continue
        if x + x0 < -2:
            x0 = -2 - x
        if x + x1 > new_adv + 2:
            x1 = new_adv + 2 - x
        if x1 <= x0:
            continue
        crop = cov[y0:y1, x0:x1]
        blob = struct.pack('<bbBB', x + x0, y + y0, x1 - x0, y1 - y0) + crop.tobytes()
        h = next((hl for hl in holes if hl[1] - hl[0] >= len(blob)), None)
        if h is None:
            skipped += 1
            continue
        off = h[0]
        h[0] += len(blob)
        assert 0 < off < (1 << 24)
        f[off:off + len(blob)] = blob
        f[e + 5:e + 8] = off.to_bytes(3, 'little')
        total += len(blob)

    assert len(f) == len(src) and f[-20:] == src[-20:]
    pct_tight = (1.0 - latin_adv_new / max(latin_adv_old, 1)) * 100.0
    print(f'[{name}] bytes={len(f)} packed={total}B holes_left={sum(b - a for a, b in holes)}B skipped={skipped}')
    print(f'  sources: F5.6={stats["f56"]} noto_latin={stats["noto_latin"]} '
          f'noto_jp={stats["noto_jp"]} noto_sc={stats["noto_sc"]}')
    print(f'  latin advance tightened: {pct_tight:.1f}% ({latin_adv_old} -> {latin_adv_new})')
    return bytes(f)


def build(base_mod, out_mod):
    for p in (F56, NOTO_LATIN, NOTO_JP, NOTO_SC):
        if not os.path.exists(p):
            raise SystemExit(f'missing font {p}; run: python3 tools/getfonts.py')
    fw = m9fw.Firmware.load(os.path.join(ROOT, 'firmware', 'stock', 'm9-1_216.upd'))
    m = json.load(open(base_mod))
    use = collect_chars(fw, m)
    print(f'[openfont] collected {len(use)} unique chars')
    out_dir = os.path.join(ROOT, 'mods', 'm9-plus')
    for name in ('FONT1', 'FONT2'):
        src = m9fw.find(fw.tree, 'GUI/' + name).data
        out = make_font(name, src, use)
        dst = os.path.join(out_dir, name + '-aa')
        open(dst, 'wb').write(out)
        print(f'  wrote {dst}')
        # no character that stock FONT1/FONT2 can draw may lose its glyph
        _, langs = m9fw.parse_trans(m9fw.find(fw.tree, 'GUI/TRANS').data)
        missing = sorted({c for _, pairs in langs for _, v in pairs for c in v
                          if c != '\n' and m9fw.font_has(src, ord(c)) and not m9fw.font_has(out, ord(c))})
        if missing:
            print(f'  !! lost glyph in {name}: {"".join(missing)!r}')
    m['replace']['GUI/FONT1'] = 'FONT1-aa'
    m['replace']['GUI/FONT2'] = 'FONT2-aa'
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
