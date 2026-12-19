#!/usr/bin/env python3
"""Step 64 (the owner, 2026-12-18): 「红晕很不自然 很有锯齿」. The red halo of the look 800T (step 62, tools/look800.py) made again.

Step 62 drew a band of constant width and colour with a hard edge (a 45-point disc, then a logarithmic table), so the 16-pixel
cells of the small picture were visible as steps. Now, like the light that comes back from the film base:
- source: the smallest of raw R, G, B per cell; nothing below 35 % of full scale, then rising with the square
- field:  blur (two recursive passes forward and back, rows and columns), about 1.5 cells, 70 %; the same blurred again at half
          size, about 5 cells, 30 %. It fades out smoothly, the cells are not visible any more
  (step 62 read the first column after its red had been overwritten; now green and blue count there)
- light:  square root of the field (64 steps per octave), red; green only close to the lamp (orange edge)
- laying it over the picture: sum of the squares of picture and light (= sum of light, not of display values), white stays white
Same places as before: map behind the small picture in the shot's own buffer, read by the JPEG encoder (hs_get, unchanged) and
laid over the small picture. New: the last 59196 bytes of that buffer hold the half-size field while it is made (the buffer is the
raw 320 x 214 x 6 bytes of the small picture; all lines have been read by then).

model_*() are bit exact with the code (tools/look800test.py mod-menu64.json).

    python3 tools/halo.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
import look800 as l8
import lookfix as lf
from bfasm import Asm
from infocells import RAsm, call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
W, H, N, HW, HROWS, FIELD, MARK, FIRST, SLOTLEN = l8.W, l8.H, l8.N, l8.HW, l8.HROWS, l8.FIELD, l8.MARK, l8.FIRST, l8.SLOTLEN
W2, H2 = W // 2, H // 2
HALF = MARK + 64 & ~31                                    # half-size field, then one line of 32-bit sums
LINE = HALF + 2 * W2 * H2 + 31 & ~31
assert LINE + 4 * (W2 + 2) <= SLOTLEN
AC, AW, WC, WW = 166, 118, 180, 76                        # blur factors / 256, shares / 256
KR, KG, PW, TOE = 9.0, 1.1, 1.15, 3
WHITE2 = 232 * 232
O_L, O_Q, SQN = 512, 512 + 2 * 704, 1801
LUTS_IN, LUTS_OUT = 'LUTS-t62', 'LUTS-t64'
STEP_NAME = '第 64 步：800T 的红晕重做（柔和，没有锯齿）'
V = dict(l8.V, tab=24)


# ------------------------------------------------------------------ tables
def tables():
    x = np.arange(256) / 254; src = np.rint(60000 * np.clip((x - .35) / .65, 0, 1) ** 2).astype(np.int64); L = np.zeros((704, 2), np.int64)
    for i in range(704):
        e, g = (0, i) if i < 128 else (i // 64 - 1, i % 64 + 64); F = (g + .5 * (e > 0)) * 2 ** e / 60000
        for c, h in enumerate((KR * F ** PW, KG * F ** (2 * PW))): L[i, c] = round(max(0, 255 * np.sqrt(1 - np.exp(-h)) - TOE) * 255 / (255 - TOE))
    q = np.array([4 * i if i < 1024 else 64 * (i - 960) for i in range(SQN)]); q = np.rint(np.sqrt(q)).astype(np.int64)
    assert src.max() <= 60000 and not L[0].any() and (np.diff(L, axis=0) >= 0).all() and q.max() <= 232; return src, L, q


def table_bytes(): s, L, q = tables(); return s.astype('<u2').tobytes() + L.astype(np.uint8).tobytes() + q.astype(np.uint8).tobytes()


def make_luts(src):
    old = l8.halo_bytes(); assert src.endswith(old); d = src[:-len(old)] + table_bytes(); assert lf.ARCHIVE46 + len(d) - 551104 <= 0x400000, 'PROCESS archive would exceed the 4 MiB buffer'
    return d


# ------------------------------------------------------------------ models
def blur(f, a, axis):
    f = np.moveaxis(f, axis, 0).copy()
    for d in (1, -1, 1, -1):
        g = f[::d]; y = g[0] << 6
        for i in range(len(g)): y = y + (((g[i] << 6) - y) * a >> 8); g[i] = y >> 6
    return np.moveaxis(f, 0, axis)


def model_map(raw):
    """raw: the smallest of raw R, G, B (H x W, 8 bits) -> (red light, green light) per cell"""
    s, L, _ = tables(); f = blur(blur(s[np.asarray(raw)], AC, 1), AC, 0); w = f[::2, ::2] + f[1::2, ::2] + f[::2, 1::2] + f[1::2, 1::2] >> 2; w = blur(blur(w, AW, 1), AW, 0)
    y, x = np.arange(H), np.arange(W); near = lambda i, n: np.clip((i >> 1) + np.where(i & 1, 1, -1), 0, n - 1)
    t = 3 * w[y >> 1] + w[near(y, H2)]; u = 3 * t[:, x >> 1] + t[:, near(x, W2)] >> 4; F = f * WC + u * WW >> 8
    e, g = np.zeros_like(F), F.copy()
    for _ in range(10): m = g >= 128; g = np.where(m, g >> 1, g); e += m
    return L[64 * e + g]


def lamp(raw):
    """H x W x 3 raw values (16 bits) -> what hs_px keeps"""
    m = np.asarray(raw).min(-1) >> 8; m[:, 0] = np.asarray(raw)[:, 0, 1:].min(-1) >> 8; return m


def screen(v, l):
    q = tables()[2]; v = np.asarray(v, np.int64); l = np.asarray(l, np.int64); c = np.minimum(v, 231); s = c * c + ((WHITE2 - c * c) * l * l >> 16)
    return np.where(v >= 232, 0, np.maximum(q[np.where(s < 4096, s >> 2, (s >> 6) + 960)] - c, 0))


def activate():
    """look800 (its test, its models) works with this step"""
    l8.activate(); l8.lamp, l8.model_map, l8.screen, l8.V, l8.SCRATCH = lamp, model_map, screen, V, LINE + 4 * (W2 + 2)


# ------------------------------------------------------------------ code
REGS = l8.REGS + [(0x557f0, 0x55900), (0x96c94, 0x96d98), (0x9f4c8, 0x9f5cc), (0xa82d8, 0xa83e4)]      # tools/deadcode.py


def ch_new(a, X):
    """as in step 62; hs_sc moved out"""
    a.align(4); a.label('hs_v'); a.data(bytes(28))
    a.label('hs_new')
    a.link(0x18); a.call(X['lt_new']); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'P1')
    a.la('P2', 'hs_v'); a.li('R1', 0); a.st32('P2', V['cnt'], 'R1'); a.st32('P2', V['want'], 'R1'); a.cmp('R0', '==', 0); a.if_cc('nw_x')
    a.ld32('P0', 'P3', 0x4200); a.ldb('R0', 'P0', 0x137, signed=True); a.li('R1', l8.SAT); a.cmp('R0', '==', 'R1'); a.if_cc('nw_x', neg=True)
    a.ld32('R0', 'P2', V['src']); a.cmp('R0', '==', 0); a.if_cc('nw_h', neg=True)
    a.li('R0', N); a.call(l8.MALLOC); a.la('P2', 'hs_v'); a.st32('P2', V['src'], 'R0'); a.cmp('R0', '==', 0); a.if_cc('nw_x')
    a.label('nw_h'); a.li('R0', N); a.st32('P2', V['cnt'], 'R0'); a.st32('P2', V['want'], 'R0')
    a.label('nw_x'); a.ld32('R0', 'FP', -4); a.ld32('P1', 'FP', -8); a.unlink(); a.rts()

    a.label('hs_px')
    a.la('P2', 'hs_v'); a.ld32('R0', 'P2', V['cnt']); a.cmp('R0', '==', 0); a.if_cc('px_x')
    a.li('R1', 255); a.mov('R2', 'P4'); a.mov('R3', 'P0'); a.cmp('R2', '<', 'R3'); a.if_cc('px_1')      # first pixel of a line: its red is overwritten by the result already (in place, 3 bytes for 6)
    a.ldb('R1', 'P4', 1)
    a.label('px_1'); a.ldb('R2', 'P4', 3); a.min_('R1', 'R1', 'R2'); a.ldb('R2', 'P4', 5); a.min_('R1', 'R1', 'R2')
    a.ld32('R2', 'P2', V['src']); a.li('R3', N); a.add('R2', 'R2', 'R3'); a.sub('R2', 'R2', 'R0')
    a.add7('R0', -1); a.st32('P2', V['cnt'], 'R0'); a.mov('P2', 'R2'); a.stb('P2', 0, 'R1')
    a.label('px_x'); a.jump_l(X['lt_fix'])


def ch_sc(a, X):
    # R0 value >= 0, R1 light -> R2 = what is added, R0 = sum; R1, R3, P0, P1 used
    a.label('hs_sc')
    a.li('R2', 232); a.cmp('R0', '<', 'R2'); a.if_cc('sc_1'); a.li('R2', 0); a.rts()
    a.label('sc_1'); a.mov('R3', 'R0'); a.mul('R3', 'R0'); a.li('R2', WHITE2); a.sub('R2', 'R2', 'R3'); a.mul('R1', 'R1'); a.mul('R2', 'R1'); a.lsr('R2', 16); a.add('R2', 'R2', 'R3')
    a.li('R3', 4096); a.cmp('R2', '<', 'R3'); a.if_cc('sc_2'); a.lsr('R2', 4); a.li('R3', 960 * 4); a.add('R2', 'R2', 'R3')
    a.label('sc_2'); a.lsr('R2', 2); a.mov('P0', 'R2'); a.la('P1', 'hs_v'); a.ld32('P1', 'P1', V['tab']); a.add('P1', 'P1', 'P0'); a.ldb('R2', 'P1', 0)
    a.sub('R2', 'R2', 'R0'); a.li('R3', 0); a.max_('R2', 'R2', 'R3'); a.add('R0', 'R0', 'R2'); a.rts()

    # hs_fl(R0 = preview buffer): data cache lines of the small picture and the map back to memory and out of the cache
    a.label('hs_fl')
    a.mov('P0', 'R0'); a.li('P1', SLOTLEN // 32); a.loop('fl_1', 'fl_1', 0, 'P1')
    a.label('fl_1'); a._emit(2, lambda pc: [0x0268], 'FLUSHINV[P0++];')
    a._emit(2, lambda pc: [0x0024], 'SSYNC;'); a.rts()

    # hs_iir: P5 = first cell, R6 = bytes from cell to cell, P3 = cells, R7 = bytes from line to line, P4 = lines, R5 = factor; R0-R4, P0-P2 used
    a.label('hs_iir')
    a.mov('P0', 'P5'); a.mov('P1', 'R6'); a.li('P2', 4)
    a.label('ii_p'); a.ldw('R4', 'P0', 0); a.shl('R4', 6); a.loop('ii_c', 'ii_e', 0, 'P3')
    a.label('ii_c'); a.ldw('R0', 'P0', 0); a.shl('R0', 6); a.sub('R0', 'R0', 'R4'); a.mul('R0', 'R5'); a.asr('R0', 8); a.add('R4', 'R4', 'R0'); a.mov('R1', 'R4'); a.lsr('R1', 6); a.stw('P0', 0, 'R1')
    a.label('ii_e'); a.add('P0', 'P0', 'P1')
    a.mov('R0', 'P0'); a.mov('R1', 'P1'); a.sub('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.li('R0', 0); a.sub('R1', 'R0', 'R1'); a.mov('P1', 'R1')      # the other way
    a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc('ii_p', neg=True)
    a.mov('R0', 'P5'); a.add('R0', 'R0', 'R7'); a.mov('P5', 'R0'); a.add7('P4', -1); a.cmp('P4', '==', 0); a.if_cc('hs_iir', neg=True); a.rts()


def ch_end(a, X):
    # in the place of CALL 0x3d788 (R0 = thumbproc): the two last lines, then the halo. FP - 4 = preview buffer, FP - 8 = tables
    a.label('hs_end')
    a.push(4, 3); a.link(0x1c); a.mov('P5', 'R0'); a.call(l8.LASTLINES)
    a.la('P4', 'hs_v'); a.ld32('R0', 'P4', V['want']); a.cmp('R0', '==', 0); a.if_far('en_x')
    a.li('R0', 0); a.st32('P4', V['want'], 'R0'); a.ld32('R0', 'P4', V['cnt']); a.cmp('R0', '==', 0); a.if_far('en_x', neg=True)
    a.ld32('P0', 'P5', 0x4200); a.ld32('R0', 'P0', 0x35c); a.li('R1', SLOTLEN); a.mul('R0', 'R1'); a.li('R1', l8.SLOT0); a.add('R0', 'R0', 'R1'); a.st32('FP', -4, 'R0')
    a.call('hs_fl')
    a.li('P1', FIELD); a.ld32('P0', 'FP', -4); a.add('P0', 'P0', 'P1'); a.li('P1', (MARK - FIELD) // 4); a.li('R0', 0); a.loop('en_0', 'en_0', 0, 'P1')
    a.label('en_0'); a.sti('P0', 'R0', 4)
    a.li('P0', X['lt_tab']); a.ld32('R0', 'P0', 0); a.li('R1', X['halo'] - l8.PLACE); a.add('R0', 'R0', 'R1'); a.st32('FP', -8, 'R0'); a.mov('P3', 'R0')
    a.li('R1', O_Q); a.add('R0', 'R0', 'R1'); a.st32('P4', V['tab'], 'R0')
    a.ld32('P4', 'P4', V['src']); a.li('P1', FIRST); a.ld32('P5', 'FP', -4); a.add('P5', 'P5', 'P1'); a.li('R7', H); a.li('P2', W); a.li('P0', 16)
    a.label('en_r'); a.loop('en_c', 'en_ce', 0, 'P2')
    a.label('en_c'); a.ldi('R0', 'P4', 1); a.mov('P1', 'R0'); a.idx('P1', 'P3', 'P1', 1); a.ldw('R0', 'P1', 0)
    a.label('en_ce'); a.sti('P5', 'R0', 2)
    a.add('P5', 'P5', 'P0'); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('en_r', neg=True)
    a.jump_l('hs_mid')
    a.label('en_x'); a.unlink(); a.pop(4, 3); a.rts()


def iir(a, off, step, n, line, lines, f): a.li('P1', off); a.ld32('P5', 'FP', -4); a.add('P5', 'P5', 'P1'); a.li('R6', step); a.li('P3', n); a.li('R7', line); a.li('P4', lines); a.li('R5', f); a.call('hs_iir')


def ch_mid(a, X):
    # blur, half size
    a.label('hs_mid')
    iir(a, FIRST, 2, W, 2 * HW, H, AC); iir(a, FIRST, 2 * HW, H, 2, W, AC)
    a.ld32('R0', 'FP', -4); a.li('R1', FIRST); a.add('R1', 'R1', 'R0'); a.mov('P5', 'R1'); a.li('R1', HALF); a.add('R1', 'R1', 'R0'); a.mov('P4', 'R1'); a.li('R7', H2); a.li('P3', W2); a.li('P2', 2 * HW)
    a.label('md_r'); a.mov('P0', 'P5'); a.mov('P1', 'P5'); a.add('P1', 'P1', 'P2'); a.add('P5', 'P1', 'P2'); a.loop('md_c', 'md_ce', 0, 'P3')
    a.label('md_c'); a.ldi('R0', 'P0', 2); a.ldi('R1', 'P0', 2); a.add('R0', 'R0', 'R1'); a.ldi('R1', 'P1', 2); a.add('R0', 'R0', 'R1'); a.ldi('R1', 'P1', 2); a.add('R0', 'R0', 'R1'); a.lsr('R0', 2)
    a.label('md_ce'); a.sti('P4', 'R0', 2)
    a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('md_r', neg=True)
    a.jump_l('hs_mi2')


def ch_mi2(a, X):
    # blur of the half-size field
    a.label('hs_mi2')
    iir(a, HALF, 2, W2, 2 * W2, H2, AW); iir(a, HALF, 2 * W2, H2, 2, W2, AW)
    a.jump_l('hs_lay')


def ch_lay(a, X):
    # field -> light; light over the small picture. P4 = small picture, P5 = field, R7 = line, R5 = pairs left, P2 = sums of this line
    a.label('hs_lay')
    a.ld32('P4', 'FP', -4); a.li('P1', FIRST); a.add('P5', 'P4', 'P1'); a.ld32('P3', 'FP', -8); a.li('P1', O_L); a.add('P3', 'P3', 'P1'); a.li('R7', 0)
    a.label('ly_r')
    a.mov('R1', 'R7'); a.lsr('R1', 1); a.mov('R0', 'R1'); a.li('R2', 1); a.and_('R2', 'R2', 'R7'); a.shl('R2', 1); a.add7('R2', -1); a.add('R1', 'R1', 'R2')      # nearest line of the half-size field, the next one
    a.li('R2', 0); a.max_('R1', 'R1', 'R2'); a.li('R2', H2 - 1); a.min_('R1', 'R1', 'R2'); a.li('R2', 2 * W2); a.mul('R0', 'R2'); a.mul('R1', 'R2')
    a.ld32('R3', 'FP', -4); a.li('R2', HALF); a.add('R2', 'R2', 'R3'); a.add('R0', 'R0', 'R2'); a.add('R1', 'R1', 'R2'); a.mov('P0', 'R0'); a.mov('P1', 'R1')
    a.li('R2', LINE + 4); a.add('R2', 'R2', 'R3'); a.mov('P2', 'R2'); a.st32('FP', -12, 'R2'); a.li('R5', W2)
    a.label('ly_s'); a.ldi('R0', 'P0', 2); a.ldi('R1', 'P1', 2); a.mov('R3', 'R0'); a.shl('R3', 1); a.add('R0', 'R0', 'R3'); a.add('R0', 'R0', 'R1'); a.sti('P2', 'R0', 4); a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('ly_s', neg=True)
    a.st32('P2', 0, 'R0'); a.ld32('P2', 'FP', -12); a.ld32('R0', 'P2', 0); a.st32('P2', -4, 'R0'); a.li('R5', W2)
    a.label('ly_c')
    for off in (-4, 4): a.ld32('R0', 'P2', 0); a.mov('R1', 'R0'); a.shl('R1', 1); a.add('R0', 'R0', 'R1'); a.ld32('R1', 'P2', off); a.add('R0', 'R0', 'R1'); a.lsr('R0', 4); a.call('hs_cel')
    a.add7('P2', 4); a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('ly_c', neg=True)
    a.add7('P5', 16); a.add7('R7', 1); a.li('R0', H); a.cmp('R7', '==', 'R0'); a.if_far('ly_r', neg=True)
    a.jump_l('hs_fin')


def ch_cel(a, X):
    # R0 = half-size field here, P5 = field (next), P4 = picture (next), P3 = light table
    a.label('hs_cel')
    a._emit(2, lambda pc: [0x0167], '[--SP] = RETS;')
    a.li('R1', WW); a.mul('R0', 'R1'); a.ldw('R1', 'P5', 0); a.li('R2', WC); a.mul('R1', 'R2'); a.add('R0', 'R0', 'R1'); a.lsr('R0', 8); a.li('R1', 0); a.li('R2', 128)
    a.label('ce_e'); a.cmp('R0', '<', 'R2'); a.if_cc('ce_d'); a.lsr('R0', 1); a.add7('R1', 63); a.add7('R1', 1); a.jump_s('ce_e')
    a.label('ce_d'); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.idx('P0', 'P3', 'P0', 1); a.ldw('R4', 'P0', 0); a.sti('P5', 'R4', 2)
    a.cmp('R4', '==', 0); a.if_cc('ce_n')
    a.ldb('R0', 'P4', 0); a.zb('R1', 'R4'); a.call('hs_sc'); a.stb('P4', 0, 'R0')
    a.ldb('R0', 'P4', 1); a.mov('R1', 'R4'); a.lsr('R1', 8); a.call('hs_sc'); a.stb('P4', 1, 'R0')
    a.label('ce_n'); a.add7('P4', 3)
    a._emit(2, lambda pc: [0x0127], 'RETS = [SP++];'); a.rts()

    a.label('hs_fin')
    a.mov('P0', 'P4'); a.li('P1', -960); a.add('P0', 'P0', 'P1'); a.li('P1', 480); a.loop('ly_2', 'ly_2e', 0, 'P1')       # lines 214, 215 repeat line 213, as the stock does
    a.label('ly_2'); a.ldi('R0', 'P0', 4)
    a.label('ly_2e'); a.sti('P4', 'R0', 4)
    a.ld32('R0', 'FP', -4); a.mov('P0', 'R0'); a.li('P1', MARK); a.add('P0', 'P0', 'P1'); a.li('R1', l8.MAGIC); a.st32('P0', 0, 'R1')
    a.call('hs_fl'); a.jump_l('en_x')


def ch_open(a, X):
    """as in step 62, plus the address of the square root table"""
    a.label('hs_open')
    a.push(4, 3); a.link(0x18); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2')
    a.la('P4', 'hs_v'); a.li('R0', 0); a.st32('P4', V['map'], 'R0'); a.mov('P5', 'R1')
    a.li('P0', X['cc_tab']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('op_x')
    a.li('R1', X['halo'] - l8.PLACE + O_Q); a.add('R0', 'R0', 'R1'); a.st32('FP', -16, 'R0')
    a.ldb('R0', 'P5', 0x137 - 0x360, signed=True); a.li('R1', l8.SAT); a.cmp('R0', '==', 'R1'); a.if_cc('op_x', neg=True)
    a.ld32('R7', 'P5', 4); a.cmp('R7', '<=', 0); a.if_cc('op_x')
    a.ld32('R0', 'FP', -16); a.st32('P4', V['tab'], 'R0')
    a.li('R0', -0x360); a.mov('R1', 'P5'); a.add('R0', 'R0', 'R1'); a.call(l8.PREVIEW); a.cmp('R0', '==', 0); a.if_cc('op_x')
    a.li('R1', MARK); a.add('R1', 'R1', 'R0'); a.mov('P0', 'R1'); a.ld32('R1', 'P0', 0); a.li('R2', l8.MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('op_x', neg=True)
    a.li('R1', FIRST); a.add('R0', 'R0', 'R1'); a.st32('P4', V['map'], 'R0')
    for k, v in ((l8.CX, 'du'), (l8.CY, 'dv')):
        a.li('R0', k); a.li('R1', -1); a.label('op_' + v); a.add7('R1', 1); a.sub('R0', 'R0', 'R7'); a.cmp('R0', '<', 0); a.if_cc('op_' + v, neg=True); a.st32('P4', V[v], 'R1')
    a.li('P0', X['fx_v']); a.ld32('R0', 'P0', fx.V['on']); a.li('R1', 4); a.or_('R0', 'R0', 'R1'); a.st32('P0', fx.V['on'], 'R0')      # fx_get counts the blocks
    a.label('op_x'); a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -12); a.unlink(); a.pop(4, 3); a.jump_l(fx.STOCK_SETUP)

    a.label('hs_l1')
    for r in ('R0', 'R1'): a.mov('R3', r); a.shl('R3', 8); a.or_(r, r, 'R3'); a.li('R3', 0x00ff00ff); a.and_(r, r, 'R3')
    a.label('hs_l2'); a.sub('R1', 'R1', 'R0'); a.mul('R1', 'R2'); a.shl('R0', 8); a.add('R0', 'R0', 'R1'); a.lsr('R0', 8); a.li('R3', 0x00ff00ff); a.and_('R0', 'R0', 'R3'); a.rts()


CHUNKS = [(l8.ch_lit, 0), (l8.ch_get, 1), (ch_end, 2), (ch_open, 3), (ch_new, 4), (ch_lay, 7), (l8.ch_pair, 6), (ch_sc, 8), (ch_mid, 9), (ch_mi2, 10), (ch_cel, 5)]


def assemble(X):
    RAsm.G = {}; asms = []
    for c, r in CHUNKS: a = fx.FAsm(REGS[r][0]); c(a, X); a._layout(); RAsm.G.update(a.labels); asms.append((REGS[r], a, c.__name__[3:]))
    for (lo, hi), a, nm in asms: print(nm, hex(lo), max(a.labels.values()) - lo)
    out = [(lo, hi, a.assemble(), nm, a) for (lo, hi), a, nm in asms]
    for lo, hi, c, nm, a in out: print(nm, len(c), 'of', hi - lo); a.verify()
    assert all(lo + len(c) <= hi for lo, hi, c, *_ in out); return out, dict(RAsm.G)


def names(img):
    """addresses in the built image: look800's hooks point at its own code now, so follow them"""
    X = {}; rd = lambda x: struct.unpack_from('<H', img, x + 2 - BASE)[0] | struct.unpack_from('<H', img, x + 6 - BASE)[0] << 16
    m61 = built_image(json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu61.json')))); X.update(l8.names(m61)); return X


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); d = os.path.dirname(os.path.abspath(out_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img0 = built_image(m)
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN; src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read(); luts = make_luts(src); open(os.path.join(d, LUTS_OUT), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    X = names(img0); X['halo'] = len(src) - len(l8.halo_bytes()); assert X['halo'] % 4 == 0
    old = {int(p['addr'], 16): p for p in m['patches'] if p['file'] == 'BF547' and '第 62 步：红晕 ' in p['note'] and int(p['addr'], 16) in [lo for lo, _ in l8.REGS]}; assert len(old) == 7; oldrun = [(x, x + len(p['new']) // 2) for x, p in old.items()]
    m['patches'] = [p for p in m['patches'] if p not in old.values()]; img = built_image(m); at = lambda x, k, i=img: bytes(i[x - BASE:x - BASE + k])
    out, G = assemble(X); jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]      # 0xe3000 on: data
    sites = [(X['s_new'], 'hs_new', 'call'), (X['s_px'], 'hs_px', 'call'), (l8.END_SITE, 'hs_end', 'call'), (X['s_open'], 'hs_open', 'jump_l'), (X['s_get'], 'hs_get', 'call')]; mine = {s[0] for s in sites}
    for lo, hi, code, nm, a in out:
        assert at(lo, hi - lo) == stock[lo - BASE:hi - BASE], nm
        for x, t in jumps: assert not (lo <= t < hi and not lo <= x < hi and x not in mine), f'{x:#x} calls into {lo:#x}'
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(lo, len(code)).hex(), 'new': code.hex(), 'note': f'第 62 步、第 64 步：红晕 {nm}（{len(code)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})
    for x, g, op in sites:
        c = Asm(x); getattr(c, op)(G[g]); nb = c.assemble(); c.verify(); now = at(x, len(nb)); t = call_target(img, x); assert any(lo <= t < hi for lo, hi in oldrun), hex(x)
        if nb != now: put(m, x, now, nb, '第 64 步：' + g)
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print({k: hex(v) for k, v in X.items()}, 'LUTS', len(src), '->', len(luts), 'archive left', 0x400000 - lf.ARCHIVE46 - len(luts) + 551104); return G


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
