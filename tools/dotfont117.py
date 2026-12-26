#!/usr/bin/env python3
"""Dot-matrix glyphs of the DELETE panel (step 117, design 32): figures, letters, Chinese, function icons, position dots.

Everything is drawn from small patterns of round dots and stored as ordinary smooth glyphs in FONT1's unused private-use
characters, so the camera draws it with its normal text function:

  U+E100 + c   ASCII c (0x20..0x5f: figures, signs, capitals), 0x7f = plus-minus: 10 dot rows, pitch 3.5 px (the chosen value)
  U+E180 + c   the same and the small letters (0x20..0x7f) at pitch 2.5 px (longer values)
  U+E200 + 4i .. + 3  ZH[i] in four upright strips: Leica's own 1 bit characters (stock FONT1, up to 17 dot rows) and
               matching letters, pitch 2.25 px (strips, because the free places in FONT1 are small)
  U+E3C0 + k   icon of INFO card item k, 13 x 13 dots, pitch 2.75 px
  U+E3F0 / F1  small / big position dot

Drawn at pen y, every glyph has its middle at y + MID.
"""
import math
import os
import struct

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MID = 24
FIG, SMALL, HAN, ICON, DOT = 0xe100, 0xe180, 0xe200, 0xe3c0, 0xe3f0
CUT = 4                                            # strips of a Chinese character
P_FIG, P_SMALL, P_HAN, P_ICON = 3.5, 2.5, 2.25, 2.75


def A(s):
    r = s.split(); assert len({len(x) for x in r}) == 1, s
    return np.array([[c == '#' for c in x] for x in r])


def rep(*parts):                                   # ('#....#', 3) -> three equal rows
    out = []
    for p in parts:
        out += [p[0]] * p[1] if isinstance(p, tuple) else p.split()
    return A(' '.join(out))


O_ = '.####.'; S_ = '#....#'
CAPS = {
 '0': rep(O_, (S_, 8), O_), '1': rep('..# .## #.#', ('..#', 7)),
 '2': A('.####. #....# .....# .....# ....#. ...#.. ..#... .#.... #..... ######'),
 '3': A('.####. #....# .....# .....# ..###. .....# .....# .....# #....# .####.'),
 '4': A('....#. ...##. ..#.#. .#..#. #...#. #...#. ###### ....#. ....#. ....#.'),
 '5': A('###### #..... #..... #####. .....# .....# .....# .....# #....# .####.'),
 '6': rep(O_, S_, '#..... #..... #####.', (S_, 4), O_),
 '7': A('###### .....# .....# ....#. ....#. ...#.. ...#.. ..#... ..#... ..#...'),
 '8': rep(O_, (S_, 3), O_, (S_, 4), O_), '9': rep(O_, (S_, 4), '.##### .....# .....#', S_, O_),
 'A': rep('..##.. .#..#.', (S_, 3), '######', (S_, 4)), 'B': rep('#####.', (S_, 3), '#####.', (S_, 4), '#####.'),
 'C': rep(O_, S_, ('#.....', 6), S_, O_), 'D': rep('####.. #...#.', (S_, 6), '#...#. ####..'),
 'E': rep('######', ('#.....', 3), '#####.', ('#.....', 4), '######'), 'F': rep('######', ('#.....', 3), '#####.', ('#.....', 5)),
 'G': rep(O_, S_, ('#.....', 3), '#..###', (S_, 3), O_), 'H': rep((S_, 4), '######', (S_, 5)), 'I': rep(('#', 10)),
 'J': rep(('.....#', 7), (S_, 2), O_), 'K': A('#....# #...#. #..#.. #.#... ##.... #.#... #..#.. #...#. #....# #....#'),
 'L': rep(('#.....', 9), '######'), 'M': rep('#.....# ##...## #.#.#.# #.#.#.# #..#..# #..#..#', ('#.....#', 4)),
 'N': A('#....# ##...# ##...# #.#..# #.#..# #..#.# #..#.# #...## #...## #....#'), 'O': rep(O_, (S_, 8), O_),
 'P': rep('#####.', (S_, 4), '#####.', ('#.....', 4)), 'Q': rep(O_, (S_, 6), '#..#.# #...#. .###.#'),
 'R': rep('#####.', (S_, 4), '#####. #.#... #..#.. #...#. #....#'),
 'S': rep(O_, S_, '#..... #..... .####. .....# .....# .....#', S_, O_), 'T': rep('#######', ('...#...', 9)),
 'U': rep((S_, 9), O_), 'V': rep(('#.....#', 3), ('.#...#.', 3), ('..#.#..', 2), ('...#...', 2)),
 'W': rep(('#...#...#', 5), ('.#.#.#.#.', 3), ('..#...#..', 2)),
 'X': A('#....# #....# .#..#. .#..#. ..##.. ..##.. .#..#. .#..#. #....# #....#'),
 'Y': rep('#.....# .#...#. .#...#. ..#.#.. ..#.#..', ('...#...', 5)),
 'Z': A('###### .....# ....#. ....#. ...#.. ..#... .#.... .#.... #..... ######'),
 '+': A('..... ..... ..... ..#.. ..#.. ##### ..#.. ..#.. ..... .....'), '-': rep(('.....', 5), '#####', ('.....', 4)),
 '\x7f': A('..... ..... ..#.. ..#.. ##### ..#.. ..#.. ..... ##### .....'),
 '/': A('....# ....# ...#. ...#. ..#.. ..#.. .#... .#... #.... #....'), '\\': A('#.... #.... .#... .#... ..#.. ..#.. ...#. ...#. ....# ....#'),
 '.': rep(('.', 9), '#'), ':': rep(('.', 3), '#', ('.', 3), '#', ('.', 2)), '!': rep(('#', 7), '. . #'), "'": rep(('#', 3), ('.', 7)), '`': rep(('#', 2), ('.', 8)),
 '"': rep(('#.#', 3), ('...', 7)), '&': A('.##... #..#.. #..#.. #..#.. .##... .##..# #..#.# #...#. #..##. .##..#'),
 '(': rep('..# .#.', ('#..', 6), '.#. ..#'), ')': rep('#.. .#.', ('..#', 6), '.#. #..'), '[': rep('###', ('#..', 8), '###'), ']': rep('###', ('..#', 8), '###'),
 '{': rep('..#', ('.#.', 3), '#.. #..', ('.#.', 3), '..#'), '}': rep('#..', ('.#.', 3), '..# ..#', ('.#.', 3), '#..'), '|': rep(('#', 10)),
 '_': rep(('.....', 9), '#####'), '=': rep(('.....', 3), '##### ..... ..... #####', ('.....', 3)), '*': A('..... ..... ..#.. #.#.# .###. #.#.# ..#.. ..... ..... .....'),
 '#': A('..... .#.#. .#.#. ##### .#.#. .#.#. ##### .#.#. .#.#. .....'), '%': A('.#...# #.#..# .#..#. ...#.. ...#.. ..#... ..#... .#..#. #..#.# #...#.'),
 '$': A('..#.. .#### #.#.. #.#.. .###. ..#.# ..#.# ####. ..#.. ..#..'), '@': rep('.#####.', '#.....# #..##.# #.#.#.# #.#.#.# #.#.#.# #..###. #...... #.....# .#####.'),
 '<': A('..... ...#. ..#.. .#... #.... #.... .#... ..#.. ...#. .....'), '>': A('..... .#... ..#.. ...#. ....# ....# ...#. ..#.. .#... .....'),
 '?': A('.###. #...# ....# ....# ...#. ..#.. ..#.. ..... ..... ..#..'), '^': rep('..#.. .#.#. #...#', ('.....', 7)), '~': rep(('......', 4), '.##..# #..##.', ('......', 4)),
}
s5 = '#...#'; o5 = '.###.'; n5 = '.....'
LOWER = {                                           # 12 rows: 0-9 as the capitals, 10-11 below the line
 'a': rep((n5, 3), o5, s5, '....# .####', (s5, 2), '.####', (n5, 2)), 'b': rep(('#....', 3), '####.', (s5, 5), '####.', (n5, 2)),
 'c': rep((n5, 3), o5, s5, ('#....', 3), s5, o5, (n5, 2)), 'd': rep(('....#', 3), '.####', (s5, 5), '.####', (n5, 2)),
 'e': rep((n5, 3), o5, (s5, 2), '##### #....', s5, o5, (n5, 2)), 'f': rep('..## .#.. .#.. ####', ('.#..', 6), ('....', 2)),
 'g': rep((n5, 3), '.####', (s5, 5), '.#### ....# .###.'), 'h': rep(('#....', 3), '####.', (s5, 6), (n5, 2)), 'i': rep('# . .', ('#', 7), ('.', 2)),
 'j': rep('..# ... ...', ('..#', 8), '##.'), 'k': rep(('#....', 3), '#...# #..#. #.#.. ##... #.#.. #..#. #...#', (n5, 2)), 'l': rep(('#', 10), ('.', 2)),
 'm': rep(('.......', 3), '######.', ('#..#..#', 6), ('.......', 2)), 'n': rep((n5, 3), '####.', (s5, 6), (n5, 2)), 'o': rep((n5, 3), o5, (s5, 5), o5, (n5, 2)),
 'p': rep((n5, 3), '####.', (s5, 5), '####. #.... #....'), 'q': rep((n5, 3), '.####', (s5, 5), '.#### ....# ....#'), 'r': rep(('....', 3), '#.## ##..', ('#...', 5), ('....', 2)),
 's': rep((n5, 3), '.#### #.... #.... .###. ....# ....# ####.', (n5, 2)), 't': rep('.... .#.. .#.. ####', ('.#..', 5), '..##', ('....', 2)),
 'u': rep((n5, 3), (s5, 6), '.####', (n5, 2)), 'v': rep((n5, 3), (s5, 3), ('.#.#.', 2), ('..#..', 2), (n5, 2)), 'w': rep(('.......', 3), ('#..#..#', 6), '.##.##.', ('.......', 2)),
 'x': rep((n5, 3), '#...# #...# .#.#. ..#.. .#.#. #...# #...#', (n5, 2)), 'y': rep((n5, 3), (s5, 6), '.#### ....# .###.'), 'z': rep((n5, 3), '##### ....# ...#. ..#.. .#... #.... #####', (n5, 2)),
 ',': rep(('..', 9), '.# .# #.'), ';': rep(('..', 3), '.#', ('..', 5), '.# .# #.'),
}
s7 = '#.....#'
TALL = {                                            # 13 rows, next to Chinese characters
 '1': rep('...# ..## .#.# #..#', ('...#', 9)), '2': A('..###.. .#...#. #.....# ......# ......# .....#. ....#.. ...#... ..#.... .#..... #...... #...... #######'),
 '+': rep(('.......', 3), ('...#...', 3), '#######', ('...#...', 3), ('.......', 3)),
 'D': rep('#####.. #....#.', (s7, 9), '#....#. #####..'), 'N': A('#.....# ##....# ##....# #.#...# #.#...# #..#..# #..#..# #..#..# #...#.# #...#.# #....## #....## #.....#'),
 'G': rep('..###.. .#...#. #.....#', ('#......', 3), '#...###', (s7, 4), '.#...#. ..###..'), 'J': rep(('.....#', 10), ('#....#', 2), '.####.'),
 'P': rep('######.', (s7, 5), '######.', ('#......', 6)), 'I': rep(('#', 13)), 'O': rep('..###.. .#...#.', (s7, 9), '.#...#. ..###..'),
 'S': rep('.#####.', s7, ('#......', 4), '.#####.', ('......#', 4), s7, '.#####.'), ' ': np.zeros((13, 2), bool),
}
Y, X = np.mgrid[-6:7, -6:7]; D = np.hypot(X, Y); gx, gy = X + 6, Y + 6
_g = np.random.RandomState(12).rand(13, 13)
_dng = np.zeros((13, 13), bool); _dng[4:9, 0:3] = A('##. #.# #.# #.# ##.'); _dng[4:9, 4:8] = A('#..# ##.# #.## #..# #..#'); _dng[4:9, 9:12] = A('.## #.. #.# #.# .##')
# INFO card item number (tools/infocells.py, infomore.py, infoprof93.py) -> 13 x 13 picture
ICONS = {
 0: A('............. ............. ............. #..###...###. #.#...#.#...# #.#.....#...# #..###..#...# #.....#.#...# #.#...#.#...# #..###...###. ............. ............. .............'),   # ISO
 1: A('......#...... .#....#....#. ..#.......#.. .....###..... ....#...#.... ...#.....#... ##.#.....#.## ...#.....#... ....#...#.... .....###..... ..#.......#.. .#....#....#. ......#......'),      # 白平衡
 2: ((gx + gy == 12) & (gx > 0) & (gx < 12)) | ((gy == 3) & (abs(gx - 3) < 3)) | ((gx == 3) & (abs(gy - 3) < 3)) | ((gy == 9) & (abs(gx - 9) < 3)),                                                # 曝光补偿
 3: _dng,                                                                                                                                                                                              # 压缩格式
 4: ((abs(X) == 6) & (abs(Y) > 2)) | ((abs(Y) == 6) & (abs(X) > 2)) | ((abs(X) < 3) & (abs(Y) < 3) & ((X + Y) % 2 == 0)),                                                                              # 分辨率
 5: ((D > 5.3) & (D < 6.5)) | ((D > 2.6) & (D < 3.7)) | ((X == 0) & (Y == 0)),                                                                                                                         # 镜头
 8: A('#.#.#.#.#.#.# ............. ############# #...........# #.......##..# #.......##..# #...#.......# #..#.#...#..# #.#...#.#.#.# ##.....#...## ############# ............. #.#.#.#.#.#.#'),   # 胶片风格
 9: (_g < .26) & (D < 6.6),                                                                                                                                                                            # 颗粒效果
 10: A('...#.....#... ...#.....#... ############# #...........# ############# #...........# #...#.#.#.#.# #...........# #.#.#.#.#...# #...........# #.#.#.......# #...........# #############'),  # 日期水印
 11: ((D > 5.3) & (D < 6.5)) | ((D < 6.5) & (X >= 0)),                                                                                                                                                 # 动态优化
 12: ((D > 5.3) & (D < 6.5)) | np.pad(A('..#.. .#.#. #...# ##### #...# #...#'), ((3, 4), (4, 4))),                                                                                                     # AWB矫正
 13: A('....#####.... ...#.....#... ...#.....#... ...#.....#... ...#.....#... ....#####.... ............. ..#########.. .#.........#. #...........# #...........# #...........# #...........#'),  # 个人设定
}
METER = ((np.hypot(X, gy - 8) > 5.3) & (np.hypot(X, gy - 8) < 6.5) & (gy <= 8)) | ((gx + gy == 14) & (gy > 4) & (gy < 9)) | ((gy == 11) & (abs(X) < 4))      # step 137, item 4: a light meter, 曝光矫正


def meter():
    """step 137: item 4 is 曝光矫正 in place of 分辨率 (tools/expfix137.py). For tests and later fonts."""
    ICONS[4] = METER


# characters of the values shown big in Chinese (checked against the firmware's texts by tools/xpanel117.py)
ZH = ' 12+DNGJPISO' + ''.join(sorted(set(
    '自动白炽灯荧光日闪阴天影手色温设定关闭标准增强开启精细基本弱中年月时速写无编码'
    '自動白熾燈熒光日閃陰天影手色溫設定關閉標準增強開啓精細基本弱中年月日時速寫無編碼')))


def leica(ch):
    """Leica's own 1 bit character from the stock FONT1: 19 rows (y -2 .. 16) x its ink width"""
    b = leica.b = getattr(leica, 'b', None) or open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'FONT1'), 'rb').read()
    tab = struct.unpack_from('<5I', b, len(b) - 20)[3]; e = tab + 12 * ord(ch)
    x0, y0, w, h = struct.unpack_from('<bbBB', b, e); o = struct.unpack_from('<I', b, e + 8)[0]; rb = (w + 7) // 8; assert w and h, ch
    g = np.unpackbits(np.frombuffer(b, np.uint8, rb * h, o).reshape(h, rb), axis=1)[:, :w] > 0
    assert -2 <= y0 and y0 + h <= 17 and w <= 17, (ch, x0, y0, w, h)
    m = np.zeros((19, w), bool); m[y0 + 2:y0 + 2 + h] = g
    k = np.flatnonzero(m.any(0)); return m[:, k[0]:k[-1] + 1]


ALIGN = False


def align():
    """step 135: every Chinese character on the same middle line (tools/panelname135.py). For tests and later fonts."""
    global ALIGN
    ALIGN = True


def middle(m):
    """Leica's characters sit up to a row and a half higher or lower than each other (精 rows 2 - 16, 细 1 - 15): move by whole dot rows, so that the rows of all
    characters stay in one grid, until the middle of the ink is at row 9, or 8.5 when the height is even. Figures and capitals (TALL): rows 3 - 15, middle 9"""
    y = np.flatnonzero(m.any(1)); s = (18 - int(y[0]) - int(y[-1])) // 2; o = np.zeros_like(m); assert 0 <= y[0] + s and y[-1] + s < len(m); o[y[0] + s:y[-1] + s + 1] = m[y[0]:y[-1] + 1]; return o


def dots(points, adv):
    """(x, y, r) relative to pen x and the middle line -> font glyph (adv, dx, dy, w x h alpha 0..16)"""
    K = 16; x0 = math.floor(min(x - r for x, y, r in points)); x1 = math.ceil(max(x + r for x, y, r in points))
    y0 = math.floor(min(y - r for x, y, r in points)); y1 = math.ceil(max(y + r for x, y, r in points)); w, h = x1 - x0, y1 - y0
    yy, xx = np.mgrid[0:h * K, 0:w * K]; m = np.zeros((h * K, w * K), bool)
    for x, y, r in points:
        cx, cy = (x - x0) * K, (y - y0) * K; a, b = max(int(cy - r * K) - 1, 0), int(cy + r * K) + 2; c, d = max(int(cx - r * K) - 1, 0), int(cx + r * K) + 2
        m[a:b, c:d] |= (xx[a:b, c:d] + .5 - cx) ** 2 + (yy[a:b, c:d] + .5 - cy) ** 2 <= (r * K) ** 2
    al = np.rint(m.reshape(h, K, w, K).mean((1, 3)) * 16).astype(np.uint8)
    return adv, x0, MID + y0, al


def glyph(m, P, gap, rows, r=.42):
    """pattern m (its rows 0..rows-1 centred on the middle line), pitch P, gap empty columns shared left / right"""
    h, w = m.shape; adv = round((w + gap) * P); x0 = (adv - (w - 1) * P) / 2; y0 = -(rows - 1) / 2 * P
    p = [(x0 + x * P, y0 + y * P, r * P) for y in range(h) for x in range(w) if m[y, x]]
    return dots(p, adv) if p else (adv, 0, 0, None)


def strips(g):
    """glyph -> CUT glyphs that drawn one after the other give the same picture"""
    adv, dx, dy, al = g; at = [adv * k // CUT for k in range(CUT + 1)]; out = []
    for k, (a, b) in enumerate(zip(at, at[1:])):
        if al is None: out.append((b - a, 0, 0, None)); continue
        lo = 0 if k == 0 else min(max(a - dx, 0), al.shape[1]); hi = al.shape[1] if k == CUT - 1 else min(max(b - dx, 0), al.shape[1])
        out.append((b - a, dx + lo - a, dy, al[:, lo:hi]) if hi > lo else (b - a, 0, 0, None))
    return out


def all_glyphs():
    G = {}
    for c in range(0x20, 0x80):
        ch = chr(c); m = np.zeros((10, 1), bool) if ch == ' ' else CAPS[ch] if ch in CAPS else LOWER[ch]; assert ch == ' ' or m.shape[0] in (10, 12), ch
        if c < 0x60 or c == 0x7f: G[FIG + c] = glyph(m, P_FIG, 2, 10)
        G[SMALL + c] = glyph(m, P_SMALL, 2, 10)
    assert HAN + CUT * len(ZH) <= ICON
    for i, ch in enumerate(ZH):
        if ch in TALL:
            m = np.zeros((19, TALL[ch].shape[1]), bool); assert TALL[ch].shape[0] == 13, ch; m[3:16] = TALL[ch]
        else:                                                     # at least 18 columns each, so narrow ones (日, 月) do not crowd
            m = middle(leica(ch)) if ALIGN else leica(ch); k = max(18 - 2 - m.shape[1], 0); m = np.pad(m, ((0, 0), ((k + 1) // 2, k // 2)))
        G.update({HAN + CUT * i + k: g for k, g in enumerate(strips(glyph(m, P_HAN, 2, 19)))})
    for k, m in ICONS.items():
        assert m.shape == (13, 13), k; G[ICON + k] = glyph(m, P_ICON, 1.5, 13); assert G[ICON + k][0] == 40
    G[DOT] = dots([(4, 0, 1.7)], 8); G[DOT + 1] = dots([(4, 0, 3.6)], 8)
    return G


def add(src):
    """FONT1 file with these glyphs in its free slots and free bytes (same size, nothing else changed)"""
    from fix98 import BIG_CPS, PUA, holes
    f = bytearray(src); asc, desc, cnt, tab, _ = struct.unpack_from('<5I', f, len(f) - 20); total = 0
    for c in BIG_CPS:                                                 # step 98's big LG1052 glyphs: only the old panel drew them
        e = tab + 12 * (PUA + c); f[e + 2] = f[e + 3] = 1; f[e + 4:e + 8] = b'\x05\0\0\0'
    H = holes(f)
    for cp, (adv, dx, dy, al) in sorted(all_glyphs().items(), key=lambda t: -(t[1][3].size if t[1][3] is not None else 0)):
        e = tab + 12 * cp; assert cp < cnt and f[e + 2] <= 1 and f[e + 3] <= 1 and not any(f[e + 5:e + 8]), hex(cp)
        f[e + 2] = f[e + 3] = 1; assert 0 < adv < 256; f[e + 4] = adv             # w, h stay 1 x 1: the stock code skips 0 x 0
        if al is None: continue
        h, w = al.shape; assert -128 <= dx < 128 and 0 <= dy < 128 and w < 256 and h < 256
        d = struct.pack('<bbBB', dx, dy, w, h) + al.tobytes()
        k = min((x for x in H if x[1] - x[0] >= len(d)), key=lambda x: x[1] - x[0]); o = k[0]; k[0] += len(d); f[o:o + len(d)] = d; total += len(d)
        f[e + 5:e + 8] = o.to_bytes(3, 'little')
    assert len(f) == len(src) and f[-20:] == src[-20:]
    print(f'FONT1: {len(all_glyphs())} dot glyphs, {total} bytes')
    return bytes(f)
