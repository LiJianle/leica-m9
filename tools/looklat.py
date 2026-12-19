#!/usr/bin/env python3
"""Step 59: the film looks get the wider latitude too (the owner, 2026-12-17: 「我们的宽容度增加对仿色起效果吗」, 「这个别忘了」).

Highlights: the reconstruction of step 51 (tools/hlrec.py) now also runs for shots with a look. It folds one more stop into the
upper part of the data, so each look's tone tables (60..69: look x 2 + family) are made again for data in that form:
    u = value after the fold (1 = full scale), x = the scene value it stands for (1 = old white, 2 = one stop more)
    x <= X0          the look's own curve, as before
    X0 < x <= 1      slightly under it, 1 < x <= 2 up to the look's old white: monotone cubic through
                     (X0, T(X0)), (1, T(1) - D), (2, T(1)), slope of the old curve at X0
Shadows: a lift of its own, at most 7 levels (stops below white -10..-3: 1 2 4 7 7 4 1.5 0). The looks are crushed deeper than
the stock curve (STV MCY is flat at 1 up to -7 stops), so the toe of step 50 would only make a flat grey there; this one keeps
every stop apart from the next and black below 10.
The look's matrices and colour correction stay. Always on with a look, no switch (the 暗部高光细节 setting does not act on looks).
"""
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hlrec

X0, D = .42, 9
TOE = ((-12, 0), (-10, 1), (-9, 2), (-8, 4), (-7, 7), (-6, 7), (-5, 4), (-4, 1.5), (-3, 0))


def unfold(u):
    """inverse of hlrec.knee on 0..1 -> 0..2 (full scale 0x3fff)"""
    v = np.arange(0, 2 * 0x3fff + 1); return np.interp(np.asarray(u) * 0x3fff, hlrec.knee(v), v) / 0x3fff


def curve(t):
    t = np.asarray(t, float); n = len(t) - 1; T = lambda x: np.interp(np.asarray(x) * n, np.arange(n + 1), np.convolve(np.pad(t, 8, 'edge'), np.ones(17) / 17, 'valid'))
    white = t[-1]; xs = np.array([X0, 1., 2.]); ys = np.array([T(X0), white - D, white]); m0 = (T(X0 + .02) - T(X0 - .02)) / .04
    dl = np.diff(ys) / np.diff(xs); m1 = 3 * dl[0] * dl[1] / (dl[0] + 2 * dl[1]) if dl.min() > 0 else 0.; m = np.array([min(m0, 3 * dl[0]), m1, 0.])
    x = unfold(np.arange(n + 1) / n); out = np.interp(x * n, np.arange(n + 1), t)
    k = x > X0; i = np.clip(np.searchsorted(xs, x[k], 'right') - 1, 0, 1); h = np.diff(xs)[i]; s = (x[k] - xs[i]) / h
    out[k] = ys[i] * (2 * s**3 - 3 * s**2 + 1) + h * m[i] * (s**3 - 2 * s * s + s) + ys[i + 1] * (3 * s * s - 2 * s**3) + h * m[i + 1] * (s**3 - s * s)
    out += np.interp(np.log2(np.maximum(np.arange(n + 1), .01) / n), [p[0] for p in TOE], [p[1] for p in TOE])
    r = np.maximum.accumulate(np.clip(np.rint(out), 0, 255)).astype(np.uint8); r[0] = t[0]; return r


def make_luts(src):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]
    for i in range(60, 70): d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = curve(np.frombuffer(src, np.uint8, 2048, h1 + 2048 * i)).tobytes()
    assert len(d) == len(src); return bytes(d)


# ------------------------------------------------------------------ BF547
BASE = 0x20000
REG = (0x68c40, 0x68d50)                         # beeper_ctor_dup (tools/deadcode.py: no caller; not used by steps 1-58)
LUTS_IN, LUTS_OUT = 'LUTS-t50', 'LUTS-t59'
STEP_NAME = '第 59 步：仿色也加宽容度（高光重建对仿色生效，10 张仿色色调表重做：白的地方多一档层次，最暗处逐级拉开）'


def build(base_mod, out_mod):
    """- LUTS: tables 60..69
       - hl_c (tools/hlrec.py): the contrast byte may also be a look's (20..69 instead of 20..44)
       - lt_line (tools/thumbpair.py, small picture with a look): its gain + shading part -> CALL lt_px, which does the same, or with
         the reconstruction on hands the shaded values to hlpix (the small picture of step 51)
       - ll_in: with a look the line goes to lt_line even when the reconstruction is on (hl_line knows only one matrix)"""
    import json
    from bfasm import Asm
    from infocells import call_target
    from pixopts import ROOT, built_image, put
    from playjpg import bits
    import thumbpair as tp
    m = json.load(open(base_mod)); img = built_image(m); d = os.path.dirname(os.path.abspath(out_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    open(os.path.join(d, LUTS_OUT), 'wb').write(make_luts(open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read())); m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT

    def one(pat, lo, hi, what):
        x = img.find(pat, lo - BASE, hi - BASE); assert x >= 0 and img.find(pat, x + 1, hi - BASE) < 0, what; return x + BASE
    rng = lambda k: bits(lambda a: (a.add7('R1', -20), a.li('R2', k), a.cmp('R1', '<u', 'R2')))
    x = one(rng(25), *hlrec.REG_C, 'hl_c'); put(m, x, rng(25), rng(50), '第 59 步：仿色也做高光重建（反差字节 20–69）')
    # hl_line starts with R0 = [hl_cur]; hl_cur is the first word of REG_B, hlpix is called from hl_line
    hl_cur = hlrec.REG_B[0]; hlpix = None
    for y in range(hlrec.REG_A[0], hlrec.REG_A[1] - 4, 2):
        if struct.unpack_from('<H', img, y - BASE)[0] >> 8 == 0xe3 and hlrec.REG_B[0] <= call_target(img, y) < hlrec.REG_B[1]: assert hlpix is None; hlpix = call_target(img, y)

    def gains(a):                                             # as in tools/thumbpair.py lt_line
        for i, r in enumerate(('R4', 'R5', 'R6')):
            a.ldw(r, 'P4', 2 * i); a.ld32('R0', 'P1', 0x42b0 + 4 * i); a.mul(r, 'R0'); a.lsr(r, 14)
            a.ldb('R0', 'P5', i); a.mul(r, 'R0'); a.asr(r, 6)
            a.li('R0', 0xffff); a.cmp(r, '<=', 'R0'); a.movcc(r, 'R0', neg=True)
    a = Asm(REG[0])
    a.label('lt_px')                                          # P1 obj, P4 source, P5 shading -> R4, R5, R6 (16 bit); R0-R3, R7, P2 free
    a.li('P2', hl_cur); a.ld32('R0', 'P2', 0); a.cmp('R0', '==', 0); a.if_cc('new', neg=True)
    gains(a); a.rts()
    a.label('new')
    a.li('R1', 0xffff)
    for i, r in enumerate(('R4', 'R5', 'R6')):
        a.ldw(r, 'P4', 2 * i); a.ldb('R0', 'P5', i); a.mul(r, 'R0'); a.lsr(r, 6); a.cmp(r, '<=', 'R1'); a.movcc(r, 'R1', neg=True); a.lsr(r, 2)
    a.jump_l(hlpix)
    # entry of thumb_line_to_rgb: a look (lt_cur != 0) -> lt_line, else hl_line (step 51; goes on to lt_line / stock itself)
    hl_line = call_target(img, hlrec.LINE); assert hl_line == hlrec.REG_A[0]
    a.label('ll_in'); a.li('P0', tp.REG2[0]); a.ld32('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_cc('ll_hl'); a.jump_l(tp.REG[0])
    a.label('ll_hl'); a.jump_l(hl_line)
    c = a.assemble(); n = a.verify(); assert REG[0] + len(c) <= REG[1], len(c)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert all(q <= REG[0] or p >= REG[1] for p, q in spans)
    m['patches'].append({'file': 'BF547', 'addr': hex(REG[0]), 'orig': stock[REG[0] - BASE:REG[0] - BASE + len(c)].hex(), 'new': c.hex(), 'note': f'第 59 步：lt_px，有仿色的缩略图也做高光重建（{len(c)} 字节，没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）'})
    old = bits(gains); x = one(old, *tp.REG, 'lt_line gains')
    t = Asm(x); t.call(a.labels['lt_px']); new = t.assemble(); t.verify()
    t = Asm(x + 4); t.jump_s(x + len(old)); new += t.assemble(); t.verify()
    put(m, x, old, new + bytes(len(old) - len(new)), '第 59 步：lt_line 的增益和阴影校正改由 lt_px 做')
    t = Asm(hlrec.LINE); t.jump_l(a.labels['ll_in']); nb = t.assemble(); t.verify(); put(m, hlrec.LINE, bytes(img[hlrec.LINE - BASE:hlrec.LINE - BASE + 4]), nb, '第 59 步：有仿色的缩略图走 lt_line')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(n, 'instructions verified; lt_px', len(c), 'of', REG[1] - REG[0], 'bytes; hlpix', hex(hlpix), 'lt_line site', hex(x))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
