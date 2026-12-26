#!/usr/bin/env python3
"""Step 112 check (tools/remjpg112.py) in the GDB Blackfin simulator, on the bytes of the build itself:

chip    the white-balance stage of the image chip (all four copies): exposure mode = the Python model for random and
        near-threshold data, gains, S, black levels, sizes; every other gain set = the bytes step 99's code leaves (build 111);
        registers, stack and the bytes around the block untouched
pieces  rx_exp for every c8; ex_send for random gains (green 1.0 and not), S, job kinds; rx_un / rx_uz
shot    a shot from the settings to the small picture and to the settings sent for the JPG (Leica's 0x37070, 0xb0004, 0xafa24,
        0x3a036), looks x contrast x saturation x colour space x file format x scene brightness x exposure compensation:
        - JPG written: green field = 2^c of the model of the metering, DNG numerator moved by the same c, small picture =
          the chip's rule on the same fields; DNG only: small picture and fields as without 二次测光
        - switch off: every byte as in build 111
Build 111 fails chip (zeros instead of a picture) and shot (the JPG gets no correction).

    python3 tools/remjpg112test.py MOD.json [chip|pieces|shot] [--part K/N]
"""
import json
import os
import random
import re
import struct
import sys
import tempfile
from multiprocessing import get_context

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
import hlfast99 as F
import hlrec
import hlrectest as T
import remeter91model as RM
import remjpg112 as X
from pixopts import ROOT, built_image

hlrec.set_knee(hlrec.KNEE78)
BASE = 0x20000


def chip_bytes(mod, name, wb):
    """(slot, variant 0) of one copy, as built"""
    out = []
    for addr, n in ((wb, hlrec.WB_SIZE), (F.VAR0[wb], F.VAR0_SIZE)):
        o, ad, c, fl, d = next(b for b in bf561.blocks(name) if b[4] is not None and not b[3] & 0x10 and b[1] <= addr and addr + n <= b[1] + b[2])
        buf = bytearray(d); at = o + 10
        for p in mod['patches']:
            if p.get('file') != f'BF561/{name}': continue
            q, nb = int(p['offset'], 16) - at, bytes.fromhex(p['new'])
            if 0 <= q < len(buf): buf[q:q + len(nb)] = nb[:len(buf) - q]
        out.append(bytes(buf[addr - ad:addr - ad + n]))
    return out


def run_chip(code, wb, d, w, h, gains, border, blk):
    slot, var0 = code; img = bytearray(T.image(slot, d, w, h, gains, border, blk)); at = T.FN + F.VAR0[wb] - wb - T.LO
    assert at > 0x400 and not any(img[at:at + len(var0)]); img[at:at + len(var0)] = var0
    with tempfile.TemporaryDirectory() as tmp: buf, cap = T.run(bytes(img), tmp, [(T.BUF - 64, 2 * w * h + 128), (T.CAP, 8 + 4 * len(T.SAVED))])
    v = struct.unpack(f'<{2 + len(T.SAVED)}I', cap); assert v[0] == 0x600d and v[1] == T.STACK and list(v[2:]) == [x for _, x in T.SAVED], [hex(x) for x in v]
    assert buf[:64] == bytes(64) and buf[-64:] == bytes(64), 'wrote outside the block'; return np.frombuffer(buf[64:-64], '<u2').reshape(h, w)


def want_chip(d, w, h, fields, border, blk):
    o = d.astype(np.int64).copy(); y, x = border + 2 * ((h - 2 * border) // 2), border + 2 * ((w - 2 * border) // 2)
    s = [(slice(border + a, y, 2), slice(border + b, x, 2)) for a, b in ((0, 0), (0, 1), (1, 0), (1, 1))]
    for k, v in zip(s, X.quad(*[o[k].copy() for k in s], fields, blk)): o[k] = v
    return o.astype(np.uint16)


def chip_case(a):
    k, codes, old = a; rng = np.random.default_rng(1120 + k); name, wb = [(n, w) for n in ('bf0', 'bf1') for w in hlrec.WB_ADDR][k % 4]; code = codes[name, wb]
    w, h = 2 * int(rng.integers(3, 20)), int(rng.integers(6, 26));      # even widths, as in the camera (Leica's row step needs that)
    border = int(rng.integers(0, 3)); blk = int(rng.choice([0, 44, 133, 205, 700, 0x3fff])) if k % 9 else int(rng.integers(0, 0x4000))
    kind = k % 5; d = rng.integers(0, 0x4000, (h, w)) if kind == 0 else rng.integers(0, 3000, (h, w)) if kind == 1 else np.where(rng.random((h, w)) < .4, rng.integers(0x3e00, 0x4000, (h, w)), rng.integers(0, 0x4000, (h, w)))
    if k % 4 != 3:                                                    # exposure mode
        s = int(rng.integers(0x2000, 0x9400)) if k % 7 else int(rng.choice([0x2000, 0x3fff, 0x4002, 0x9309, 0xfffe])); s = s if s not in (0x4000, 0x4001) else 0x4002
        gr, gb = (int(v) + (int(v) == 0x4000) for v in rng.integers(0x3000, 0xffff, 2))
        if (max(gr, gb) * s >> 16) > 40000: gr, gb = gr // 2 + 1, gb // 2 + 1       # Leica's gains (< 4) times 2.3 stay below that
        if kind >= 3:                                                 # raw values around the three thresholds
            for i, g in (((0, 0), (gr * s) >> 16), ((1, 1), (gb * s) >> 16), ((0, 1), s >> 2), ((1, 0), s >> 2)):
                t = min(blk + (min(hlrec.K1, 0x3fff - blk) << 12) // max(g, 1), 0x3fff); m = d[(border + i[0]) % 2::2, (border + i[1]) % 2::2]; m[:] = np.where(rng.random(m.shape) < .6, np.clip(t + rng.integers(-3, 4, m.shape), 0, 0x3fff), m)
        got = run_chip(code, wb, d, w, h, (gr, s, gb), border, blk); want = want_chip(d, w, h, (gr, s, gb), border, blk)
    else:                                                             # everything else: as build 111
        g = [int(v) for v in rng.integers(0x4001, 0xffff, 3)]; g[1] = [0x4000, 0x4001, g[1]][k // 4 % 3]
        if g[1] not in (0x4000, 0x4001): g[int(rng.choice([0, 2]))] = 0x4000
        gr, s, gb = g; got = run_chip(code, wb, d, w, h, g, border, blk); want = run_chip(old[name, wb], wb, d, w, h, g, border, blk)
    return None if np.array_equal(got, want) else (k, name, hex(wb), w, h, border, blk, hex(gr), hex(s), hex(gb), int((got != want).sum()), got.max(), want.max())


def test_chip(mod, old, part, parts, n=160):
    K = [(name, wb) for name in ('bf0', 'bf1') for wb in hlrec.WB_ADDR]; codes, was = ({k: chip_bytes(m, *k) for k in K} for m in (mod, old))
    ks = list(range(n))[part::parts]
    with get_context('fork').Pool(2) as p: bad = [r for r in p.map(chip_case, [(k, codes, was) for k in ks], chunksize=4) if r]
    print(f'chip: {len(ks)} blocks, {len(bad)} wrong', *bad[:4], sep='\n  ' if bad else ' '); return len(bad)


# ------------------------------------------------------------------ BF547
def labels(mod):
    at = {}
    for p in mod['patches']:
        q = re.match(r'第 \d+ 步：((?:rx|ex|rm)_\w+)（', p.get('note', ''))
        if q and p['file'] == 'BF547': at[q[1]] = int(p['addr'], 16)
    at['rx_dif'] = at.get('rx_tab', 0) + 16; return at


def unsaved(sim, L, look, dif):
    """uz_render (step 55) as a whole, its two callees stubbed: is the small picture drawn over the canvas? (None: something else is wrong)"""
    import remeter91test as R
    import unzoom as U
    GAL, VIEW, Z, VT, PREV, CANV, ENT = 0x230000, 0x2c8000, 0x2c8100, 0x2c8200, 0x280000, 0x2c0000, 0x2c8300; w, h, pitch = 32, 20, 96
    rng = np.random.default_rng(3); small = rng.integers(1, 256, (U.TH, U.TW, 3)).astype(np.uint8)
    def call(a):
        a.push(4, 3); a.link(0x1c); a.li('P5', VIEW); a.li('R3', 1)
        for k in range(3): a.st32('SP', 0xc + 4 * k, 'R3')
        a.li('R0', GAL); a.li('R1', VIEW + 0x24); a.li('R2', 0); a.call(U.REG[0]); a.unlink(); a.pop(4, 3); a.rts()
    st = [R.stub(0x1f4000, call), R.stub(0x5a500, lambda a: (a.li('R0', 0x77), a.rts())),
          R.stub(U.ROW_PTR, lambda a: (a.ld32('P0', 'SP', 0xc), a.li('R0', pitch), a.st32('P0', 0, 'R0'), a.li('R0', CANV), a.rts()))]
    mem = {GAL + U.CUR_ENTRY: struct.pack('<I', ENT), ENT + U.ENTRY_PREV: struct.pack('<I', PREV), GAL + U.ZOOM: struct.pack('<I', Z), Z: struct.pack('<I', VT), VT + 0x30: struct.pack('<I', X.UNSTORED),
           Z + 0x10: struct.pack('<2I', 5212, 3472), Z + 0x28: struct.pack('<I', 1), VIEW + 0x24: struct.pack('<4i', 0, 0, w, h), PREV: small.tobytes(), CANV: bytes(pitch * h), X.LOOK: struct.pack('<I', look), L['rx_dif']: struct.pack('<i', dif)}
    ret, d = sim.run(0x1f4000, {}, mem, st); got = np.frombuffer(d, np.uint8, pitch * h, CANV).reshape(h, w, 3)
    if ret != 0x77: return None
    if not got.any(): return False
    have = {tuple(int(v) for v in p) for p in small[:, :, [0, 2, 1]].reshape(-1, 3)}; return True if all(tuple(int(v) for v in p) in have for p in got.reshape(-1, 3)) else None


def test_pieces(mod):
    import remeter91test as R
    img = built_image(mod); L = labels(mod)
    if 'rx_exp' not in L: print('pieces: not in this build'); return 1
    n = 0; rng = random.Random(112)
    with tempfile.TemporaryDirectory() as tmp:
        sim = R.Sim(img, {}, tmp); OUT, SB = 0x240000, 0x250000
        def every(a):                                                 # rx_exp for -256 .. 307 in one run
            a.push(4, 5); a.link(0xc); a.li('R4', -256); a.li('P5', OUT); a.label('l'); a.mov('R0', 'R4'); a.call(L['rx_exp']); a.st32('P5', 0, 'R0'); a.add7('P5', 4); a.add7('R4', 1)
            a.li('R0', 308); a.cmp('R4', '==', 'R0'); a.if_cc('l', neg=True); a.unlink(); a.pop(4, 5); a.rts()
        _, d = sim.run(0x1f4000, {}, {}, [R.stub(0x1f4000, every)]); got = struct.unpack_from('<564I', d, OUT); want = [X.exp14(c) for c in range(-256, 308)]
        assert list(got) == want, next((i - 256, g, w) for i, (g, w) in enumerate(zip(got, want)) if g != w)
        assert max(abs(w / 16384 / 2 ** (c / 256) - 1) for c, w in zip(range(-256, 308), want) if abs(c) >= X.DEAD) < .004; n += 564
        def ups(a):                                                   # rx_up for 1 .. 2555 in one run
            a.push(4, 5); a.link(0xc); a.li('R4', 1); a.li('P5', OUT); a.label('l'); a.mov('R7', 'R4'); a.call(L['rx_up']); a.st32('P5', 0, 'R7'); a.add7('P5', 4); a.add7('R4', 1)
            a.li('R0', 2556); a.cmp('R4', '==', 'R0'); a.if_cc('l', neg=True); a.unlink(); a.pop(4, 5); a.rts()
        _, d = sim.run(0x1f4000, {}, {}, [R.stub(0x1f4000, ups)]); up = struct.unpack_from('<2555i', d, OUT); assert list(up) == [RM.up112(x) for x in range(1, 2556)]
        assert all(0 <= b - a <= 1 for a, b in zip(up, up[1:])) and up[255] == up[511] == 128 and up[767] == 308, 'the curve has a jump'; n += 2555
        st = [R.stub(X.SEND, lambda a: (a.li('P0', R.CAP + 0x80), a.st32('P0', 0, 'R0'), a.st32('P0', 4, 'R1'), a.st32('P0', 8, 'R2'), a.li('R0', 0x77), a.rts()))]
        for i in range(36):
            g = [rng.randint(0x4001, 0xffff) for _ in range(3)]; g[1 if i % 3 else rng.choice([0, 2])] = 0x4000; kind = 3 if i % 6 else 2; slot = i % 7
            s = X.ONE if i % 5 == 4 else X.exp14(rng.randint(-256, 307)); sb = bytes(rng.randrange(256) for _ in range(4)) + bytes([kind]) + bytes(rng.randrange(256) for _ in range(32)); tab = [0x4000] * 8; tab[slot] = s
            mem = {SB: sb, SB + 0x230: struct.pack('<I', slot), L['rx_tab']: struct.pack('<8H', *tab)}; mem.update({SB + o: struct.pack('<I', v) for o, v in zip((0x2e0, 0x2e8, 0x2f0), g)})
            ret, d = sim.run(X.SEND_SITE, {'R0': 0xa1, 'R1': SB, 'R2': 0xa3}, mem, st); f = X.sent(g, s) if kind == 3 else None; want = bytearray(sb)
            if f:
                for o, v in zip((0xf, 0x11, 0x13), f): want[o:o + 2] = struct.pack('<H', v)
                assert 0x4000 not in f and f[1] != 0x4001
            assert struct.unpack_from('<3I', d, R.CAP + 0x80) == (0xa1, SB, 0xa3) and ret == 0x77 and d[SB:SB + 37] == bytes(want), (i, g, hex(s), kind, d[SB:SB + 37].hex(), bytes(want).hex()); n += 1
        raw = [R.stub(X.UNSTORED + 6, lambda a: (a.unlink(), a.pop(4, 3), a.li('R0', 0x77), a.rts()))]
        for look, dif in ((0, 0), (1, 0), (0, 700), (0, -900 & 0xffffffff), (2, 5)):
            mem = {X.LOOK: struct.pack('<I', look), L['rx_dif']: struct.pack('<I', dif)}
            ret, _ = sim.run(X.UNSTORED, {'R0': 1, 'R1': 2, 'R2': 3}, mem, raw); assert ret == (0 if look or dif else 0x77), (look, dif, ret)
            ret, _ = sim.run(L['rx_uz'], {}, mem); assert (ret != 0) == bool(look or dif), (look, dif, ret); n += 2
        for look, dif in ((0, 0), (1, 0), (0, 700), (0, -900)):
            r = unsaved(sim, L, look, dif); assert r is bool(look or dif), ('unsaved picture', look, dif, r); n += 1
    print(f'pieces: {n} cases OK'); return 0


def test_shot(mod, old):
    import filmlook as fl
    import look800
    import look81
    import thumbpairtest as tp
    from infocells import call_target
    look800.activate(); look81.activate(); d = os.path.join(ROOT, 'mods', 'm9-plus'); luts = open(os.path.join(d, mod['replace']['LUTS/PROCESS/LUTS']), 'rb').read()
    b = built_image(json.load(open(os.path.join(d, 'mod-menu47.json')))); w = struct.unpack_from('<4H', b, call_target(b, 0x370a6) - BASE); SET = w[1] | w[3] << 16 if w[0] == 0xe108 else w[3] | w[1] << 16
    rng = np.random.default_rng(112); src = rng.integers(0, 9000, (2, tp.W, 3)); src[0, :80] = rng.integers(0, 600, (80, 3)); src[0, 80:160] = rng.integers(0, 65536, (80, 3)); src[1, :3] = [[0] * 3, [65535] * 3, [16383] * 3]
    shade = rng.integers(64, 200, (tp.W, 3)).astype(np.uint8); RM.tune112(); RT8 = 2555      # tools/remeter101.py
    grids = [rng.integers(60, 200, 600), rng.integers(500, 900, 600), rng.integers(900, 1100, 600), rng.integers(9000, 15000, 600), rng.integers(5000, 5600, 600), rng.integers(180, 230, 600), rng.integers(300, 330, 600)]
    C8 = [RM.model101([int(v) for v in g], 0, [0x4000] * 600, RT8) for g in grids]; assert max(C8) == 307 and min(C8) == -256 and len(set(C8)) == 7 and 128 in C8 and any(128 < c < 256 for c in C8) and any(abs(c) < X.DEAD for c in C8), C8
    gains = (0x8f12, 0x4000, 0x6a35); cases = [(lk, con, sat, cs, iso, jpg, g, bias) for lk in (0, 1, 2, 5) for con, sat in ((2, 2), (0, 5), (4, 0)) for cs in (0, 1) for iso in (1, 7) for jpg in (0, 1) for g in range(7) for bias in (0, -131072, 21760)]
    cases = [c for i, c in enumerate(cases) if i % 7 == c[6] or c[0] == 0 and c[4] == 7 and c[3] == 0]
    on = labels(mod)
    if 'rm_data' in on: rm_on = on['rm_data']
    import remeter91 as R91
    from freespace import free
    _, G = R91.place({'hl_end': 0x473d4, 'fm_pack': 0xc1668, 'fm_unpack': 0xc171a, 'fm_live': 0x2dab0, 'prev_des': 0x2dad6, 'prev_reset': 0x2db10, 'prev_get': 0x3aba0, 'prev_disp': 0x3ab3c}, free(os.path.join(d, 'mod-menu90.json'), 32)); rm_on = G['rm_on']
    go = lambda m, sw, cs_=cases: tp.run(m, cs_, src, shade, luts, SET, 0, dict(on=sw, rm_on=rm_on, grids=grids, gains=gains))
    new, g_last = go(mod, 1); off, g0 = go(mod, 0); was, g1 = go(old, 0); assert g0 == g1
    bad = [('switch off differs from the build before', c) for c, a, b_ in zip(cases, off, was) if a[1] != b_[1] or not np.array_equal(a[0], b_[0])]; seen = set(); lifted = toned = 0; MT = {}
    # the shading table of the metering is what Leica's code left in the object: flat here
    for c, (p, s), (p0, s0) in zip(cases, new, off):
        lk, con, sat, cs, iso, jpg, g, bias = c; f = struct.unpack_from('<3H', s, 0xf); f0 = struct.unpack_from('<3H', s0, 0xf); num = struct.unpack_from('<h', s, 0x26)[0]; assert f0 in (gains, (gains[0], 0x4001, gains[2])), f0
        c8 = C8[g] if bias >= 0 else min(C8[g], 256); seen.add((g, bias, c8))
        if num != RM.dng_num(-500, 1000, c8): bad.append(('BaselineExposure of the DNG', c, c8, num)); continue
        S = X.exp14(c8) if jpg else X.ONE; want = X.sent(gains, S) or f0
        if f != want: bad.append(('fields for the JPG', c, c8, [hex(v) for v in f], [hex(v) for v in want])); continue
        if S == X.ONE:
            if not np.array_equal(p, p0): bad.append(('small picture changed without a correction', c))
            continue
        lifted += 1
        if sat in (5, 6): continue
        x = X.thumb(src, shade[None], g0, S)
        if lk: q = tp.fixed(tp.chip(x, s, luts), s, luts)
        else:                                                   # no look: Leica's own small-picture path, one matrix (as in hlrectest.test_thumb)
            if (con, sat, cs, iso) not in MT: tp.run(mod, [(0, con, sat, cs, iso, 1)], src, shade, luts, SET, 0); MT[con, sat, cs, iso] = tp.run.last
            M, TT = MT[con, sat, cs, iso]; q = TT[np.clip(np.maximum((x @ M.T.astype(np.int64) + 2 ** 31) % 2 ** 32 - 2 ** 31, 0) >> 18, 0, 2047)]
        if not np.array_equal(p, q): bad.append(('small picture', c, c8, int(np.abs(p.astype(int) - q).max())))
    for tone in (1, 2):                                             # 动态范围优化 标准 / 增强: same fields for the chip; the level is the one without the correction
        cs_ = [(lk, 2, 2, 0, 1, 1, g, bias) for lk in (0, 1, 5) for g in range(7) for bias in (0, -131072)]
        a, b_, c_ = (tp.run(m, cs_, src, shade, luts, SET, tone, dict(on=sw, rm_on=rm_on, grids=grids, gains=gains))[0] for m, sw in ((mod, 1), (mod, 0), (old, 0)))
        for c, (p, s), (p0, s0), (p1, s1) in zip(cs_, a, b_, c_):
            if s0 != s1 or not np.array_equal(p0, p1): bad.append(('tone: switch off differs from the build before', tone, c))
            c8 = C8[c[6]] if c[7] >= 0 else min(C8[c[6]], 256); S = X.exp14(c8); f0 = struct.unpack_from('<3H', s0, 0xf); f = struct.unpack_from('<3H', s, 0xf)
            if S == X.ONE:
                if s[:0x25] != s0[:0x25] or not np.array_equal(p, p0): bad.append(('tone: changed without a correction', tone, c, c8))
                continue
            assert f0 == (gains[0], 0x4001, gains[2]), f0
            if f != X.sent(gains, S) or s[:0xf] + s[0x15:0x25] != s0[:0xf] + s0[0x15:0x25]: bad.append(('tone: fields for the JPG', tone, c, c8, [hex(v) for v in f], s.hex(), s0.hex()))
            if c[0] and not np.array_equal(p, tp.fixed(tp.chip(X.thumb(src, shade[None], g0, S), s, luts), s, luts)): bad.append(('tone: small picture', tone, c, c8))
            toned += 1
    if not lifted: bad.append(('no picture was corrected',))
    # the chip's own arithmetic and the small picture's agree
    v = rng.integers(0, 0x3f00, (4000, 3)); worst = 0
    for c8 in (-256, -100, 40, 160, 307):
        S = X.exp14(c8); a = X.thumb(v * 4, 64, gains, S) >> 2; b_ = np.stack(X.quad(v[:, 0], v[:, 1], v[:, 1], v[:, 2], X.sent(gains, S), 0), -1)[:, [0, 1, 3]]; e = np.abs(a - b_)[(v < hlrec.T_TH).all(1)]; worst = max(worst, e.max())   # between T_TH and T_RAW only the averaged small picture counts as clipped (step 51)
    if worst > 12: bad.append(('small picture and JPG differ', worst))
    print(f'shot: {len(cases)} shots, {lifted} corrected (+ {toned} with 动态范围优化), c8 {sorted({x[2] for x in seen})}; JPG and small picture differ by at most {worst} of 16383; {len(bad)} wrong', *bad[:5], sep='\n  ' if bad else ' '); return len(bad)


def main():
    A = [a for a in sys.argv[1:] if a.endswith('.json')]; mod = json.load(open(A[0])); old = json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu111.json')))
    part, parts = (int(v) for v in sys.argv[sys.argv.index('--part') + 1].split('/')) if '--part' in sys.argv else (0, 1)
    want = [k for k in ('chip', 'pieces', 'shot') if k in sys.argv] or ['chip', 'pieces', 'shot']; bad = 0
    if 'chip' in want: bad += test_chip(mod, old, part, parts)
    if 'pieces' in want: bad += test_pieces(mod)
    if 'shot' in want: bad += test_shot(mod, old)
    print('all OK' if not bad else f'{bad} WRONG'); sys.exit(int(bool(bad)))


if __name__ == '__main__':
    main()
