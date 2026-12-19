#!/usr/bin/env python3
"""Step 62 (the owner, 2026-12-18): new look 800T with the red halo, 负片 removed, 仿色 in a new order, grain 15 % weaker.
「我要 800t 电影正片 然后红晕比正常的稍微强一点 比强红晕稍微弱一点」「仿色里的排列顺序是越往下越适合晚上 stv 排第一个 然后是 5207 5207+ 500t 800t」
「胶片颗粒的强度三个档位整体降低 15%」

Look: takes the place of 负片 (value 2): tone tables 62 / 63, matrices, correction table at 0x66f4, name. Data: tools/filmlooks62.json.

Red halo (halation: CineStill 800T has no black backing, strong light comes back from the film base into the red layer, and a
little into the green one). It needs the neighbourhood of every lamp, the encoder only sees 16 x 8 pixels, so the lamps come
from the camera's small picture (320 x 214, made before the JPG):
- hs_new  (with lt_new, at the start of the small picture): look 800T -> count = 68480, buffer (malloc once, kept). No memory: no halo.
- hs_px   (with lt_fix, every pixel): the smallest of raw R, G, B, 8 bits (255 = burnt out in all three)
- hs_end  (with 0x3d788, picture complete): source table, 45-point disc around every lamp, light table -> per cell (red light,
  green light), kept behind the small picture in this shot's own preview buffer (0x181c700 + slot x 0x64500: the small picture
  uses 207360 of 410880 bytes, the raw lines behind it have all been read by now), so bursts cannot mix shots up. The small
  picture gets its halo here too.
- hs_open (end of cc_open, before the JPG): finds that map (mark behind it), scale for this JPG size
- hs_get  (with cc_get, every 16 x 8 pixels): map read between its points (straight lines), light laid over the picture:
  v + (232 - v) x light / 232 for red and green; nothing where the map is 0 or the picture is white.
Small picture against the JPG: 1 cell = 16.5 x 16.4 pixels of 5216 x 3472, first cell centre at (-24.3, -11.5) (measured on 21
reference shots, the same numbers as in the firmware's blemish code 0x62afc: 66 / 4, 82 / 5).
DNG files, other looks and pictures without a look: not a byte changes.

model_*() are bit exact with the code (tools/look800test.py).

    python3 tools/look800.py BASE.json OUT.json
"""
import base64
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
import filmlook as fl
import grainiso as gi
import look500 as l5
import looklat
import lookfix as lf
import thumbpair as tp
from bfasm import Asm
from infocells import RAsm, call_target
from pixopts import ROOT, built_image, put
from playjpg import bits

BASE = 0x20000
D62 = json.load(open(os.path.join(ROOT, 'tools', 'filmlooks62.json')))
VAL = 2                                                   # 负片's value
SAT = fl.LOOK_M + VAL - 1                                 # saturation byte of a shot with this look
ORDER = (0, 3, 5, 1, 4, 2)                                # values of the 仿色 list
LUTS_IN, LUTS_OUT = 'LUTS-t60', 'LUTS-t62'
W, H, N = 320, 214, 320 * 214
WHITE, K = 232, 283                                       # 65536 / 232
HW, HROWS = W + 8, H + 6                                  # halo field with a margin of 4 columns, 3 rows
FIELD, MARK = 207360, 207360 + 2 * HW * HROWS             # places in the preview buffer (410880 bytes)
FIRST = FIELD + 2 * (3 * HW + 4)
MAGIC = 0x48414c38
SLOT0, SLOTLEN = 0x181c700, 0x64500
assert MARK + 4 <= SLOTLEN
CX, CY = 65536 * 5216 * 2 // 33, 65536 * 5216 * 5 // 82   # cells per pixel x width, / 65536
U0, V0 = round((32.5 / 16.5 - .5) * 65536), round((19.7 / 16.4 - .5) * 65536)
STEP_NAME = '第 62 步：仿色新增 800T（带红晕），去掉负片，菜单按白天到晚上排；胶片颗粒减弱 15%'
NF = [54, 44, 37, 31, 24, 20, 17, 14]                     # grain: gi.FACT x 0.85, in 1/64
assert all(abs(n / 64 / (f / 16) - .85) < .04 for n, f in zip(NF, gi.FACT))
PLACE = l5.places()[VAL - 1]
MALLOC, PREVIEW, LASTLINES = 0xc5540, 0x372f4, 0x3d788
END_SITE = 0xafe54


# ------------------------------------------------------------------ tables
def halo_tables():
    h = D62['halo']; src = np.zeros(256, np.int64); src[h['src0']:] = h['src']; L = np.array(h['L']); k = [(dy, dx, w) for d, w in zip(h['d2'], h['w']) for dy in range(-3, 4) for dx in range(-3, 4) if dy * dy + dx * dx == d]
    assert len(k) == 45 and sum(w for _, _, w in k) <= 65536 and src.max() < 65536 and L.max() <= 232 and not L[0].any()
    return src, L, k


def halo_bytes():
    s, L, k = halo_tables()
    return s.astype('<u2').tobytes() + L.astype(np.uint8).tobytes() + b''.join(struct.pack('<hH', 2 * (dy * HW + dx), w) for dy, dx, w in k)


def halo_place(n): return n + 3 & ~3


def fix_bytes(now):
    t = bytearray(base64.b85decode(D62['fix'])); n = l5.SHARE; assert len(t) == lf.FIXLEN and len(now) == lf.FIXLEN
    t[:n] = now[:n]; t[-n:] = now[-n:]; return bytes(t)   # 208 bytes at each end belong to the neighbours (no colour reaches them)


def make_luts(src):
    d = bytearray(src); h1, h2 = struct.unpack_from('<II', src, 4); lk = D62['look']; t = np.array(lk['t'])
    assert len(t) == 2048 and (np.diff(t) >= 0).all() and t[-1] < 256
    tab = lambda i: src[h1 + 2048 * i:h1 + 2048 * (i + 1)]
    for fam, b in enumerate((bytes(lk['t']), fl.pull(lk['t'], *STOCK_TABS))):
        i = fl.LOOK_T + 2 * (VAL - 1) + fam; d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = looklat.curve(np.frombuffer(bytes(b), np.uint8)).tobytes()
    for cs, pair in enumerate((lk['m'], [fl.adobe(m) for m in lk['m']])):
        for m in pair:
            for r in m: assert all(abs(v) < 32768 for v in r) and sum(v for v in r if v > 0) < 32768
        struct.pack_into('<18h', d, h2 + 36 * (SAT + lf.NLOOK * cs), *[v for m in pair for r in m for v in r])
    d[PLACE:PLACE + lf.FIXLEN] = fix_bytes(bytes(d[PLACE:PLACE + lf.FIXLEN]))
    d += bytes(halo_place(len(d)) - len(d)) + halo_bytes()
    assert lf.ARCHIVE46 + len(d) - 551104 <= 0x400000, 'PROCESS archive would exceed the 4 MiB buffer'
    return bytes(d)


def _stock_tabs():
    s = open(os.path.join(ROOT, 'mods', 'm9-plus', lf.LUTS_IN), 'rb').read(); h1 = struct.unpack_from('<I', s, 4)[0]; return s[h1 + 4096:h1 + 6144], s[h1 + 2048 * 12:h1 + 2048 * 13]


STOCK_TABS = _stock_tabs()


def activate():
    """tools and tests that ask lookfix for the tables get the ones of this step"""
    if getattr(lf, '_step', 0) == 62: return
    lf._step = 62; l5.tables(); lf.LOOKS[VAL - 1].update(D62['look']); ms = fx.model_strength; fx.model_strength = lambda kind: tuple((v * NF[0]) >> 6 for v in ms(kind))      # grain up to ISO 320
    l5.activate(); f = lf.fix_table; mine = fix_bytes(f(VAL - 1)); lf.fix_table = lambda i: mine if i == VAL - 1 else f(i)


# ------------------------------------------------------------------ models
def lamp(raw): return np.asarray(raw).min(-1) >> 8      # (step 62, 63: wrong in the first column, see tools/halo.py)


def model_map(raw):
    """raw: the smallest of raw R, G, B (H x W, 8 bits) -> (red light, green light) per cell"""
    s, L, k = halo_tables(); v = s[np.asarray(raw)]; f = np.zeros((HROWS, HW), np.int64)
    for dy, dx, w in k: f[3 + dy:3 + dy + H, 4 + dx:4 + dx + W] += (v * w) >> 16
    assert f.max() < 65536; f = f[3:3 + H, 4:4 + W]; e = np.zeros_like(f); g = f.copy()
    for _ in range(12): m = g >= 32; g = np.where(m, g >> 1, g); e += m
    return L[16 * e + g]


def screen(v, l): return (np.maximum(WHITE - v, 0) * l * K + 32768) >> 16


def model_small(rgb, mp):
    o = np.asarray(rgb).astype(np.int64).copy()
    for c in (0, 1): o[..., c] += screen(o[..., c], mp[..., c])
    return o.astype(np.uint8)


def model_jpeg(Y, Cb, Cr, mp, width=None, y0=0):
    """4:2:2 planes u8, whole MCUs; y0 = first line"""
    Y, Cb, Cr = (p.astype(np.int64) for p in (Y, Cb, Cr)); h, w = Y.shape; width = width or w; du, dv = CX // width, CY // width
    u = du + U0 + du * 2 * np.arange(w // 2); v = (dv >> 1) + V0 + dv * (y0 + np.arange(h)); i, fu = u >> 16, (u >> 8 & 255)[None, :, None]; j, fv = v >> 16, (v >> 8 & 255)[:, None, None]
    lerp = lambda a, b, f: (256 * a + (b - a) * f) >> 8
    l = lerp(lerp(mp[j][:, i], mp[j][:, i + 1], fu), lerp(mp[j + 1][:, i], mp[j + 1][:, i + 1], fu), fv)
    two = np.stack([Y[:, ::2], Y[:, 1::2]], -1); l = np.where((two.sum(-1) >= 460)[..., None], 0, l)
    cb, cr = Cb - 128, Cr - 128; rc, gc = (359 * cr) >> 8, -((88 * cb + 183 * cr) >> 8)
    dr, dg = (screen(np.maximum(two + c[..., None], 0), l[..., k][..., None]) for k, c in ((0, rc), (1, gc)))
    two = np.minimum(two + ((77 * dr + 150 * dg + 128) >> 8), 255); sr, sg = dr.sum(-1), dg.sum(-1); on = l.any(-1)
    cb2 = np.clip(Cb + ((-43 * sr - 85 * sg + 256) >> 9), 0, 255); cr2 = np.clip(Cr + ((128 * sr - 107 * sg + 256) >> 9), 0, 255)
    return tuple(a.astype(np.uint8) for a in (two.reshape(h, w), np.where(on, cb2, Cb), np.where(on, cr2, Cr)))


# ------------------------------------------------------------------ code
V = dict(src=0, cnt=4, want=8, map=12, du=16, dv=20)
REGS = [(0xe250c, 0xe2664), (0xe1930, 0xe1a58), (0x59f74, 0x5a090), (0xa710c, 0xa7228), (0x368bc, 0x369bc), (0x697dc, 0x698dc), (0xb83f8, 0xb84fc)]      # tools/deadcode.py, no caller, no pointer


def ch_new(a, X):
    a.align(4); a.label('hs_v'); a.data(bytes(24))
    # in lt_mat, in the place of CALL lt_new (P3 = thumbproc); R0 and P1 as lt_new leaves them
    a.label('hs_new')
    a.link(0x18); a.call(X['lt_new']); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'P1')
    a.la('P2', 'hs_v'); a.li('R1', 0); a.st32('P2', V['cnt'], 'R1'); a.st32('P2', V['want'], 'R1'); a.cmp('R0', '==', 0); a.if_cc('nw_x')
    a.ld32('P0', 'P3', 0x4200); a.ldb('R0', 'P0', 0x137, signed=True); a.li('R1', SAT); a.cmp('R0', '==', 'R1'); a.if_cc('nw_x', neg=True)
    a.ld32('R0', 'P2', V['src']); a.cmp('R0', '==', 0); a.if_cc('nw_h', neg=True)
    a.li('R0', N); a.call(MALLOC); a.la('P2', 'hs_v'); a.st32('P2', V['src'], 'R0'); a.cmp('R0', '==', 0); a.if_cc('nw_x')
    a.label('nw_h'); a.li('R0', N); a.st32('P2', V['cnt'], 'R0'); a.st32('P2', V['want'], 'R0')
    a.label('nw_x'); a.ld32('R0', 'FP', -4); a.ld32('P1', 'FP', -8); a.unlink(); a.rts()

    # in lt_line, in the place of CALL lt_fix: P4 = raw R, G, B (u16; their high bytes are not overwritten yet); R0-R7, P2 free
    a.label('hs_px')
    a.la('P2', 'hs_v'); a.ld32('R0', 'P2', V['cnt']); a.cmp('R0', '==', 0); a.if_cc('px_x')
    a.ldb('R1', 'P4', 1); a.ldb('R2', 'P4', 3); a.min_('R1', 'R1', 'R2'); a.ldb('R2', 'P4', 5); a.min_('R1', 'R1', 'R2')
    a.ld32('R2', 'P2', V['src']); a.li('R3', N); a.add('R2', 'R2', 'R3'); a.sub('R2', 'R2', 'R0')
    a.add7('R0', -1); a.st32('P2', V['cnt'], 'R0'); a.mov('P2', 'R2'); a.stb('P2', 0, 'R1')
    a.label('px_x'); a.jump_l(X['lt_fix'])

    # R0 value 0..255, R1 light -> R2 = what is added, R0 = sum; R3 used
    a.label('hs_sc')
    a.li('R2', WHITE); a.sub('R2', 'R2', 'R0'); a.li('R3', 0); a.max_('R2', 'R2', 'R3'); a.mul('R2', 'R1'); a.li('R3', K); a.mul('R2', 'R3')
    a.li('R3', 32768); a.add('R2', 'R2', 'R3'); a.lsr('R2', 16); a.add('R0', 'R0', 'R2'); a.rts()


def ch_end(a, X):
    # in the place of CALL 0x3d788 (R0 = thumbproc): the two last lines, then the halo
    a.label('hs_end')
    a.push(4, 3); a.link(0x18); a.mov('P5', 'R0'); a.call(LASTLINES)
    a.la('P4', 'hs_v'); a.ld32('R0', 'P4', V['want']); a.cmp('R0', '==', 0); a.if_far('en_x')
    a.li('R0', 0); a.st32('P4', V['want'], 'R0'); a.ld32('R0', 'P4', V['cnt']); a.cmp('R0', '==', 0); a.if_far('en_x', neg=True)
    a.ld32('P0', 'P5', 0x4200); a.ld32('R0', 'P0', 0x35c); a.li('R1', SLOTLEN); a.mul('R0', 'R1'); a.li('R1', SLOT0); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0')
    a.call('hs_fl')
    a.li('P1', FIELD); a.ld32('P0', 'FP', -4); a.add('P0', 'P0', 'P1'); a.li('P1', (MARK - FIELD) // 4); a.li('R0', 0); a.loop('en_0', 'en_0', 0, 'P1')
    a.label('en_0'); a.sti('P0', 'R0', 4)
    a.li('P3', X['lt_tab']); a.ld32('P3', 'P3', 0); a.li('P1', X['halo'] - PLACE); a.add('P3', 'P3', 'P1')                    # tables
    # every lamp lights the cells around it
    a.ld32('P4', 'P4', V['src']); a.li('P1', FIRST); a.ld32('P5', 'FP', -4); a.add('P5', 'P5', 'P1'); a.li('R7', H)
    a.label('en_r'); a.li('R5', W)
    a.label('en_c')
    a.ldi('R0', 'P4', 1); a.mov('P1', 'R0'); a.idx('P1', 'P3', 'P1', 1); a.ldw('R4', 'P1', 0); a.cmp('R4', '==', 0); a.if_cc('en_n')
    a.li('P0', 1024); a.add('P0', 'P0', 'P3'); a.li('P2', 45); a.loop('en_k', 'en_ke', 0, 'P2')
    a.label('en_k')
    a.ldi('R1', 'P0', 2, signed=True); a.ldi('R2', 'P0', 2); a.mov('P1', 'R1'); a.add('P1', 'P1', 'P5'); a.mul('R2', 'R4'); a.lsr('R2', 16)
    a.ldw('R1', 'P1', 0); a.add('R1', 'R1', 'R2')
    a.label('en_ke'); a.stw('P1', 0, 'R1')
    a.label('en_n'); a.add7('P5', 2); a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('en_c', neg=True)
    a.add7('P5', 16); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('en_r', neg=True)
    a.jump_l('hs_lay')
    a.label('en_x'); a.unlink(); a.pop(4, 3); a.rts()

    # hs_fl(R0 = preview buffer): data cache lines of the small picture and the map back to memory and out of the cache
    a.label('hs_fl')
    a.mov('P0', 'R0'); a.li('P1', (MARK + 64) // 32); a.loop('fl_1', 'fl_1', 0, 'P1')
    a.label('fl_1'); a._emit(2, lambda pc: [0x0268], 'FLUSHINV[P0++];')
    a._emit(2, lambda pc: [0x0024], 'SSYNC;'); a.rts()


def ch_lay(a, X):
    # second part of hs_end: field -> light; light over the small picture
    a.label('hs_lay')
    a.ld32('P4', 'FP', -4); a.li('P1', FIRST); a.mov('P5', 'P4'); a.add('P5', 'P5', 'P1'); a.li('R7', H)
    a.label('ly_r'); a.li('R5', W)
    a.label('ly_c')
    a.ldw('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('ly_n'); a.li('R1', 0); a.li('R2', 32)
    a.label('ly_e'); a.cmp('R0', '<u', 'R2'); a.if_cc('ly_d'); a.lsr('R0', 1); a.add7('R1', 16); a.jump_s('ly_e')
    a.label('ly_d'); a.add('R0', 'R0', 'R1'); a.li('P1', 256); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P1'); a.idx('P0', 'P3', 'P0', 1); a.ldw('R4', 'P0', 0); a.stw('P5', 0, 'R4')
    a.cmp('R4', '==', 0); a.if_cc('ly_n')
    a.ldb('R0', 'P4', 0); a.zb('R1', 'R4'); a.call('hs_sc'); a.stb('P4', 0, 'R0')
    a.ldb('R0', 'P4', 1); a.mov('R1', 'R4'); a.lsr('R1', 8); a.call('hs_sc'); a.stb('P4', 1, 'R0')
    a.label('ly_n'); a.add7('P4', 3); a.add7('P5', 2); a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('ly_c', neg=True)
    a.add7('P5', 16); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('ly_r', neg=True)
    a.mov('P0', 'P4'); a.li('P1', -960); a.add('P0', 'P0', 'P1'); a.li('P1', 480); a.loop('ly_2', 'ly_2e', 0, 'P1')       # lines 214, 215 repeat line 213, as the stock does
    a.label('ly_2'); a.ldi('R0', 'P0', 4)
    a.label('ly_2e'); a.sti('P4', 'R0', 4)
    a.ld32('R0', 'FP', -4); a.mov('P0', 'R0'); a.li('P1', MARK); a.add('P0', 'P0', 'P1'); a.li('R1', MAGIC); a.st32('P0', 0, 'R1')
    a.call('hs_fl'); a.jump_l('en_x')


def ch_open(a, X):
    # end of cc_open, in the place of JUMP.L stock set-up: R0 encoder, R1 info, R2, stack arguments kept
    a.label('hs_open')
    a.push(4, 3); a.link(0x18); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2')
    a.la('P4', 'hs_v'); a.li('R0', 0); a.st32('P4', V['map'], 'R0'); a.mov('P5', 'R1')
    a.li('P0', X['cc_tab']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('op_x')
    a.ldb('R0', 'P5', 0x137 - 0x360, signed=True); a.li('R1', SAT); a.cmp('R0', '==', 'R1'); a.if_cc('op_x', neg=True)
    a.ld32('R7', 'P5', 4); a.cmp('R7', '<=', 0); a.if_cc('op_x')
    a.li('R0', -0x360); a.mov('R1', 'P5'); a.add('R0', 'R0', 'R1'); a.call(PREVIEW); a.cmp('R0', '==', 0); a.if_cc('op_x')
    a.li('R1', MARK); a.add('R1', 'R1', 'R0'); a.mov('P0', 'R1'); a.ld32('R1', 'P0', 0); a.li('R2', MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('op_x', neg=True)
    a.li('R1', FIRST); a.add('R0', 'R0', 'R1'); a.st32('P4', V['map'], 'R0')
    for k, v in ((CX, 'du'), (CY, 'dv')):
        a.li('R0', k); a.li('R1', -1); a.label('op_' + v); a.add7('R1', 1); a.sub('R0', 'R0', 'R7'); a.cmp('R0', '<', 0); a.if_cc('op_' + v, neg=True); a.st32('P4', V[v], 'R1')
    a.li('P0', X['fx_v']); a.ld32('R0', 'P0', fx.V['on']); a.li('R1', 4); a.or_('R0', 'R0', 'R1'); a.st32('P0', fx.V['on'], 'R0')      # fx_get counts the blocks
    a.label('op_x'); a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -12); a.unlink(); a.pop(4, 3); a.jump_l(fx.STOCK_SETUP)

    # hs_l1(R0, R1 = two map cells, R2 = 0..255) -> R0 = red | green << 16 between them; hs_l2: cells already spread; R3 used
    a.label('hs_l1')
    for r in ('R0', 'R1'): a.mov('R3', r); a.shl('R3', 8); a.or_(r, r, 'R3'); a.li('R3', 0x00ff00ff); a.and_(r, r, 'R3')
    a.label('hs_l2'); a.sub('R1', 'R1', 'R0'); a.mul('R1', 'R2'); a.shl('R0', 8); a.add('R0', 'R0', 'R1'); a.lsr('R0', 8); a.li('R3', 0x00ff00ff); a.and_('R0', 'R0', 'R3'); a.rts()


def ch_get(a, X):
    # in fx_get, in the place of CALL cc_get (R0 = encoder) -> R0 = 256 bytes: Y0[64] Y1[64] Cb[64] Cr[64]
    a.label('hs_get')
    a.link(0xc); a.call(X['cc_get']); a.unlink()
    a.la('P1', 'hs_v'); a.ld32('R1', 'P1', V['map']); a.cmp('R1', '==', 0); a.if_cc('gt_go', neg=True); a.rts()
    a.label('gt_go')
    a.push(4, 3); a.link(0x40); a.st32('FP', -4, 'R0'); a.mov('P4', 'P1'); a.li('P0', X['fx_v'])
    a.ld32('R4', 'P4', V['du']); a.ld32('R5', 'P0', fx.V['mx']); a.shl('R5', 4); a.mul('R5', 'R4'); a.add('R5', 'R5', 'R4'); a.li('R0', U0); a.add('R5', 'R5', 'R0'); a.st32('FP', -8, 'R5')
    a.ld32('R6', 'P4', V['dv']); a.ld32('R7', 'P0', fx.V['my']); a.shl('R7', 3); a.mul('R7', 'R6'); a.mov('R0', 'R6'); a.lsr('R0', 1); a.add('R7', 'R7', 'R0'); a.li('R0', V0); a.add('R7', 'R7', 'R0')
    # nothing in the cells under this block: done
    a.li('R0', 14); a.mul('R0', 'R4'); a.add('R0', 'R0', 'R5'); a.lsr('R0', 16); a.mov('R2', 'R5'); a.lsr('R2', 16); a.sub('R0', 'R0', 'R2'); a.add7('R0', 2); a.mov('P2', 'R0')
    a.li('R0', 7); a.mul('R0', 'R6'); a.add('R0', 'R0', 'R7'); a.lsr('R0', 16); a.mov('R3', 'R7'); a.lsr('R3', 16); a.sub('R0', 'R0', 'R3'); a.add7('R0', 2); a.mov('P5', 'R0')
    a.li('R0', 2 * HW); a.mul('R3', 'R0'); a.add('R3', 'R3', 'R1'); a.shl('R2', 1); a.add('R3', 'R3', 'R2'); a.li('R2', 0)
    a.loop('gt_t', 'gt_te', 0, 'P5')
    a.label('gt_t'); a.mov('P0', 'R3'); a.add('R3', 'R3', 'R0'); a.loop('gt_u', 'gt_ue', 1, 'P2')
    a.label('gt_u'); a.ldi('R1', 'P0', 2)
    a.label('gt_ue'); a.or_('R2', 'R2', 'R1')
    a.label('gt_te'); a.nop()
    a.cmp('R2', '==', 0); a.if_far('gt_x')
    a.li('R0', 0); a.st32('FP', -12, 'R0')                                              # pixel pair 0..63: line x 8 + pair
    a.label('gt_l')                                                                      # a line: R7 = its place in the map
    a.mov('R0', 'R7'); a.lsr('R0', 16); a.li('R1', 2 * HW); a.mul('R0', 'R1'); a.ld32('R1', 'P4', V['map']); a.add('R0', 'R0', 'R1'); a.st32('FP', -16, 'R0')
    a.mov('R0', 'R7'); a.lsr('R0', 8); a.zb('R0', 'R0'); a.st32('FP', -20, 'R0'); a.ld32('R5', 'FP', -8)
    a.label('gt_p'); a.call('hs_pair')
    a.ld32('R0', 'P4', V['du']); a.shl('R0', 1); a.add('R5', 'R5', 'R0')
    a.ld32('R0', 'FP', -12); a.add7('R0', 1); a.st32('FP', -12, 'R0'); a.li('R1', 7); a.and_('R1', 'R1', 'R0'); a.cmp('R1', '==', 0); a.if_cc('gt_p', neg=True)
    a.ld32('R1', 'P4', V['dv']); a.add('R7', 'R7', 'R1'); a.li('R1', 64); a.cmp('R0', '==', 'R1'); a.if_cc('gt_l', neg=True)
    a.label('gt_x'); a.ld32('R0', 'FP', -4); a.unlink(); a.pop(4, 3); a.rts()


def ch_pair(a, X):
    # hs_pair: one pair of pixels; frame of hs_get (no LINK here: FP is the caller's), R5 = place in the map (kept, like R7, P4)
    a.label('hs_pair')
    a._emit(2, lambda pc: [0x0167], '[--SP] = RETS;')
    a.ld32('R0', 'FP', -12); a.ld32('P5', 'FP', -4); a.mov('P3', 'R0'); a.add('P3', 'P3', 'P5')                                  # P3 + 128 / 192 = Cb / Cr
    a.li('R1', 0x38); a.and_('R1', 'R1', 'R0'); a.li('R2', 3); a.and_('R2', 'R2', 'R0'); a.shl('R2', 1); a.add('R1', 'R1', 'R2'); a.li('R2', 4); a.and_('R2', 'R2', 'R0'); a.shl('R2', 4); a.add('R1', 'R1', 'R2')
    a.mov('P0', 'R1'); a.add('P5', 'P5', 'P0')                                           # P5 = brightness
    a.ldb('R0', 'P5', 0); a.ldb('R1', 'P5', 1); a.add('R0', 'R0', 'R1'); a.li('R1', 460); a.cmp('R0', '<', 'R1'); a.if_far('pr_x', neg=True)
    a.mov('R0', 'R5'); a.lsr('R0', 16); a.shl('R0', 1); a.ld32('R1', 'FP', -16); a.add('R0', 'R0', 'R1'); a.mov('P2', 'R0'); a.mov('R2', 'R5'); a.lsr('R2', 8); a.zb('R2', 'R2')
    a.li('R0', 2 * HW); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P2')
    a.ldw('R0', 'P2', 0); a.ldw('R1', 'P2', 2); a.call('hs_l1'); a.mov('R4', 'R0')
    a.ldw('R0', 'P0', 0); a.ldw('R1', 'P0', 2); a.call('hs_l1'); a.mov('R1', 'R0'); a.mov('R0', 'R4'); a.ld32('R2', 'FP', -20); a.call('hs_l2')
    a.cmp('R0', '==', 0); a.if_far('pr_x'); a.st32('FP', -24, 'R0')                      # light
    a.jump_l('hs_lit')
    a.label('pr_x')
    a._emit(2, lambda pc: [0x0127], 'RETS = [SP++];'); a.rts()


def ch_lit(a, X):
    # rest of hs_pair: P3, P5 as there, light at FP - 24
    a.label('hs_lit')
    a.ldb('R4', 'P3', 128); a.ldb('R6', 'P3', 192); a.add7('R4', -64); a.add7('R4', -64); a.add7('R6', -64); a.add7('R6', -64)
    a.li('R0', 359); a.mul('R0', 'R6'); a.asr('R0', 8); a.st32('FP', -28, 'R0')
    a.li('R0', 88); a.mul('R0', 'R4'); a.li('R1', 183); a.mul('R1', 'R6'); a.add('R0', 'R0', 'R1'); a.asr('R0', 8); a.li('R1', 0); a.sub('R0', 'R1', 'R0'); a.st32('FP', -32, 'R0')
    a.li('R4', 0); a.li('R6', 0); a.li('P2', 2)                                          # sums of the red, green added
    a.label('pr_1')
    a.ldb('R0', 'P5', 0); a.ld32('R1', 'FP', -28); a.add('R0', 'R0', 'R1'); a.li('R1', 0); a.max_('R0', 'R0', 'R1'); a.ld32('R1', 'FP', -24); a.zb('R1', 'R1'); a.call('hs_sc'); a.add('R4', 'R4', 'R2'); a.st32('FP', -36, 'R2')
    a.ldb('R0', 'P5', 0); a.ld32('R1', 'FP', -32); a.add('R0', 'R0', 'R1'); a.li('R1', 0); a.max_('R0', 'R0', 'R1'); a.ld32('R1', 'FP', -24); a.lsr('R1', 16); a.call('hs_sc'); a.add('R6', 'R6', 'R2')
    a.li('R0', 150); a.mul('R2', 'R0'); a.ld32('R1', 'FP', -36); a.li('R0', 77); a.mul('R1', 'R0'); a.add('R1', 'R1', 'R2'); a.li('R0', 128); a.add('R1', 'R1', 'R0'); a.lsr('R1', 8)
    a.ldb('R0', 'P5', 0); a.add('R0', 'R0', 'R1'); a.li('R1', 255); a.min_('R0', 'R0', 'R1'); a.sti('P5', 'R0', 1)
    a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc('pr_1', neg=True)
    for off, kr, kg in ((128, -43, -85), (192, 128, -107)):
        a.li('R0', kr); a.mul('R0', 'R4'); a.li('R1', kg); a.mul('R1', 'R6'); a.add('R0', 'R0', 'R1'); a.li('R1', 256); a.add('R0', 'R0', 'R1'); a.asr('R0', 9)
        a.ldb('R1', 'P3', off); a.add('R0', 'R0', 'R1'); a.li('R1', 0); a.max_('R0', 'R0', 'R1'); a.li('R1', 255); a.min_('R0', 'R0', 'R1'); a.stb('P3', off, 'R0')
    a._emit(2, lambda pc: [0x0127], 'RETS = [SP++];'); a.rts()


CHUNKS = [(ch_lit, 0), (ch_get, 1), (ch_end, 2), (ch_open, 3), (ch_new, 4), (ch_lay, 5), (ch_pair, 6)]


def assemble(X):
    RAsm.G = {}; asms = []
    for c, r in CHUNKS:
        a = fx.FAsm(REGS[r][0]); c(a, X); a._layout(); RAsm.G.update(a.labels); asms.append((REGS[r], a, c.__name__[3:]))
    out = []
    for (lo, hi), a, nm in asms:
        code = a.assemble(); a.verify(); print(nm, len(code), 'of', hi - lo); out.append((lo, hi, code, nm, len(a.listing)))
    assert all(lo + len(c) <= hi for lo, hi, c, *_ in out)
    return out, dict(RAsm.G)


def names(img):
    """addresses of the code of steps 45-49 in the built image"""
    X = {}; lt_mat = call_target(img, tp.MAT)
    s49 = None
    for x in range(lt_mat, lt_mat + 0xa0, 2):                  # lt_mat: CALL lt_new in lf.REGS[2]
        if img[x + 1 - BASE] == 0xe3 and lf.REGS[2][0] <= call_target(img, x) < lf.REGS[2][1]: assert s49 is None; s49 = x
    X['s_new'], X['lt_new'] = s49, call_target(img, s49)
    hit = [x for x in range(*tp.REG, 2) if img[x + 1 - BASE] == 0xe3 and lf.REGS[0][0] <= call_target(img, x) < lf.REGS[0][1]]; assert len(hit) == 1; X['s_px'], X['lt_fix'] = hit[0], call_target(img, hit[0])
    from infocells import word
    g = word(img, fx.SLOT_GET) + 4; X['s_get'], X['cc_get'] = g, call_target(img, g); assert lf.REGS[1][0] <= X['cc_get'] < lf.REGS[1][1]; X['cc_tab'] = X['cc_get'] - 4
    la = lambda x: struct.unpack_from('<H', img, x + 2 - BASE)[0] | struct.unpack_from('<H', img, x + 6 - BASE)[0] << 16
    def after(pat, lo, hi): i = img.find(pat, lo - BASE, hi - BASE); assert i >= 0; return i + BASE
    X['fx_v'] = la(g + 8); X['lt_tab'] = la(X['lt_fix'])     # fx_get: LINK / CALL / UNLINK / P1 = fx_v; lt_fix: P2 = lt_tab
    hit = [x for x in range(lf.REGS[2][0], X['lt_new'], 2) if img[x + 1 - BASE] == 0xe2 and call_target(img, x) == fx.STOCK_SETUP]; assert len(hit) == 1; X['s_open'] = hit[0]
    assert la(X['cc_get'] + 12) == X['cc_tab'] and X['lt_tab'] == lf.REGS[3][0]; return X


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); d = os.path.dirname(os.path.abspath(out_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read(); luts = make_luts(src)
    open(os.path.join(d, LUTS_OUT), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    X = names(img); X['halo'] = halo_place(len(src)); out, G = assemble(X)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    for lo, hi, code, nm, _ in out:
        assert all(b <= lo or a >= hi for a, b in spans) and at(lo, hi - lo) == stock[lo - BASE:hi - BASE]
        for x in range(BASE, BASE + len(img) - 4, 2):
            if img[x + 1 - BASE] in (0xe2, 0xe3) and lo <= call_target(img, x) < hi and not lo <= x < hi: raise SystemExit(f'{x:#x} calls into {lo:#x}')
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(lo, len(code)).hex(), 'new': code.hex(), 'note': f'第 62 步：红晕 {nm}（{len(code)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})

    def site(x, fn, note, add=False):
        c = Asm(x); fn(c); nb = c.assemble(); c.verify(); old = at(x, len(nb))
        if add: m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 62 步：' + note})
        else: put(m, x, old, nb, '第 62 步：' + note)
    site(X['s_new'], lambda c: c.call(G['hs_new']), '小图开始：是 800T 就准备找亮灯')
    site(X['s_px'], lambda c: c.call(G['hs_px']), '小图逐像素：记下过曝程度')
    assert at(END_SITE, 4) == stock[END_SITE - BASE:END_SITE - BASE + 4] and call_target(img, END_SITE) == LASTLINES
    site(END_SITE, lambda c: c.call(G['hs_end']), '小图做完：算红晕图', add=True)
    site(X['s_open'], lambda c: c.jump_l(G['hs_open']), '开始编码 JPG：找这张照片的红晕图')
    site(X['s_get'], lambda c: c.call(G['hs_get']), '取下一块像素：先经过 hs_get（红晕）')
    # ---- menu: name, order; mean matrices
    old = b'Negative\0'; assert img.count(old) == 1; nm = img.find(old) + BASE; put(m, nm, old, b'800T\0'.ljust(len(old), b'\0'), '第 62 步：负片的位置换成 800T')
    B = lambda x: struct.unpack_from('<5I', img, x - BASE); hit = [x for x in range(BASE, BASE + len(img) - 140, 4) if [B(x + 20 * i)[1] for i in range(6)] == [0, 2, 3, 4, 5, 1] and B(x + 120) == (0,) * 5]
    assert len(hit) == 1 and B(hit[0] + 20)[0] == nm; hit = hit[0]; rows = {B(hit + 20 * i)[1]: at(hit + 20 * i, 20) for i in range(6)}; put(m, hit, at(hit, 120), b''.join(rows[v] for v in ORDER), '第 62 步：仿色顺序')
    pk = lambda p: struct.pack('<9h', *[(x + y) // 2 for ra, rb in zip(*p) for x, y in zip(ra, rb)]); om, nw = lf.LOOKS[VAL - 1]['m'], D62['look']['m']
    a10 = img.index(b''.join(pk(p) for p in lf.matrices())) + BASE                    # lk_mats10 of step 49 (the older table of step 45 is not read any more)
    for i, p, q in ((VAL - 1, om, nw), (VAL - 1 + lf.NLOOK, [fl.adobe(v) for v in om], [fl.adobe(v) for v in nw])): put(m, a10 + 18 * i, pk(p), pk(q), '第 62 步：小图平均矩阵')
    # ---- grain: factors in 1/64 (tools/grainiso.py gi_tiles)
    s = img.find(bytes(gi.FACT), gi.REG[0] - BASE, gi.REG[1] - BASE); assert s > 0; put(m, s + BASE, bytes(gi.FACT), bytes(NF), '第 62 步：颗粒强度 × 0.85（单位 1/64）')
    old = bits(lambda c: (c.ldw('R0', 'P0', 0), c.mul('R0', 'R2'), c.lsr('R0', 4))); s = img.find(old, gi.REG[0] - BASE, gi.REG[1] - BASE); assert s > 0
    put(m, s + BASE, old, bits(lambda c: (c.ldw('R0', 'P0', 0), c.mul('R0', 'R2'), c.lsr('R0', 6))), '第 62 步：颗粒强度单位 1/64')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(sum(o[4] for o in out), 'instructions verified;', {k: hex(v) for k, v in X.items()}, 'LUTS', len(src), '->', len(luts), 'archive left', 0x400000 - lf.ARCHIVE46 - len(luts) + 551104)
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
