#!/usr/bin/env python3
"""Step 124 (the owner, 2026-12-25: 「做第 124 版」): the red halo of 800T also around lamps that are not burnt out, in dark scenes only.

Idea: GitHub PR #7 by ZexinLiu725 (his step 94). The light source table of the halo (step 64) is zero below 35 % of full scale, so at
night many lamps have no halo. The PR raises the value of cells that are brighter than their surroundings before the table. Checked with
468 real photos it did more than that, so two of its rules are different here:
- "dark scene" was: mean of the raw values below 50 of 255. Real photos are nearly all below that (459 of 468), daylight too: red edges on
  branches, window frames, stones. Now: the camera's own scene brightness Bv (settings bytes 0x21/0x22, 1/256 EV, as in step 102):
  the whole gain up to Bv 1, none from Bv 2 (from there on the owner's photos are mostly shade in daylight and dusk: the sky between leaves
  must not get redder; at night so much light burns the lamps out anyway). The mean still ends the gain in a picture that is bright all over.
- "surroundings" were: the mean of 8 points 6 cells away (about 100 pixels). At the edge of a large bright area half of them are dark, so
  pale clothes in lamp light got a red outline. Now: the brightest of the 8, so only spots smaller than about 6 cells get the gain.
  Points outside the picture: the one on the other side is taken.

per cell: v = smallest of raw R, G, B, 8 bits;  extra = min(448, (50 - mean) * 16) * weight(Bv) / 256
          gate = clip((v - brightest of the 8 - 8) * 10, 0, 256);  v' = min(255, v + ((v - 54) * extra / 256) * gate / 256)  for v > 54
Everything after the table (blur, colours, laying over) is as before. No gain: the same bytes as build 123.

Code: hs_end (step 64) notes the record of the shot (0x59fa0) and its loop over the source table (0x5a022) becomes a jump. New code in
unused stock functions (tools/freespace.py). model() is bit exact with the code (tools/haloadapt124test.py).

    python3 tools/haloadapt124.py mods/m9-plus/mod-menu123.json mods/m9-plus/mod-menu124.json
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import halo
import look800 as l8
from filmfx import FAsm
from freespace import free
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 124 步：800T 暗场景里的小灯也有红晕（GitHub PR #7 的思路，ZexinLiu725）'
W, H = l8.W, l8.H
MEAN, GAIN, FLOOR, RAD, OVER, SLOPE = 50, 448, 54, 6, 8, 10
BV0 = 2 * 256                                                  # no gain from Bv 2; the whole gain from Bv 1 down
REC_SITE, REC_OLD = 0x59fa0, bytes.fromhex('28e58010')         # P0 = [P5 + 0x4200], the record
LOOP_SITE, LOOP_OLD = 0x5a022, bytes.fromhex('a2e00620')       # LSETUP of the loop over the source table
MID = halo.REGS[9][0]                                          # hs_mid
BVAT = 0x12c + 0x21                                            # in the record, s16 at an odd address


# ------------------------------------------------------------------ model
def extra(v, bv):
    """v: H x W cells, bv in 1/256 EV"""
    w = min(256, max(0, BV0 - bv)); return min(GAIN, max(0, (MEAN - (int(np.asarray(v, np.int64).sum()) >> 16)) * 16)) * w >> 8


def model(v, bv):
    v = np.asarray(v).astype(np.int64); x = extra(v, bv)
    if not x: return v
    y, c = np.arange(H), np.arange(W); up, dn = np.where(y < RAD, y + RAD, y - RAD), np.where(y > H - 1 - RAD, y - RAD, y + RAD); lf, rt = np.where(c < RAD, c + RAD, c - RAD), np.where(c > W - 1 - RAD, c - RAD, c + RAD)
    ring = np.max([v[a][:, b] for a in (up, y, dn) for b in (lf, c, rt) if not (a is y and b is c)], 0)
    g = np.clip((v - ring - OVER) * SLOPE, 0, 256); return np.where(v > FLOOR, np.minimum(255, v + (((np.maximum(v - FLOOR, 0) * x) >> 8) * g >> 8)), v)


def model_map(v, bv): return halo.model_map(model(v, bv))


# ------------------------------------------------------------------ code
def look(a):                                                   # R0 -> source table (P3) -> field (P5)
    a.mov('P1', 'R0'); a.idx('P1', 'P3', 'P1', 1); a.ldw('R0', 'P1', 0); a.sti('P5', 'R0', 2)


def c_rec(a, G):                                               # called at 0x59fa0
    a.ld32('P0', 'P5', 0x4200); a.st32('FP', -12, 'P0'); a.rts()


def c_in(a, G):
    """P4 cells, P5 field, P3 table, R7 = 214, P2 = 320, P0 = 16, FP - 12 record; FP - 12 .. - 28 are free from here to hs_lay"""
    a.ld32('P1', 'FP', -12); a.ldb('R0', 'P1', BVAT); a.ldb('R1', 'P1', BVAT + 1, signed=True); a.shl('R1', 8); a.or_('R0', 'R0', 'R1')
    a.li('R1', BV0); a.sub('R1', 'R1', 'R0'); a.cmp('R1', '<=', 0); a.if_cc('br_r')
    a.li('R0', 256); a.min_('R6', 'R1', 'R0')                                                                # R6 weight
    a.mov('P0', 'P4'); a.li('P1', l8.N); a.li('R0', 0); a.loop('su_c', 'su_e', 0, 'P1')
    a.label('su_c'); a.ldi('R1', 'P0', 1)
    a.label('su_e'); a.add('R0', 'R0', 'R1')
    a.li('P0', 16); a.lsr('R0', 16); a.li('R1', MEAN); a.sub('R1', 'R1', 'R0'); a.cmp('R1', '<=', 0); a.if_cc('br_r')
    a.shl('R1', 4); a.li('R0', GAIN); a.min_('R1', 'R1', 'R0'); a.mul('R1', 'R6'); a.lsr('R1', 8); a.cmp('R1', '==', 0); a.if_cc('br_r')
    a.st32('FP', -16, 'R1'); a.jump_l(G['ha_dark'])
    a.label('br_r'); a.loop('br_c', 'br_e', 0, 'P2')                                                          # no gain: the loop of step 64
    a.label('br_c'); a.ldi('R0', 'P4', 1); a.mov('P1', 'R0'); a.idx('P1', 'P3', 'P1', 1); a.ldw('R0', 'P1', 0)
    a.label('br_e'); a.sti('P5', 'R0', 2)
    a.add('P5', 'P5', 'P0'); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('br_r', neg=True)
    a.jump_l(MID)


def step(a, r, at, lim, unit):                                 # r = -unit, at < lim: +unit   (or the other way round for a negative unit)
    a.li(r, -unit); a.li('R1', lim); a.cmp(at, '<', 'R1') if unit > 0 else a.cmp(at, '<=', 'R1'); s = f'st_{r}_{lim}'; a.if_cc(s, neg=unit > 0); a.li(r, unit); a.label(s)


def c_dark(a, G):
    """R7 line, R6 column; FP - 20, - 24: way to the line above and below"""
    a.li('R7', 0)
    a.label('ha_y'); step(a, 'R0', 'R7', RAD, RAD * W); a.st32('FP', -20, 'R0'); step(a, 'R0', 'R7', H - 1 - RAD, -RAD * W); a.st32('FP', -24, 'R0'); a.li('R6', 0)
    a.label('ha_x'); a.ldi('R0', 'P4', 1); a.li('R1', FLOOR); a.cmp('R0', '<=', 'R1'); a.if_cc('ha_l')         # the table is 0 there
    a.jump_l(G['ha_ring'])
    a.label('ha_l'); look(a)
    a.add7('R6', 1); a.li('R1', W); a.cmp('R6', '==', 'R1'); a.if_cc('ha_x', neg=True)
    a.add7('P5', 16); a.add7('R7', 1); a.li('R1', H); a.cmp('R7', '==', 'R1'); a.if_cc('ha_y', neg=True)
    a.jump_l(MID)


def c_ring(a, G):
    """R0 value, P4 the cell after it -> R0 raised value"""
    step(a, 'R4', 'R6', RAD, RAD); step(a, 'R5', 'R6', W - 1 - RAD, -RAD); a.li('R2', 0)
    for off in (-20, -24, None):
        a.mov('R3', 'P4'); a.add7('R3', -1)
        if off: a.ld32('R1', 'FP', off); a.add('R3', 'R3', 'R1')
        for c in ('R4', 'R5') + ((None,) if off else ()):
            if c: a.add('R1', 'R3', c); a.mov('P0', 'R1')
            else: a.mov('P0', 'R3')
            a.ldb('R1', 'P0', 0); a.max_('R2', 'R2', 'R1')
    a.jump_l(G['ha_gate'])


def c_gate(a, G):
    a.sub('R1', 'R0', 'R2'); a.add7('R1', -OVER); a.cmp('R1', '<=', 0); a.if_cc('ga_x'); a.li('R2', SLOPE); a.mul('R1', 'R2'); a.li('R2', 256); a.min_('R1', 'R1', 'R2')
    a.mov('R3', 'R0'); a.add7('R3', -FLOOR); a.ld32('R2', 'FP', -16); a.mul('R3', 'R2'); a.lsr('R3', 8); a.mul('R3', 'R1'); a.lsr('R3', 8); a.add('R0', 'R0', 'R3'); a.li('R1', 255); a.min_('R0', 'R0', 'R1')
    a.label('ga_x'); a.jump_l(G['ha_l'])


CHUNKS = [('ha_in', c_in), ('ha_ring', c_ring), ('ha_dark', c_dark), ('ha_gate', c_gate), ('ha_rec', c_rec)]


def place(regions):
    G = dict({n: 0x90000 for n, _ in CHUNKS}, ha_l=0x90000)
    for _ in range(4):
        rs = [list(r) for r in regions]; out = []; new = {}
        for n, f in CHUNKS:
            p = FAsm(0x90000); f(p, G); k = len(p.assemble()); r = min((r for r in rs if r[0] + (-r[0]) % 4 + k <= r[1]), key=lambda r: r[1] - r[0]); lo = r[0] + (-r[0]) % 4
            a = FAsm(lo); f(a, G); b = a.assemble(); a.verify(); assert len(b) == k; out.append((lo, b, n, tuple(r))); r[0] = lo + k; new[n] = lo
            if 'ha_l' in a.labels: new['ha_l'] = a.labels['ha_l']
        if new == G: return out, G
        G = new
    raise SystemExit('placement did not settle')


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    out, G = place(free(base_mod, 32))
    for lo, b, n, r in out:
        s = slice(lo - BASE, lo - BASE + len(b)); assert img[s] == stock[s], hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': stock[s].hex(), 'new': b.hex(), 'note': f'第 124 步：{n}（{len(b)} 字节，没人调用的原厂代码，tools/freespace.py）'})
    def one(x, f): a = FAsm(x); f(a); b = a.assemble(); a.verify(); assert len(b) == 4; return b
    put(m, REC_SITE, REC_OLD, one(REC_SITE, lambda a: a.call(G['ha_rec'])), '第 124 步：记下这张照片的记录（ha_rec）'); put(m, LOOP_SITE, LOOP_OLD, one(LOOP_SITE, lambda a: a.jump_l(G['ha_in'])), '第 124 步：查光源表之前（ha_in）')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod, sum(len(b) for _, b, *_ in out), 'bytes:', ', '.join(f'{n} {lo:#x} {len(b)} of {r[1] - lo}' for lo, b, n, r in out))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
