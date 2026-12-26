#!/usr/bin/env python3
"""Step 104 (the owner, 2026-12-22: 「123 做了」, item 3 of the audit at the end of step 101): 动态范围优化「增强」 lifts the
shadows by region, not with one curve for the whole picture.

One curve that lifts the shadows flattens them (they turn grey, colours fade). Now 增强 on shots with a JPG uses the weakest
标准 table (code 20) in the image chip, and the BF547 lifts dark regions afterwards. 标准, 关闭, film looks and DNG-only shots
are not touched; DNG files never are.

Map (from the small picture, 320 x 216 R G B, as soon as it is complete):
    E(Y) = brightness of a display value in 1/64 EV; mean of 4 x 4 pixels -> 80 x 54 cells m
    guided filter: M, S = blur(m), blur(m m / 16);  a = var / (var + 0.6 EV^2);  b = M (1 - a);  both blurred again
    base = a E + b follows large edges (no halos) and ignores small detail (detail keeps its contrast)
    kept per cell: A = k a (Q12), C = k (P - b) (EV, Q12);  P = where stock shows level 110;  k = (22 + 10 level) / 256
Lift: e = max(C - A E(Y), 0) in EV = k (P - base); in display values a factor s = 2 ^ (gamma(Y) e), at most 2, for the
brightness and for both colour differences: colours keep their saturation, black stays black.
JPG: where the encoder takes its next 16 x 8 pixels (fx_get, step 45), map read every 8 x 4 pixels, one factor per 4 x 2.
The small picture gets the same per pixel, so playback and the JPG match.
Level (0..4) = step 103's rule. Strength chosen on the 9 public photos: the dark areas get 1.2-1.6 x the lift 增强 had, with nearly
the saturation of 关闭 (the old 增强 lost about 10 %) and more detail.

Code (all in the BF547; the BF561 is not changed):
- lv_kd   tt_cap (step 44) asks kd for the tone table: 增强 with a JPG -> table 20, note record and k
- lv_end  small picture complete (in the place of CALL hs_end, step 62; calls it first): map, small picture
- lv_open before every main JPEG (in the place of JUMP.L hs_open): finds the map behind this shot's small picture by its mark
- lv_get  every 16 x 8 pixels (in the place of CALL hs_get; calls it first)
The map lies where the halo of 800T has its map (that look and 动态范围优化 exclude each other): this shot's own preview buffer,
behind the small picture; every new small picture overwrites the mark with raw data. Tables: 1024 bytes at the end of LUTS.

model_*() are bit exact with the code (tools/local104test.py).

    python3 tools/local104.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
import filmlook as fl
import halo
import look800 as l8
import lookfix as lf
import tone82
from bfasm import Asm, regnum
from freespace import free
from infocells import RAsm, call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
W, H, CW, CH = 320, 216, 80, 54
CODE = 20                                                  # tone table of the picture under the lift
EPS = 154                                                  # 0.6 EV^2 in units of (1/64 EV)^2 / 16 (the square of a cell must fit 16 bits)
AF = 138                                                   # blur factor / 256: 4 passes = sigma 2.5 cells = 10 small pixels
K0, K1 = 22, 10                                            # strength / 256 = K0 + K1 level
MAGIC = 0x4c494654
MAP, LS = l8.FIELD, 4 * (CW + 1)                           # map in the preview buffer: 55 lines of 81 cells (last line and column repeated), s16 A, s16 C
MARK = MAP + LS * (CH + 1)
LUTS_IN, LUTS_OUT = 'LUTS-t82', 'LUTS-t104'
KD_SITE = 0x611da                                          # tt_cap: CALL kd
UDIV = 0xb4a4c
STEP_NAME = '第 104 步：动态范围优化「增强」按区域提亮暗部（颜色不变灰，黑色和细节保住；只对 JPG）'


# ------------------------------------------------------------------ tables
def tone(i, luts=LUTS_IN):
    d = open(os.path.join(ROOT, 'mods', 'm9-plus', luts), 'rb').read(); h = struct.unpack_from('<I', d, 4)[0]
    return np.frombuffer(d, np.uint8, 2048, h + 2048 * i)


_T = None


def tables():
    """-> E (1/64 EV of a display value under table 20), GAM (gamma there, / 64), P (1/64 EV), G (2 ^ (i / 256), Q14)"""
    global _T
    if _T is None:
        T = tone(CODE).astype(float); v = np.arange(256.); first, last = np.searchsorted(T, v), np.searchsorted(T, v, 'right') - 1
        ok = (last >= first) & (v > T[0]) & (v < T[-1]); X = np.interp(v, np.concatenate([[0], v[ok], [255]]), np.concatenate([[.5], ((first + last) / 2)[ok], [2047]]))
        e = np.log2(np.maximum.accumulate(np.maximum(X, .5))) + 1; E = np.rint(64 * e).astype(np.int64)                 # + 1: never negative
        u = np.arange(0, 12, .125); lv = np.log2(np.maximum(np.interp(u, e + np.arange(256) * 1e-9, v), .5)); g = np.gradient(np.convolve(np.pad(lv, 4, 'edge'), np.ones(9) / 9, 'valid'), .125)
        GAM = np.clip(np.rint(64 * np.interp(e, u, g)), 0, 63).astype(np.int64); G = np.minimum(np.rint(16384 * 2 ** (np.arange(256) / 256)), 32767).astype(np.int64)
        assert E.max() < 1024 and (np.diff(E) >= 0).all(); _T = E, GAM, round(64 * (np.log2(np.searchsorted(tone(2), 110)) + 1)), G
    return _T


def table_bytes(): E, GAM, _, G = tables(); return (E << 6 | GAM).astype('<u2').tobytes() + G.astype('<u2').tobytes()


def make_luts(src):
    assert len(src) % 4 in (0, 1, 2, 3); d = src + bytes(-len(src) % 4) + table_bytes()
    assert lf.ARCHIVE46 + len(d) - 551104 <= 0x400000, 'PROCESS archive would exceed the 4 MiB buffer'; return d


# ------------------------------------------------------------------ models
def blur(f):
    """step 64's recursive blur (hs_iir), along the lines, then the columns"""
    for ax in (1, 0):
        f = np.moveaxis(f, ax, 0).copy()
        for d in (1, -1, 1, -1):
            g = f[::d]; y = g[0] << 6
            for i in range(len(g)): y = y + (((g[i] << 6) - y) * AF >> 8); g[i] = y >> 6
        f = np.moveaxis(f, 0, ax)
    return f


def luma(rgb): return (np.asarray(rgb).astype(np.int64) @ np.array([77, 150, 29])) >> 8


def model_map(rgb, k):
    """small picture (216 x 320 x 3), strength k -> 55 x 81 x 2 (A, C)"""
    E, _, P, _ = tables(); m = E[luma(rgb)].reshape(CH, 4, CW, 4).sum((1, 3)) >> 4
    M, S = blur(m), blur(m * m >> 4); var = np.maximum(S - (M * M >> 4), 0); a = (var << 8) // (var + EPS); b = M * (256 - a) >> 8
    a, b = blur(a), blur(b); r = np.stack([a * k >> 4, (P - b) * k >> 2], -1); assert abs(r).max() < 32768; return np.pad(r, ((0, 1), (0, 1), (0, 0)), 'edge')


def fmul(a, b):
    """R.H * R.H: round(a b 2 / 65536), halves to even"""
    p = np.asarray(a, np.int64) * np.asarray(b, np.int64) * 2; q = (p + 0x8000) >> 16; return np.where((p & 0xffff) == 0x8000, q & ~1, q)


def places(p):
    """1/65536 small pixels -> cell, fraction (Q15, steps of 1/256)"""
    p = np.maximum(p - 98304, 0) >> 2; return p >> 16, (p >> 8 & 255) << 7


def read_map(mp, v, u):
    (j, fv), (i, fu) = places(v), places(u); L = lambda a, b, t: a + fmul(b - a, t); fu, fv = fu[None, :, None], fv[:, None, None]
    return L(L(mp[j][:, i], mp[j][:, i + 1], fu), L(mp[j + 1][:, i], mp[j + 1][:, i + 1], fu), fv)


def factor(Y, ac):
    E, GAM, _, G = tables(); e = np.maximum((ac[..., 1] << 16) + ac[..., 0] - (ac[..., 0] * E[Y] << 10) >> 16, 0); return G[np.minimum(e * GAM[Y] >> 10, 255)]


def model_small(rgb, mp):
    rgb = np.asarray(rgb).astype(np.int64); s = factor(luma(rgb), read_map(mp, 65536 * np.arange(H), 65536 * np.arange(W)))
    return np.minimum(rgb * s[..., None] + 8192 >> 14, 255).astype(np.uint8)


def steps(width): return l8.CX // width, l8.CY // width


def chroma106(p, c):
    """from step 106 on (tools/chroma106.py): scaled around 127.5, the middle of the chip's own (rounded down) grey"""
    return (fmul(p << 7, c) + 8192 - fmul(16321, c)) >> 6


def model_jpeg(Y, Cb, Cr, mp, width=None, y0=0, mid=False):
    """4:2:2 planes u8, whole MCUs (16 x 8); y0 = first line; mid: with step 106"""
    Y, Cb, Cr = (p.astype(np.int64) for p in (Y, Cb, Cr)); h, w = Y.shape; du, dv = steps(width or w)
    ac = read_map(mp, l8.V0 + 2 * dv + 4 * dv * (np.arange(h // 4) + y0 // 4), l8.U0 + 4 * du + 8 * du * np.arange(w // 8)).repeat(2, 0).repeat(2, 1)
    s = factor((Y.reshape(h // 2, 2, w // 4, 4).sum((1, 3)) + 4) >> 3, ac).repeat(2, 0)
    return (np.minimum(fmul(2 * Y, s.repeat(4, 1)), 255).astype(np.uint8),) + tuple(np.clip(chroma106(p, c) if mid else fmul(2 * p, c) + 128 - fmul(256, c), 0, 255).astype(np.uint8) for p, c in ((Cb, s.repeat(2, 1)), (Cr, s.repeat(2, 1))))


def strength(level): return K0 + K1 * level


# ------------------------------------------------------------------ code
V = dict(rec=0, k=4, map=8, du=12, dv=16, tab=20)
SAVE, LOAD = (lambda a: a._emit(2, lambda pc: [0x0167], '[--SP] = RETS;')), (lambda a: a._emit(2, lambda pc: [0x0127], 'RETS = [SP++];'))


class LAsm(lf.LAsm):
    def mfu(self, d, a, b): self._d32(0xc288, 0x2000 | regnum(d)[1] << 6 | regnum(a)[1] << 3 | regnum(b)[1], f'{d} = {a}.L * {b}.L (FU);')      # d = R0, R2, R4, R6
    def vsub(self, d, a, b): self._d32(0xc400, 0xc000 | self._r3(d, a, b), f'{d} = {a} -|- {b};')


def ch_kd(a, X):
    a.align(4); a.label('lv_v'); a.data(bytes(24))
    # in tt_cap, in the place of CALL kd: P1 = histogram, R7 = 0, P4 = record -> R3 = tone table code. R0-R2, P0, P2 free there
    a.label('lv_kd')
    a.link(0xc); a.call(tone82.KD); a.unlink()
    a.la('P0', 'lv_v'); a.st32('P0', V['rec'], 'R7'); a.li('R1', 40); a.cmp('R3', '<', 'R1'); a.if_cc('kd_r')                      # 标准
    a.ld32('R0', 'P4', 0xc); a.cmp('R0', '==', 0); a.if_cc('kd_r')                                                                # no JPG
    a.ldb('R0', 'P4', 0x136, signed=True); a.li('R1', 20); a.cmp('R0', '<', 'R1'); a.if_cc('kd_r')
    a.add7('R3', -40); a.li('R0', K1); a.mul('R0', 'R3'); a.add7('R0', K0); a.st32('P0', V['k'], 'R0'); a.mov('R0', 'P4'); a.st32('P0', V['rec'], 'R0'); a.li('R3', CODE)
    a.label('kd_r'); a.rts()


def ch_tab(a, X):
    # lv_tab() -> R0 = our tables in LUTS or 0 (as cc_open, step 49)
    a.label('lv_tab')
    a.link(0x10); a.li('P0', lf.OBJ_PTR); a.ld32('R0', 'P0', 0); a.li('R1', 0); a.li('R2', 0); a.st32('SP', 0xc, 'R1'); a.call(fl.GET); a.unlink()
    a.cmp('R0', '==', 0); a.if_cc('tb_r'); a.li('R1', X['place'] - X['h1']); a.add('R0', 'R0', 'R1')
    a.label('tb_r'); a.rts()

    # lv_bl: both fields of the map blurred along the lines and the columns; FP - 4 = preview buffer
    a.label('lv_bl')
    SAVE(a); a.li('R0', MAP); a.call('lv_b1'); a.li('R0', MAP + 2); a.call('lv_b1'); LOAD(a); a.rts()
    a.label('lv_b1')
    SAVE(a); a.ld32('R1', 'FP', -4); a.add('R0', 'R0', 'R1'); a.st32('FP', -8, 'R0'); a.mov('P5', 'R0')
    a.li('R6', 4); a.li('P3', CW); a.li('R7', LS); a.li('P4', CH); a.li('R5', AF); a.call(X['hs_iir'])
    a.ld32('P5', 'FP', -8); a.li('R6', LS); a.li('P3', CH); a.li('R7', 4); a.li('P4', CW); a.li('R5', AF); a.call(X['hs_iir'])
    LOAD(a); a.rts()


def ch_end(a, X):
    # in the place of CALL hs_end (R0 = thumbproc): the small picture is complete. FP - 4 preview buffer, FP - 12 tables, FP - 16 k
    a.label('lv_end')
    a.push(4, 3); a.link(0x20); a.mov('P5', 'R0'); a.call(X['hs_end'])
    a.la('P4', 'lv_v'); a.ld32('R0', 'P4', V['rec']); a.li('R1', 0); a.st32('P4', V['rec'], 'R1'); a.ld32('R1', 'P5', 0x4200); a.cmp('R0', '==', 'R1'); a.if_cc('le_x', neg=True)
    a.mov('P0', 'R1'); a.ldb('R0', 'P0', 0x136, signed=True); a.li('R1', CODE); a.cmp('R0', '==', 'R1'); a.if_cc('le_x', neg=True)
    a.ld32('R0', 'P0', 0x35c); a.li('R1', l8.SLOTLEN); a.mul('R0', 'R1'); a.li('R1', l8.SLOT0); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0'); a.call(X['hs_fl'])
    a.call('lv_tab'); a.st32('FP', -12, 'R0'); a.cmp('R0', '==', 0); a.if_cc('le_x'); a.ld32('R0', 'P4', V['k']); a.st32('FP', -16, 'R0')
    a.jump_l('lv_m1')
    a.label('le_x'); a.unlink(); a.pop(4, 3); a.rts()


def ch_m1(a, X):
    # cells: mean brightness of 4 x 4 pixels, its square / 16
    a.label('lv_m1')
    a.ld32('P4', 'FP', -4); a.ld32('P3', 'FP', -12); a.li('P1', MAP); a.add('P5', 'P4', 'P1'); a.li('R7', CH); a.li('P2', 4)
    a.label('m1_r'); a.li('R6', CW)
    a.label('m1_c'); a.li('R5', 0); a.mov('P1', 'P4'); a.li('R4', 4)
    a.label('m1_l'); a.loop('m1_p', 'm1_e', 0, 'P2')
    a.label('m1_p')
    a.ldi('R0', 'P1', 1); a.li('R1', 77); a.mul('R0', 'R1'); a.ldi('R1', 'P1', 1); a.li('R2', 150); a.mul('R1', 'R2'); a.add('R0', 'R0', 'R1'); a.ldi('R1', 'P1', 1); a.li('R2', 29); a.mul('R1', 'R2'); a.add('R0', 'R0', 'R1'); a.lsr('R0', 8)
    a.mov('P0', 'R0'); a.idx('P0', 'P3', 'P0', 1); a.ldw('R0', 'P0', 0); a.lsr('R0', 6)
    a.label('m1_e'); a.add('R5', 'R5', 'R0')
    a.mov('R0', 'P1'); a.li('R1', 3 * W - 12); a.add('R0', 'R0', 'R1'); a.mov('P1', 'R0'); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('m1_l', neg=True)
    a.lsr('R5', 4); a.sti('P5', 'R5', 2); a.mul('R5', 'R5'); a.lsr('R5', 4); a.sti('P5', 'R5', 2)
    a.add7('P4', 12); a.add7('R6', -1); a.cmp('R6', '==', 0); a.if_cc('m1_c', neg=True)
    a.mov('R0', 'P4'); a.li('R1', 9 * W); a.add('R0', 'R0', 'R1'); a.mov('P4', 'R0'); a.add7('P5', LS - 4 * CW); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('m1_r', neg=True)
    a.jump_l('lv_m2')


def ch_m2(a, X):
    # M, S -> a, b
    a.label('lv_m2')
    a.call('lv_bl')
    a.ld32('P4', 'FP', -4); a.li('P1', MAP); a.add('P5', 'P4', 'P1'); a.li('R7', CH)
    a.label('m2_r'); a.li('R6', CW)
    a.label('m2_c')
    a.ldw('R4', 'P5', 0); a.mov('R0', 'R4'); a.mul('R0', 'R4'); a.lsr('R0', 4); a.ldw('R1', 'P5', 2); a.sub('R0', 'R1', 'R0'); a.li('R1', 0); a.max_('R0', 'R0', 'R1')
    a.li('R1', EPS); a.add('R1', 'R1', 'R0'); a.shl('R0', 8); a.call(UDIV)
    a.sti('P5', 'R0', 2); a.li('R1', 256); a.sub('R1', 'R1', 'R0'); a.mul('R4', 'R1'); a.lsr('R4', 8); a.sti('P5', 'R4', 2)
    a.add7('R6', -1); a.cmp('R6', '==', 0); a.if_cc('m2_c', neg=True)
    a.add7('P5', LS - 4 * CW); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('m2_r', neg=True)
    a.call('lv_bl'); a.jump_l('lv_m3')


def ch_m3(a, X):
    # a, b -> A, C; last column and line repeated; mark
    a.label('lv_m3')
    a.ld32('P4', 'FP', -4); a.li('P1', MAP); a.add('P5', 'P4', 'P1'); a.ld32('R6', 'FP', -16); a.li('R5', X['P']); a.li('R7', CH); a.li('P2', CW)
    a.label('m3_r'); a.loop('m3_c', 'm3_e', 0, 'P2')
    a.label('m3_c')
    a.ldw('R0', 'P5', 0); a.mul('R0', 'R6'); a.lsr('R0', 4); a.ldw('R1', 'P5', 2); a.sub('R1', 'R5', 'R1'); a.mul('R1', 'R6'); a.asr('R1', 2); a.shl('R1', 16); a.or_('R0', 'R0', 'R1')
    a.label('m3_e'); a.sti('P5', 'R0', 4)
    a.sti('P5', 'R0', 4); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('m3_r', neg=True)
    a.mov('R0', 'P5'); a.li('R1', LS); a.sub('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.li('P2', CW + 1); a.loop('m3_d', 'm3_f', 0, 'P2')
    a.label('m3_d'); a.ldi('R0', 'P0', 4)
    a.label('m3_f'); a.sti('P5', 'R0', 4)
    a.li('R0', MAGIC); a.st32('P5', 0, 'R0')
    a.jump_l('lv_sm')


def ch_sm(a, X):
    # the small picture itself: P4 = pixel, R7 = line (Q15 fraction pair in FP - 24), R5 = 64 x - 96 (cells, / 256), FP - 20 = map line
    a.label('lv_sm')
    a.li('R7', 0); a.ld32('P3', 'FP', -12)
    a.label('sm_r')
    a.mov('R0', 'R7'); a.shl('R0', 6); a.li('R1', 96); a.sub('R0', 'R0', 'R1'); a.li('R1', 0); a.max_('R0', 'R0', 'R1'); a.zb('R1', 'R0'); a.call('lv_fr'); a.st32('FP', -24, 'R1')
    a.lsr('R0', 8); a.li('R1', LS); a.mul('R0', 'R1'); a.ld32('R1', 'FP', -4); a.add('R0', 'R0', 'R1'); a.li('R1', MAP); a.add('R0', 'R0', 'R1'); a.st32('FP', -20, 'R0')
    a.li('R5', -96)
    a.label('sm_c')
    a.li('R1', 0); a.max_('R0', 'R5', 'R1'); a.zb('R1', 'R0'); a.call('lv_fr'); a.lsr('R0', 8); a.shl('R0', 2); a.ld32('R2', 'FP', -20); a.add('R0', 'R0', 'R2'); a.mov('P0', 'R0'); a.ld32('R4', 'FP', -24); a.call('lv_lp')
    a.jump_l('lv_px')
    a.label('sm_n')
    a.add7('P4', 3); a.add7('R5', 63); a.add7('R5', 1); a.li('R0', 64 * W - 96); a.cmp('R5', '==', 'R0'); a.if_cc('sm_c', neg=True)
    a.add7('R7', 1); a.li('R0', H); a.cmp('R7', '==', 'R0'); a.if_cc('sm_r', neg=True)
    a.ld32('R0', 'FP', -4); a.call(X['hs_fl']); a.jump_l('le_x')


def ch_lp(a, X):
    # lv_fr: R1 = fraction 0..255 -> Q15 in both halves
    a.label('lv_fr'); a.shl('R1', 7); a.mov('R2', 'R1'); a.shl('R2', 16); a.or_('R1', 'R1', 'R2'); a.rts()

    # lv_lp: P0 = map cell, R1 / R4 = fractions right / down -> R0 = C << 16 | A between the four cells; R2, R3 used
    a.label('lv_lp')
    a.ld32('R0', 'P0', 0); a.ld32('R2', 'P0', 4); a.vsub('R2', 'R2', 'R0'); a.vmul('R2', 'R2', 'R1'); a.vadd('R0', 'R0', 'R2')
    a.li('P1', LS); a.add('P0', 'P0', 'P1')
    a.ld32('R2', 'P0', 0); a.ld32('R3', 'P0', 4); a.vsub('R3', 'R3', 'R2'); a.vmul('R3', 'R3', 'R1'); a.vadd('R2', 'R2', 'R3')
    a.vsub('R2', 'R2', 'R0'); a.vmul('R2', 'R2', 'R4'); a.vadd('R0', 'R0', 'R2'); a.rts()

    # lv_fa: R0 = C << 16 | A, R1 = brightness, P3 = tables -> CC = 1: no lift; else R0 = factor (Q14); R1-R3, P0 used
    a.label('lv_fa')
    a.mov('P0', 'R1'); a.idx('P0', 'P3', 'P0', 1); a.ldw('R1', 'P0', 0); a.li('R3', 63); a.and_('R3', 'R3', 'R1'); a.lsr('R1', 6)
    a.mfu('R2', 'R0', 'R1'); a.shl('R2', 10); a.sub('R0', 'R0', 'R2'); a.asr('R0', 16); a.cmp('R0', '<=', 0); a.if_cc('fa_r')
    a.mul('R0', 'R3'); a.lsr('R0', 10); a.li('R1', 255); a.min_('R0', 'R0', 'R1'); a.li('R1', 256); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.idx('P0', 'P3', 'P0', 1); a.ldw('R0', 'P0', 0); a.cmp('R0', '==', 0)
    a.label('fa_r'); a.rts()


def ch_px(a, X):
    # one pixel of the small picture: R0 = map, P4 = R G B (kept), P3 = tables
    a.label('lv_px')
    a.ldb('R1', 'P4', 0); a.li('R2', 77); a.mul('R1', 'R2'); a.ldb('R2', 'P4', 1); a.li('R3', 150); a.mul('R2', 'R3'); a.add('R1', 'R1', 'R2'); a.ldb('R2', 'P4', 2); a.li('R3', 29); a.mul('R2', 'R3'); a.add('R1', 'R1', 'R2'); a.lsr('R1', 8)
    a.call('lv_fa'); a.if_cc('px_n')
    a.li('R3', 8192); a.li('R2', 255)
    for i in range(3): a.ldb('R1', 'P4', i); a.mul('R1', 'R0'); a.add('R1', 'R1', 'R3'); a.lsr('R1', 14); a.min_('R1', 'R1', 'R2'); a.stb('P4', i, 'R1')
    a.label('px_n'); a.jump_l('sm_n')


def ch_open(a, X):
    # end of cc_open, in the place of JUMP.L hs_open: R0 encoder, R1 info, R2, stack arguments kept
    a.label('lv_open')
    a.push(4, 3); a.link(0x1c); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2')
    a.la('P4', 'lv_v'); a.li('R0', 0); a.st32('P4', V['map'], 'R0'); a.mov('P5', 'R1')
    a.ldb('R0', 'P5', 0x136 - 0x360, signed=True); a.li('R1', CODE); a.cmp('R0', '==', 'R1'); a.if_cc('lo_x', neg=True)
    a.li('R0', -0x360); a.mov('R1', 'P5'); a.add('R0', 'R0', 'R1'); a.call(l8.PREVIEW); a.cmp('R0', '==', 0); a.if_cc('lo_x'); a.mov('R6', 'R0')
    a.li('R1', MARK); a.add('R1', 'R1', 'R0'); a.mov('P0', 'R1'); a.ld32('R1', 'P0', 0); a.li('R2', MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('lo_x', neg=True)
    a.jump_l('lv_op2')
    a.label('lo_x'); a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -12); a.unlink(); a.pop(4, 3); a.jump_l(X['hs_open'])


def ch_op2(a, X):
    a.label('lv_op2')
    a.ld32('R7', 'P5', 4); a.cmp('R7', '<=', 0); a.if_cc('o2_x')
    a.call('lv_tab'); a.cmp('R0', '==', 0); a.if_cc('o2_x'); a.st32('P4', V['tab'], 'R0')
    for k, v in ((l8.CX, 'du'), (l8.CY, 'dv')): a.li('R0', k); a.mov('R1', 'R7'); a.call(UDIV); a.st32('P4', V[v], 'R0')
    a.li('R0', MAP); a.add('R0', 'R0', 'R6'); a.st32('P4', V['map'], 'R0')
    a.li('P0', X['fx_v']); a.ld32('R0', 'P0', fx.V['on']); a.li('R1', 4); a.or_('R0', 'R0', 'R1'); a.st32('P0', fx.V['on'], 'R0')      # fx_get counts the blocks
    a.label('o2_x'); a.jump_l('lo_x')


def ch_get(a, X):
    # in fx_get, in the place of CALL hs_get (R0 = encoder) -> R0 = 256 bytes: Y0[64] Y1[64] Cb[64] Cr[64]
    # FP - 4 pixels, - 8 place right, - 12 place down (1/65536 small pixels), - 16 tile 0..3
    a.label('lv_get')
    a.link(0xc); a.call(X['hs_get']); a.unlink()
    a.la('P1', 'lv_v'); a.ld32('R1', 'P1', V['map']); a.cmp('R1', '==', 0); a.if_cc('lg_go', neg=True); a.rts()
    a.label('lg_go')
    a.push(4, 3); a.link(0x24); a.st32('FP', -4, 'R0'); a.mov('P4', 'P1'); a.li('P0', X['fx_v']); a.ld32('P3', 'P4', V['tab']); a.li('R7', 0x00ff00ff)
    a.ld32('R1', 'P4', V['du']); a.ld32('R0', 'P0', fx.V['mx']); a.shl('R0', 2); a.add7('R0', 1); a.mul('R0', 'R1'); a.shl('R0', 2); a.li('R2', l8.U0 - 98304); a.add('R0', 'R0', 'R2'); a.st32('FP', -8, 'R0')      # (16 mx + 4) du
    a.ld32('R1', 'P4', V['dv']); a.ld32('R0', 'P0', fx.V['my']); a.shl('R0', 2); a.add7('R0', 1); a.mul('R0', 'R1'); a.shl('R0', 1); a.li('R2', l8.V0 - 98304); a.add('R0', 'R0', 'R2'); a.st32('FP', -12, 'R0')     # (8 my + 2) dv
    a.li('R0', 0); a.st32('FP', -16, 'R0'); a.jump_l('lv_ti')


def ch_ti(a, X):
    # one 8 x 4 tile (R7 = 0x00ff00ff, P3 = tables): its place in the map -> R6 = C << 16 | A
    a.label('lv_ti')
    a.li('R5', 0); a.ld32('R6', 'FP', -16); a.btst('R6', 1); a.ld32('R0', 'FP', -12); a.if_cc('ti_1', neg=True); a.ld32('R1', 'P4', V['dv']); a.shl('R1', 2); a.add('R0', 'R0', 'R1')
    a.label('ti_1'); a.max_('R0', 'R0', 'R5'); a.lsr('R0', 10); a.zb('R1', 'R0'); a.call('lv_fr'); a.mov('R4', 'R1'); a.lsr('R0', 8); a.li('R1', LS); a.mul('R0', 'R1'); a.ld32('R1', 'P4', V['map']); a.add('R3', 'R0', 'R1')
    a.btst('R6', 0); a.ld32('R0', 'FP', -8); a.if_cc('ti_2', neg=True); a.ld32('R1', 'P4', V['du']); a.shl('R1', 3); a.add('R0', 'R0', 'R1')
    a.label('ti_2'); a.max_('R0', 'R0', 'R5'); a.lsr('R0', 10); a.zb('R1', 'R0'); a.call('lv_fr'); a.lsr('R0', 8); a.shl('R0', 2); a.add('R0', 'R0', 'R3'); a.mov('P0', 'R0'); a.call('lv_lp')
    a.mov('R1', 'R0'); a.asr('R1', 16); a.cmp('R1', '<=', 0); a.if_cc('ti_n'); a.call('lv_un')                              # base above the pivot: nothing to lift here
    a.label('ti_n'); a.ld32('R0', 'FP', -16); a.add7('R0', 1); a.st32('FP', -16, 'R0'); a.li('R1', 4); a.cmp('R0', '==', 'R1'); a.if_cc('lv_ti', neg=True)
    a.ld32('R0', 'FP', -4); a.unlink(); a.pop(4, 3); a.rts()


def ch_un(a, X):
    # lv_un: R6 = tile (bit 0: right block, bit 1: lower half), R0 = map there -> two rows of two 4 x 2 units
    a.label('lv_un')
    SAVE(a); a.li('R1', 1); a.and_('R1', 'R1', 'R6'); a.lsr('R6', 1); a.shl('R6', 5); a.ld32('R2', 'FP', -4); a.add('R2', 'R2', 'R6'); a.mov('R6', 'R0')                                     # R2 = base + line x 8
    a.shl('R1', 2); a.add('R3', 'R2', 'R1'); a.mov('P2', 'R3'); a.li('P0', 128); a.add('P2', 'P2', 'P0'); a.shl('R1', 4); a.add('R2', 'R2', 'R1'); a.mov('P5', 'R2')                        # Cb: + 128 + block x 4; Y: + block x 64
    a.call('lv_pr'); a.add7('P5', 12); a.call('lv_pr'); LOAD(a); a.rts()

    # lv_pr: two units side by side at P5, their 2 x 2 lines of 4 colour values at P2 (Cb) and P2 + 64 (Cr) -> P5 + 4, P2 + 16
    a.label('lv_pr')
    SAVE(a); a.call('lv_y'); a.st32('FP', -20, 'R5'); a.add7('P5', 4); a.call('lv_y'); LOAD(a); a.ld32('R4', 'FP', -20)
    a.shl('R5', 16); a.or_('R5', 'R5', 'R4'); a.li('R4', 0x40004000); a.cmp('R5', '==', 'R4'); a.if_cc('pr_n'); a.jump_l('lv_co')
    a.label('pr_n'); a.add7('P2', 16); a.rts()


def ch_co(a, X):
    # second part of lv_pr: R5 = factors right, left; R4 = 0x40004000
    a.label('lv_co')
    a.lsr('R4', 6); a.vmul('R0', 'R4', 'R5'); a.lsr('R4', 1); a.vsub('R4', 'R4', 'R0'); a.li('R2', 0); a.li('P0', 2); a.loop('pr_1', 'pr_e', 0, 'P0')                                         # 128 - 128 s
    a.label('pr_1')
    for o in (0, 64):
        a.ld32('R0', 'P2', o); a.and_('R1', 'R0', 'R7'); a.lsr('R0', 8); a.and_('R0', 'R0', 'R7')
        for r in ('R1', 'R0'): a.shl(r, 1); a.vmul(r, r, 'R5'); a.vadd(r, r, 'R4'); a.vmax(r, r, 'R2'); a.vmin(r, r, 'R7')
        a.shl('R0', 8); a.or_('R0', 'R0', 'R1'); a.st32('P2', o, 'R0')
    a.label('pr_e'); a.add7('P2', 8)
    a.rts()


def ch_y(a, X):
    # lv_y: one 4 x 2 unit at P5, R6 = map, R7 = 0x00ff00ff, P3 = tables -> lifted, R5 = factor (Q14); R0-R4, P0 used
    a.label('lv_y')
    a.ld32('R0', 'P5', 0); a.ld32('R1', 'P5', 8); a.and_('R2', 'R0', 'R7'); a.lsr('R0', 8); a.and_('R0', 'R0', 'R7'); a.and_('R3', 'R1', 'R7'); a.lsr('R1', 8); a.and_('R1', 'R1', 'R7')
    a.add('R4', 'R0', 'R2'); a.add('R4', 'R4', 'R1'); a.add('R4', 'R4', 'R3'); a.mov('R5', 'R4'); a.lsr('R5', 16); a.zh('R4', 'R4'); a.add('R4', 'R4', 'R5'); a.add7('R4', 4); a.lsr('R4', 3)      # mean brightness
    a.mov('P0', 'R4'); a.idx('P0', 'P3', 'P0', 1); a.ldw('R5', 'P0', 0); a.mov('R4', 'R5'); a.lsr('R4', 6); a.mfu('R4', 'R4', 'R6'); a.shl('R4', 10); a.sub('R4', 'R6', 'R4'); a.asr('R4', 16); a.cmp('R4', '<=', 0); a.if_cc('y_0')
    a.shl('R5', 26); a.lsr('R5', 26); a.mul('R4', 'R5'); a.lsr('R4', 10); a.cmp('R4', '==', 0); a.if_cc('y_0'); a.zh('R5', 'R7'); a.min_('R4', 'R4', 'R5'); a.mov('P0', 'R4'); a.idx('P0', 'P3', 'P0', 1); a.ldw('R5', 'P0', 512)
    a.mov('R4', 'R5'); a.shl('R4', 16); a.or_('R4', 'R4', 'R5')
    for r in ('R0', 'R1', 'R2', 'R3'): a.shl(r, 1); a.vmul(r, r, 'R4'); a.vmin(r, r, 'R7')
    a.shl('R0', 8); a.or_('R0', 'R0', 'R2'); a.st32('P5', 0, 'R0'); a.shl('R1', 8); a.or_('R1', 'R1', 'R3'); a.st32('P5', 8, 'R1'); a.rts()
    a.label('y_0'); a.lo('R5', 0x4000); a.hi('R5', 0); a.rts()


CHUNKS = [ch_kd, ch_tab, ch_end, ch_m1, ch_m2, ch_m3, ch_sm, ch_lp, ch_px, ch_open, ch_op2, ch_get, ch_ti, ch_un, ch_co, ch_y]


def assemble(X, regions):
    """chunks -> free regions (smallest that fits, longest chunk first), all labels shared"""
    size = {}
    RAsm.G = {}
    for c in CHUNKS: a = LAsm(0x100000); c(a, X); a._layout(); RAsm.G.update(a.labels)
    for c in CHUNKS: a = LAsm(0x100000); c(a, X); size[c] = len(a.assemble())
    left, at = [list(r) for r in regions], {}
    for c in sorted(CHUNKS, key=lambda c: -size[c]):
        fit = [r for r in left if r[1] - r[0] >= size[c]]
        if not fit: raise SystemExit(f'{c.__name__}: {size[c]} bytes, no free place; largest {max(r[1] - r[0] for r in left)}')
        r = min(fit, key=lambda r: r[1] - r[0]); at[c] = r[0]; r[0] = r[0] + size[c] + 3 & ~3
    RAsm.G = {}; asms = []
    for c in CHUNKS: a = LAsm(at[c]); c(a, X); a._layout(); RAsm.G.update(a.labels); asms.append((c, a))
    out = []
    for c, a in asms: code = a.assemble(); assert len(code) == size[c]; a.verify(); out.append((c.__name__[3:], at[c], code))
    return out, dict(RAsm.G)


def names(img):
    """addresses of the code of steps 45-64 in the built image"""
    X = halo.names(img); X['halo'] = len(open(os.path.join(ROOT, 'mods', 'm9-plus', halo.LUTS_IN), 'rb').read()) - len(l8.halo_bytes()); out, G = halo.assemble(X)
    for lo, hi, code, nm, _ in out: assert bytes(img[lo - BASE:lo - BASE + len(code)]) == code, nm
    for n, x in (('hs_end', l8.END_SITE), ('hs_open', X['s_open']), ('hs_get', X['s_get'])): X[n] = G[n]
    X['hs_iir'], X['hs_fl'] = G['hs_iir'], G['hs_fl']; return X


SITES = lambda X: ((KD_SITE, 'call', tone82.KD, 'lv_kd', '选色调表：增强 + 有 JPG 时用最弱的标准表，记下强度'), (l8.END_SITE, 'call', X['hs_end'], 'lv_end', '小图做完：算区域图，提亮小图'),
                   (X['s_open'], 'jump_l', X['hs_open'], 'lv_open', '开始编码 JPG：找这张照片的区域图'), (X['s_get'], 'call', X['hs_get'], 'lv_get', '取下一块像素：按区域图提亮'))


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); d = os.path.dirname(os.path.abspath(out_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = bytes(built_image(m))
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN; src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read(); luts = make_luts(src)
    open(os.path.join(d, LUTS_OUT), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    X = names(img); X.update(place=len(luts) - 1024, h1=struct.unpack_from('<I', src, 4)[0], P=tables()[2]); out, G = assemble(X, free(base_mod, 32)); at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    for nm, x, code in out:
        assert at(img, x, len(code)) == at(stock, x, len(code))
        m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': at(stock, x, len(code)).hex(), 'new': code.hex(), 'note': f'第 104 步：按区域提亮 {nm}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
        print(f'{nm:5} {x:#x} {len(code)}')
    for x, op, old, g, note in SITES(X):
        assert call_target(img, x) == old, hex(x); c = Asm(x); getattr(c, op)(G[g]); nb = c.assemble(); c.verify(); put(m, x, at(img, x, 4), nb, '第 104 步：' + note)
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'{sum(len(c) for *_, c in out)} bytes of code; LUTS {len(src)} -> {len(luts)}, archive left {0x400000 - lf.ARCHIVE46 - len(luts) + 551104}'); return G


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
