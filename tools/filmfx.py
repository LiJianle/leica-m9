#!/usr/bin/env python3
"""Step 45, part 2: 胶片颗粒 (film grain) and 日期印 (date stamp) in the JPEG, on the BF547.

Where: the JPEG encoder object (static, 0xffb00000, vtable 0xfd6c0) gives the encoder one MCU at a time:
jpegenc_input_run 0x63dc0 (vtable word 0xfd6d8) returns a pointer to the next 256 bytes in L1 memory:
Y0[64] Y1[64] Cb[64] Cr[64] = 16 x 8 pixels, 4:2:2. The word now points at fx_get: stock function first, then
the date and the grain are worked into those 256 bytes. Only the main picture uses this object (the EXIF
thumbnail and the DNG do not), so DNG files and everything the image chip does stay as they were.
CALL 0x39a78 (the only start of a main JPEG) -> fx_open: settings of this shot, noise tiles, date picture.
Both off: fx_get adds a handful of instructions per MCU and changes nothing.

Grain: two noise tiles (256 x 256, 240 x 240, s16; made on the camera, kept in memory until the strength
changes), added with a new offset for every shot; strength by brightness from the published granularity of
Kodak 50D / 250D / 500T (RMS 2.5 / 3.6 / 4.4 at 48 um, scaled to the 6.9 um pixel) = 细 / 中 / 粗; the
softening (blur .55 / .65 / .80 px) is in the tiles. Colour noise: 9/16 of the luminance strength.

Date: the shot's own time (record + 0x37c, "YYYY:MM:DD HH:MM:SS"), orange slanted seven-segment figures with
a glow, height 2.7 % of the picture, bottom right. Laid over the picture as light with the "screen" rule
out = 255 - (255 - picture)(255 - stamp) / 255, in RGB; pixels without stamp light stay bit exact.
Monochrome pictures: brightness only.

model_*() below are bit exact with the code (tools/filmfxtest.py compares them in the simulator).
"""
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

# ------------------------------------------------------------------ memory (free end of the 4 MB FONT1+FONT2+TRANS buffer)
NA = 0x175b000                       # tile A, s16 [256][256]
NB = NA + 256 * 256 * 2              # tile B, s16 [240][240]
PLANE = 0x2c000                      # 180224 bytes per date plane (月日时 at full size needs the most)
PR = NB + 240 * 240 * 2              # date planes: red, green, blue light (while drawing: blur 1, blur 2, core)
PG, PC = PR + PLANE, PR + 2 * PLANE
SY = PC + PLANE                      # u32[256]: strength twice (Y)
SC = SY + 1024                       # u32[256]: strength twice (Cb / Cr)
LB = SC + 1024                       # line buffer (2 KB)
LIST = LB + 2048                     # strengths of one MCU (256 B)
FX_END = LIST + 256
BUF_END = 0x181c700
assert FX_END <= BUF_END

# ------------------------------------------------------------------ grain parameters
LV = [0, 10, 25, 45, 70, 95, 120, 145, 170, 195, 220, 240, 250, 255]
GR = [[0, 4.7, 7.6, 10.9, 12.8, 14.2, 14.0, 12.3, 10.6, 8.0, 5.3, 2.4, 1.2, .4],
      [0, 6.6, 11.6, 15.6, 17.7, 19.1, 18.7, 16.4, 14.3, 11.3, 7.8, 3.4, 1.8, .6],
      [0, 10.5, 18.4, 24.0, 25.4, 26.5, 25.3, 22.2, 19.2, 14.9, 10.0, 4.5, 2.1, .7]]
# per brightness range: (strength twice at its start, slope * 256)
SEG2 = [[(round(16 * g[i]), round(16 * 256 * (g[i + 1] - g[i]) / (LV[i + 1] - LV[i]))) for i in range(13)] for g in GR]
BLUR = [.55, .65, .80]
SEED = 0x2545f491


def kernel(s):
    """5 taps of the exact Gaussian response used in the previews -> (k0, k1, k2)"""
    f = np.fft.fftfreq(256)
    h = np.fft.ifft(np.exp(-2 * (np.pi * s) ** 2 * f * f)).real[:3]
    return h / (h[0] + 2 * h[1] + 2 * h[2])


GAIN = .668 * 32 / 2 ** .5 * 64 / 147.8             # raw noise (sum of 4 random bytes) -> tile units
KER = []
for _s in BLUR:
    _k = kernel(_s)
    KER.append([int(round(v * 128)) for v in _k] + [int(round(v * GAIN * 64)) for v in _k])


def model_tiles(kind):
    """kind 1..3 -> tile A, tile B (s16)"""
    x, out = SEED, []
    k = KER[kind - 1]
    for n in (256, 240):
        raw = np.empty(n * n, np.int64)
        for i in range(n * n):
            x ^= x << 13 & 0xffffffff; x ^= x >> 17; x ^= x << 5 & 0xffffffff
            raw[i] = (x & 255) + (x >> 8 & 255) + (x >> 16 & 255) + (x >> 24) - 510
        t = raw.reshape(n, n)
        for ax, (k0, k1, k2), sh in ((1, k[:3], 7), (0, k[3:], 6)):
            t = (k0 * t + k1 * (np.roll(t, 1, ax) + np.roll(t, -1, ax)) + k2 * (np.roll(t, 2, ax) + np.roll(t, -2, ax))) >> sh
        assert abs(t).max() < 8192
        out.append(t.astype(np.int16))
    return out


def model_strength(kind):
    s = []
    for y in range(256):
        i = 0
        while i < 12 and LV[i + 1] <= y:
            i += 1
        b, sl = SEG2[kind - 1][i]
        s.append(b + (sl * (y - LV[i]) >> 8))
    return np.array(s), np.array([v * 9 >> 4 for v in s])


def fmul(a, b):
    """R.H * R.H (default fraction mode): round(a * b * 2 / 65536), halves to even"""
    p = np.asarray(a, np.int64) * np.asarray(b, np.int64) * 2
    q = (p + 0x8000) >> 16
    return np.where((p & 0xffff) == 0x8000, q & ~1, q)


def offsets(h):
    """hash -> tile offsets in MCU units: ((x, y) for tile A, (x, y) for tile B) of Y, Cb, Cr"""
    a, b, c, d = h & 31, h >> 5 & 31, h >> 10 & 15, h >> 15 & 31
    return a, b, c, d


def model_grain(Y, Cb, Cr, kind, h, tiles=None, mono=False):
    """Y (h, w), Cb, Cr (h, w/2) u8, whole MCUs"""
    A, B = tiles or model_tiles(kind); S, C = model_strength(kind)
    A, B = A.astype(np.int64), B.astype(np.int64)
    a, b, c, d = offsets(h); H, W = Y.shape
    Yo, Cbo, Cro = Y.astype(np.int64).copy(), Cb.copy(), Cr.copy()
    yy, xx = np.mgrid[0:H, 0:W]
    n = A[(yy + 8 * b) & 255, (xx + 16 * (a & 15)) & 255] + B[(yy + 8 * d) % 240, (xx + 16 * c) % 240]
    s = S[Y][:, ::2].repeat(2, 1)
    Yo = np.clip(Yo + fmul(n, s), 0, 255).astype(np.uint8)
    if mono:
        return Yo, Cbo, Cro
    yy, xx = np.mgrid[0:H, 0:W // 2]
    s = C[Y][:, ::4].repeat(2, 1)
    r = []
    for P, (ax, ay, bx, by) in ((Cb, (5, 13, 11, 17)), (Cr, (19, 7, 23, 9))):
        n = A[(yy + 8 * (b + ay)) & 255, (xx + 8 * (a + ax)) & 255] + B[(yy + 8 * (d + by)) % 240, (xx + 8 * (c + bx)) % 240]
        r.append(np.clip(P.astype(np.int64) + fmul(n, s), 0, 255).astype(np.uint8))
    return Yo, r[0], r[1]


# ------------------------------------------------------------------ date stamp
SEGS = {'0': 0x3f, '1': 0x06, '2': 0x5b, '3': 0x4f, '4': 0x66, '5': 0x6d, '6': 0x7d, '7': 0x07, '8': 0x7f, '9': 0x6f}  # bits a b c d e f g
K15, K027, K26, K21, K12 = 9830, 1769, 17039, 13763, 7864     # fractions of the height, / 65536


def date_text(stamp, kind):
    """kind 1 年月日, 2 年月, 3 月日, 4 月日时 ; stamp "YYYY:MM:DD HH:MM:SS" """
    y, m, d, t = stamp[2:4], stamp[5:7], stamp[8:10], stamp[11:16]
    return [None, f"'{y} {m} {d}", f"'{y} {m}", f'{m} {d}', f'{m} {d} {t}'][kind]


def geometry(W, Hi, txt):
    H = (Hi * 1769 + 32768) >> 16; U = H * 16             # .027
    q = lambda k: U * k >> 16
    gap = q(K26)
    adv = lambda ch: (U >> 1) + gap if ch.isdigit() else (q(K21) if ch == ' ' else q(K15)) + (gap >> 1)
    tw = sum(adv(c) for c in txt)
    xe = W - (W * 3604 >> 16)                              # .055
    left = xe - ((tw + q(K12) + 8 * 16) >> 4) + 4
    top = Hi - (Hi * 4260 >> 16) - H - 4                   # .065
    pad = H >> 1
    x0, y0 = (left - pad) & ~15, (top - pad) & ~7
    rw, rh = (xe + pad - x0 + 15) & ~15, (top + H + pad - y0 + 7) & ~7
    return dict(H=H, U=U, left=left, top=top, x0=x0, y0=y0, rw=rw, rh=rh, adv=adv, gap=gap)


def model_seg(C, g, ox, vert, flat, c, a, b, t2):
    """one bar: axis at c from a to b (1/16 px, glyph coordinates), half width t2; 45 degree ends unless flat"""
    U, rw, rh = g['U'], g['rw'], g['rh']
    lo, hi = (a, b) if vert else (c - t2, c + t2)
    y1 = max((lo >> 4) + g['oy'] - 1, 0); y2 = min((hi >> 4) + g['oy'] + 2, rh)
    for y in range(y1, y2):
        Yg = ((y - g['oy']) << 4) + 8
        sl = (U - Yg) * K12 >> 16                       # slant at this line
        l, h = (c - t2, c + t2) if vert else (a, b)
        x1 = ((l + sl + ox) >> 4) - 1; x2 = ((h + sl + ox) >> 4) + 2
        for x in range(max(x1, 0), min(x2, rw)):
            Xg = (x << 4) + 8 - ox - sl
            u, v = (Yg, Xg) if vert else (Xg, Yg)
            v = abs(v - c); e = min(u - a, b - u)
            d = t2 - v
            e = e if flat else (e - v) * 181 >> 8
            d = min(d, e) * 16 + 128
            d = min(max(d, 0), 255)
            if d > C[y, x]:
                C[y, x] = d


def model_boxline(v, r):
    k = (65536 + r) // (2 * r + 1)
    p = np.concatenate([np.zeros(r + 1, np.int64), v, np.zeros(r, np.int64)]); c = np.cumsum(p)
    n = len(v)
    s = c[2 * r + 1:2 * r + 1 + n] - c[:n]
    return np.minimum((s * k + 32768) >> 16, 255)


def model_box(P, r):
    P = P.astype(np.int64)
    for y in range(P.shape[0]):
        for _ in range(3):
            P[y] = model_boxline(P[y], r)
    for x in range(P.shape[1]):
        for _ in range(3):
            P[:, x] = model_boxline(P[:, x], r)
    return P


def model_stamp(W, Hi, txt):
    """-> geometry, planes sR, sG, sB (the stamp on black)"""
    g = geometry(W, Hi, txt); H, U = g['H'], g['U']
    if g['rw'] * g['rh'] > PLANE or g['x0'] < 0 or g['y0'] < 0 or H < 16:
        return None
    C = np.zeros((g['rh'], g['rw']), np.int64)
    q = lambda k: U * k >> 16
    t = q(K15); t2, gg = t >> 1, q(K027); w = U >> 1; m = U >> 1
    g['oy'] = g['top'] - g['y0']; ox = (g['left'] - g['x0']) << 4
    for ch in txt:
        if ch.isdigit():
            s = SEGS[ch]
            for bit, (vert, c, a, b) in enumerate((
                    (0, t2, t2 + gg, w - t2 - gg), (1, w - t2, t2 + gg, m - gg), (1, w - t2, m + gg, U - t2 - gg),
                    (0, U - t2, t2 + gg, w - t2 - gg), (1, t2, m + gg, U - t2 - gg), (1, t2, t2 + gg, m - gg),
                    (0, m, t2 + gg, w - t2 - gg))):
                if s >> bit & 1:
                    model_seg(C, g, ox, vert, 0, c, a, b, t2)
        elif ch == "'":
            model_seg(C, g, ox, 1, 1, t2, gg, q(K26), (t2 * 3) >> 2)
        elif ch == ':':
            for yy in (q(19661), q(45875)):
                model_seg(C, g, ox, 1, 1, t2, yy - t2, yy + t2, t2)
        ox += g['adv'](ch)
    R = model_box(C, max(H * 6554 >> 16, 1)); G = model_box(R, max(H * 17040 >> 16, 1))
    if H >= 70:
        C = model_box(C, 1)
    glow = (R * 86 + G * 67) >> 8
    c = C * 243 >> 8
    sR = glow + ((255 - glow) * c >> 8); g0 = glow * 60 >> 8
    sG = g0 + ((112 - g0) * c >> 8)
    return g, sR, sG, c * 24 >> 8


def model_date(Y, Cb, Cr, st, mono=False):
    """screen the stamp over the picture (4:2:2 u8 planes), in place copies"""
    g, sR, sG, sB = st
    Y, Cb, Cr = (v.astype(np.int64).copy() for v in (Y, Cb, Cr))
    x0, y0, w, h = g['x0'], g['y0'], g['rw'], g['rh']
    y = Y[y0:y0 + h, x0:x0 + w]; cb = Cb[y0:y0 + h, x0 // 2:(x0 + w) // 2]; cr = Cr[y0:y0 + h, x0 // 2:(x0 + w) // 2]
    b2, r2 = (cb - 128).repeat(2, 1), (cr - 128).repeat(2, 1)
    R = np.clip(y + (359 * r2 >> 8), 0, 255); G = np.clip(y - ((88 * b2 + 183 * r2) >> 8), 0, 255); B = np.clip(y + (454 * b2 >> 8), 0, 255)
    d = [((255 - v) * s * 257 + 32768) >> 16 for v, s in ((R, sR), (G, sG), (B, sB))]
    y[:] = np.clip(y + ((77 * d[0] + 150 * d[1] + 29 * d[2] + 128) >> 8), 0, 255)
    if not mono:
        D = [v[:, ::2] + v[:, 1::2] for v in d]
        cb[:] = np.clip(cb + ((-43 * D[0] - 85 * D[1] + 128 * D[2] + 256) >> 9), 0, 255)
        cr[:] = np.clip(cr + ((128 * D[0] - 107 * D[1] - 21 * D[2] + 256) >> 9), 0, 255)
    return Y.astype(np.uint8), Cb.astype(np.uint8), Cr.astype(np.uint8)


def to_hash(stamp, count):
    h = count & 0xffffffff
    for ch in stamp[:19].encode():
        h = (h * 33 + ch) & 0xffffffff
    h = h * 0x9e3779b1 & 0xffffffff
    return h >> 12


# ------------------------------------------------------------------ assembler: short forms + vector ops
from bfasm import regnum, hexs                   # noqa: E402
from infocells import RAsm                       # noqa: E402


class FAsm(RAsm):
    """RAsm that uses the 2-byte load / store forms where they fit, plus the few DSP instructions needed"""
    def ld32(self, d, p, off=0):
        g, n = regnum(d); gp, q = regnum(p)
        if p == 'FP' and -128 <= off < 0 and off % 4 == 0:
            self._emit(2, lambda pc: [0xb800 | (off + 128 >> 2) << 4 | g << 3 | n], f'{d} = [FP + {hexs(off)}];')
        elif 0 <= off <= 60 and off % 4 == 0:
            self._emit(2, lambda pc: [(0xac00 if g else 0xa000) | off >> 2 << 6 | q << 3 | n], f'{d} = [{p} + {hexs(off)}];')
        else:
            super().ld32(d, p, off)

    def st32(self, p, off, s_):
        g, n = regnum(s_); gp, q = regnum(p)
        if p == 'FP' and -128 <= off < 0 and off % 4 == 0:
            self._emit(2, lambda pc: [0xba00 | (off + 128 >> 2) << 4 | g << 3 | n], f'[FP + {hexs(off)}] = {s_};')
        elif 0 <= off <= 60 and off % 4 == 0:
            self._emit(2, lambda pc: [(0xbc00 if g else 0xb000) | off >> 2 << 6 | q << 3 | n], f'[{p} + {hexs(off)}] = {s_};')
        else:
            super().st32(p, off, s_)

    def ldw(self, d, p, off=0, signed=False):
        _, n = regnum(d); _, q = regnum(p)
        if 0 <= off <= 30 and off % 2 == 0:
            self._emit(2, lambda pc: [(0xa800 if signed else 0xa400) | off >> 1 << 6 | q << 3 | n], f'{d} = W[{p} + {hexs(off)}] ({"X" if signed else "Z"});')
        else:
            super().ldw(d, p, off, signed)

    def stw(self, p, off, s_):
        _, n = regnum(s_); _, q = regnum(p)
        if 0 <= off <= 30 and off % 2 == 0:
            self._emit(2, lambda pc: [0xb400 | off >> 1 << 6 | q << 3 | n], f'W[{p} + {hexs(off)}] = {s_};')
        else:
            super().stw(p, off, s_)

    def ldb(self, d, p, off=0, signed=False):
        _, n = regnum(d); _, q = regnum(p)
        if off == 0:
            self._emit(2, lambda pc: [0x9900 | (0x40 if signed else 0) | q << 3 | n], f'{d} = B[{p}] ({"X" if signed else "Z"});')
        else:
            super().ldb(d, p, off, signed)

    def stb(self, p, off, s_):
        _, n = regnum(s_); _, q = regnum(p)
        if off == 0:
            self._emit(2, lambda pc: [0x9b00 | q << 3 | n], f'B[{p}] = {s_};')
        else:
            super().stb(p, off, s_)

    def ldi(self, d, p, sz, signed=False):
        """d = [p++] / W[p++] / B[p++]"""
        _, n = regnum(d); _, q = regnum(p)
        op = {4: 0x9000, 2: 0x9400, 1: 0x9800}[sz] | (0x40 if signed else 0)
        self._emit(2, lambda pc: [op | q << 3 | n], f'{d} = {dict([(4, ""), (2, "W"), (1, "B")])[sz]}[{p}++]{"" if sz == 4 else " (X)" if signed else " (Z)"};')

    def sti(self, p, s_, sz):
        _, n = regnum(s_); _, q = regnum(p)
        self._emit(2, lambda pc: [{4: 0x9200, 2: 0x9600, 1: 0x9a00}[sz] | q << 3 | n], f'{dict([(4, ""), (2, "W"), (1, "B")])[sz]}[{p}++] = {s_};')

    def xor(self, d, a, b): self._comp3(4, d, a, b, '^')

    def asr_r(self, d, s_):
        _, nd = regnum(d); _, ns = regnum(s_)
        self._emit(2, lambda pc: [0x4000 | ns << 3 | nd], f'{d} >>>= {s_};')

    def zb(self, d, s_):
        _, nd = regnum(d); _, ns = regnum(s_)
        self._emit(2, lambda pc: [0x4340 | ns << 3 | nd], f'{d} = {s_}.B (Z);')

    def idx(self, d, a, b, sh):
        """P = P + (P << sh), sh 1 or 2"""
        _, nd = regnum(d); _, na = regnum(a); _, nb = regnum(b)
        self._emit(2, lambda pc: [(0x5c00 if sh == 1 else 0x5e00) | nd << 6 | nb << 3 | na], f'{d} = {a} + ({b} << {sh:#x});')

    def _d32(self, w0, w1, text): self._emit(4, lambda pc: [w0, w1], text)

    def _r3(self, d, a, b): return regnum(d)[1] << 9 | regnum(a)[1] << 3 | regnum(b)[1]
    def vadd(self, d, a, b): self._d32(0xc400, self._r3(d, a, b), f'{d} = {a} +|+ {b};')
    def vmax(self, d, a, b): self._d32(0xc406, self._r3(d, a, b), f'{d} = MAX ({a}, {b}) (V);')
    def vmin(self, d, a, b): self._d32(0xc406, 0x4000 | self._r3(d, a, b), f'{d} = MIN ({a}, {b}) (V);')
    def max_(self, d, a, b): self._d32(0xc407, self._r3(d, a, b), f'{d} = MAX ({a}, {b});')
    def min_(self, d, a, b): self._d32(0xc407, 0x4000 | self._r3(d, a, b), f'{d} = MIN ({a}, {b});')
    def abs_(self, d, a): self._d32(0xc407, 0x8000 | regnum(d)[1] << 9 | regnum(a)[1] << 3, f'{d} = ABS {a};')

    def vmul(self, d, a, b):
        """both halves: rounded fractional 16 x 16"""
        self._d32(0xc204, 0xe000 | regnum(d)[1] << 6 | regnum(a)[1] << 3 | regnum(b)[1], f'{d}.H = {a}.H * {b}.H, {d}.L = {a}.L * {b}.L;')

    def loop(self, first, last, lc, p):
        """hardware loop: first / last = labels of the first and the last instruction"""
        _, n = regnum(p)
        def enc(pc):
            b, e = self.addr(first) - pc, self.addr(last) - pc
            assert 4 <= b <= 30 and 4 <= e <= 2046 and not (b | e) & 1, (b, e)
            return [0xe0a0 | lc << 4 | b >> 1, n << 12 | e >> 1]
        self._emit(4, enc, lambda pc: f'LSETUP({self.addr(first):#x}, {self.addr(last):#x}) LC{lc} = {p};')


# ------------------------------------------------------------------ BF547 code
STOCK_SETUP, STOCK_START, STOCK_GET = 0x64020, 0x63e98, 0x63dc0
SITE_OPEN, SLOT_START, SLOT_GET = 0x39a78, 0xfd6d0, 0xfd6d8
# state words (fx_v)
V = {n: 4 * i for i, n in enumerate('on mono mx my mw a b c d made key count X0 Y0 X1 Y1 U H oy ox rw rh sc sa sb sv sflat st left ngl'.split())}
PAT = [b"\x27\x02\x03 \x05\x06 \x08\x09\0\0\0", b"\x27\x02\x03 \x05\x06\0\0\0\0\0\0", b"\x05\x06 \x08\x09\0\0\0\0\0\0\0", b"\x05\x06 \x08\x09 \x0b\x0c\x0d\x0e\x0f\0"]
SEGT = [(0, 4, 5, 0), (1, 4, 6, 1), (1, 7, 8, 1), (2, 4, 5, 0), (0, 7, 8, 1), (0, 4, 6, 1), (3, 4, 5, 0)]      # c, a, b, vertical
assert V['ngl'] < 128


def ch_vars(a, X):
    a.align(4)
    a.label('fx_v'); a.data(bytes(4 * len(V)))
    a.label('fx_txt'); a.data(bytes(16))
    a.label('fx_len'); a.data(bytes(36))             # seven-segment lengths of the present size
    a.label('fx_w3')                                 # per colour: weights Y, Cb, Cr
    a.data(struct.pack('<9i', 77, -43, 128, 150, -85, -107, 29, 128, -21))
    a.label('fx_pat'); a.data(b''.join(PAT))
    a.label('fx_segt'); a.data(b''.join(bytes(t) for t in SEGT))
    a.label('fx_dig'); a.data(bytes(SEGS[str(i)] for i in range(10)) + b'\0\0')


def ch_lists(a, X):
    a.align(4)
    a.label('fx_ker'); a.data(struct.pack('<18h', *[v for k in KER for v in k]))
    a.label('fx_seg2'); a.data(struct.pack('<78h', *[v for r in SEG2 for t in r for v in t]))
    a.label('fx_lv'); a.data(bytes(LV) + b'\0\0')


def ch_get(a, X):
    # encoder vtable +0x10: a new pass over the picture starts (R0 = object)
    a.label('fx_start')
    # WRONG here: [obj+0x84] is the blocks of a 16-line strip = 2 lines of blocks, so the date never printed and the
    # grain jumped. Kept as built in 45 / 46; step 47 (tools/playjpg.py pj_mw) replaces these 6 bytes and halves it.
    a.mov('P1', 'R0'); a.ld32('R1', 'P1', 0x84)
    a.la('P1', 'fx_v'); a.st32('P1', V['mw'], 'R1'); a.li('R1', 0); a.st32('P1', V['mx'], 'R1'); a.st32('P1', V['my'], 'R1')
    a.jump_l(STOCK_START)
    # encoder vtable +0x18: next MCU (R0 = object) -> R0 = 256 bytes
    a.label('fx_get')
    a.link(0xc); a.call(STOCK_GET); a.unlink()
    a.la('P1', 'fx_v'); a.ld32('R1', 'P1', V['on']); a.cmp('R1', '==', 0); a.if_cc('fg_go', neg=True); a.rts()
    a.label('fg_go')
    a.push(4, 3); a.link(0x10)
    a.mov('P4', 'P1'); a.mov('P5', 'R0')
    a.btst('R1', 1); a.if_cc('fg_nd', neg=True)
    a.ld32('R2', 'P4', V['mx']); a.ld32('R3', 'P4', V['X0']); a.cmp('R2', '<', 'R3'); a.if_cc('fg_nd')
    a.ld32('R3', 'P4', V['X1']); a.cmp('R2', '<', 'R3'); a.if_cc('fg_nd', neg=True)
    a.ld32('R2', 'P4', V['my']); a.ld32('R3', 'P4', V['Y0']); a.cmp('R2', '<', 'R3'); a.if_cc('fg_nd')
    a.ld32('R3', 'P4', V['Y1']); a.cmp('R2', '<', 'R3'); a.if_cc('fg_nd', neg=True)
    a.call('fx_dat')
    a.label('fg_nd')
    a.ld32('R1', 'P4', V['on']); a.btst('R1', 0); a.if_cc('fg_ng', neg=True)
    a.call('fx_grain')
    a.label('fg_ng')
    a.ld32('R0', 'P4', V['mx']); a.add7('R0', 1); a.ld32('R1', 'P4', V['mw']); a.cmp('R0', '<', 'R1'); a.if_cc('fg_x')
    a.ld32('R0', 'P4', V['my']); a.add7('R0', 1); a.st32('P4', V['my'], 'R0'); a.li('R0', 0)
    a.label('fg_x'); a.st32('P4', V['mx'], 'R0')
    a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.rts()


def ch_grain(a, X):
    # fx_grain: P5 = MCU, P4 = fx_v (both kept)
    a.label('fx_grain')
    a.push(4, 3); a.link(0x10)
    a.ld32('R0', 'P4', V['mono']); a.cmp('R0', '==', 0); a.if_cc('gr_y', neg=True)
    # colour: strengths from the brightness of every 4th pixel (before the grain)
    a.li('P1', SC); a.li('P2', LIST); a.mov('P0', 'P5'); a.li('P3', 8); a.loop('gr_c1', 'gr_c2', 0, 'P3')
    a.label('gr_c1')
    for o in (0, 4, 64, 68):
        a.ldb('R0', 'P0', o); a.mov('P3', 'R0'); a.idx('P3', 'P1', 'P3', 2); a.ld32('R0', 'P3', 0); a.sti('P2', 'R0', 4)
    a.label('gr_c2'); a.add7('P0', 8)
    for off, (ax, ay, bx, by) in ((128, (5, 13, 11, 17)), (192, (19, 7, 23, 9))):
        a.ld32('R4', 'P4', V['mx']); a.ld32('R5', 'P4', V['my'])
        a.ld32('R0', 'P4', V['a']); a.add('R0', 'R0', 'R4'); a.add7('R0', ax)
        a.ld32('R1', 'P4', V['b']); a.add('R1', 'R1', 'R5'); a.add7('R1', ay)
        a.ld32('R2', 'P4', V['c']); a.add('R2', 'R2', 'R4'); a.add7('R2', bx)
        a.ld32('R3', 'P4', V['d']); a.add('R3', 'R3', 'R5'); a.add7('R3', by)
        a.call('fx_tp'); a.li('R0', off); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P5'); a.li('P3', LIST); a.call('fx_blk')
    a.label('gr_y')
    a.li('P1', SY); a.li('P2', LIST); a.mov('P0', 'P5'); a.li('P3', 64); a.loop('gr_y1', 'gr_y2', 0, 'P3')
    a.label('gr_y1')
    a.ldb('R0', 'P0', 0); a.add7('P0', 2); a.mov('P3', 'R0'); a.idx('P3', 'P1', 'P3', 2); a.ld32('R0', 'P3', 0)
    a.label('gr_y2'); a.sti('P2', 'R0', 4)
    a.ld32('R4', 'P4', V['mx']); a.ld32('R5', 'P4', V['my'])
    a.ld32('R0', 'P4', V['a']); a.add('R0', 'R0', 'R4'); a.shl('R0', 1)
    a.ld32('R1', 'P4', V['b']); a.add('R1', 'R1', 'R5')
    a.ld32('R2', 'P4', V['c']); a.add('R2', 'R2', 'R4'); a.shl('R2', 1)
    a.ld32('R3', 'P4', V['d']); a.add('R3', 'R3', 'R5')
    a.call('fx_tp'); a.st32('FP', -4, 'P1'); a.st32('FP', -8, 'P2')
    a.mov('P0', 'P5'); a.li('P3', LIST); a.call('fx_blk')                  # P0 -> second block, P3 -> its strengths
    a.ld32('P1', 'FP', -4); a.add7('P1', 16); a.ld32('P2', 'FP', -8); a.add7('P2', 16); a.call('fx_blk')
    a.unlink(); a.pop(4, 3); a.rts()

    # fx_tp: tile places from R0 (A column) R1 (A row) R2 (B column) R3 (B row), 8-pixel units -> P1, P2; R0-R7 used
    a.label('fx_tp')
    a.li('R7', 31); a.and_('R0', 'R0', 'R7'); a.and_('R1', 'R1', 'R7'); a.shl('R0', 4); a.shl('R1', 12); a.add('R0', 'R0', 'R1')
    a.li('R7', NA); a.add('R0', 'R0', 'R7'); a.mov('P1', 'R0')
    a.li('R6', 2185); a.li('R7', 30)
    for r in ('R2', 'R3'):
        a.mov('R0', r); a.mul('R0', 'R6'); a.lsr('R0', 16); a.mul('R0', 'R7'); a.sub(r, r, 'R0')
    a.shl('R2', 4); a.li('R0', 3840); a.mul('R3', 'R0'); a.add('R2', 'R2', 'R3'); a.li('R0', NB); a.add('R2', 'R2', 'R0'); a.mov('P2', 'R2')
    a.rts()

    # fx_blk: 8 x 8 bytes at P0 += tile A (P1) + tile B (P2), strengths P3 (P0, P3 advance)
    a.label('fx_blk')
    a.push(None, 4)
    a.li('R7', 0x00ff00ff); a.li('R6', 0)
    a.li('R5', 496); a.li('R4', 464); a.li('P4', 8); a.li('P5', 4)
    a.loop('bl_r', 'bl_re', 0, 'P4')
    a.label('bl_r')
    a.loop('bl_p', 'bl_pe', 1, 'P5')
    a.label('bl_p')
    a.ldi('R2', 'P1', 4); a.ldi('R3', 'P2', 4); a.vadd('R2', 'R2', 'R3'); a.ldi('R1', 'P3', 4); a.vmul('R2', 'R2', 'R1')
    a.ldw('R0', 'P0', 0); a.mov('R1', 'R0'); a.shl('R1', 8); a.or_('R1', 'R1', 'R0'); a.and_('R1', 'R1', 'R7')
    a.vadd('R2', 'R2', 'R1'); a.vmax('R2', 'R2', 'R6'); a.vmin('R2', 'R2', 'R7'); a.mov('R1', 'R2'); a.lsr('R1', 8); a.or_('R2', 'R2', 'R1')
    a.label('bl_pe'); a.sti('P0', 'R2', 2)
    a.mov('R0', 'P1'); a.add('R0', 'R0', 'R5'); a.mov('P1', 'R0'); a.mov('R0', 'P2'); a.add('R0', 'R0', 'R4')
    a.label('bl_re'); a.mov('P2', 'R0')
    a.pop(None, 4); a.rts()


def ch_tiles(a, X):
    # fx_tiles(R0 = 1..3): noise tiles and strength tables
    a.label('fx_tiles')
    a.push(4, 3); a.link(0x1c); a.st32('FP', -4, 'R0')
    a.li('P0', NA); a.li('R0', SEED); a.li('P1', 256 * 256 + 240 * 240); a.li('R7', 510)
    a.loop('ti_a', 'ti_b', 0, 'P1')
    a.label('ti_a')
    a.mov('R1', 'R0'); a.shl('R1', 13); a.xor('R0', 'R0', 'R1')
    a.mov('R1', 'R0'); a.lsr('R1', 17); a.xor('R0', 'R0', 'R1')
    a.mov('R1', 'R0'); a.shl('R1', 5); a.xor('R0', 'R0', 'R1')
    a.zb('R1', 'R0'); a.mov('R2', 'R0'); a.lsr('R2', 8); a.zb('R3', 'R2'); a.add('R1', 'R1', 'R3')
    a.lsr('R2', 8); a.zb('R3', 'R2'); a.add('R1', 'R1', 'R3'); a.lsr('R2', 8); a.add('R1', 'R1', 'R2'); a.sub('R1', 'R1', 'R7')
    a.label('ti_b'); a.sti('P0', 'R1', 2)
    a.ld32('R0', 'FP', -4); a.add7('R0', -1); a.li('R1', 12); a.mul('R0', 'R1'); a.la('P5', 'fx_ker'); a.mov('P1', 'R0'); a.add('P5', 'P5', 'P1')
    a.st32('FP', -8, 'P5')
    for base, n in ((NA, 256), (NB, 240)):
        for stride, step, ko, sh in ((2, 2 * n, 0, 7), (2 * n, 2, 6, 6)):
            a.ld32('P5', 'FP', -8)
            if ko:
                a.add7('P5', ko)
            a.li('R0', base); a.li('P1', stride); a.li('R1', step); a.li('R2', n); a.li('R3', sh); a.call('fx_conv')
    # strength tables
    a.ld32('R0', 'FP', -4); a.add7('R0', -1); a.li('R1', 52); a.mul('R0', 'R1'); a.la('P0', 'fx_seg2'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1')
    a.la('P1', 'fx_lv'); a.li('P2', SY); a.li('R7', 0); a.li('R6', 255)
    a.label('ts_y')
    a.ldb('R0', 'P1', 1); a.cmp('R0', '<=', 'R7'); a.if_cc('ts_in', neg=True)
    a.cmp('R7', '==', 'R6'); a.if_cc('ts_in')                   # the last range ends at 255
    a.add7('P1', 1); a.add7('P0', 4); a.jump_s('ts_y')
    a.label('ts_in')
    a.ldb('R0', 'P1', 0); a.sub('R0', 'R7', 'R0'); a.ldw('R1', 'P0', 2, signed=True); a.mul('R0', 'R1'); a.asr('R0', 8)
    a.ldw('R1', 'P0', 0, signed=True); a.add('R0', 'R0', 'R1')
    a.mov('R1', 'R0'); a.shl('R1', 3); a.add('R1', 'R1', 'R0'); a.asr('R1', 4)
    a.mov('R2', 'R0'); a.shl('R2', 16); a.or_('R0', 'R0', 'R2'); a.mov('R2', 'R1'); a.shl('R2', 16); a.or_('R1', 'R1', 'R2')
    a.st32('P2', SC - SY, 'R1'); a.sti('P2', 'R0', 4)
    a.add7('R7', 1); a.cmp('R7', '<=', 'R6'); a.if_cc('ts_y')
    a.unlink(); a.pop(4, 3); a.rts()


def ch_conv(a, X):
    # fx_conv: R0 first sample, P1 bytes between samples, R1 bytes between lines, R2 samples = lines, R3 shift, P5 kernel (3 x s16)
    a.label('fx_conv')
    a.push(4, 3); a.link(0x14)
    a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2'); a.st32('FP', -16, 'R2'); a.st32('FP', -20, 'R3')
    a.ldw('R5', 'P5', 0, signed=True); a.ldw('R6', 'P5', 2, signed=True); a.ldw('R7', 'P5', 4, signed=True)
    a.label('cv_l')
    a.ld32('P0', 'FP', -4); a.li('P2', LB + 4); a.ld32('P3', 'FP', -12); a.loop('cv_g', 'cv_ge', 0, 'P3')
    a.label('cv_g'); a.ldw('R0', 'P0', 0); a.add('P0', 'P0', 'P1')
    a.label('cv_ge'); a.sti('P2', 'R0', 2)
    a.ldw('R0', 'P2', -4); a.ldw('R1', 'P2', -2); a.li('P0', LB); a.stw('P0', 0, 'R0'); a.stw('P0', 2, 'R1')
    a.ldw('R0', 'P0', 4); a.ldw('R1', 'P0', 6); a.stw('P2', 0, 'R0'); a.stw('P2', 2, 'R1')
    a.ld32('R4', 'FP', -20); a.ld32('P2', 'FP', -4); a.ld32('P3', 'FP', -12); a.loop('cv_c', 'cv_ce', 0, 'P3')
    a.label('cv_c')
    a.ldw('R0', 'P0', 0, signed=True); a.ldw('R1', 'P0', 8, signed=True); a.add('R0', 'R0', 'R1'); a.mul('R0', 'R7')
    a.ldw('R2', 'P0', 2, signed=True); a.ldw('R1', 'P0', 6, signed=True); a.add('R2', 'R2', 'R1'); a.mul('R2', 'R6'); a.add('R0', 'R0', 'R2')
    a.ldw('R2', 'P0', 4, signed=True); a.mul('R2', 'R5'); a.add('R0', 'R0', 'R2'); a.asr_r('R0', 'R4')
    a.stw('P2', 0, 'R0'); a.add7('P0', 2)
    a.label('cv_ce'); a.add('P2', 'P2', 'P1')
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0')
    a.ld32('R0', 'FP', -16); a.add7('R0', -1); a.st32('FP', -16, 'R0'); a.cmp('R0', '==', 0); a.if_cc('cv_l', neg=True)
    a.unlink(); a.pop(4, 3); a.rts()


def ch_open(a, X):
    # CALL 0x39a78 (R0 encoder, R1 info = record + 0x360, R2, stack arguments: all kept) -> stock set-up 0x64020
    a.label('fx_open')
    a.push(4, 3); a.link(0x18)
    a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2')
    a.mov('P3', 'R1'); a.la('P4', 'fx_v')
    a.li('R7', 0)                                             # what is on
    a.ld32('R0', 'P3', 0x44c - 0x360); a.zb('R0', 'R0'); a.add7('R0', -5); a.li('R6', 0); a.li('R1', 1); a.cmp('R0', '<u', 2); a.movcc('R6', 'R1')
    a.st32('P4', V['mono'], 'R6')
    # grain
    a.li('P0', X['grain']); a.ld32('R6', 'P0', 0); a.add7('R6', -1); a.cmp('R6', '<u', 3); a.if_cc('op_ng', neg=True)
    a.add7('R6', 1); a.li('R7', 1)
    a.ld32('R0', 'P3', 0x1dc); a.li('R1', 99); a.li('R2', 97); a.cmp('R0', '==', 'R1'); a.movcc('R0', 'R2'); a.st32('P3', 0x1dc, 'R0')     # JPEG 高画质: 97 is enough under grain
    a.ld32('R0', 'P4', V['made']); a.cmp('R0', '==', 'R6'); a.if_cc('op_off')
    a.mov('R0', 'R6'); a.call('fx_tiles'); a.st32('P4', V['made'], 'R6')
    a.label('op_off')                                         # a new place in the tiles for every shot
    a.ld32('R0', 'P4', V['count']); a.add7('R0', 1); a.st32('P4', V['count'], 'R0')
    a.mov('P0', 'P3'); a.add7('P0', 0x1c); a.li('P1', 19); a.loop('op_h', 'op_he', 0, 'P1')
    a.label('op_h'); a.ldi('R1', 'P0', 1); a.mov('R2', 'R0'); a.shl('R0', 5); a.add('R0', 'R0', 'R2')
    a.label('op_he'); a.add('R0', 'R0', 'R1')
    a.li('R1', 0x9e3779b1); a.mul('R0', 'R1'); a.lsr('R0', 12)
    a.li('R2', 31)
    a.and_('R1', 'R0', 'R2'); a.st32('P4', V['a'], 'R1'); a.lsr('R0', 5)
    a.and_('R1', 'R0', 'R2'); a.st32('P4', V['b'], 'R1'); a.lsr('R0', 5); a.li('R2', 15)
    a.and_('R1', 'R0', 'R2'); a.st32('P4', V['c'], 'R1'); a.lsr('R0', 5); a.li('R2', 31)
    a.and_('R1', 'R0', 'R2'); a.st32('P4', V['d'], 'R1')
    a.label('op_ng')
    # date
    a.li('P0', X['date']); a.ld32('R0', 'P0', 0); a.add7('R0', -1); a.cmp('R0', '<u', 4); a.if_cc('op_nd', neg=True)
    a.call('fx_date'); a.cmp('R0', '==', 0); a.if_cc('op_nd'); a.add7('R7', 2)
    a.label('op_nd')
    a.st32('P4', V['on'], 'R7')
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -12)
    a.unlink(); a.pop(4, 3); a.jump_l(STOCK_SETUP)

    # fx_date(R0 = kind - 1), P3 = info, P4 = fx_v -> R0 1 ready / 0 does not fit; makes the light planes when text or size changed
    a.label('fx_date')
    a.push(4, 3); a.link(0x10)
    a.la('P0', 'fx_pat'); a.li('R1', 12); a.mul('R0', 'R1'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.la('P1', 'fx_txt')
    a.ld32('R6', 'P3', 4); a.ld32('R7', 'P3', 8)
    a.mov('R5', 'R6'); a.shl('R5', 13); a.add('R5', 'R5', 'R7')                   # key: size, then the characters
    a.li('P2', 12); a.li('R3', 32); a.loop('da_c', 'da_ce', 0, 'P2')
    a.label('da_c')
    a.ldi('R0', 'P0', 1); a.cmp('R0', '==', 0); a.if_cc('da_l'); a.cmp('R0', '<', 'R3'); a.if_cc('da_l', neg=True)
    a.mov('P5', 'R0'); a.add('P5', 'P5', 'P3'); a.ldb('R0', 'P5', 0x1c)
    a.label('da_l')
    a.sti('P1', 'R0', 1); a.mov('R1', 'R5'); a.shl('R5', 5); a.add('R5', 'R5', 'R1')
    a.label('da_ce'); a.add('R5', 'R5', 'R0')
    a.ld32('R0', 'P4', V['key']); a.cmp('R0', '==', 'R5'); a.if_cc('da_ok')
    a.li('R0', 0); a.st32('P4', V['key'], 'R0')
    a.mov('R0', 'R6'); a.mov('R1', 'R7'); a.call('fx_geo'); a.cmp('R0', '==', 0); a.if_cc('da_r')
    a.call('fx_make')
    a.st32('P4', V['key'], 'R5')
    a.label('da_ok'); a.li('R0', 1)
    a.label('da_r'); a.unlink(); a.pop(4, 3); a.rts()


def _q(a, d, k):
    """d = U * k >> 16 (U in R4)"""
    a.li(d, k); a.mul(d, 'R4'); a.lsr(d, 16)


def ch_geo(a, X):
    # fx_geo(R0 = width, R1 = height), P4 = fx_v, text ready -> sizes and places; R0 1 fits / 0 not
    a.label('fx_geo')
    a.push(4, 4); a.link(0x10)
    a.mov('R6', 'R0'); a.mov('R7', 'R1')
    a.li('R5', 1769); a.mul('R5', 'R7'); a.li('R0', 32768); a.add('R5', 'R5', 'R0'); a.lsr('R5', 16)       # H
    a.st32('P4', V['H'], 'R5'); a.mov('R4', 'R5'); a.shl('R4', 4); a.st32('P4', V['U'], 'R4')
    # lengths: t2, w - t2, U - t2, m, t2 + gg, w - t2 - gg, m - gg, m + gg, U - t2 - gg
    a.la('P5', 'fx_len')
    _q(a, 'R0', K15); a.lsr('R0', 1); _q(a, 'R1', K027); a.mov('R2', 'R4'); a.lsr('R2', 1)
    a.st32('P5', 0, 'R0'); a.st32('P5', 12, 'R2')
    a.sub('R3', 'R2', 'R0'); a.st32('P5', 4, 'R3'); a.sub('R3', 'R3', 'R1'); a.st32('P5', 20, 'R3')
    a.sub('R3', 'R4', 'R0'); a.st32('P5', 8, 'R3'); a.sub('R3', 'R3', 'R1'); a.st32('P5', 32, 'R3')
    a.add('R3', 'R0', 'R1'); a.st32('P5', 16, 'R3'); a.sub('R3', 'R2', 'R1'); a.st32('P5', 24, 'R3'); a.add('R3', 'R2', 'R1'); a.st32('P5', 28, 'R3')
    # width of the text
    a.li('R0', 0); a.st32('FP', -4, 'R0'); a.la('P5', 'fx_txt')
    a.label('ge_c'); a.ldi('R0', 'P5', 1); a.cmp('R0', '==', 0); a.if_cc('ge_e')
    a.call('fx_adv'); a.ld32('R1', 'FP', -4); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0'); a.jump_s('ge_c')
    a.label('ge_e')
    a.ld32('R0', 'FP', -4); _q(a, 'R1', K12); a.add('R0', 'R0', 'R1'); a.li('R1', 128); a.add('R0', 'R0', 'R1'); a.lsr('R0', 4)
    a.li('R1', 3604); a.mul('R1', 'R6'); a.lsr('R1', 16); a.sub('R6', 'R6', 'R1')                         # right edge
    a.sub('R0', 'R6', 'R0'); a.add7('R0', 4); a.st32('P4', V['left'], 'R0')
    a.li('R1', 4260); a.mul('R1', 'R7'); a.lsr('R1', 16); a.sub('R7', 'R7', 'R1'); a.sub('R7', 'R7', 'R5'); a.add7('R7', -4)      # top
    a.mov('R4', 'R5'); a.lsr('R4', 1)                                                                      # margin
    a.sub('R0', 'R0', 'R4'); a.asr('R0', 4); a.st32('P4', V['X0'], 'R0'); a.cmp('R0', '<', 0); a.if_cc('ge_no')
    a.sub('R1', 'R7', 'R4'); a.asr('R1', 3); a.st32('P4', V['Y0'], 'R1'); a.cmp('R1', '<', 0); a.if_cc('ge_no')
    a.mov('R2', 'R1'); a.shl('R2', 3); a.sub('R2', 'R7', 'R2'); a.st32('P4', V['oy'], 'R2')
    a.add('R6', 'R6', 'R4'); a.add7('R6', 15); a.lsr('R6', 4); a.st32('P4', V['X1'], 'R6'); a.sub('R6', 'R6', 'R0'); a.shl('R6', 4); a.st32('P4', V['rw'], 'R6')
    a.add('R7', 'R7', 'R5'); a.add('R7', 'R7', 'R4'); a.add7('R7', 7); a.lsr('R7', 3); a.st32('P4', V['Y1'], 'R7'); a.sub('R7', 'R7', 'R1'); a.shl('R7', 3); a.st32('P4', V['rh'], 'R7')
    a.li('R0', 16); a.cmp('R5', '<', 'R0'); a.if_cc('ge_no')
    a.mul('R6', 'R7'); a.li('R0', PLANE); a.cmp('R6', '<=', 'R0'); a.if_cc('ge_no', neg=True)
    a.li('R0', 1); a.jump_s('ge_r')
    a.label('ge_no'); a.li('R0', 0)
    a.label('ge_r'); a.unlink(); a.pop(4, 4); a.rts()

    # fx_adv(R0 = character), P4 = fx_v -> R0 = step to the next one (1/16 px); R1-R3 used
    a.label('fx_adv')
    a.push(4, None)
    a.ld32('R4', 'P4', V['U']); _q(a, 'R1', K26)
    a.mov('R2', 'R0'); a.add7('R2', -48); a.li('R3', 10); a.cmp('R2', '<u', 'R3'); a.if_cc('ad_o', neg=True)
    a.lsr('R4', 1); a.add('R0', 'R4', 'R1'); a.jump_s('ad_r')
    a.label('ad_o'); a.li('R3', 32); a.cmp('R0', '==', 'R3'); _q(a, 'R0', K15); _q(a, 'R2', K21); a.movcc('R0', 'R2')
    a.lsr('R1', 1); a.add('R0', 'R0', 'R1')
    a.label('ad_r'); a.pop(4, None); a.rts()


def ch_make(a, X):
    # fx_make: P4 = fx_v, text + geometry ready -> the three light planes
    a.label('fx_make')
    a.push(4, 3); a.link(0x10)
    a.li('R1', PC); a.call('fx_size'); a.mov('P0', 'R1'); a.lsr('R0', 2); a.mov('P1', 'R0'); a.li('R0', 0)
    a.loop('mk_0', 'mk_0', 0, 'P1')
    a.label('mk_0'); a.sti('P0', 'R0', 4)
    a.ld32('R0', 'P4', V['left']); a.ld32('R1', 'P4', V['X0']); a.shl('R1', 4); a.sub('R0', 'R0', 'R1'); a.shl('R0', 4); a.st32('P4', V['ox'], 'R0')
    a.la('P3', 'fx_txt')
    a.label('mk_c')
    a.ldb('R0', 'P3', 0); a.cmp('R0', '==', 0); a.if_far('mk_e')
    a.la('P5', 'fx_len'); a.ld32('R1', 'P5', 0); a.st32('P4', V['st'], 'R1'); a.st32('P4', V['sc'], 'R1')
    a.mov('R2', 'R0'); a.add7('R2', -48); a.li('R3', 10); a.cmp('R2', '<u', 'R3'); a.if_cc('mk_o', neg=True)
    # a figure: its bars
    a.li('R3', 0); a.st32('P4', V['sflat'], 'R3')
    a.la('P0', 'fx_dig'); a.mov('P1', 'R2'); a.add('P0', 'P0', 'P1'); a.ldb('R7', 'P0', 0); a.la('P5', 'fx_segt')
    a.label('mk_s')
    a.btst('R7', 0); a.if_cc('mk_sn', neg=True)
    a.la('P0', 'fx_len')
    for k, v in enumerate(('sc', 'sa', 'sb')):
        a.ldb('R0', 'P5', k); a.mov('P1', 'R0'); a.idx('P1', 'P0', 'P1', 2); a.ld32('R0', 'P1', 0); a.st32('P4', V[v], 'R0')
    a.ldb('R0', 'P5', 3); a.st32('P4', V['sv'], 'R0'); a.call('fx_seg')
    a.label('mk_sn'); a.add7('P5', 4); a.lsr('R7', 1); a.cmp('R7', '==', 0); a.if_cc('mk_s', neg=True); a.jump_s('mk_n')
    a.label('mk_o')
    a.li('R3', 1); a.st32('P4', V['sflat'], 'R3'); a.st32('P4', V['sv'], 'R3')
    a.mov('R6', 'R1'); a.ld32('R4', 'P4', V['U'])
    a.li('R3', 0x27); a.cmp('R0', '==', 'R3'); a.if_cc('mk_q', neg=True)
    _q(a, 'R0', K027); a.st32('P4', V['sa'], 'R0'); _q(a, 'R0', K26); a.st32('P4', V['sb'], 'R0')
    a.mov('R0', 'R6'); a.shl('R0', 1); a.add('R0', 'R0', 'R6'); a.lsr('R0', 2); a.st32('P4', V['st'], 'R0'); a.call('fx_seg'); a.jump_s('mk_n')
    a.label('mk_q')
    a.li('R3', 0x3a); a.cmp('R0', '==', 'R3'); a.if_cc('mk_n', neg=True)
    for k in (19661, 45875):
        _q(a, 'R0', k); a.sub('R1', 'R0', 'R6'); a.st32('P4', V['sa'], 'R1'); a.add('R1', 'R0', 'R6'); a.st32('P4', V['sb'], 'R1'); a.call('fx_seg')
    a.label('mk_n')
    a.ldi('R0', 'P3', 1); a.call('fx_adv'); a.ld32('R1', 'P4', V['ox']); a.add('R0', 'R0', 'R1'); a.st32('P4', V['ox'], 'R0'); a.jump_l('mk_c')
    a.label('mk_e')
    # light around the figures: two widths
    a.ld32('R7', 'P4', V['H'])
    a.li('R0', PC); a.li('R1', PR); a.call('fx_copy')
    a.li('R2', 6554); a.mul('R2', 'R7'); a.lsr('R2', 16); a.li('R0', PR); a.call('fx_box')
    a.li('R0', PR); a.li('R1', PG); a.call('fx_copy')
    a.li('R2', 17040); a.mul('R2', 'R7'); a.lsr('R2', 16); a.li('R0', PG); a.call('fx_box')
    a.li('R1', 70); a.cmp('R7', '<', 'R1'); a.if_cc('mk_m'); a.li('R2', 1); a.li('R0', PC); a.call('fx_box')
    a.label('mk_m')
    a.call('fx_size'); a.mov('P5', 'R0'); a.li('P0', PR); a.li('P1', PG); a.li('P2', PC); a.li('R7', 255)
    a.loop('mk_x', 'mk_xe', 0, 'P5')
    a.label('mk_x')
    a.ldb('R0', 'P0', 0); a.li('R3', 86); a.mul('R0', 'R3'); a.ldb('R1', 'P1', 0); a.li('R3', 67); a.mul('R1', 'R3'); a.add('R0', 'R0', 'R1'); a.lsr('R0', 8)     # glow
    a.ldb('R1', 'P2', 0); a.li('R3', 243); a.mul('R1', 'R3'); a.lsr('R1', 8)                                                                                    # core
    a.sub('R2', 'R7', 'R0'); a.mul('R2', 'R1'); a.lsr('R2', 8); a.add('R2', 'R2', 'R0'); a.sti('P0', 'R2', 1)
    a.li('R3', 60); a.mul('R0', 'R3'); a.lsr('R0', 8); a.li('R2', 112); a.sub('R2', 'R2', 'R0'); a.mul('R2', 'R1'); a.lsr('R2', 8); a.add('R2', 'R2', 'R0'); a.sti('P1', 'R2', 1)
    a.li('R3', 24); a.mul('R1', 'R3'); a.lsr('R1', 8)
    a.label('mk_xe'); a.sti('P2', 'R1', 1)
    a.unlink(); a.pop(4, 3); a.rts()


def ch_box(a, X):
    # fx_size -> R0 = bytes of a plane (R1 kept, R2 used)
    a.label('fx_size'); a.ld32('R0', 'P4', V['rw']); a.ld32('R2', 'P4', V['rh']); a.mul('R0', 'R2'); a.rts()
    # fx_copy(R0 from, R1 to)
    a.label('fx_copy')
    a.mov('P0', 'R0'); a.mov('P1', 'R1'); a.link(0xc); a.call('fx_size'); a.unlink(); a.lsr('R0', 2); a.mov('P2', 'R0'); a.loop('cp_a', 'cp_b', 0, 'P2')
    a.label('cp_a'); a.ldi('R0', 'P0', 4)
    a.label('cp_b'); a.sti('P1', 'R0', 4)
    a.rts()
    # fx_box(R0 plane, R2 radius): three running means along the lines, then along the columns
    a.label('fx_box')
    a.push(4, 3); a.link(0x1c); a.st32('FP', -4, 'R0')
    a.li('R7', 1); a.max_('R7', 'R2', 'R7'); a.st32('FP', -8, 'R7')
    a.mov('R1', 'R7'); a.shl('R1', 1); a.add7('R1', 1)                    # k = (65536 + r) / (2 r + 1)
    a.li('R0', 65536); a.add('R0', 'R0', 'R7'); a.li('R6', 0)
    a.label('bx_d'); a.sub('R0', 'R0', 'R1'); a.cmp('R0', '<', 0); a.if_cc('bx_dd'); a.add7('R6', 1); a.jump_s('bx_d')
    a.label('bx_dd')
    a.ld32('R0', 'P4', V['rw']); a.ld32('R1', 'P4', V['rh'])
    a.li('R2', 1); a.mov('R3', 'R0'); a.call('bx_go')                     # n, lines, step, line step
    a.ld32('R0', 'P4', V['rh']); a.ld32('R1', 'P4', V['rw'])
    a.mov('R2', 'R1'); a.li('R3', 1); a.call('bx_go')
    a.unlink(); a.pop(4, 3); a.rts()
    # bx_go(R0 n, R1 lines, R2 step, R3 line step): plane start from fx_box's frame, R6 / R7 = factor / radius
    a.label('bx_go')
    a.ld32('R4', 'FP', -4); a.link(0x1c); a.st32('FP', -12, 'R1'); a.st32('FP', -16, 'R3'); a.mov('P5', 'R2'); a.mov('R5', 'R0')
    a.li('P0', LB); a.li('P1', 512); a.li('R0', 0); a.loop('bg_0', 'bg_0', 0, 'P1')
    a.label('bg_0'); a.sti('P0', 'R0', 4)
    a.label('bg_l')
    a.mov('P0', 'R4'); a.li('P1', LB + 64); a.mov('P2', 'R5'); a.loop('bg_g', 'bg_ge', 0, 'P2')
    a.label('bg_g'); a.ldb('R0', 'P0', 0); a.add('P0', 'P0', 'P5')
    a.label('bg_ge'); a.sti('P1', 'R0', 1)
    a.li('R0', 0); a.li('R1', 1024); a.mov('P2', 'R1'); a.add('P2', 'P2', 'P1'); a.li('P3', 64); a.loop('bg_z', 'bg_ze', 0, 'P3')
    a.label('bg_z'); a.sti('P1', 'R0', 1)
    a.label('bg_ze'); a.sti('P2', 'R0', 1)
    for s_, d in ((LB, LB + 1024), (LB + 1024, LB), (LB, LB + 1024)):
        a.li('R0', s_ + 64); a.li('P2', d + 64); a.call('bx_run')
    a.mov('P0', 'R4'); a.li('P1', LB + 1024 + 64); a.mov('P2', 'R5'); a.loop('bg_p', 'bg_pe', 0, 'P2')
    a.label('bg_p'); a.ldi('R0', 'P1', 1); a.stb('P0', 0, 'R0')
    a.label('bg_pe'); a.add('P0', 'P0', 'P5')
    a.ld32('R0', 'FP', -16); a.add('R4', 'R4', 'R0')
    a.ld32('R0', 'FP', -12); a.add7('R0', -1); a.st32('FP', -12, 'R0'); a.cmp('R0', '==', 0); a.if_cc('bg_l', neg=True)
    a.unlink(); a.rts()
    # bx_run: one running mean, R0 -> P2, n R5, radius R7, factor R6
    a.label('bx_run')
    a.sub('R1', 'R0', 'R7'); a.mov('P1', 'R1'); a.mov('P0', 'R0')
    a.li('R2', 0); a.mov('P3', 'R7'); a.loop('br_s', 'br_se', 0, 'P3')
    a.label('br_s'); a.ldi('R0', 'P0', 1)
    a.label('br_se'); a.add('R2', 'R2', 'R0')
    a.li('R3', 32768); a.mov('P3', 'R5'); a.loop('br_x', 'br_xe', 0, 'P3')
    a.label('br_x')
    a.ldi('R0', 'P0', 1); a.add('R2', 'R2', 'R0'); a.mov('R0', 'R2'); a.mul('R0', 'R6'); a.add('R0', 'R0', 'R3'); a.lsr('R0', 16)
    a.li('R1', 255); a.min_('R0', 'R0', 'R1'); a.sti('P2', 'R0', 1); a.ldi('R0', 'P1', 1)
    a.label('br_xe'); a.sub('R2', 'R2', 'R0')
    a.rts()


def ch_seg(a, X):
    # fx_seg: draw one bar (sc sa sb st sv sflat ox in fx_v) into the core plane; P4 = fx_v
    a.label('fx_seg')
    a.push(4, 3); a.link(0x20)
    a.ld32('R4', 'P4', V['sc']); a.ld32('R5', 'P4', V['st'])
    a.sub('R0', 'R4', 'R5'); a.add('R1', 'R4', 'R5')
    a.ld32('R2', 'P4', V['sa']); a.ld32('R3', 'P4', V['sb'])
    a.ld32('R6', 'P4', V['sv']); a.cmp('R6', '==', 0); a.if_cc('sg_h')
    a.mov('R6', 'R0'); a.mov('R0', 'R2'); a.mov('R2', 'R6'); a.mov('R6', 'R1'); a.mov('R1', 'R3'); a.mov('R3', 'R6')
    a.label('sg_h')                                          # R0..R1 lines, R2..R3 columns
    a.st32('FP', -4, 'R2'); a.st32('FP', -8, 'R3')
    a.ld32('R6', 'P4', V['oy']); a.asr('R0', 4); a.add('R0', 'R0', 'R6'); a.add7('R0', -1); a.li('R7', 0); a.max_('R0', 'R0', 'R7')
    a.asr('R1', 4); a.add('R1', 'R1', 'R6'); a.add7('R1', 2); a.ld32('R7', 'P4', V['rh']); a.min_('R1', 'R1', 'R7')
    a.st32('FP', -12, 'R0'); a.st32('FP', -16, 'R1')
    a.label('sg_y')
    a.ld32('R0', 'FP', -12); a.ld32('R1', 'FP', -16); a.cmp('R0', '<', 'R1'); a.if_far('sg_r', neg=True)
    a.ld32('R1', 'P4', V['oy']); a.sub('R7', 'R0', 'R1'); a.shl('R7', 4); a.add7('R7', 8)                  # Yg
    a.ld32('R1', 'P4', V['U']); a.sub('R1', 'R1', 'R7'); a.li('R2', K12); a.mul('R1', 'R2'); a.asr('R1', 16)
    a.ld32('R2', 'P4', V['ox']); a.add('R1', 'R1', 'R2')                                                  # slant + ox
    a.ld32('R2', 'FP', -4); a.add('R2', 'R2', 'R1'); a.asr('R2', 4); a.add7('R2', -1); a.li('R3', 0); a.max_('R2', 'R2', 'R3')
    a.ld32('R3', 'FP', -8); a.add('R3', 'R3', 'R1'); a.asr('R3', 4); a.add7('R3', 2); a.ld32('R6', 'P4', V['rw']); a.min_('R3', 'R3', 'R6')
    a.mul('R0', 'R6'); a.add('R0', 'R0', 'R2'); a.li('R6', PC); a.add('R0', 'R0', 'R6'); a.mov('P0', 'R0')
    a.sub('R3', 'R3', 'R2'); a.cmp('R3', '<=', 0); a.if_cc('sg_n')
    a.mov('P1', 'R3'); a.shl('R2', 4); a.add7('R2', 8); a.sub('R6', 'R2', 'R1')                            # Xg
    a.loop('sg_x', 'sg_xe', 0, 'P1')
    a.label('sg_x')
    a.mov('R0', 'R6'); a.mov('R1', 'R7')                     # u along the bar, v across
    a.ld32('R2', 'P4', V['sv']); a.cmp('R2', '==', 0); a.movcc('R0', 'R7', neg=True); a.movcc('R1', 'R6', neg=True)
    a.sub('R1', 'R1', 'R4'); a.abs_('R1', 'R1')
    a.ld32('R2', 'P4', V['sa']); a.sub('R2', 'R0', 'R2'); a.ld32('R3', 'P4', V['sb']); a.sub('R3', 'R3', 'R0'); a.min_('R2', 'R2', 'R3')
    a.ld32('R3', 'P4', V['sflat']); a.cmp('R3', '==', 0); a.if_cc('sg_f', neg=True)
    a.sub('R2', 'R2', 'R1'); a.li('R3', 181); a.mul('R2', 'R3'); a.asr('R2', 8)
    a.label('sg_f')
    a.sub('R1', 'R5', 'R1'); a.min_('R1', 'R1', 'R2'); a.shl('R1', 4); a.li('R2', 128); a.add('R1', 'R1', 'R2')
    a.li('R2', 255); a.min_('R1', 'R1', 'R2'); a.ldb('R2', 'P0', 0); a.max_('R1', 'R1', 'R2'); a.sti('P0', 'R1', 1)
    a.label('sg_xe'); a.add7('R6', 16)
    a.label('sg_n')
    a.ld32('R0', 'FP', -12); a.add7('R0', 1); a.st32('FP', -12, 'R0'); a.jump_l('sg_y')
    a.label('sg_r'); a.unlink(); a.pop(4, 3); a.rts()


def ch_dat(a, X):
    # fx_dat: P5 = MCU, P4 = fx_v (kept): screen the stamp light over this MCU
    a.label('fx_dat')
    a.push(4, 3); a.link(0x44)
    a.st32('FP', -4, 'P5'); a.st32('FP', -8, 'P4')
    a.ld32('R0', 'P4', V['my']); a.ld32('R1', 'P4', V['Y0']); a.sub('R0', 'R0', 'R1'); a.shl('R0', 3); a.ld32('R1', 'P4', V['rw']); a.mul('R0', 'R1')
    a.ld32('R2', 'P4', V['mx']); a.ld32('R3', 'P4', V['X0']); a.sub('R2', 'R2', 'R3'); a.shl('R2', 4); a.add('R0', 'R0', 'R2')
    a.li('R2', PR); a.add('R0', 'R0', 'R2'); a.st32('FP', -12, 'R0')                     # light of the first pixel
    a.ld32('R0', 'P4', V['mono']); a.st32('FP', -16, 'R0')
    a.li('R7', 0)                                                                        # pixel pair 0..63: row * 8 + pair
    a.label('dt_p')
    a.li('R1', 7); a.and_('R0', 'R7', 'R1'); a.mov('R2', 'R7'); a.lsr('R2', 3)
    a.ld32('R1', 'P4', V['rw']); a.mul('R1', 'R2'); a.ld32('R3', 'FP', -12); a.add('R1', 'R1', 'R3'); a.add('R1', 'R1', 'R0'); a.add('R1', 'R1', 'R0'); a.mov('P0', 'R1')
    a.ldw('R3', 'P0', 0); a.li('P1', PLANE); a.add('P1', 'P1', 'P0'); a.ldw('R1', 'P1', 0); a.or_('R3', 'R3', 'R1')
    a.li('P2', PLANE); a.add('P1', 'P1', 'P2'); a.ldw('R1', 'P1', 0); a.or_('R3', 'R3', 'R1'); a.cmp('R3', '==', 0); a.if_far('dt_n')
    # places: luminance = row * 8 + (pair & 3) * 2 (+ 64 in the right block), colour = 128 + pair number
    a.ld32('P5', 'FP', -4); a.mov('R1', 'R7'); a.mov('P3', 'R1'); a.add('P3', 'P3', 'P5')                # P3 + 128 / + 192 = Cb / Cr
    a.li('R1', 3); a.and_('R1', 'R0', 'R1'); a.shl('R1', 1); a.shl('R2', 3); a.add('R1', 'R1', 'R2')
    a.btst('R0', 2); a.li('R2', 64); a.li('R3', 0); a.movcc('R3', 'R2'); a.add('R1', 'R1', 'R3'); a.mov('P2', 'R1'); a.add('P5', 'P5', 'P2')       # P5 = luminance
    a.ldb('R4', 'P3', 128); a.ldb('R5', 'P3', 192); a.li('R1', -128); a.add('R4', 'R4', 'R1'); a.add('R5', 'R5', 'R1')
    a.li('R0', 359); a.mul('R0', 'R5'); a.asr('R0', 8); a.st32('FP', -28, 'R0')          # what each colour adds to the brightness
    a.li('R0', 88); a.mul('R0', 'R4'); a.li('R1', 183); a.mul('R1', 'R5'); a.add('R0', 'R0', 'R1'); a.asr('R0', 8); a.li('R1', 0); a.sub('R0', 'R1', 'R0'); a.st32('FP', -24, 'R0')
    a.li('R0', 454); a.mul('R0', 'R4'); a.asr('R0', 8); a.st32('FP', -20, 'R0')
    a.li('R0', 256); a.st32('FP', -32, 'R0'); a.st32('FP', -36, 'R0')                    # sums Cb, Cr
    a.li('P1', 2); a.loop('dt_x', 'dt_xe', 0, 'P1')
    a.label('dt_x')
    a.st32('FP', -40, 'P0'); a.ldb('R4', 'P5', 0); a.li('R5', 128); a.la('P2', 'fx_w3'); a.mov('P4', 'FP'); a.add7('P4', -28)
    a.li('P1', 3); a.loop('dt_c', 'dt_ce', 1, 'P1')
    a.label('dt_c')
    a.ldi('R0', 'P4', 4); a.add('R0', 'R0', 'R4'); a.li('R6', 0); a.max_('R0', 'R0', 'R6'); a.li('R6', 255); a.min_('R0', 'R0', 'R6'); a.sub('R0', 'R6', 'R0')
    a.ldb('R1', 'P0', 0); a.li('R6', PLANE); a.mov('P1', 'R6'); a.add('P0', 'P0', 'P1')
    a.mul('R0', 'R1'); a.li('R1', 257); a.mul('R0', 'R1'); a.li('R1', 32768); a.add('R0', 'R0', 'R1'); a.lsr('R0', 16)
    a.ldi('R1', 'P2', 4); a.mul('R1', 'R0'); a.add('R5', 'R5', 'R1')
    a.ldi('R1', 'P2', 4); a.mul('R1', 'R0'); a.ld32('R2', 'FP', -32); a.add('R2', 'R2', 'R1'); a.st32('FP', -32, 'R2')
    a.ldi('R1', 'P2', 4); a.mul('R1', 'R0'); a.ld32('R2', 'FP', -36); a.add('R2', 'R2', 'R1')
    a.label('dt_ce'); a.st32('FP', -36, 'R2')
    a.asr('R5', 8); a.add('R4', 'R4', 'R5'); a.li('R6', 255); a.min_('R4', 'R4', 'R6'); a.sti('P5', 'R4', 1)
    a.ld32('P0', 'FP', -40)
    a.label('dt_xe'); a.add7('P0', 1)
    a.ld32('P4', 'FP', -8)
    a.ld32('R0', 'FP', -16); a.cmp('R0', '==', 0); a.if_cc('dt_n', neg=True)
    for off, fr in ((128, -32), (192, -36)):
        a.ldb('R0', 'P3', off); a.ld32('R1', 'FP', fr); a.asr('R1', 9); a.add('R0', 'R0', 'R1')
        a.li('R1', 0); a.max_('R0', 'R0', 'R1'); a.li('R1', 255); a.min_('R0', 'R0', 'R1'); a.stb('P3', off, 'R0')
    a.label('dt_n')
    a.add7('R7', 1); a.li('R0', 64); a.cmp('R7', '<', 'R0'); a.if_far('dt_p')
    a.unlink(); a.pop(4, 3); a.rts()


CHUNKS = [ch_vars, ch_lists, ch_get, ch_grain, ch_tiles, ch_conv, ch_open, ch_geo, ch_make, ch_box, ch_seg, ch_dat]
