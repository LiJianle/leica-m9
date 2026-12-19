#!/usr/bin/env python3
"""Step 78: gentler highlight compression (the owner, 2026-12-18, photo 2 of the public sample page: 「感觉标准的和增强的
高光压过头了」 「这个部分比较明显」 (the white cloth), candidates A / B shown -> 「用方案 A」).

The highlight reconstruction of step 51 (tools/hlrec.py) folds 2 x white onto white and starts at 0.4 of white, so a white
that was never clipped comes out 0.46 EV darker (photo 2: white cloth 233 -> 226, brightest parts 249 -> 239).
Setting A: starts at 0.6 of white, 1.5 x white lands on white (half a stop of highlights kept instead of a full stop).
    KNEE51 (6553, 13107, 11469, 17875) -> KNEE78 (9830, 9830, 13106, 17526)
Changed:
- BF561 Process_WB (4 copies, tools/hlrec.wb_code): the four constants; same instructions, same length.
- BF547 kn (the small picture, tools/hlrec.bf547_code): the same four constants.
- LUTS tables 60..69 (the film looks, made for the old fold in step 59): new(u) = old(knee51(knee78^-1(u))), so a look
  shows every scene value below 1.5 x white exactly as before; 1.5..2 x white now clips there.
标准 / 增强 tables and all codes are unchanged. Shots without the reconstruction (DNG only, unusual white balance gains)
never used the fold and are not touched.

    python3 tools/hlknee78.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
import hlrec
from bfasm import Asm
from pixopts import ROOT, built_image, put

BASE = 0x20000
LUTS_IN, LUTS_OUT = 'LUTS-t77', 'LUTS-t78'
LOOK_TABLES = range(60, 70)
STEP_NAME = '第 78 步：高光重建压得少一些（从白色的 0.6 开始压，1.5 倍白色压到白色），白色不再变暗；仿色表按新曲线重算，样子不变'


def knee_with(kc, x):
    old = (hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2); hlrec.set_knee(kc)
    try:
        return hlrec.knee(x)
    finally:
        hlrec.set_knee(old)


def remap(t):
    """a look table made for KNEE51 -> the same picture with KNEE78 (index i ~ i / 2047 of white, as tools/look72.py)"""
    t = np.frombuffer(bytes(t), np.uint8).astype(float); n = len(t) - 1; W = 0x3fff
    xs = np.arange(0, 2 * W + 1, dtype=np.int64); kn = knee_with(hlrec.KNEE78, xs).astype(float)
    x = np.rint(np.interp(np.arange(n + 1) / n * W, kn, xs)).astype(np.int64)
    v = knee_with(hlrec.KNEE51, x) / W * n
    return np.rint(np.interp(v, np.arange(n + 1), t)).astype(np.uint8).tobytes()


def kn_bytes(kc):
    """BF547 kn as tools/hlrec.bf547_code assembles it (at REG_B + 4, after hl_cur)"""
    old = (hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2); hlrec.set_knee(kc)
    try:
        b = Asm(hlrec.REG_B[0])
        R = lambda r: int(r[1]); raw = lambda w, t: b._emit(2 * len(w), lambda pc: list(w), t)
        mx = lambda d, x, y: raw([0xc407, R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MAX ({x}, {y});')
        mn = lambda d, x, y: raw([0xc407, 0x4000 | R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MIN ({x}, {y});')
        b.label('hl_cur'); b.data(bytes(4))
        b.label('kn')
        for k, c in ((hlrec.K1, hlrec.C1), (hlrec.K2P, hlrec.C2)):
            b.li('R1', k); b.cmp('R0', '<=', 'R1'); b.if_cc('kfin')
            b.sub('R7', 'R0', 'R1'); b.li('R1', c); b.mul('R7', 'R1'); b.asr('R7', 15); b.sub('R0', 'R0', 'R7')
        b.label('kfin')
        b.li('R1', 0x3fff); mn('R0', 'R0', 'R1'); b.li7('R1', 0); mx('R0', 'R0', 'R1'); b.shl('R0', 2); b.rts()
        return b.assemble()[4:]
    finally:
        hlrec.set_knee(old)


def wb_bytes(fn, kc):
    old = (hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2); hlrec.set_knee(kc)
    try:
        return hlrec.wb_code(fn)
    finally:
        hlrec.set_knee(old)


def make_luts(src):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]
    for i in LOOK_TABLES:
        old = bytes(src[h1 + 2048 * i:h1 + 2048 * (i + 1)]); new = remap(old)
        assert all(a <= b for a, b in zip(new, old)) and new[0] == old[0], i            # the fold passes more, so the table gives less
        assert all(b >= a for a, b in zip(new, new[1:])), i
        d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = new
    ch = {(i - h1) // 2048 for i in range(len(src)) if d[i] != src[i]}
    assert ch <= set(LOOK_TABLES) and all(i >= h1 for i in range(len(src)) if d[i] != src[i])
    return bytes(d)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    # BF547 kn
    o, n = kn_bytes(hlrec.KNEE51), kn_bytes(hlrec.KNEE78); assert len(o) == len(n)
    at = hlrec.REG_B[0] + 4; assert bytes(img[at - BASE:at - BASE + len(o)]) == o, 'kn is not the step-51 code'
    put(m, at, o, n, '第 78 步：缩略图的高光压缩曲线换成新常数')
    # BF561 Process_WB, 4 copies
    fn = next(d[hlrec.WB_ADDR[0] - a_:][:hlrec.WB_SIZE] for o_, a_, c, fl, d in bf561.blocks('bf0') if d is not None and a_ <= hlrec.WB_ADDR[0] < a_ + c)
    (o5, n5, s5), (o8, n8, s8) = wb_bytes(fn, hlrec.KNEE51), wb_bytes(fn, hlrec.KNEE78)
    assert len(o5) == len(o8) == hlrec.WB_SIZE and s5 == s8
    diff = [i for i in range(len(o5)) if o5[i] != o8[i]]
    hits = 0
    for p in m['patches']:
        if p['file'].startswith('BF561/') and p['orig'] == fn.hex():
            assert p['new'] == o5.hex(), p['note']
            p['new'] = o8.hex(); p['note'] += '；第 78 步：高光压缩曲线换成新常数'; hits += 1
    assert hits == 4, hits
    # LUTS
    d = os.path.dirname(os.path.abspath(base_mod))
    src = open(os.path.join(d, LUTS_IN), 'rb').read(); new = make_luts(src)
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), LUTS_OUT), 'wb').write(new)
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT; m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    W = 16383
    print('knee51', [round(float(knee_with(hlrec.KNEE51, np.int64(x * W))) / W, 3) for x in (.5, .8, 1, 1.5, 2)])
    print('knee78', [round(float(knee_with(hlrec.KNEE78, np.int64(x * W))) / W, 3) for x in (.5, .8, 1, 1.5, 2)])
    print(f'BF547 kn {len(n)} bytes; BF561 Process_WB: {len(diff)} bytes differ in each of 4 copies; tables {list(LOOK_TABLES)}; wrote {out_mod}, {LUTS_OUT}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
