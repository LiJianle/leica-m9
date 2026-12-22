#!/usr/bin/env python3
"""JPEG-path noise reduction of the M9 BF561 (`Process_Noise`, bf0 0xffa02990), reimplemented
bit-exactly in numpy and checked against the real firmware code in the GDB Blackfin simulator.

    python3 tools/nrsim.py params [ISO|index] [sharpness] [--wb R G B] [--res N]   parameter struct
    python3 tools/nrsim.py buildsim [DIR]       build the patched simulator the tests need (see SIMULATOR)
    python3 tools/nrsim.py test [N]             bit-exact tests: model vs firmware code in the simulator
    python3 tools/nrsim.py bench                instruction counts per pixel for every kernel
    python3 tools/nrsim.py dng FILE.DNG OUT.npz [--iso I] [--sharp S] [--gi sim|approx]
                                                WB'd Bayer -> G / colour-difference planes -> Process_Noise

Library use:  p = noise_params(7, 2, wb=(0x8000, 0x4000, 0x6000));  G2, X2 = apply(G, X, p)

Findings are in docs/jpeg-noise.md. Summary ([V] = verified in the simulator, [I] = inferred):

WHERE IT RUNS [V]
  `Run` (bf0 0xffa10320) per 32-line block, flag bit 6 (JPEG flags 0x17ff), after
  `GreenInterpolationWithCo` and before `Process_Sharpness`. Call at 0xffa10c76:
      Process_Noise(w, h, X=[buf+0x34], G=[buf+0x3c], S1=[buf+0x38], S2=[buf+0x40], S1 again,
                    param=L2+0x238, &border, [buf+0x44] (unused))
  w, h = block size including the 16-pixel overlap on every side; S1/S2 are scratch planes (S1 is
  passed twice: as pass-1 output and as the kernels' line buffer). All planes are int16, row-major,
  stride w.

PLANES AT THAT POINT [V: GreenInterpolationWithCo run in the simulator]
  G: full-resolution interpolated green, 14-bit, black level still included (the WB stage computes
     blk + ((raw - blk) * gain >> 14), clamped 0..16383).
  X: the Bayer buffer, overwritten at the red and blue sites ((row + col) even in block coordinates,
     i.e. the R and B sites of the RGGB mosaic) with the colour difference G - R / G - B as estimated
     by the green interpolation.
     (Fit on real crops, tools/nrprev.py: X at an R site ~ B_est - G, at a B site ~ R_est - G, i.e. the
     other colour minus green; see docs/jpeg-noise.md section 2.) Green sites keep the white-balanced raw value and are not touched.
  border = 4 when the stage starts (green interpolation leaves 3, `Run` rounds odd values up).

PARAMETER STRUCT (L2+0x238, the `param` argument) [V]
  +0x00 A    pass-1 enable (1 = on)     LUTS 0x20c u32[5 sharpness][13 ISO]  (via `Set`)
  +0x04 B    kernel 0..5                LUTS 0x310 u32[5][13]
             (`Set`: JPEG resolution code 1 or 4 at ISO index 11/12 uses the ISO-1600 column 10)
  +0x08 T1 = 1 << S1, +0x0c S1         pass-1 blend scale; from W[L2+0x264] = LUTS 0x47c[ISO]
  +0x10 T2 = 1 << S2, +0x14 S2         pass-2 blend scale; from L2+0x264 and the WB gains
  +0x18 C  = [+0x38] (64), +0x1c CS = floor(log2 C) (6)       chroma attenuation
  +0x20/+0x24  DNG-noise scale from W[L2+0x266] (0 on the JPEG path -> 1, 0; not used here)
  +0x28 mode (LUTS 0x414, DNG only), +0x2c W s264, +0x2e W s266
  +0x30..+0x38  31, 128, 64  (LUTS 0x200)
  +0x320 u8[256] weight curve, indexed by G >> 6   (LUTS 0x4f0)
  CalculateNoiseParameter (L2 0xfeb164b8, soft float, called once per job in `Run`):
      k  = f32(31) * f32(s264 / 256);   a_i = trunc(f32(gain_i * k) / 16384)   (gains Q14 R, G, B)
      S1 = max(1, bitlength(a_G));      T1 = 1 << S1
      S2 = smallest m >= 2 with 4**(m-1) > max(a_R, a_B)**2 + a_G**2   (1 if that sum is 0)
      t  = trunc(s266 / 256 * 31);  +0x24 = bitlength(t) (0 if t <= 0);  +0x20 = 1 << that
      CS = floor(log2(C))

THE STAGE (b = incoming border, nb = new border written back) [V]
  Pass 1, only if A == 1 (stock: ISO 2500 only), on G:
      gs = 3x3 [1 2 1]x[1 2 1]/16 of G (horizontal then vertical, each /4 rounded half-to-even,
           unsigned saturating; Blackfin FU fractional MAC);
      over rows/cols [b+4, size-b-4):   d1 = min(|gs - G| (16-bit wrap), 32767)
      w1 = s16((d1 * curve[G >> 6]) >> 4);   W1 = w1 (kept for pass 2)
      if w1 < T1:  G = (G * w1 + gs * (T1 - w1)) >> S1          (else G unchanged)
  Pass 2, if B in 1..5, on X at the R/B sites:
      xs = same-colour separable smoothing of X (taps at +-2 px, horizontal then vertical):
        B=1 Gauss5CDI  [1 2 1] >> 2                    (floor)
        B=2 ASMBox9CDI [1 2 2 2 1] / 8                 (round half to even, saturating)
        B=3 Gauss13CDI [1 2 3 4 3 2 1] >> 4
        B=4 Gauss17CDI [1 3 4 5 6 5 4 3 1] >> 5
        B=5 Gauss21CDI [1 3 6 8 9 10 9 8 6 3 1] >> 6
      for sites in rows/cols [nb, size-nb) (checkerboard starting at (nb, nb)):
        A == 0:  g = min(G, 16383) and G is written back clamped;  d = s16(|X - xs|)
        A == 1:  g = G (after pass 1);                              d = s16(|X - xs| + W1)
        w = s16((d * curve[g >> 6]) >> 4)
        if w < T2:            X = ((T2 - w) * xs + w * X) >> S2       (blend towards the smooth value)
        elif (w >> S2) < C:   X = ((C - (w >> S2)) * X) >> CS        (attenuate the colour difference)
        else:                 X = 0                                   (grey)
  New border nb (quirk of the compiled code, all [V]):
      A=0: B=1..4 -> b + 2B;  B=5 -> 5 (absolute: the kernel then reads outside the block);
      A=1: B=5 -> b + 10;     B=1..4 -> B, B=0 -> 0 (absolute; B 1..4 read outside the block)
      A=0, B=0: nothing happens, border unchanged.
  So only A=0 with B 0..4 and A=1 with B 0 or 5 are usable; the stock LUTS uses A=0/B=1..4 and A=1/B=5.
  The border budget function (L2 0xfeb1664e) adds exactly these amounts (2B, or 10 for A=1/B=5).
  Other limits [V]: the curve byte is signed (values > 127 act negative); with A=1 nothing clamps G,
  so G > 16383 indexes past the curve into other L2 data (the model reads zeros there: not exact;
  real G after the green interpolation is 0..16383, so this does not occur in the camera [I]);
  block width must be a multiple of 4 (ASMBox9CDI faults at w % 4 == 2, pass 1 at odd w).

SIMULATOR
  Stock GDB's Blackfin simulator writes the 32-bit ALU result of a parallel (multi-issue)
  instruction before the 16-bit slots run, so a store in the same bundle saw the new value. On the
  hardware all slots read their operands first (and the firmware relies on it: in Process_Noise
  `R3 = R6 - R4 (NS) || W[P2 ++ P5] = R3.L` must store the old R3, or G gets overwritten with X - xs).
  `buildsim` builds a private copy of emu/build-sim with that fixed (emu/ itself is not touched).
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
LUTS_PATH = os.path.join(ROOT, 'work/unpacked/LUTS/PROCESS/LUTS')
ISOS = (160, 200, 250, 320, 400, 500, 640, 800, 1000, 1280, 1600, 2000, 2500)
SHARPNESS = ('off', 'low', 'standard', 'medium high', 'high')   # settings byte 0xc = 0..4 [I: names]

# LUTS offsets (luts-formats.md 6.1); L2 = LUTS offset + 0x68 for this whole block [V via Set]
OFF_A, OFF_B, OFF_MODE, OFF_S264, OFF_S266 = 0x20c, 0x310, 0x414, 0x47c, 0x4b0
OFF_K, OFF_CURVE = 0x200, 0x4f0

TAPS = {1: ((1, 2, 1), 2, 'floor'),
        2: ((1, 2, 2, 2, 1), 3, 'rne'),
        3: ((1, 2, 3, 4, 3, 2, 1), 4, 'floor'),
        4: ((1, 3, 4, 5, 6, 5, 4, 3, 1), 5, 'floor'),
        5: ((1, 3, 6, 8, 9, 10, 9, 8, 6, 3, 1), 6, 'floor')}
KERNEL_NAMES = {1: 'Gauss5CDI', 2: 'ASMBox9CDI', 3: 'Gauss13CDI', 4: 'Gauss17CDI', 5: 'Gauss21CDI'}
CAMERA_BORDER = 4          # border value when Process_Noise starts in `Run` [V]


# ============================================================================ parameters
def luts_bytes(path=None):
    return open(path or LUTS_PATH, 'rb').read()


def _bitlen_min1(v):
    n = 1
    while (v >> n) > 0:
        n += 1
    return n


def calculate_noise_parameter(s264, s266, gains, k30=31, k38=64):
    """CalculateNoiseParameter (L2 0xfeb164b8): returns the struct words +0x08..+0x24.
    float32 arithmetic like the firmware's soft-float routines; float->int truncates [V 408 cases]"""
    f = np.float32
    k = f(f(k30) * f(f(s264) / f(256.0)))
    a = [int(f(f(f(g) * k) / f(16384.0))) for g in gains]
    s1 = _bitlen_min1(a[1]) if (a[1] >> 1) > 0 else 1
    m = max(a[0], a[2])
    tot = m * m + a[1] * a[1]
    s2 = 1
    if tot >= 1:
        r0 = 2
        while True:
            s2 += 1
            c = (1 << r0) <= tot
            r0 += 2
            if not c:
                break
    t = int(f(f(f(s266) / f(256.0)) * f(k30)))
    n = _bitlen_min1(t) if t > 0 else 0
    cs = k38.bit_length() - 1 if k38 else -1
    return {'T1': 1 << s1, 'S1': s1, 'T2': 1 << s2, 'S2': s2, 'C': k38, 'CS': cs, 'T3': 1 << n, 'S3': n}


def noise_params(iso, sharp=2, wb=(0x4000, 0x4000, 0x4000), res=0, luts=None, dng=False):
    """parameter struct exactly as `Set` + CalculateNoiseParameter build it for a JPEG job.
    iso: index 0..12 (ISO 160..2500) or an ISO value; sharp: settings byte 0xc (0..4);
    wb: Q14 gains (R, G, B) = settings bytes 0xf/0x11/0x13; res: JPEG resolution code (byte 5)."""
    d = luts or luts_bytes()
    i = ISOS.index(iso) if iso > 12 else iso
    u = lambda o: struct.unpack_from('<I', d, o)[0]
    col = 10 if (res in (1, 4) and i in (11, 12)) else i
    A, B = u(OFF_A + 52 * sharp + 4 * col), u(OFF_B + 52 * sharp + 4 * col)
    s264 = u(OFF_S264 + 4 * i) & 0xffff
    s264 -= (s264 & 0x8000) << 1
    s266 = u(OFF_S266 + 4 * i) if dng else 0
    k = struct.unpack_from('<3I', d, OFF_K)
    p = {'A': A, 'B': B, 'iso_index': i, 'iso': ISOS[i], 'sharp': sharp, 's264': s264, 's266': s266,
         'k': k, 'curve': bytes(d[OFF_CURVE:OFF_CURVE + 256]), 'wb': tuple(wb),
         'luts_area': bytes(d[0x20c:0x4f0])}
    p.update(calculate_noise_parameter(s264, s266, wb, k[0], k[2]))
    return p


def param_struct(p):
    """the 0x420-byte block at L2+0x238 (only the fields Process_Noise reads are meaningful)"""
    b = bytearray(0x420)
    struct.pack_into('<10i', b, 0, p['A'], p['B'], p['T1'], p['S1'], p['T2'], p['S2'], p['C'], p['CS'],
                     p.get('T3', 1), p.get('S3', 0))
    struct.pack_into('<hh', b, 0x2c, p.get('s264', 0), p.get('s266', 0))
    struct.pack_into('<3I', b, 0x30, *p.get('k', (31, 128, 64)))
    if 'luts_area' in p:                       # L2+0x274..0x557 = LUTS 0x20c..0x4ef (A, B, ... tables)
        b[0x3c:0x320] = p['luts_area']
    b[0x320:0x420] = p['curve']
    return bytes(b)


# ============================================================================ numpy model
def _s16(a):
    a = np.asarray(a, np.int64) & 0xffff
    return a - ((a & 0x8000) << 1)


def _rne_shift(s, n):
    q = s >> n
    r = s - (q << n)
    half = 1 << (n - 1)
    return q + ((r > half) | ((r == half) & ((q & 1) == 1)))


def _filt(a, axis, taps, sh, mode):
    """same-colour 1-D filter (taps 2 px apart) along axis; output covers the valid part only"""
    r = len(taps) // 2
    n = a.shape[axis] - 4 * r
    acc = np.zeros(a.shape[:axis] + (n,) + a.shape[axis + 1:], np.int64)
    for k, t in enumerate(taps):
        sl = [slice(None)] * a.ndim
        sl[axis] = slice(2 * k, 2 * k + n)
        acc += t * a[tuple(sl)]
    if mode == 'floor':
        return _s16(acc >> sh)
    return np.clip(_rne_shift(acc, sh), -32768, 32767)


def cdi_smooth(X, B):
    """kernel B applied to the whole plane; result[r, c] belongs to X[r + R, c + R], R = 2 * radius"""
    taps, sh, mode = TAPS[B]
    return _filt(_filt(_s16(X), 1, taps, sh, mode), 0, taps, sh, mode)


def gauss3(G):
    """ASMGauss3: result[r, c] belongs to G[r + 1, c + 1] (inputs read as unsigned 16-bit)"""
    a = np.asarray(G, np.int64) & 0xffff
    h = np.clip(_rne_shift(a[:, :-2] + 2 * a[:, 1:-1] + a[:, 2:], 2), 0, 65535)
    return np.clip(_rne_shift(h[:-2] + 2 * h[1:-1] + h[2:], 2), 0, 65535)


def new_border(A, B, b):
    """border after the stage; raises for the combinations whose kernel reads outside the block"""
    if A != 1:
        if B <= 0:
            return b
        if B in (1, 2, 3, 4):
            return b + 2 * B
        raise ValueError(f'A=0 B={B}: border becomes {B}, the kernel reads outside the block')
    if B == 5:
        return b + 10
    if B <= 0:
        return 0
    raise ValueError(f'A=1 B={B}: border becomes {B}, the kernel reads outside the block')


def _core(X, G, p, e1, rows, cols):
    """pass 1 on the rectangle e1 = (r0, r1, c0, c1), pass 2 at the sites (rows, cols)"""
    X = _s16(X)
    G = _s16(G)
    # the firmware indexes B[param + 0x320 + (G >> 6)] (signed byte): G outside 0..16383 reads the
    # struct before the curve or L2 after it (L2+0x658..: sharpening mode, sharpness, ...; zeros here)
    mem = np.frombuffer(param_struct(p) + bytes(0x100), np.int8).astype(np.int64)
    lut = lambda idx: mem[0x320 + idx]
    A, B = p['A'], p['B']
    W1 = None
    if A == 1:
        r0, r1, c0, c1 = e1
        gs = np.zeros_like(G)
        gs[1:-1, 1:-1] = _s16(gauss3(G))
        g0, ga = G[r0:r1, c0:c1], gs[r0:r1, c0:c1]
        d1 = np.minimum(np.abs(_s16(ga - g0)), 32767)
        w1 = _s16((d1 * lut(g0 >> 6)) >> 4)
        W1 = np.zeros_like(G)
        W1[r0:r1, c0:c1] = w1
        T, S = p['T1'], p['S1']
        G[r0:r1, c0:c1] = np.where(w1 < T, _s16((g0 * w1 + ga * (T - w1)) >> S), g0)
    if B in TAPS and len(rows):
        R = 4 * (len(TAPS[B][0]) // 2) // 2
        h, w = G.shape
        sm = np.zeros_like(X)
        sm[R:h - R, R:w - R] = cdi_smooth(X, B)
        x, xs = X[rows, cols], sm[rows, cols]
        if A == 1:
            g = G[rows, cols]
            d = _s16(np.abs(x - xs) + W1[rows, cols])
        else:
            g = np.minimum(G[rows, cols], 16383)
            G[rows, cols] = g
            d = _s16(np.abs(x - xs))
        wgt = _s16((d * lut(g >> 6)) >> 4)
        T, S, C, CS = p['T2'], p['S2'], p['C'], p['CS']
        blend = _s16(((T - wgt) * xs + wgt * x) >> S)
        k = _s16(wgt >> S)
        att = np.where(k < C, _s16(((C - k) * x) >> CS), 0)
        X[rows, cols] = np.where(wgt < T, blend, att)
    return X, G


def process_noise_block(X, G, p, b=CAMERA_BORDER):
    """exact model of one Process_Noise call on a w x h block; returns X', G', new border"""
    G = np.asarray(G)
    h, w = G.shape
    A, B = p['A'], p['B']
    if A != 1 and B <= 0:
        return _s16(X), _s16(G), b
    nb = new_border(A, B, b)
    e = b + 4
    n = (w - 2 * nb) // 2
    rows, cols = np.zeros(0, int), np.zeros(0, int)
    if B in TAPS and n > 0 and h - 2 * nb > 0:
        rr = np.arange(nb, h - nb)
        rows = np.repeat(rr, n)
        cols = (nb + ((rr - nb) & 1))[:, None] + 2 * np.arange(n)[None, :]
        cols = cols.ravel()
    X2, G2 = _core(X, G, p, (e, h - e, e, w - e), rows, cols)
    return X2, G2, nb


def reach(p):
    """pixels next to the frame edge the whole-image model leaves unprocessed"""
    r = 2 * (len(TAPS[p['B']][0]) // 2) if p['B'] in TAPS else 0
    return max(r, 1 if p['A'] == 1 else 0)


def apply(G, X, p, rb_parity=0, strip=512):
    """whole-frame Process_Noise. G, X: H x W planes in the format above; the R/B (colour
    difference) sites are those with (row + col) % 2 == rb_parity (0 for an RGGB frame whose
    origin is a red pixel). Works in strips (exact: the filter is local). Pixels closer than
    reach(p) to the frame edge are left as they are (the camera crops >= 22 px anyway).
    Returns (G', X') as int16."""
    G = _s16(G)
    X = _s16(X)
    H, W = G.shape
    if p['A'] != 1 and p['B'] <= 0:
        return G.astype(np.int16), X.astype(np.int16)
    if p['B'] not in TAPS and p['B'] > 0:
        raise ValueError('B must be 0..5')
    m = reach(p)
    ov = m + 2
    Go, Xo = G.copy(), X.copy()
    for y0 in range(0, H, strip):
        a, z = max(0, y0 - ov), min(H, y0 + strip + ov)
        g, x = G[a:z], X[a:z]
        hh = z - a
        r0, r1 = max(m, y0 - a), min(hh - m, y0 + strip - a)
        if r1 <= r0:
            continue
        e1 = (max(1, r0), min(hh - 1, r1), 1, W - 1) if p['A'] == 1 else (0, 0, 0, 0)
        rows, cols = [], []
        if p['B'] in TAPS:
            rr, cc = np.mgrid[r0:r1, m:W - m]
            sel = ((rr + a + cc) % 2) == rb_parity
            rows, cols = rr[sel], cc[sel]
        x2, g2 = _core(x, g, p, e1, np.asarray(rows, int), np.asarray(cols, int))
        Go[a + r0:a + r1] = g2[r0:r1]
        Xo[a + r0:a + r1] = x2[r0:r1]
    return Go.astype(np.int16), Xo.astype(np.int16)


# ============================================================================ simulator
SIM_DEFAULT = os.path.join(ROOT, 'work', 'nrsim', 'build-sim', 'sim', 'bfin', 'run')
OBJCOPY = os.environ.get('OBJCOPY', '/opt/homebrew/opt/binutils/bin/objcopy')
FIS = os.path.join(ROOT, 'emu/work/t3/fis.bin')
PROM = os.path.join(ROOT, 'emu/work/t3/prom.bin')
SIM_PATCH_OLD = """  insn_len = _interp_insn_bfin (cpu, pc);

  /* Proper display of multiple issue instructions.  */
  if (insn_len == 8)
    {
      PARALLEL_GROUP = BFIN_PARALLEL_GROUP1;
      _interp_insn_bfin (cpu, pc + 4);
      PARALLEL_GROUP = BFIN_PARALLEL_GROUP2;
      _interp_insn_bfin (cpu, pc + 6);
    }
"""
SIM_PATCH_NEW = """  bu32 m9_dold[8], m9_dnew[8];
  for (i = 0; i < 8; i++)
    m9_dold[i] = DREG (i);

  insn_len = _interp_insn_bfin (cpu, pc);

  /* Proper display of multiple issue instructions.  */
  if (insn_len == 8)
    {
      /* nrsim: the 16-bit slots must read the data registers as they were before the
         instruction; the 32-bit slot has already written its result.  */
      for (i = 0; i < 8; i++)
        { m9_dnew[i] = DREG (i); DREG (i) = m9_dold[i]; }
      PARALLEL_GROUP = BFIN_PARALLEL_GROUP1;
      _interp_insn_bfin (cpu, pc + 4);
      PARALLEL_GROUP = BFIN_PARALLEL_GROUP2;
      _interp_insn_bfin (cpu, pc + 6);
      for (i = 0; i < 8; i++)
        if (m9_dnew[i] != m9_dold[i])
          DREG (i) = m9_dnew[i];
    }
"""


def build_sim(dst=None):
    """copy emu/build-sim (+ a copy of the sim sources, other sources symlinked) to dst, apply the
    parallel-issue fix to the copy and rebuild bfin/run there. emu/ is only read."""
    dst = os.path.abspath(dst or os.path.join(ROOT, 'work', 'nrsim'))
    emu = os.path.join(ROOT, 'emu')
    src = os.path.join(dst, 'src', 'gdb-16.3')
    os.makedirs(dst, exist_ok=True)
    if not os.path.isdir(os.path.join(dst, 'build-sim')):
        subprocess.run(['cp', '-Rp', os.path.join(emu, 'build-sim'), os.path.join(dst, 'build-sim')], check=True)
    os.makedirs(src, exist_ok=True)
    for n in os.listdir(os.path.join(emu, 'src', 'gdb-16.3')):
        t = os.path.join(src, n)
        if n == 'sim':
            if not os.path.isdir(t):
                subprocess.run(['cp', '-Rp', os.path.join(emu, 'src', 'gdb-16.3', 'sim'), t], check=True)
        elif not os.path.lexists(t):
            os.symlink(os.path.join(emu, 'src', 'gdb-16.3', n), t)
    f = os.path.join(src, 'sim', 'bfin', 'bfin-sim.c')
    s = open(f).read()
    if 'nrsim:' not in s:
        assert s.count(SIM_PATCH_OLD) == 1, 'unexpected bfin-sim.c'
        open(f, 'w').write(s.replace(SIM_PATCH_OLD, SIM_PATCH_NEW))
    subprocess.run(['make', 'bfin/run'], cwd=os.path.join(dst, 'build-sim', 'sim'), check=True)
    return os.path.join(dst, 'build-sim', 'sim', 'bfin', 'run')


def sim_path():
    p = os.environ.get('NRSIM_SIM', SIM_DEFAULT)
    if not os.path.exists(p):
        raise SystemExit(f'patched simulator not found at {p}: run  python3 tools/nrsim.py buildsim')
    return p


_FW = None


def fw_regions():
    """bf0 core-A L1 code, L1 code/cache bank and L2 as loaded after boot. DMAmemcpy is redirected
    to direct_memcpy (the BF547 model has no BF561 memory DMA; both just copy)."""
    global _FW
    if _FW is None:
        import bf561
        from bfasm import Asm
        runs = bf561.image('bf0')
        out = []
        for lo, hi in ((0xffa00000, 0xffa04000), (0xffa10000, 0xffa14000), (0xfeb00000, 0xfeb20000)):
            b = bytearray(bf561.region_bytes(runs, lo, hi)[0])
            if lo == 0xffa10000:
                st = Asm(0xffa1160e)
                st.jump_l(0xffa113a8)
                c = st.assemble()
                st.verify()
                b[0x160e:0x160e + len(c)] = c
            out.append((lo, bytes(b)))
        _FW = out
    return _FW


HARN, CAP, STACK = 0x20000, 0x30000, 0x3f000


def _harness(calls):
    """calls: list of (fn, regs, stack args); records the instruction count around each call"""
    from bfasm import Asm
    a = Asm(HARN)
    a.li('P0', STACK)
    a.mov('SP', 'P0')
    a.add7('SP', -0x40)
    marks = []
    for i, (fn, regs, stack) in enumerate(calls):
        for j, v in enumerate(stack):
            a.li('R3', v)
            a.st32('SP', 0xc + 4 * j, 'R3')
        for j, v in enumerate(regs):
            a.li('R%d' % j, v)
        a.li('P2', fn)
        a.label(f'c{i}')
        a.call_p('P2')
        a.label(f'r{i}')
        a.li('P0', CAP + 8 + 4 * i)
        a.st32('P0', 0, 'R0')
    a.li('P0', CAP)
    a.li('R0', 0x600d)
    a.st32('P0', 4, 'R0')
    a.label('halt')
    a.jump_s('halt')
    code = a.assemble()
    a.verify()
    for i in range(len(calls)):
        marks += [a.labels[f'c{i}'], a.labels[f'r{i}']]
    return code, marks


def sim_run(calls, data, reads, max_insns, count=False):
    """run the firmware calls in the simulator. data: [(addr, bytes)] in DDR; reads: [(addr, n)].
    returns (list of bytes, return values, instruction counts per call or None)"""
    code, marks = _harness(calls)
    with tempfile.TemporaryDirectory() as tmp:
        secs = [(HARN, code)] + list(data) + fw_regions()
        paths = []
        for i, (ad, b) in enumerate(secs):
            pth = os.path.join(tmp, f's{i}.bin')
            open(pth, 'wb').write(b)
            paths.append(pth)
        elf = os.path.join(tmp, 'img.elf')
        cmd = [OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address',
               f'.data={HARN:#x}', '--rename-section', '.data=.text,alloc,load,code,contents',
               '--set-start', f'{HARN:#x}']
        for i, (ad, b) in enumerate(secs[1:], 1):
            cmd += ['--add-section', f'.s{i}={paths[i]}', '--set-section-flags', f'.s{i}=alloc,load,code,contents',
                    '--change-section-address', f'.s{i}={ad:#x}']
        subprocess.run(cmd + [paths[0], elf], check=True, capture_output=True)
        dump = os.path.join(tmp, 'ddr.bin')
        env = dict(os.environ, M9_MAX_INSNS=str(max_insns), M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'),
                   M9_RTC=os.path.join(tmp, 'rtc.txt'), M9_QUIET_MMR='1', M9_QUIET_SLOTS='1')
        if count:
            env['M9_TRACE_PCS'] = ','.join('%x' % m for m in marks)
        r = subprocess.run([sim_path(), '--environment', 'operating', '--model', 'bf547',
                            '--memory-region', '0,0x4000000', elf], capture_output=True, env=env)
        if not os.path.exists(dump):
            raise RuntimeError(f'simulator failed: {r.stderr[-800:]!r}')
        with open(dump, 'rb') as f:
            f.seek(CAP)
            hdr = f.read(8 + 4 * len(calls))
            out = []
            for ad, n in reads:
                f.seek(ad)
                out.append(f.read(n))
    if struct.unpack_from('<I', hdr, 4)[0] != 0x600d:
        raise RuntimeError('harness did not finish (raise max_insns?)')
    rets = struct.unpack_from('<%di' % len(calls), hdr, 8)
    counts = None
    if count:
        import re
        hits = [int(m) for m in re.findall(rb'reached [0-9a-f]+ after (\d+) insns', r.stderr)]
        counts = [hits[2 * i + 1] - hits[2 * i] for i in range(len(calls))]
    return out, rets, counts


BX, BG, BS1, BS2, BPAR, BBRD, B44 = 0x100000, 0x200000, 0x300000, 0x400000, 0x500000, 0x510000, 0x600000


def sim_process_noise(X, G, p, b=CAMERA_BORDER, count=False, max_insns=None):
    """run the firmware's Process_Noise on one block, called exactly as `Run` calls it"""
    G = np.asarray(G)
    h, w = G.shape
    i16 = lambda a: np.asarray(a).astype('<i2').tobytes()
    data = [(BX, i16(X)), (BG, i16(G)), (BS1, bytes(2 * w * h)), (BS2, bytes(2 * w * h)),
            (BPAR, param_struct(p)), (BBRD, struct.pack('<i', b))]
    call = (0xffa02990, [w, h, BX], [BG, BS1, BS2, BS1, BPAR, BBRD, B44])
    n = 2 * w * h
    out, _, counts = sim_run([call], data, [(BX, n), (BG, n), (BBRD, 4)],
                             max_insns or (300 * w * h + 2_000_000), count)
    f = lambda bb: np.frombuffer(bb, '<i2').reshape(h, w).astype(np.int64)
    res = (f(out[0]), f(out[1]), struct.unpack('<i', out[2])[0])
    return res + (counts[0],) if count else res


def sim_calculate_noise_parameter(cases):
    """cases: [(s264, s266, (gR, gG, gB), k30, k38)] -> struct words +0x08..+0x24 per case"""
    base = 0x700000
    data = bytearray(0x100 * len(cases))
    calls = []
    for i, (s4, s6, g, k30, k38) in enumerate(cases):
        o = 0x100 * i
        struct.pack_into('<I', data, o + 0x30, k30)
        struct.pack_into('<I', data, o + 0x38, k38)
        struct.pack_into('<3I', data, o + 0x80, *g)
        calls.append((0xfeb164b8, [s4 & 0xffffffff, s6, base + o + 0x80], [base + o]))
    out, _, _ = sim_run(calls, [(base, bytes(data))], [(base, len(data))], 30000 * len(cases) + 200000)
    return [struct.unpack_from('<8i', out[0], 0x100 * i + 8) for i in range(len(cases))]


GI = 0xfeb10660   # GreenInterpolationWithCo


def sim_green_interp(bayer, b=0, count=False):
    """firmware green interpolation on one block (as `Run` calls it). bayer: white-balanced 14-bit
    mosaic with black level, R at (0, 0). returns X (colour differences at R/B sites), G, border"""
    bayer = np.asarray(bayer)
    h, w = bayer.shape
    i16 = lambda a: np.asarray(a).astype('<i2').tobytes()
    z = bytes(2 * w * h)
    data = [(BX, i16(bayer)), (BG, z), (BS1, z), (BS2, z), (B44, z), (BBRD, struct.pack('<i', b))]
    call = (GI, [BX, BG, BS1], [BS2, w, h, 2, BBRD, B44])
    n = 2 * w * h
    out, _, counts = sim_run([call], data, [(BX, n), (BG, n), (BBRD, 4)], 400 * w * h + 2_000_000, count)
    f = lambda bb: np.frombuffer(bb, '<i2').reshape(h, w).astype(np.int64)
    res = (f(out[0]), f(out[1]), struct.unpack('<i', out[2])[0])
    return res + (counts[0],) if count else res


def green_interp_frame(bayer, tile=(256, 512), margin=8, progress=True):
    """firmware green interpolation over a whole frame, tile by tile in the simulator (exact in the
    interior: the interpolation is local; tiles overlap by `margin` >= its 3-pixel reach).
    Slow: about 6 minutes for a full 18 MP frame on this Mac."""
    bayer = np.asarray(bayer)
    H, W = bayer.shape
    G = np.zeros((H, W), np.int64)
    X = bayer.astype(np.int64).copy()
    th, tw = tile
    jobs = [(y, x) for y in range(0, H, th) for x in range(0, W, tw)]
    for k, (y, x) in enumerate(jobs):
        a, c = max(0, y - margin), max(0, x - margin)
        z, e = min(H, y + th + margin), min(W, x + tw + margin)
        xb, gb, _ = sim_green_interp(bayer[a:z, c:e])
        G[y:min(H, y + th), x:min(W, x + tw)] = gb[y - a:y - a + min(th, H - y), x - c:x - c + min(tw, W - x)]
        X[y:min(H, y + th), x:min(W, x + tw)] = xb[y - a:y - a + min(th, H - y), x - c:x - c + min(tw, W - x)]
        if progress and k % 20 == 0:
            print(f'  green interpolation tile {k + 1}/{len(jobs)}', file=sys.stderr)
    return G, X


def approx_planes(bayer):
    """quick stand-in for the firmware green interpolation (bilinear G; X = G - C at R/B sites)"""
    b = np.asarray(bayer, np.int64)
    H, W = b.shape
    rb = (np.add.outer(np.arange(H), np.arange(W)) % 2) == 0
    pad = np.pad(b, 1, mode='reflect')
    nb4 = (pad[:-2, 1:-1] + pad[2:, 1:-1] + pad[1:-1, :-2] + pad[1:-1, 2:] + 2) >> 2
    G = np.where(rb, nb4, b)
    X = np.where(rb, G - b, b)
    return G, X


# ============================================================================ DNG helper
def dng_bayer(path):
    """M9 DNG -> camera-like white-balanced 14-bit mosaic with black level (Process_WB on the
    linearised data), RGGB with R at (0, 0); also returns the Q14 gains and the ISO"""
    import m9tiff
    bb = open(path, 'rb').read()
    d = dict(m9tiff.ifds(bb)[0])
    t0, raw = d['IFD0'], d['SUB0']
    W, H = raw[0x100], raw[0x101]
    so = raw[0x111]
    so = so if isinstance(so, list) else [so]
    sc = raw[0x117]
    sc = sc if isinstance(sc, list) else [sc]
    a = np.frombuffer(b''.join(bb[o:o + c] for o, c in zip(so, sc)), np.uint8)[:W * H].reshape(H, W)
    lin = np.array(raw[0xc618], np.int64)
    v = lin[a]
    blk = int(raw[0xc61a])
    neutral = np.array(t0[0xc628], float)
    g = np.rint(16384 * neutral[1] / neutral).astype(np.int64)
    gm = np.zeros((H, W), np.int64)
    gm[0::2, 0::2] = g[0]
    gm[0::2, 1::2] = g[1]
    gm[1::2, 0::2] = g[1]
    gm[1::2, 1::2] = g[2]
    out = np.clip(blk + (((v - blk) * gm) >> 14), 0, 16383)
    iso = None
    ex = d.get('EXIF', {})
    if isinstance(ex, dict):
        iso = ex.get(0x8827)
        iso = iso[0] if isinstance(iso, list) else iso
    return out, tuple(int(x) for x in g), blk, iso


# ============================================================================ tests
def _rand_planes(rng, h, w, kind):
    if kind == 'random':
        return rng.integers(-3000, 3000, (h, w)), rng.integers(0, 16384, (h, w))
    if kind == 'extreme':
        return rng.integers(-32768, 32768, (h, w)), rng.integers(0, 32768, (h, w))
    yy, xx = np.mgrid[0:h, 0:w]
    base = 300 + 12000 * (0.5 + 0.5 * np.sin(xx / 7.0 + yy / 11.0))
    G = np.clip(base + rng.normal(0, rng.choice([20, 80, 250]), (h, w)), 0, 16383).astype(np.int64)
    X = (300 * np.cos(yy / 5.0) + rng.normal(0, rng.choice([30, 120, 400]), (h, w))).astype(np.int64)
    if kind == 'edges':
        X[:, w // 2:] += 2500
        G[h // 2:] = np.clip(G[h // 2:] + 6000, 0, 16383)
    return X, G


def run_tests(n=4, seed=1):
    rng = np.random.default_rng(seed)
    d = luts_bytes()
    stock = [noise_params(i, 2, wb=(0x8000, 0x4000, 0x6000), luts=d) for i in range(13)]
    sets = []
    for A, B in ((0, 1), (0, 2), (0, 3), (0, 4), (1, 5), (1, 0), (0, 0)):
        for _ in range(n):
            wb = tuple(int(v) for v in rng.integers(0x3000, 0xc000, 3))
            p = dict(noise_params(int(rng.integers(0, 13)), 2, wb=wb, luts=d))
            p['A'], p['B'] = A, B
            if rng.random() < 0.3:                      # odd scales too
                p['S1'] = int(rng.integers(1, 12)); p['T1'] = 1 << p['S1']
                p['S2'] = int(rng.integers(1, 12)); p['T2'] = 1 << p['S2']
            sets.append(p)
    sets += [stock[i] for i in (0, 3, 7, 10, 11, 12)]
    bad = 0
    for k, p in enumerate(sets):
        kind = ('random', 'smooth', 'edges', 'extreme')[k % 4]
        h = int(rng.integers(36, 64)) & ~1
        w = int(rng.integers(36, 90)) & ~3          # the firmware faults on w % 4 == 2 (Box9) or odd w
        b = int(rng.choice([4, 4, 2, 6]))
        X, G = _rand_planes(rng, h, w, kind)
        if p['A'] == 1:
            G = np.minimum(G, 16383)               # pass 1 has no clamp: larger G reads past the curve
        sx, sg, sb = sim_process_noise(X, G, p, b)
        mx, mg, mb = process_noise_block(X, G, p, b)
        ok = np.array_equal(sx, mx) and np.array_equal(sg, mg) and sb == mb
        bad += not ok
        print(f'{"ok  " if ok else "FAIL"} A={p["A"]} B={p["B"]} T1={p["T1"]} T2={p["T2"]} {kind:8s} '
              f'{h}x{w} b={b} -> {sb}/{mb}  X changed {int((sx != X).sum())}, '
              f'mismatch X {int((sx != mx).sum())} G {int((sg != mg).sum())}')
    # CalculateNoiseParameter
    cases = []
    for _ in range(150):
        g = tuple(int(rng.choice([0x4000, rng.integers(0x3000, 0x10000)])) for _ in range(3))
        cases.append((int(rng.integers(0, 2500)), int(rng.integers(0, 2500)), g, 31, 64))
    for i in range(13):
        s4, s6 = struct.unpack_from('<I', d, OFF_S264 + 4 * i)[0], struct.unpack_from('<I', d, OFF_S266 + 4 * i)[0]
        cases.append((s4, s6, (0x4000, 0x4000, 0x4000), 31, 64))
    got = sim_calculate_noise_parameter(cases)
    keys = ('T1', 'S1', 'T2', 'S2', 'C', 'CS', 'T3', 'S3')
    cbad = sum(tuple(r) != tuple(calculate_noise_parameter(*c[:3], c[3], c[4])[k] for k in keys)
               for c, r in zip(cases, got))
    print(f'CalculateNoiseParameter: {len(cases)} cases, {cbad} mismatches')
    print(f'Process_Noise: {len(sets)} blocks, {bad} mismatches')
    return bad + cbad


def bench():
    """instruction counts of the stage per block pixel (block = 32 rows + 2 x 16 border)"""
    rng = np.random.default_rng(7)
    d = luts_bytes()
    h, w = 64, 160
    X, G = _rand_planes(rng, h, w, 'smooth')
    print(f'block {w} x {h} (b = 4); counts per block pixel / per output pixel of the 32-row x {w - 32} core')
    for A, B in ((0, 1), (0, 2), (0, 3), (0, 4), (1, 5), (1, 0)):
        p = dict(noise_params(7, 2, luts=d))
        p['A'], p['B'] = A, B
        *_, n = sim_process_noise(X, G, p, 4, count=True)
        name = KERNEL_NAMES.get(B, '-') + (' + pass 1' if A == 1 else '')
        print(f'  A={A} B={B} {name:24s} {n:9d} insns  {n / (w * h):6.1f}/px  {n / (32 * (w - 32)):6.1f}/core px')
    bay = rng.integers(0, 16384, (h, w))
    *_, n = sim_green_interp(bay, count=True)
    print(f'  GreenInterpolationWithCo             {n:9d} insns  {n / (w * h):6.1f}/px')


def _parse_iso(s):
    v = int(s)
    return ISOS.index(v) if v > 12 else v


def main():
    args = sys.argv[1:]
    if not args:
        raise SystemExit(__doc__)
    cmd = args.pop(0)
    if cmd == 'params':
        wb, res = (0x4000, 0x4000, 0x4000), 0
        if '--wb' in args:
            i = args.index('--wb')
            wb = tuple(int(x, 0) for x in args[i + 1:i + 4])
            del args[i:i + 4]
        if '--res' in args:
            i = args.index('--res')
            res = int(args[i + 1])
            del args[i:i + 2]
        isos = [_parse_iso(args[0])] if args else range(13)
        sh = int(args[1]) if len(args) > 1 else 2
        for i in isos:
            p = noise_params(i, sh, wb=wb, res=res)
            print(f"ISO {p['iso']:4d} (index {i:2d}) sharp {sh}: A={p['A']} B={p['B']} "
                  f"({KERNEL_NAMES.get(p['B'], 'none')}) s264={p['s264']} T1={p['T1']} S1={p['S1']} "
                  f"T2={p['T2']} S2={p['S2']} C={p['C']} CS={p['CS']}")
    elif cmd == 'buildsim':
        print(build_sim(args[0] if args else None))
    elif cmd == 'test':
        sys.exit(1 if run_tests(int(args[0]) if args else 4) else 0)
    elif cmd == 'bench':
        bench()
    elif cmd == 'dng':
        path, out = args[0], args[1]
        opt = dict(zip(args[2::2], args[3::2]))
        bay, gains, blk, iso = dng_bayer(path)
        i = _parse_iso(opt['--iso']) if '--iso' in opt else (ISOS.index(iso) if iso in ISOS else 0)
        p = noise_params(i, int(opt.get('--sharp', 2)), wb=gains)
        if opt.get('--gi', 'approx') == 'sim':
            G, X = green_interp_frame(bay)
        else:
            G, X = approx_planes(bay)
        G2, X2 = apply(G, X, p)
        np.savez_compressed(out, bayer=bay.astype(np.int16), G=G.astype(np.int16), X=X.astype(np.int16),
                            G_nr=G2, X_nr=X2, black=blk, gains=gains, iso_index=i)
        print(f'{out}: ISO index {i}, A={p["A"]} B={p["B"]} T2={p["T2"]}, '
              f'{int((X2 != X).sum())} colour-difference values changed')
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    main()
