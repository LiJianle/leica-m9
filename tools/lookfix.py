#!/usr/bin/env python3
"""Step 49: the film looks come much closer to the original films, and a fifth look "5207" (owner, 2026-12-17).

A look was two colour matrices + one tone table in the image chip (tools/filmlook.py). One shared tone table cannot make
cool shadows and warm highlights, so some colours stayed off. Now the BF547 adds a small correction afterwards:
    (Y, Cb, Cr) -> (dY, dCb, dCr), table of 9 x 13 x 13 nodes, straight lines between them (tetrahedra, 1/16 steps)
The image chip's program, DNG files, pictures without a look and 500T stay as they were.

Table node (u32, little endian): (dY + 32) << 22 | (dCb + 64) << 11 | (dCr + 64); node = (iY * 13 + iCb) * 13 + iCr,
Y in steps of 32, Cb / Cr 32..224 in steps of 16 (outside: the edge).
LUTS (LUTS-t46 -> LUTS-t49):
- the 2 tone tables of the 5th look go behind the others (tables 68, 69), the 10 matrices to hdr[2] + 36 * (13 + look - 1 + 5 cs)
- correction tables at 0x5000, 0x67c4, 0x7f88 (old place of the stock tone tables, unused since step 44, see
  LUTS_OPEN in tools/m9fw.py) and one at the end. 0x1000..0x5000 is copied by 0x62598 (weight table) and stays untouched.

BF547:
- cc_open (end of fx_open, before every main JPEG): finds the table from the settings bytes stored with the shot itself
  (record = info - 0x360: +0x136 contrast, +0x137 saturation), so a change of the menu during a burst does no harm.
- cc_get (called by fx_get in place of the stock function): 16 x 8 pixels; one table lookup for 4 x 2 pixels.
  Order: picture, correction, date, grain.
- lt_new / lt_fix: the small picture (tools/thumbpair.py) gets the same correction per pixel.
- menu: 6 values in 仿色; saved settings have 3 bits for the look already; older builds read 5207 as 关闭.

model_*() are bit exact with the code; tools/lookfixtest.py compares them in the simulator.

    python3 tools/lookfix.py mods/m9-plus/mod-menu48.json mods/m9-plus/mod-menu49.json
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
import thumbpair as tp
from bfasm import Asm
from infocells import RAsm, call_target, word
from pixopts import ROOT, built_image, put
from playjpg import bits

BASE = 0x20000
D49 = json.load(open(os.path.join(ROOT, 'tools', 'filmlooks49.json')))
LOOKS = fl.LOOKS + [D49['new']]                       # menu order, value 1..5
NLOOK = len(LOOKS)
NY, NC, CLO = 9, 13, D49['lo']
assert (NY, NC, CLO) == (9, 13, 32) and D49['grid'] == [9, 13, 13]
SY, SB, SR = 4 * NC * NC, 4 * NC, 4                   # bytes from node to node
FIXLEN = NY * NC * NC * 4
HOLE = (0x5000, 0xacf8)
OBJ_PTR = 0xe2fb8                                     # -> the object with the LUTS pointers (0xb001a, GET's R0)
LUTS_IN, LUTS_OUT = 'LUTS-t46', 'LUTS-t49'
ARCHIVE46 = fl.ARCHIVE44 + 551104 - 550624
REGS = [(0x2db8c, 0x2dd60), (0xd1d3c, 0xd1f10), (0x4a8b0, 0x4aa00), (0x6d314, 0x6d464), (0xbcaac, 0xbcbc0)]      # tools/deadcode.py, no caller, no pointer
STEP_NAME = '第 49 步：仿色 Vision3 250D / 负片 / STV MCY 更接近原版，新增 5207（主芯片给 JPG 和缩略图加一张颜色修正表）'


def fix_table(i):
    """look number - 1 -> bytes or None"""
    f = D49['fix'].get(LOOKS[i]['name'])
    if f is None: return None
    b = base64.b85decode(f); assert len(b) == FIXLEN
    w = np.frombuffer(b, '<u4'); assert not (w & ~np.uint32(63 << 22 | 127 << 11 | 127)).any()
    return b


def matrices():
    return [l['m'] for l in LOOKS] + [[fl.adobe(m) for m in l['m']] for l in LOOKS]


def fix_places():
    """look - 1 -> file offset (0 = no table); the last one behind the tone tables"""
    out, x, n = [], HOLE[0], 0
    end = fl.TABS + 2048 * (fl.NTAB44 + 2 * NLOOK)
    for i in range(NLOOK):
        if fix_table(i) is None: out.append(0)
        elif x + FIXLEN <= HOLE[1]: out.append(x); x += FIXLEN
        else: out.append(end); end += FIXLEN
    return out, end


def make_luts(src):
    h = struct.unpack_from('<13I', src, 0); n46 = fl.NTAB44 + 2 * len(fl.LOOKS)
    assert h[1] == fl.TABS and h[2] == 0xb44 and h[12] == fl.WEIGHT2 and len(src) == fl.TABS + 2048 * n46
    assert fl.WEIGHT2 + fl.WEIGHT_COPY <= HOLE[0] and not any(HOLE[0] <= v < HOLE[1] for v in h[1:6] + h[10:13])
    out = bytearray(src); t = D49['new']['t']
    assert len(t) == 2048 and all(b >= a for a, b in zip(t, t[1:])) and 0 <= t[0] and t[-1] < 256
    tab = lambda i: src[fl.TABS + 2048 * i:fl.TABS + 2048 * (i + 1)]
    out += bytes(t) + fl.pull(t, tab(2), tab(12))
    for i, pair in enumerate(matrices()):
        o = h[2] + 36 * (fl.LOOK_M + i); assert 0xcf8 <= o and o + 36 <= fl.WEIGHT2
        for m in pair:
            for r in m: assert all(abs(v) < 32768 for v in r) and sum(v for v in r if v > 0) < 32768
        struct.pack_into('<18h', out, o, *[v for m in pair for r in m for v in r])
    place, end = fix_places(); out += bytes(end - len(out))
    for i, o in enumerate(place):
        if o: out[o:o + FIXLEN] = fix_table(i)
    assert ARCHIVE46 + len(out) - len(src) <= 0x400000, 'PROCESS archive would exceed the 4 MiB buffer'
    return bytes(out)


def con_byte(look, cs, iso): return fl.con_byte(look, cs, iso)
def sat_byte(look, cs): return fl.LOOK_M + look - 1          # 5 matrices per colour space = the image chip's own step


# ------------------------------------------------------------------ models
def model_lookup(y8, c4, tab):
    """y8 = 8 x brightness, c4 = 4 x (Cb, Cr) (+ rounding already in) -> sum of the 4 nodes x 16ths + 8 per field (u32)"""
    y8, c4 = np.asarray(y8, np.int64), np.clip(np.asarray(c4, np.int64) - 4 * CLO, 0, 4 * (16 * NC - 16) - 1)
    node = (y8 >> 8) * NC * NC + (c4[..., 0] >> 6) * NC + (c4[..., 1] >> 6)
    k = np.stack([(y8 >> 4 & 15) << 16 | SY, (c4[..., 0] >> 2 & 15) << 16 | SB, (c4[..., 1] >> 2 & 15) << 16 | SR], -1)
    k = -np.sort(-k, -1); f = k >> 16; s = np.cumsum((k & 0xffff) // 4, -1)
    n = [tab[node]] + [tab[node + s[..., j]] for j in range(3)]
    return 16 * n[0] + sum(f[..., j] * (n[j + 1] - n[j]) for j in range(3)) + (8 << 22 | 8 << 11 | 8)


def model_delta(r): return (r >> 26) - 32, (r >> 15 & 127) - 64, (r >> 4 & 127) - 64


def model_jpeg(Y, Cb, Cr, table):
    """4:2:2 planes u8, whole MCUs"""
    if table is None: return Y, Cb, Cr
    t = np.frombuffer(table, '<u4').astype(np.int64); Y, Cb, Cr = (v.astype(np.int64) for v in (Y, Cb, Cr)); h, w = Y.shape
    y8 = Y.reshape(h // 2, 2, w // 4, 4).sum((1, 3)) + 4
    c = np.stack([p.reshape(h // 2, 2, w // 4, 2).sum((1, 3)) + 2 for p in (Cb, Cr)], -1)
    d = model_delta(model_lookup(y8, c, t)); up = lambda v, k: v.repeat(2, 0).repeat(k, 1)
    return tuple(np.clip(p + up(v, k), 0, 255).astype(np.uint8) for p, v, k in zip((Y, Cb, Cr), d, (4, 2, 2)))


THY, THB, THR = (4899, 9617, 1868), (-2765, -5427, 8192), (8192, -6860, -1332)          # RGB -> YCbCr, / 16384
BACK = ((0, 22970), (-5638, -11700), (29032, 0))                                        # dCb, dCr -> dR, dG, dB, / 16384


def model_thumb(rgb, table):
    """RGB u8 (.., 3) after the tone table"""
    if table is None: return rgb
    t = np.frombuffer(table, '<u4').astype(np.int64); x = rgb.astype(np.int64)
    s = [x @ np.array(k) for k in (THY, THB, THR)]
    d = model_delta(model_lookup(np.minimum(s[0] + 1024 >> 11, 2047), np.stack([(v + 2048 >> 12) + 512 for v in s[1:]], -1), t))
    return np.stack([np.clip(x[..., i] + d[0] + ((d[1] * a + d[2] * b + 8192) >> 14), 0, 255) for i, (a, b) in enumerate(BACK)], -1).astype(np.uint8)


# ------------------------------------------------------------------ code
def ch_look(a, X):
    """cc_look: R4 = 8 x Y, R2 = 4 x Cr << 16 | 4 x Cb (rounding in), P4 = table, R6 = 0x000f000f -> R0 = packed sum; R0-R5, P2, P3 used"""
    a.label('cc_look')
    # brightness: key = fraction << 16 | step, P2 = node
    a.mov('R5', 'R4'); a.lsr('R5', 8); a.shl('R4', 12); a.and_('R4', 'R4', 'R6'); a.li('R0', SY); a.mul('R5', 'R0'); a.add('R4', 'R4', 'R0'); a.mov('P2', 'R5')
    # colour, both at once
    a.li('R0', (-4 * CLO & 0xffff) * 65537); a.vadd('R2', 'R2', 'R0'); a.li('R0', 0); a.vmax('R2', 'R2', 'R0')
    a.li('R0', (4 * (16 * NC - 16) - 1) * 65537); a.vmin('R2', 'R2', 'R0')
    a.mov('R3', 'R2'); a.lsr('R3', 2); a.and_('R3', 'R3', 'R6'); a.lsr('R2', 6); a.and_('R2', 'R2', 'R6')
    a.li('R1', SB << 16 | SR); a.mul('R2', 'R1'); a.lsr('R2', 16); a.mov('P3', 'R2'); a.add('P2', 'P2', 'P3'); a.add('P2', 'P2', 'P4')
    a.mov('R1', 'R3'); a.shl('R1', 16); a.add7('R1', SB); a.lsr('R3', 16); a.shl('R3', 16); a.add7('R3', SR)
    # largest fraction first
    a.max_('R0', 'R1', 'R3'); a.min_('R2', 'R1', 'R3'); a.max_('R5', 'R0', 'R4'); a.min_('R0', 'R0', 'R4'); a.max_('R1', 'R0', 'R2'); a.min_('R2', 'R0', 'R2')
    # 16 n0 + f1 (n1 - n0) + f2 (n2 - n1) + f3 (n3 - n2): three fields in one word
    def step(key, last, new, tmp):
        a.zh(tmp, key); a.mov('P3', tmp); a.add('P2', 'P2', 'P3'); a.ld32(new, 'P2', 0); a.lsr(key, 16); a.sub(tmp, new, last); a.mul(key, tmp)
    a.ld32('R0', 'P2', 0); step('R5', 'R0', 'R3', 'R4'); a.shl('R0', 4); a.add('R0', 'R0', 'R5')
    step('R1', 'R3', 'R4', 'R5'); a.add('R0', 'R0', 'R1')
    step('R2', 'R4', 'R3', 'R5'); a.add('R0', 'R0', 'R2')
    a.li('R1', 8 << 22 | 8 << 11 | 8); a.add('R0', 'R0', 'R1'); a.rts()


class LAsm(fx.FAsm):
    def zh(self, d, s):
        from bfasm import regnum
        _, nd = regnum(d); _, ns = regnum(s)
        self._emit(2, lambda pc: [0x42c0 | ns << 3 | nd], f'{d} = {s}.L (Z);')


def ch_get(a, X):
    # in place of the stock "next 16 x 8 pixels" (R0 = encoder) -> R0 = 256 bytes: Y0[64] Y1[64] Cb[64] Cr[64]
    a.label('cc_tab'); a.data(bytes(4))                           # correction table of the JPEG being made, 0 = none
    a.label('cc_get')
    a.link(0xc); a.call(fx.STOCK_GET); a.unlink()
    a.la('P1', 'cc_tab'); a.ld32('R1', 'P1', 0); a.cmp('R1', '==', 0); a.if_cc('cg_go', neg=True); a.rts()
    a.label('cg_go')
    a.push(4, 3); a.link(0x14); a.st32('FP', -4, 'R0'); a.mov('P5', 'R0'); a.mov('P0', 'R0'); a.mov('P4', 'R1')
    a.li('R6', 0x000f000f); a.li('R7', 0x00ff00ff)
    a.li('R0', 0); a.st32('FP', -8, 'R0')
    a.label('cg_rows')                                            # 2 lines of one 8 x 8 block; FP - 8 = its place
    a.mov('R1', 'R0'); a.lsr('R1', 4); a.li('R2', 4); a.and_('R1', 'R1', 'R2'); a.li('R2', 0x30); a.and_('R0', 'R0', 'R2'); a.add('R0', 'R0', 'R1')
    a.mov('P1', 'R0'); a.add('P1', 'P1', 'P5'); a.li('P2', 128); a.add('P1', 'P1', 'P2')
    a.li('P2', 2); a.loop('cg_1', 'cg_e', 0, 'P2')
    a.label('cg_1')
    # 8 brightness bytes, 4 Cb, 4 Cr
    a.ld32('R0', 'P0', 0); a.ld32('R1', 'P0', 8)
    a.and_('R4', 'R0', 'R7'); a.lsr('R0', 8); a.and_('R0', 'R0', 'R7'); a.add('R4', 'R4', 'R0')
    a.and_('R0', 'R1', 'R7'); a.add('R4', 'R4', 'R0'); a.lsr('R1', 8); a.and_('R1', 'R1', 'R7'); a.add('R4', 'R4', 'R1')
    a.mov('R5', 'R4'); a.lsr('R5', 16); a.zh('R4', 'R4'); a.add('R4', 'R4', 'R5'); a.add7('R4', 4)
    a.ldw('R0', 'P1', 0); a.ldw('R2', 'P1', 64); a.shl('R2', 16); a.or_('R0', 'R0', 'R2')
    a.ldw('R1', 'P1', 8); a.ldw('R2', 'P1', 72); a.shl('R2', 16); a.or_('R1', 'R1', 'R2')
    a.and_('R2', 'R0', 'R7'); a.lsr('R0', 8); a.and_('R0', 'R0', 'R7'); a.add('R2', 'R2', 'R0')
    a.and_('R0', 'R1', 'R7'); a.add('R2', 'R2', 'R0'); a.lsr('R1', 8); a.and_('R1', 'R1', 'R7'); a.add('R2', 'R2', 'R1')
    a.li('R0', 0x00020002); a.add('R2', 'R2', 'R0')
    a.call('cc_look')
    # R5 = dY | dY, R4 = dCr | dCb
    a.mov('R5', 'R0'); a.lsr('R5', 26); a.mov('R4', 'R5'); a.shl('R4', 16); a.or_('R5', 'R5', 'R4'); a.li('R1', 0xffe0ffe0); a.vadd('R5', 'R5', 'R1')
    a.mov('R4', 'R0'); a.lsr('R4', 15); a.li('R1', 127); a.and_('R4', 'R4', 'R1'); a.shl('R0', 12); a.shl('R1', 16); a.and_('R0', 'R0', 'R1'); a.or_('R4', 'R4', 'R0')
    a.li('R1', 0xffc0ffc0); a.vadd('R4', 'R4', 'R1')
    a.li('R3', 0)
    def addb(d):                                                  # 4 bytes in R0 += d, kept in 0..255
        a.and_('R1', 'R0', 'R7'); a.lsr('R0', 8); a.and_('R0', 'R0', 'R7')
        for r in ('R1', 'R0'): a.vadd(r, r, d); a.vmax(r, r, 'R3'); a.vmin(r, r, 'R7')
        a.shl('R0', 8); a.or_('R0', 'R0', 'R1')
    for o in (0, 8): a.ld32('R0', 'P0', o); addb('R5'); a.st32('P0', o, 'R0')
    for o in (0, 8):
        a.ldw('R0', 'P1', o); a.ldw('R1', 'P1', 64 + o); a.shl('R1', 16); a.or_('R0', 'R0', 'R1'); addb('R4')
        a.stw('P1', o, 'R0'); a.lsr('R0', 16); a.stw('P1', 64 + o, 'R0')
    a.add7('P0', 4)
    a.label('cg_e'); a.add7('P1', 2)
    a.add7('P0', 8)
    a.ld32('R0', 'FP', -8); a.add7('R0', 16); a.st32('FP', -8, 'R0'); a.li('R1', 128); a.cmp('R0', '<', 'R1'); a.if_far('cg_rows')
    a.ld32('R0', 'FP', -4); a.unlink(); a.pop(4, 3); a.rts()


def ch_open(a, X):
    # end of fx_open: R0 encoder, R1 info, R2 and the caller's stack arguments are kept -> stock set-up
    a.label('cc_open')
    a.push(4, None); a.link(0x10); a.mov('R4', 'R0'); a.mov('R5', 'R1'); a.mov('R6', 'R2')
    a.li('R7', 0)
    a.li('R0', -0x360); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0')                     # the shot's record
    a.ldb('R0', 'P0', 0x136, signed=True); a.li('R1', fl.LOOK_T - 15); a.cmp('R0', '<', 'R1'); a.if_cc('co_s')       # no look (tools/filmlook.py lk_is)
    a.ldb('R0', 'P0', 0x137, signed=True); a.call('cc_off'); a.cmp('R0', '==', 0); a.if_cc('co_s'); a.mov('R7', 'R0')
    a.li('P0', OBJ_PTR); a.ld32('R0', 'P0', 0); a.li('R1', 0); a.li('R2', 0); a.st32('SP', 0xc, 'R1'); a.call(fl.GET)   # = LUTS + hdr[1]
    a.cmp('R0', '==', 0); a.if_cc('co_0')
    a.add('R7', 'R7', 'R0'); a.li('R1', fl.TABS); a.sub('R7', 'R7', 'R1'); a.jump_s('co_s')
    a.label('co_0'); a.li('R7', 0)
    a.label('co_s'); a.la('P0', 'cc_tab'); a.st32('P0', 0, 'R7')
    a.mov('R0', 'R4'); a.mov('R1', 'R5'); a.mov('R2', 'R6'); a.unlink(); a.pop(4, None); a.jump_l(fx.STOCK_SETUP)

    # cc_off(R0 = saturation byte of the shot) -> R0 = place of the look's table in LUTS, 0 = none; R1, P0, P1 used
    a.label('cc_off')
    a.add7('R0', -fl.LOOK_M); a.li('R1', NLOOK); a.cmp('R0', '<u', 'R1'); a.if_cc('cf_0', neg=True)
    a.mov('P1', 'R0'); a.la('P0', 'cc_place'); a.idx('P0', 'P0', 'P1', 2); a.ld32('R0', 'P0', 0); a.rts()
    a.label('cf_0'); a.li('R0', 0); a.rts()
    a.align(4); a.label('cc_place'); a.data(struct.pack(f'<{NLOOK}I', *fix_places()[0]))

    # in lt_mat (tools/thumbpair.py): R0 = pair of matrices in LUTS or 0, R1 = 5 cs + saturation byte, P3 = thumbproc.
    # The caller stores R0 at [P1] next.
    a.label('lt_new')
    a.link(0x10); a.st32('FP', -4, 'R0'); a.li('R3', 0); a.cmp('R0', '==', 0); a.if_cc('ln_s')
    a.ld32('P0', 'P3', 0x4200); a.ldb('R0', 'P0', 0x137, signed=True); a.mov('R2', 'R0')
    a.ldb('R1', 'P0', 0x13a, signed=True); a.add('R2', 'R2', 'R1'); a.shl('R1', 2); a.add('R2', 'R2', 'R1'); a.li('R1', 36); a.mul('R2', 'R1')
    a.call('cc_off'); a.cmp('R0', '==', 0); a.if_cc('ln_s')
    a.ld32('R3', 'FP', -4); a.sub('R3', 'R3', 'R2'); a.li('R1', tp.HDR2); a.sub('R3', 'R3', 'R1'); a.add('R3', 'R3', 'R0')        # LUTS + place
    a.label('ln_s'); a.la('P0', 'lt_tab'); a.st32('P0', 0, 'R3')
    a.li('P1', X['lt_cur']); a.ld32('R0', 'FP', -4); a.unlink(); a.rts()


def ch_thumb(a, X):
    # in lt_line, after a pixel: R, G, B at P0 - 3; then its two pointer steps. R0-R7, P2 free there
    a.label('lt_fix')
    a.la('P2', 'lt_tab'); a.ld32('R0', 'P2', 0); a.cmp('R0', '==', 0); a.if_cc('lf_go', neg=True)
    a.add7('P4', 6); a.add7('P5', 3); a.rts()
    a.label('lf_go')
    a.push(None, 3); a.link(0x20); a.mov('P4', 'R0'); a.mov('P5', 'P0')
    for r, o in (('R5', -3), ('R6', -2), ('R7', -1)): a.ldb(r, 'P5', o)
    def dot(d, ks):
        for i, (r, k) in enumerate(zip(('R5', 'R6', 'R7'), ks)):
            a.li('R0', k); a.mul('R0', r)
            if i: a.add(d, d, 'R0')
            else: a.mov(d, 'R0')
    dot('R4', THY); a.li('R0', 1024); a.add('R4', 'R4', 'R0'); a.lsr('R4', 11); a.li('R0', 2047); a.min_('R4', 'R4', 'R0')
    dot('R2', THB); dot('R3', THR); a.li('R0', 2048); a.li('R1', 512)
    for r in ('R2', 'R3'): a.add(r, r, 'R0'); a.asr(r, 12); a.add(r, r, 'R1')
    a.shl('R3', 16); a.or_('R2', 'R2', 'R3')
    a.li('R6', 0x000f000f); a.call('cc_look')
    a.li('R7', 127); a.mov('R4', 'R0'); a.lsr('R4', 4); a.and_('R4', 'R4', 'R7'); a.add7('R4', -64)                    # dCr
    a.mov('R3', 'R0'); a.lsr('R3', 15); a.and_('R3', 'R3', 'R7'); a.add7('R3', -64)                                  # dCb
    a.lsr('R0', 26); a.add7('R0', -32); a.mov('R5', 'R0')                                                            # dY
    a.li('R6', 255); a.li('R7', 0)
    for i, (kb, kr) in enumerate(BACK):
        a.li('R0', 8192)
        for k, r in ((kb, 'R3'), (kr, 'R4')):
            if k: a.li('R1', k); a.mul('R1', r); a.add('R0', 'R0', 'R1')
        a.asr('R0', 14); a.add('R0', 'R0', 'R5'); a.ldb('R1', 'P5', i - 3); a.add('R0', 'R0', 'R1'); a.max_('R0', 'R0', 'R7'); a.min_('R0', 'R0', 'R6'); a.stb('P5', i - 3, 'R0')
    a.mov('P0', 'P5'); a.unlink(); a.pop(None, 3); a.add7('P4', 6); a.add7('P5', 3); a.rts()


def ch_data(a, X):
    a.align(4); a.label('lt_tab'); a.data(bytes(4))               # correction table of the small picture being made
    a.label('o_look6')                                            # option list of 仿色: text, value, 0, 0x100, 0
    a.data(lambda: b''.join(struct.pack('<5I', t or a.addr('t_5207'), i, 0, 0x100, 0) for i, t in enumerate(X['names'] + [0])) + bytes(20), 140)
    a.label('t_5207'); a.data(D49['new']['name'].encode() + b'\0'); a.align(4)
    a.label('lk_mats10'); a.data(b''.join(struct.pack('<9h', *[(x + y) // 2 for ra, rb in zip(*p) for x, y in zip(ra, rb)]) for p in matrices()))
    a.align(4)


CHUNKS = [(ch_get, 1), (ch_open, 2), (ch_thumb, 0), (ch_data, 3), (ch_look, 4)]


def assemble(X):
    RAsm.G = {}; asms = []
    for c, r in CHUNKS:
        a = LAsm(REGS[r][0]); c(a, X); a._layout(); RAsm.G.update(a.labels); asms.append((REGS[r], a, c.__name__[3:]))
    out = []
    for (lo, hi), a, nm in asms:
        code = a.assemble(); a.verify(); assert lo + len(code) <= hi, (nm, len(code), hi - lo); out.append((lo, hi, code, nm, len(a.listing)))
    return out, dict(RAsm.G)


def find(img, pat, what, lo=BASE, hi=None, n=1, step=2):
    hit = []; i = img.find(pat, lo - BASE, None if hi is None else hi - BASE)
    while i >= 0:
        if i % step == 0: hit.append(i + BASE)
        i = img.find(pat, i + 1, None if hi is None else hi - BASE)
    assert len(hit) == n, (what, [hex(h) for h in hit]); return hit[0] if n == 1 else hit


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    d = os.path.dirname(os.path.abspath(base_mod))
    # ---- what is there
    fx_get, fx_open = word(img, fx.SLOT_GET), call_target(img, fx.SITE_OPEN)
    s_get = fx_get + 4; assert call_target(img, s_get) == fx.STOCK_GET and img[s_get + 1 - BASE] in (0xe2, 0xe3)
    s_open = [x for x in range(fx_open, fx_open + 0x200, 2) if struct.unpack_from('<H', img, x - BASE)[0] >> 8 == 0xe2 and call_target(img, x) == fx.STOCK_SETUP]
    assert len(s_open) == 1; s_open = s_open[0]
    lk_sat = call_target(img, 0x370b2); lt_mat = call_target(img, tp.MAT)
    L48 = tp.code(0x80000, 0x80000)[0].labels; assert L48['lt_mat'] == lt_mat
    # old option list of 仿色
    t_neg = find(img, b'Negative\0', 'Negative', step=1); lists = []
    for x in range(0, len(img) - 120, 4):
        w = struct.unpack_from('<25I', img, x)
        if w[10] == t_neg and all(w[5 * i + 1] == i and w[5 * i + 3] == 0x100 for i in range(5)): lists.append(x + BASE)
    assert len(lists) == 1, lists; o_look = lists[0]; names = [word(img, o_look + 20 * i) for i in range(5)]; assert at(o_look + 100, 20) == bytes(20)
    X = dict(names=names, lt_cur=L48['lt_cur'])
    out, G = assemble(X)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    inside = lambda t: any(lo <= t < hi for lo, hi in REGS)                  # nothing of steps 1-48 calls or points into the space used here
    for a0, b in spans:
        for x in range(a0, b - 3, 2):
            h, l = struct.unpack_from('<HH', img, x - BASE)
            assert not (h >> 8 in (0xe2, 0xe3) and inside(call_target(img, x))), hex(x)
            if h & 0xfff0 in (0xe100, 0xe140) and x + 8 <= b:
                h2, l2 = struct.unpack_from('<HH', img, x + 4 - BASE)
                if h2 == h ^ 0x40: assert not inside(l2 << 16 | l if h2 & 0x40 else l << 16 | l2), hex(x)
        for x in range(a0 + 3 & ~3, b - 3, 4): assert not inside(word(img, x)), hex(x)
    for lo, hi, code, nm, _ in out:
        assert all(b <= lo or a >= lo + len(code) for a, b in spans) and at(lo, len(code)) == stock[lo - BASE:lo - BASE + len(code)]
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(lo, len(code)).hex(), 'new': code.hex(), 'note': f'第 49 步：{nm}（{len(code)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})

    def site(addr, old, fn, note):
        c = Asm(addr); fn(c); b = c.assemble(); c.verify(); assert at(addr, len(old)) == old and len(b) == len(old), (hex(addr), note, at(addr, len(old)).hex(), old.hex(), b.hex())
        put(m, addr, old, b, '第 49 步：' + note)
    # ---- JPEG
    site(s_get, at(s_get, 4), lambda c: c.call(G['cc_get']), '取下一块像素：先经过 cc_get（颜色修正）')
    site(s_open, at(s_open, 4), lambda c: c.jump_l(G['cc_open']), '开始编码前找这张照片的修正表')
    # ---- settings bytes: 5 matrices per colour space
    ldb = bits(lambda a: a.ldb('R0', 'P5', 0x448, signed=True)); x = find(img, ldb, 'lk_sat', lk_sat, lk_sat + 0x30)
    site(x, ldb, lambda c: (c.li('R0', 0), c.nop()), '饱和度字节：每个色彩空间 5 对矩阵')
    # ---- small picture: mean matrix table of step 45 (not shown since step 48, kept right)
    lk_mat = jump_after(img, lt_mat)
    lim = bits(lambda a: (a.li('R2', 8), a.cmp('R1', '<u', 'R2'))); x = find(img, lim, 'lk_mat limit', lk_mat, lk_mat + 0x60)
    site(x, lim, lambda c: (c.li('R2', 2 * NLOOK), c.cmp('R1', '<u', 'R2')), '小图平均矩阵：10 个')
    mul = bits(lambda a: (a.li('R2', 18), a.mul('R1', 'R2'))); x = find(img, mul, 'lk_mat table', lk_mat, lk_mat + 0x60) + len(mul)
    w = struct.unpack_from('<4H', img, x - BASE); assert (w[0], w[2]) == (0xe109, 0xe149)
    site(x, at(x, 8), lambda c: (c.lo('P1', G['lk_mats10'] & 0xffff), c.hi('P1', G['lk_mats10'] >> 16)), '小图平均矩阵换成新表')
    # ---- small picture: correction
    la = bits(lambda a: (a.lo('P1', L48['lt_cur'] & 0xffff), a.hi('P1', L48['lt_cur'] >> 16))); x = find(img, la, 'lt_set', lt_mat, lt_mat + 0x90)
    site(x, la, lambda c: (c.call(G['lt_new']), c.nop(), c.nop()), '小图：找修正表')
    st = bits(lambda a: (a.add7('P4', 6), a.add7('P5', 3))); x = find(img, st, 'lt_line step', tp.REG[0], tp.REG[1])
    site(x, st, lambda c: c.call(G['lt_fix']), '小图：每个像素加颜色修正')
    # ---- menu
    old = struct.pack('<I', o_look)
    for x in find(img, old, 'o_look', n=2): put(m, x, old, struct.pack('<I', G['o_look6']), '第 49 步：仿色选项 6 项（加 5207）')
    lim = bits(lambda a: (a.li('R0', 5), a.cmp('R3', '==', 1))); x = find(img, lim, 'fm_disp')
    site(x, lim, lambda c: (c.li('R0', 6), c.cmp('R3', '==', 1)), '仿色取值 0–5')               # shared with the date: its list has no value 5, fx_open and fm_put refuse it
    a0 = bits(lambda a: a.cmp('R1', '<u', 5)); x = find(img, bits(lambda a: (a.and_('R1', 'R1', 'R0'), a.cmp('R1', '<u', 5))), 'fm_put') + 2
    site(x, a0, lambda c: c.cmp('R1', '<u', 6), '读设置：仿色 0–5')
    # ---- LUTS
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    luts = make_luts(open(os.path.join(d, LUTS_IN), 'rb').read())
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), LUTS_OUT), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(sum(o[4] for o in out), 'instructions verified;', [(o[3], hex(o[0]), len(o[2]), 'of', o[1] - o[0]) for o in out])
    print({k: hex(v) for k, v in G.items() if k.split('_')[0] in ('cc', 'lt', 'o', 'lk')}, 'LUTS', len(luts), 'archive left', 0x400000 - ARCHIVE46 - len(luts) + 551104, [hex(v) for v in fix_places()[0]])
    return G


def jump_after(img, lt_mat):
    """target of lt_mat's last JUMP.L (lk_mat)"""
    for x in range(lt_mat, lt_mat + 0xa0, 2):
        if struct.unpack_from('<H', img, x - BASE)[0] >> 8 in (0xe2,) and img[x - 2 - BASE:x - BASE] == b'\x00\x00' and img[x - 4 - BASE:x - 2 - BASE] == b'\x01\xe8': return call_target(img, x)
    raise SystemExit('lt_mat: no jump')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
