#!/usr/bin/env python3
"""Step 112 (the owner, 2026-12-22: 「二次测光只改 DNG …… 这个改了 jpg 也要」, 「[曝光补偿 -2 档的] 也要提亮 一样的 不过可以打折 比如最多 1 档曝光」):
二次测光 now changes the JPG (and the small picture that is stored with it) by the same amount as the DNG's BaselineExposure.

- Amount: the rule of steps 101 / 108, with less for photos that are only somewhat dark (the owner on L1000664 and L1000725,
  2026-12-22: 「感觉这两个稍微有点亮 其他还好」): half of what is missing, at most 0.5 EV; from 2 EV too dark on slowly more, up
  to 1.2 EV (remeter91model.up112). 6 of the owner's 459 shots change against step 108. Also new: a shot taken with a negative exposure compensation ([rec + 0x3fc] < 0, the
  value that goes into EXIF ExposureBiasValue) is brightened by at most 1 EV instead of 1.2 (DNG and JPG alike).
- Where: the white-balance stage of the image chip, on the 14-bit raw data. In exposure mode it computes, per RGGB quad,
      gR = (R' S) >> 16,  gB = (B' S) >> 16,  gG = S >> 2                (Q12)
      R = ((r - black) gR) >> 12, B and G the same;  clipped channels rebuilt as in step 51;  knee and clamp of step 78
  so the highlights are folded in, not cut off (also with 动态范围优化 off; needed when a picture is darkened: a clipped
  green would come out lower than red and blue). Tables, looks, noise reduction, 增强 (step 104) work on the result.
- How the chip knows: Leica's gains always hold one that is exactly 1.0 (0x4000). "No gain is 1.0" is never sent (the stock code
  would write black), so it now means: green field = S = 2^c in Q14 (times the green gain), red / blue = gains relative to
  green, never 0x4000. S is never 0x4000 / 0x4001. Without a correction every byte sent and every result is as before.
- c is kept per shot (rx_tab, 7 record slots): the JPG is made later than the next shot's metering.
- |c| < 8 / 256 EV and shots without a JPG: nothing changes on the JPG side (a DNG-only shot is played back from the DNG, its
  small picture must not be brighter).
- The level of 动态范围优化 stays the one of the uncorrected shot: on the owner's 459 shots it is never higher than
  the level of the corrected brightness, so nothing is lifted twice.
- A picture that is not stored yet: with a correction the raw data are not drawn over the small picture (as with a look, step 55).

BF547: rx_meas (0xb00c8, replaces rm_meas), rx_put, rx_exp, rx_end (0xb023c, calls hl_end), rx_pix (behind hlpix), ex_send / ex_rel (the
tail jump 0x3a036 of fsf_job_fill_fileinfo), rx_un / rx_uz (unsaved pictures), rx_tab (data).
BF561: 2 bytes + a jump in the Process_WB slot, new code after step 99's in the never-run variant 0.

    python3 tools/remjpg112.py BASE.json OUT.json          test: tools/remjpg112test.py OUT.json
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
import hlfast99 as F
import hlrec
import remeter101 as S1
import remeter91model as RM
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 112 步：二次测光也改 JPG 和小预览图（在图像芯片的白平衡一步按原始数据调亮度）；曝光补偿为负的照片最多提亮 1 档'
MEAS_SITE, END_SITE, SEND_SITE, SEND = 0xb00c8, 0xb023c, 0x3a036, 0x6d0a0
HLPIX, HL_CUR, UDIV = 0x7e8ee, 0x7e89c, 0xb4a4c
UNSTORED, UN_ENTRY, UZ_LOOK, LOOK = 0x5bf90, bytes.fromhex('e30500e81b00'), 0xc1b8c, 0xc0a6c
ONE, DEAD = 0x4000, 8                                          # 1.0 in Q14; |c8| below this: no change of the JPG
NEGCAP = 256                                                   # at most +1 EV after a negative exposure compensation


# ------------------------------------------------------------------ models (bit exact)
def capped(c8, bias): return min(c8, NEGCAP) if bias < 0 else c8


def exp14(c8):
    """2 ^ (c8 / 256) in Q14 (error < 0.3 %), 1.0 inside the dead zone"""
    if abs(c8) < DEAD: return ONE
    n = c8 + 256; f = n & 255
    return ((16384 + (((22 * f + 10753) * f) >> 8)) << (n >> 8)) >> 1


def sent(gains, s):
    """the three gain fields sent to the image chip for a JPG with exposure s (Q14); gains = Leica's R, G, B"""
    r, g, b = gains
    if s == ONE: return None
    rel = lambda w: ONE + 1 if (w << 14) // g == ONE else min((w << 14) // g, 0xffff)
    v = min((s * g) >> 14, 0xfffe)
    return rel(r), (0x4002 if v in (0x4000, 0x4001) else v), rel(b)


def quad(r, g1, g2, b, fields, blk):
    """raw values (black included) -> the four outputs of the white-balance stage in exposure mode"""
    r, g1, g2, b = (np.asarray(v, np.int64) for v in (r, g1, g2, b)); gr, s, gb = fields; T = hlrec.T_RAW
    gR, gG, gB = (gr * s) >> 16, s >> 2, (gb * s) >> 16
    R, B = ((r - blk) * gR) >> 12, ((b - blk) * gB) >> 12
    B = np.where(b >= T, np.maximum(B, R), B); R = np.where(r >= T, np.maximum(R, B), R); m = (R + B) >> 1
    G = [np.where(g >= T, np.maximum(((g - blk) * gG) >> 12, m), ((g - blk) * gG) >> 12) for g in (g1, g2)]
    return [np.clip(hlrec.knee(v) + blk, 0, 0x3fff) for v in (R, *G, B)]


def thumb(src, shade, gains, s):
    """the small picture's three channel values (16 bit); as hlrec.thumb, all three gains times s"""
    u = np.minimum((np.asarray(src, np.int64) * shade) >> 6, 0xffff) >> 2; g = [(w * s) >> 14 for w in gains]; T = hlrec.T_TH
    R, G, B = ((u[..., i] * g[i]) >> 14 for i in range(3))
    B = np.where(u[..., 2] >= T, np.maximum(B, R), B); R = np.where(u[..., 0] >= T, np.maximum(R, B), R)
    G = np.where(u[..., 1] >= T, np.maximum(G, (R + B) >> 1), G)
    return np.stack([np.clip(hlrec.knee(v), 0, 0x3fff) << 2 for v in (R, G, B)], -1)


# ------------------------------------------------------------------ BF547
def rx_tab(a, G):
    a.label('rx_tab'); a.data(b'\x00\x40' * 8)                  # S of the shot in record slot 0..6
    a.label('rx_dif'); a.data(bytes(4))                        # S - 1.0 of the latest shot


def slot_s(a, rec, off, d):                                    # d = &rx_tab[slot] in P1; rec + off = slot number
    a.ld32(d, rec, off); a.shl(d, 1); a.mov('P1', d); a.li('P0', a.G['rx_tab']); a.add('P1', 'P1', 'P0')


def rx_meas(a, G):                                             # in the place of rm_meas (step 101): R0-R2 = arguments of the next function, P3 = object
    a.label('rx_meas')
    a.link(0x1c); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2')
    a.li('P0', G['rm_on']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('m_set')
    a.ld32('R0', 'P3', 0x4200); a.call(G['rm_calc'])
    a.ld32('P2', 'P3', 0x4200)
    a.ld32('R1', 'P2', 0x3fc); a.li('R2', NEGCAP); a.cmp('R1', '<', 0); a.if_cc('m_c', neg=True)
    a.cmp('R2', '<', 'R0'); a.movcc('R0', 'R2')
    a.label('m_c')
    a.li('P0', G['rm_last']); a.st32('P0', 0, 'R0')
    a.ld32('R1', 'P2', 0x498); a.mul('R1', 'R0'); a.asr('R1', 8)
    a.ld32('R2', 'P2', 0x494); a.add('R2', 'R2', 'R1'); a.st32('P2', 0x494, 'R2')
    a.ld32('R1', 'P2', 0xc); a.cmp('R1', '==', 0); a.movcc('R0', 'R1')          # no JPG is written
    a.label('m_set')
    a.call(G['rx_put'])
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -12)
    a.unlink(); a.jump_l(G['prev_meas'])


def rx_put(a, G):                                              # R0 = c8 for the JPG, P3 = object -> S into this shot's slot
    a.label('rx_put')
    a.link(0xc); a.call(G['rx_exp'])
    a.ld32('P2', 'P3', 0x4200); slot_s(a, 'P2', 0x35c, 'R1'); a.stw('P1', 0, 'R0')
    a.li('R1', ONE); a.sub('R0', 'R0', 'R1'); a.li('P0', G['rx_dif']); a.st32('P0', 0, 'R0'); a.unlink(); a.rts()


def rx_exp(a, G):                                              # R0 = c8 (-256..307) -> 2 ^ (c8 / 256), Q14; R1-R3 changed
    a.label('rx_exp')
    a.mov('R1', 'R0'); a.add7('R1', DEAD - 1); a.li('R2', 2 * DEAD - 1); a.cmp('R1', '<u', 'R2'); a.li('R2', ONE); a.if_cc('e_r')
    a.li('R1', 256); a.add('R0', 'R0', 'R1'); a.li('R1', 255); a.and_('R1', 'R0', 'R1'); a.asr('R0', 8)
    a.li('R2', 22); a.mul('R2', 'R1'); a.li('R3', 10753); a.add('R2', 'R2', 'R3'); a.mul('R2', 'R1'); a.lsr('R2', 8)
    a.li('R3', ONE); a.add('R2', 'R2', 'R3')
    a.label('e_l'); a.cmp('R0', '<=', 0); a.if_cc('e_d'); a.shl('R2', 1); a.add7('R0', -1); a.jump_s('e_l')
    a.label('e_d'); a.lsr('R2', 1)
    a.label('e_r'); a.mov('R0', 'R2'); a.rts()


def rx_end(a, G):                                              # end of thumbproc_compute_awb: R0 = record, P3 = object, its gains final
    a.label('rx_end')
    a.link(0x10); a.st32('FP', -4, 'R0'); a.call(G['hl_end'])
    a.ld32('P2', 'FP', -4); slot_s(a, 'P2', 0x35c, 'R1'); a.ldw('R2', 'P1', 0)
    a.li('R1', ONE); a.cmp('R1', '==', 'R2'); a.if_cc('n_r')
    a.li('P0', HL_CUR); a.li('R0', 1); a.st32('P0', 0, 'R0')      # the small picture is made with rx_pix
    a.mov('P2', 'P3'); a.li('P1', 0x42b0); a.add('P2', 'P2', 'P1'); a.li('R3', 3)
    a.label('n_l'); a.ld32('R1', 'P2', 0); a.mul('R1', 'R2'); a.lsr('R1', 14); a.st32('P2', 0, 'R1')
    a.add7('P2', 4); a.add7('R3', -1); a.cmp('R3', '==', 0); a.if_cc('n_l', neg=True)
    a.label('n_r'); a.unlink(); a.rts()


def rx_up(a, G):                                               # called in rm_rule: R7 = x8 > 0 -> up112(x8); R1, R2 changed
    a.label('rx_up')
    a.mov('R1', 'R7'); a.asr('R1', 1); a.li('R2', 128); a.cmp('R2', '<', 'R1'); a.movcc('R1', 'R2')
    a.li('R2', 512); a.sub('R7', 'R7', 'R2'); a.li('R2', 0); a.cmp('R7', '<', 'R2'); a.movcc('R7', 'R2')
    a.li('R2', 180); a.mul('R7', 'R2'); a.asr('R7', 8); a.add('R7', 'R7', 'R1'); a.rts()


def rx_pix(a, G):
    """hlpix of step 51 with a gain for green: R4, R5, R6 = shaded r, g, b (14 bit), P1 = object -> rebuilt, knee, x 4"""
    mx = lambda d, x, y: a._emit(4, lambda pc: [0xc407, int(d[1]) << 9 | int(x[1]) << 3 | int(y[1])], f'{d} = MAX ({x}, {y});')
    a.label('rx_pix')
    a.link(0); a.li('R7', hlrec.T_TH)
    a.ld32('R0', 'P1', 0x42b0); a.mov('R2', 'R4'); a.mul('R2', 'R0'); a.lsr('R2', 14)
    a.ld32('R0', 'P1', 0x42b8); a.mov('R3', 'R6'); a.mul('R3', 'R0'); a.lsr('R3', 14)
    a.cmp('R7', '<=', 'R6'); mx('R0', 'R3', 'R2'); a.movcc('R3', 'R0')
    a.cmp('R7', '<=', 'R4'); mx('R0', 'R2', 'R3'); a.movcc('R2', 'R0')
    a.add('R1', 'R2', 'R3'); a.asr('R1', 1)
    a.cmp('R7', '<=', 'R5')
    a.ld32('R0', 'P1', 0x42b4); a.mul('R5', 'R0'); a.lsr('R5', 14); mx('R0', 'R5', 'R1'); a.movcc('R5', 'R0')
    for src, dst in (('R2', 'R4'), ('R5', 'R5'), ('R3', 'R6')):
        a.mov('R0', src); a.call(G['kn']); a.mov(dst, 'R0')
    a.unlink(); a.rts()


def ex_send(a, G):                                             # R0-R2 = arguments of bfif_send_capture_settings; R1 = settings block = record + 0x12c
    a.label('ex_send')
    a.push(4, 5); a.link(0xc); a.mov('R4', 'R0'); a.mov('R5', 'R1'); a.mov('R6', 'R2'); a.mov('P5', 'R1')
    a.ldb('R0', 'P5', 4); a.cmp('R0', '==', 3); a.if_cc('s_go', neg=True)                          # only JPG jobs
    slot_s(a, 'P5', 0x230, 'R0'); a.ldw('R7', 'P1', 0); a.li('R0', ONE); a.cmp('R0', '==', 'R7'); a.if_cc('s_go')
    for src, dst in ((0x2e0, 0xf), (0x2f0, 0x13)):                 # red, blue
        a.ldw('R0', 'P5', src); a.call(G['ex_rel']); a.stb('P5', dst, 'R0'); a.lsr('R0', 8); a.stb('P5', dst + 1, 'R0')
    a.ldw('R0', 'P5', 0x2e8); a.mul('R0', 'R7'); a.lsr('R0', 14)
    a.li('R1', 0xfffe); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')
    a.li('R1', ONE); a.li('R2', 0x4002); a.sub('R1', 'R0', 'R1'); a.li('R3', 2); a.cmp('R1', '<u', 'R3'); a.movcc('R0', 'R2')
    a.stb('P5', 0x11, 'R0'); a.lsr('R0', 8); a.stb('P5', 0x12, 'R0')
    a.label('s_go')
    a.mov('R0', 'R4'); a.mov('R1', 'R5'); a.mov('R2', 'R6'); a.unlink(); a.pop(4, 5); a.jump_l(SEND)


def ex_rel(a, G):                                              # R0 = a gain, P5 = settings block -> relative to green, never exactly 1.0
    a.label('ex_rel')
    a.link(0xc); a.ldw('R1', 'P5', 0x2e8); a.shl('R0', 14); a.call(UDIV); a.unlink()
    a.li('R1', 0xffff); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')
    a.li('R1', ONE); a.li('R2', ONE + 1); a.cmp('R0', '==', 'R1'); a.movcc('R0', 'R2'); a.rts()


def rx_un(a, G):                                               # entry of unstored_render (uz_un of step 55 + a corrected shot); all arguments kept
    a.label('rx_un')
    a.li('P1', LOOK); a.ld32('R3', 'P1', 0); a.cmp('R3', '==', 0); a.if_cc('u_s', neg=True)
    a.li('P1', G['rx_dif']); a.ld32('R3', 'P1', 0); a.cmp('R3', '==', 0); a.if_cc('u_s', neg=True)
    a.data(UN_ENTRY); a.jump_l(UNSTORED + 6)
    a.label('u_s'); a.li('R0', 0); a.rts()


def rx_uz(a, G):                                               # in uz_render: R0 = not 0 when the unsaved picture must be the small one
    a.label('rx_uz')
    a.li('P0', LOOK); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('z_r', neg=True)
    a.li('P0', G['rx_dif']); a.ld32('R0', 'P0', 0)
    a.label('z_r'); a.rts()


CHUNKS = [rx_tab, rx_meas, rx_put, rx_exp, rx_up, rx_end, rx_pix, ex_send, ex_rel, rx_un, rx_uz]
LABELS = [c.__name__ for c in CHUNKS] + ['rx_dif']


def place(G, regions):
    """-> {name: (address, code)}; G gets the labels"""
    G.update({k: 0x100000 for k in LABELS}); out = {}

    def asm(fn, lo):
        a = Asm(lo); a.G = G; fn(a, G); return a
    size = {fn.__name__: len(asm(fn, 0x100000).assemble()) for fn in CHUNKS}; regions = [list(r) for r in regions]
    for fn in sorted(CHUNKS, key=lambda f: -size[f.__name__]):
        n = size[fn.__name__]; r = min((r for r in regions if r[1] - r[0] >= n), key=lambda r: r[1] - r[0]); lo = r[0]; r[0] = (lo + n + 3) & ~3
        a = asm(fn, lo); a.assemble(); G.update({k: v for k, v in a.labels.items() if k in LABELS}); out[fn.__name__] = lo
    for fn in CHUNKS:
        a = asm(fn, out[fn.__name__]); c = a.assemble(); a.verify(); assert len(c) == size[fn.__name__]; out[fn.__name__] = (a.org if hasattr(a, 'org') else out[fn.__name__], c)
    return out


def names(img):
    """addresses of the functions this step works with, read from the build itself"""
    G = {'rm_meas': call_target(img, MEAS_SITE), 'hl_end': call_target(img, END_SITE), 'kn': HL_CUR + 4}
    x = G['rm_meas']; at = lambda p, k: bytes(img[p - BASE:p - BASE + k])
    P0 = lambda p: int.from_bytes(at(p + 2, 2), 'little') | int.from_bytes(at(p + 6, 2), 'little') << 16
    G['rm_on'] = P0(x)
    calls = [p for p in range(x, x + 90, 2) if at(p + 1, 1) == b'\xe3' and at(p, 1) in (b'\x00', b'\xff')]
    G['rm_calc'] = call_target(img, calls[0]); G['rm_last'] = P0(calls[0] + 4)
    return G


# ------------------------------------------------------------------ BF561
FR = 16                                                         # own stack: TR, TB, TG, gG


def x2_addr(wb): return (F.x_addr(wb) + len(F.x_code(wb)[0]) + 3) & ~3


def knees(a):
    """called from x2_code; they lie behind the slot's code, where there is room"""
    K1, C1, K2P, C2 = hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2; h = F._h(a); mx, mn, spl = h['mx'], h['mn'], h['spl']
    a.label('gknee')                                                       # green: R0 raw, R1 = (R + B) / 2
    a.cmp('R5', '<=', 'R0'); spl('R3', 12); a.sub('R0', 'R0', 'R6'); a.mul('R0', 'R3'); a.asr('R0', 12); mx('R4', 'R0', 'R1'); a.movcc('R0', 'R4')
    a.label('knee')
    for k, c in ((K1, C1), (K2P, C2)):
        a.li('R4', k); a.cmp('R0', '<=', 'R4'); a.if_cc('kfin')
        a.sub('R3', 'R0', 'R4'); a.li('R4', c); a.mul('R3', 'R4'); a.asr('R3', 15); a.sub('R0', 'R0', 'R3')
    a.label('kfin')
    a.add('R0', 'R0', 'R6'); a.li('R4', 0x3fff); mn('R0', 'R0', 'R4'); a.li7('R4', 0); mx('R0', 'R0', 'R4'); a.rts()


def slot112(stock_fn, wb):
    """step 99's slot; its 'no gain is 1.0' branch ("R3 = R4") jumps to the new code"""
    old, hl, _ = F.slot_code(stock_fn, wb); a = Asm(wb); n = hl + 4
    b = Asm(0); b.mov('R3', 'R4'); mv = b.assemble()
    hits = [k for k in range(hlrec.PRO, hl, 2) if old[k:k + 2] == mv and old[k + 2] & 0xf0 == 0xb0 and old[k + 3] == 0xe0]    # followed by the LSETUP of the general loop
    assert len(hits) == 1 and not any(old[n:]), hits; i = hits[0]
    a.data(old[:i]); a.jump_s('ex'); a.data(old[i + 2:n]); a.label('ex'); a.jump_l(x2_addr(wb)); knees(a); c = a.assemble(); a.verify()
    assert len(c) <= hlrec.WB_SIZE; return c + bytes(hlrec.WB_SIZE - len(c)), i, a.labels['gknee'], a.labels['knee']


def x2_code(wb, gknee, knee):
    """exposure mode; entered with the slot's registers: R1 / P3 rows, [SP+0x24] columns, [SP+0x20] line step, R2 R5 R7 = red, S, blue,
    R6 black, P2 red, P1 P5 green, P0 blue, P4 = 4. Fast path as in step 99, with a gain on green too."""
    K1, C1, K2P, C2, T = hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2, hlrec.T_RAW
    a = Asm(x2_addr(wb)); h = F._h(a); ldx, stp, mx, mn, spl, sps, step, raw = (h[k] for k in ('ldx', 'stp', 'mx', 'mn', 'spl', 'sps', 'step', 'raw'))
    a.label('x2')
    a.add7('SP', -FR); raw([0x3107], 'R0 = RETS;'); sps(0x28 + FR, 'R0')
    a.mul('R2', 'R5'); a.lsr('R2', 16); a.mul('R7', 'R5'); a.lsr('R7', 16); a.lsr('R5', 2); sps(12, 'R5')
    a.li7('R0', 0); sps(0, 'R0'); sps(4, 'R0'); sps(8, 'R0')
    a.li('R1', 0x3fff); a.cmp('R6', '<=u', 'R1'); a.if_cc('go', neg=True)
    a.sub('R1', 'R1', 'R6'); a.li('R0', K1); mn('R4', 'R1', 'R0')                                          # K1'
    for g, off in (('R2', 0), ('R7', 4), ('R5', 8)):                    # number of raw values that stay below the knee
        L = f't{off}'
        a.li7('R1', 0); a.li7('R3', 1); a.shl('R3', 14)
        a.label(L)
        a.add('R0', 'R1', 'R3'); a.add7('R0', -1); a.sub('R0', 'R0', 'R6'); a.mul('R0', g); a.asr('R0', 12)
        a.cmp('R0', '<=', 'R4'); a.add('R0', 'R1', 'R3'); a.movcc('R1', 'R0')
        a.lsr('R3', 1); a.cmp('R3', '==', 0); a.if_cc(L, neg=True)
        a.li('R0', T); mn('R1', 'R1', 'R0'); sps(off, 'R1')
    a.label('go')
    spl('R3', 0); spl('R4', 4); spl('R5', 8)

    def fast(p, g, last):
        if g is None: spl('R1', 12); g = 'R1'
        a.sub('R0', 'R0', 'R6'); a.mul('R0', g); a.asr('R0', 12); a.add('R0', 'R0', 'R6'); a.li7('R1', 0); mx('R0', 'R0', 'R1')
        a.stw(p, 0, 'R0') if last else stp(p, 'R0')

    def body():
        ldx('R0', 'P2'); a.cmp('R0', '<u', 'R3'); a.if_cc('slow', neg=True)
        ldx('R1', 'P0'); a.cmp('R1', '<u', 'R4'); a.if_cc('slow', neg=True)
        ldx('R1', 'P1'); a.cmp('R1', '<u', 'R5'); a.if_cc('slow', neg=True)
        ldx('R1', 'P5'); a.cmp('R1', '<u', 'R5'); a.if_cc('slow', neg=True)
        fast('P2', 'R2', False)
        for p, g, last in (('P0', 'R7', False), ('P1', None, False), ('P5', None, True)): ldx('R0', p); fast(p, g, last)
        a.jump_s('join')
        a.label('slow')
        a.li('R5', T)
        ldx('R0', 'P2'); ldx('R1', 'P0')
        a.sub('R4', 'R0', 'R6'); a.mul('R4', 'R2'); a.asr('R4', 12)
        a.sub('R3', 'R1', 'R6'); a.mul('R3', 'R7'); a.asr('R3', 12)
        a.cmp('R5', '<=', 'R1'); mx('R1', 'R3', 'R4'); a.movcc('R3', 'R1')
        a.cmp('R5', '<=', 'R0'); mx('R0', 'R4', 'R3'); a.movcc('R4', 'R0')
        a.add('R1', 'R4', 'R3'); a.asr('R1', 1)
        a.mov('P3', 'R3')
        a.mov('R0', 'R4'); a.call(knee); stp('P2', 'R0')
        a.mov('R0', 'P3'); a.call(knee); stp('P0', 'R0')
        ldx('R0', 'P1'); a.call(gknee); stp('P1', 'R0')
        ldx('R0', 'P5'); a.call(gknee); a.stw('P5', 0, 'R0')
        spl('R3', 0); spl('R4', 4); spl('R5', 8)
        a.label('join')
        a.add('P5', 'P5', 'P4')

    h['lsetup'](1, 'h_o', 'h_oe')
    a.label('h_o'); spl('P3', 0x24 + FR)
    h['lsetup'](0, 'h_i', 'h_ie')
    a.label('h_i'); body()
    a.label('h_ie'); a.nop()
    spl('P3', 0x20 + FR)
    step('P2'); step('P1'); step('P5'); a.label('h_oe'); step('P0')
    spl('R0', 0x28 + FR); raw([0x3838], 'RETS = R0;')
    a.add7('SP', FR); raw([0x05a3], '(R7:4, P5:3) = [SP++];'); a.rts()
    code = a.assemble(); n = a.verify(); return code, n


def bf561_patches(m):
    blocks = {n: bf561.blocks(n) for n in ('bf0', 'bf1')}; out = []

    def off(name, addr, n):
        for o, ad, c, fl, d in blocks[name]:
            if d is not None and not fl & 0x10 and ad <= addr and addr + n <= ad + c: return o + 10 + addr - ad, d[addr - ad:addr - ad + n]
        raise SystemExit(hex(addr))
    for name in ('bf0', 'bf1'):
        F._check_free(name)                                              # nothing enters variant 0 except at its first instruction
        for wb in hlrec.WB_ADDR:
            core = '核 A' if wb == hlrec.WB_ADDR[0] else '核 B'; o, stock = off(name, wb, hlrec.WB_SIZE)
            p, = [p for p in m['patches'] if p.get('file') == f'BF561/{name}' and int(p['offset'], 16) == o]
            old, _, _ = F.slot_code(stock, wb); assert bytes.fromhex(p['new']) == old, 'the slot is not step 99 as built'
            new, i, gk, kn = slot112(stock, wb); p['new'] = new.hex(); p['note'] += f'；第 112 步：三个增益都不是 1.0 时跳到调亮度的代码（+{i:#x} 改 2 字节，末尾加跳转）'
            x, _ = x2_code(wb, gk, kn); xa = x2_addr(wb); assert xa + len(x) <= F.VAR0[wb] + F.VAR0_SIZE, len(x)
            ox, orig = off(name, xa, len(x))
            assert not any(int(q['offset'], 16) < ox + len(x) and ox < int(q['offset'], 16) + len(bytes.fromhex(q['new'])) for q in m['patches'] if q.get('file') == f'BF561/{name}' and q is not p)
            m['patches'].append({'file': f'BF561/{name}', 'offset': hex(ox), 'orig': orig.hex(), 'new': x.hex(),
                                 'note': f'第 112 步：白平衡 + 调亮度 + 高光重建（{name} {core} {xa:#x}，Process_DualOutputCorrec 变体 0，第 99 步后面，1.216 从不执行；{len(x)} 字节）'})
            out.append((name, core, hex(xa), len(x), 'free after it', F.VAR0[wb] + F.VAR0_SIZE - xa - len(x)))
    return out


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    assert '第 108 步' in m['name'] and '第 112 步' not in m['name']
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); hlrec.set_knee(hlrec.KNEE78)
    G = names(img); G['prev_meas'] = S1.NEXT
    p, = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) == G['rm_meas']]; assert '第 101 步：rm_meas' in p['note']
    a = Asm(G['rm_meas']); S1.meas(G)(a); assert a.assemble() == bytes.fromhex(p['new']), 'rm_meas is not step 101 as built'
    assert bytes.fromhex(p['orig']) == at(stock, G['rm_meas'], len(p['new']) // 2); m['patches'].remove(p)      # Leica's bytes back
    assert at(img, HLPIX, 4) == bytes.fromhex('00e80000')                                                   # LINK 0: hlpix as built by step 51
    assert at(stock, UNSTORED, 6) == UN_ENTRY and at(img, UZ_LOOK, 12) == bytes.fromhex('08e16c0a48e10c0000e40000'), at(img, UZ_LOOK, 12).hex()
    tmp = out_mod + '.tmp'; json.dump(m, open(tmp, 'w')); regions = free(tmp, 16); os.remove(tmp); img2 = bytes(built_image(m))
    code = place(G, regions)
    for k, (lo, c) in code.items():
        assert at(img2, lo, len(c)) == at(stock, lo, len(c)), k
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(), 'note': f'第 112 步：{k}（{len(c)} 字节，没人调用的原厂代码，tools/freespace.py）'})
        print(k, hex(lo), len(c))

    def site(x, kind, target, note, size=4):
        a = Asm(x); getattr(a, kind)(target); a.data(bytes(size - 4)) if size > 4 else None; nb = a.assemble(); a.verify(); old = at(img2, x, size); assert len(nb) == size
        if any(p['file'] == 'BF547' and int(p['addr'], 16) <= x < int(p['addr'], 16) + len(p['new']) // 2 for p in m['patches']): put(m, x, old, nb, '第 112 步：' + note)
        else:
            assert old == at(stock, x, size); m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 112 步：' + note})
    q, = [p for p in m['patches'] if p['file'] == 'BF547' and '第 101 步：rm_rule（' in p.get('note', '')]; lo, old = int(q['addr'], 16), bytes.fromhex(q['new'])
    a = Asm(0); a.li('R2', RM.UP34); a.mul('R7', 'R2'); a.asr('R7', 2); seq = a.assemble(); i = old.find(seq); assert i > 0 and i % 2 == 0 and old.find(seq, i + 1) < 0 and len(seq) == 6
    a = Asm(lo + i); a.call(G['rx_up']); a.nop(); nb = a.assemble(); a.verify(); put(m, lo + i, seq, nb, '第 112 步：只是偏暗的照片最多提半档（原来提 3/4）')
    site(MEAS_SITE, 'call', G['rx_meas'], '测光：算出的亮度也留给 JPG')
    site(END_SITE, 'call', G['rx_end'], '白平衡增益定下来以后：小预览图的增益也乘上亮度')
    assert at(img, SEND_SITE, 4) == at(stock, SEND_SITE, 4) and call_target(img, SEND_SITE) == SEND
    site(SEND_SITE, 'jump_l', G['ex_send'], '发给图像芯片的参数：JPG 要调亮度时改三个增益')
    site(HLPIX, 'jump_l', G['rx_pix'], '小预览图的高光重建：绿色也有增益')
    site(UNSTORED, 'jump_l', G['rx_un'], '没存完的照片：调过亮度的也不用原始数据画')
    site(UZ_LOOK, 'call', G['rx_uz'], '没存完的照片：调过亮度的也显示小图', 12)
    for r in bf561_patches(m): print(*r)
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
