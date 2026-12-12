# JPEG-path noise reduction (`Process_Noise`)

Firmware 1.216, BF561 core A image pipeline. Tool: `tools/nrsim.py` (numpy model + simulator harness).
Tags: **[V]** verified by running the firmware code in the simulator, **[I]** inferred from the code or data.

## 1. Where it runs

- `Run` (bf0 0xffa10320) processes the frame in 32-line blocks with a 16-pixel overlap on every side. Each block goes through
  WB → `GreenInterpolationWithCo` (0xfeb10660) → **`Process_Noise` (0xffa02990)** → `Process_Sharpness` → R/B interpolation.
  Process_Noise runs when flag bit 6 is set (the JPEG job flags are 0x17ff) [V call site 0xffa10c76].
- The symbol "Process_Noise 436" at 0xffa015d8 in the map is stale. That address is inside `ASMGauss3` [V].
- Call, as `Run` makes it [V]:
  `Process_Noise(w, h, X, G, S1, S2, S1, param, &border, unused)`

  | Argument | Meaning |
  |---|---|
  | `w`, `h` | block size, including the overlap |
  | `X` | `[buf+0x34]`, the Bayer / colour-difference plane |
  | `G` | `[buf+0x3c]`, the full-resolution green plane |
  | `S1`, `S2` | scratch planes. S1 is passed twice: once as the pass-1 weight plane, once as the kernels' line buffer |
  | `param` | L2+0x238 |
  | `border` | how many pixels at each edge of the block are already invalid; 4 on entry |

  All planes are int16, row-major, stride `w`.
- The block width must be a multiple of 4. Otherwise the 32-bit loads fault: ASMBox9CDI faults at w%4==2, and pass 1 faults at odd w [V].

## 2. Input planes: what you must produce from a DNG

`GreenInterpolationWithCo` was run in the simulator to establish this [V].

- **Mosaic before GI**: 14-bit RGGB with R at (0,0), black level (~205 in the M9 DNGs) still included, white-balanced by
  `blk + ((v - blk) * gain >> 14)`, clamped to 0..16383. `v` is the linearised DNG value (table 0xc618), and the gains are Q14 (G = 16384).
  `nrsim.dng_bayer()` does exactly this.
- **G plane**: green interpolated at every pixel, same scale. GI also rewrites G at green sites.
- **X plane**: at R and B sites (row+col even), the colour difference **G − R** or **G − B** from GI's directional estimate. It is not simply interpolated G minus the raw value [V].
  - Correction from fitting real crops (`tools/nrprev.py`; regression over firmware GI output on an ISO 800 photo) [V for the fit, I for the meaning]:
    at an **R site** X ≈ **B_est − G** (B_est = mean of the 4 diagonal B neighbours, coefficient 0.83), and at a **B site** X ≈ **R_est − G**
    (0.91). The site's own raw value has a coefficient of about 0. So the sign is "other colour minus green", and each lattice carries
    the *other* colour's difference. Rendering with R = G + spread(X at B sites), B = G + spread(X at R sites) reproduces the stock JPG's
    mean colour within about 1 level; the reading "G − own colour" gave a ~100-level magenta cast in the shadows. At green sites X keeps the WB'd raw green, and Process_Noise never touches those values.
- For bit-exact camera planes, use `nrsim.green_interp_frame(bayer)`, which runs the firmware GI tile by tile in the simulator.
  - Tiled output is identical to single-block output [V].
  - It costs about 12 instructions per pixel in the DSP; a full frame took 6 min in the simulator (M-series Mac).
  - `nrsim.approx_planes()` is a quick bilinear stand-in (not exact).

## 3. Parameter struct (L2+0x238)

`Set` copies LUTS 0x1a0.. to L2 (L2 = LUTS offset + 0x68) and fills these fields. `CalculateNoiseParameter` (0xfeb164b8) runs once per job [V].

| Offset | Field | Source |
|---|---|---|
| +0x00 | A, pass-1 enable | LUTS 0x20c `u32[5 sharpness][13 ISO]`. Stock: 0 except ISO 2500 = 1 |
| +0x04 | B, kernel 0..5 | LUTS 0x310 `u32[5][13]`. Stock: 1,1,1,2,2,2,2,2,2,3,3,4,5 (ISO 160..2500), same for all sharpness values |
| | (override) | In `Set`: JPEG resolution code 1 or 4 at ISO index 11/12 takes A and B from column 10 (ISO 1600) |
| +0x08/+0x0c | T1 = 1<<S1, S1 | pass-1 scale, see the formula below |
| +0x10/+0x14 | T2 = 1<<S2, S2 | pass-2 scale; **depends on the white-balance gains** |
| +0x18/+0x1c | C, CS = floor(log2 C) | C = LUTS 0x208 = 64, so CS = 6 |
| +0x20/+0x24 | DNG-noise scale | from s266; 1/0 on the JPEG path. Not read here |
| +0x2c | s264 | LUTS 0x47c[ISO]: 256, 291, 332, 384, 437, 498, 576, 656, 747, 863, 984, 1121, 1278 |
| +0x30..+0x38 | 31, 128, 64 | LUTS 0x200 |
| +0x320 | int8 curve[256] | LUTS 0x4f0, indexed by `G >> 6`: 16,16,16,16,16,14,13,12,11,… down to 2 |

CalculateNoiseParameter, in IEEE float32 with truncation. It matched the simulator in 408 + 163 cases [V]:

```
k   = 31 * (s264/256)
a_i = trunc(gain_i * k / 16384)          gains Q14 (R, G, B)
S1  = max(1, bitlength(a_G))
S2  = smallest m >= 2 with 4^(m-1) > max(a_R, a_B)^2 + a_G^2
```

ISO index is `ISO code byte − 4`. Index 0..12 = ISO 160, 200, 250, 320, 400, 500, 640, **800 = 7**, 1000, 1280, 1600, 2000, 2500.
`python3 tools/nrsim.py params [ISO] [sharp] --wb R G B` prints the struct.

| | A | B | T1/S1 | T2/S2, gains 1,1,1 | T2/S2, typical daylight (2.36, 1, 1.41) | C/CS |
|---|---|---|---|---|---|---|
| ISO 160 | 0 | 1 (Gauss5CDI) | 32/5 | 128/7 | 256/8 | 64/6 |
| ISO 800 | 0 | 2 (ASMBox9CDI) | 128/7 | 256/8 | 512/9 | 64/6 |

"Standard" sharpness is assumed to be settings value 2 [I]. A and B are identical for all five sharpness columns anyway.

## 4. The algorithm [V, bit-exact]

**Pass 1** runs only when A == 1. It smooths G (luma) over rows and columns [b+4, size−b−4):

```
gs = ASMGauss3(G)            [1 2 1] horizontal, then vertical; each pass /4 rounded half-to-even, unsigned saturating
d1 = min(|gs - G| (16-bit wrap), 32767)
w1 = s16(d1 * curve[G>>6] >> 4)          kept as W1 for pass 2
G  = (G*w1 + gs*(T1 - w1)) >> S1   if w1 < T1, else unchanged
```

**Pass 2** runs when B is 1..5. It smooths X at the R/B sites in rows and columns [nb, size−nb). Kernels are same-colour (taps 2 px apart), separable, horizontal first, with int16 intermediates.

| B | Kernel | Taps | Normalise |
|---|---|---|---|
| 1 | Gauss5CDI | 1 2 1 | >>2, floor |
| 2 | ASMBox9CDI | 1 2 2 2 1 | /8, round half-to-even, saturating (fractional MAC) |
| 3 | Gauss13CDI | 1 2 3 4 3 2 1 | >>4 |
| 4 | Gauss17CDI | 1 3 4 5 6 5 4 3 1 | >>5 |
| 5 | Gauss21CDI | 1 3 6 8 9 10 9 8 6 3 1 | >>6 |

```
A==0: g = min(G,16383) (G written back clamped); d = s16(|X - xs|)
A==1: g = G;                                    d = s16(|X - xs| + W1)
w = s16(d * curve[g>>6] >> 4)
w <  T2           : X = ((T2-w)*xs + w*X) >> S2      blend towards the smoothed value
(w>>S2) < C       : X = ((C - (w>>S2)) * X) >> CS     strong outlier: shrink the colour difference
otherwise         : X = 0                             grey
```

In short: an edge-preserving (sigma-filter-like) chroma smoother. Large local deviations of the colour difference from its
smoothed value keep their own value, or get desaturated when the deviation is huge. The curve scales the deviation with brightness.
Stock curve: 16 in deep shadow down to 2 in highlights.

**Border bookkeeping** [V]. The new border `nb` is computed by code that only handles the stock pairs:

| | B = 0 | B = 1..4 | B = 5 |
|---|---|---|---|
| A = 0 | nothing runs | nb = b + 2B | nb = **5** (absolute) |
| A = 1 | pass 1 only, nb = **0** | nb = **B** (absolute) | nb = b + 10 |

The "absolute" entries make the kernel read pixels that are not valid in the block, which gives seams every 32 lines [I].
The border budget function 0xfeb1664e (used to size the block overlap) adds the same amounts: 2B, or 10 for A=1/B=5.
In the camera b = 4, so stock nb is 6, 8, 10, 12, and 14 at ISO 2500. Sharpness adds 2 more, which fills the 16-px overlap exactly at ISO 2500 [I].

**Whole frame.** Every step is local and non-recursive: kernels finish before the blend writes. So the block result equals a whole-plane result in the
block interiors. `nrsim.apply()` works on full frames in strips. On a 160×224 crop of a real ISO 800 DNG (firmware GI planes), it was checked against
12 camera-style 64×96 blocks run through the firmware, for 6 parameter sets: **0 mismatches** [V].

## 5. Making it stronger

All of these are LUTS edits. Per ISO column, roughly in order of usefulness:

1. **Bigger kernel B (0x310)** [V arithmetic, I visual]. B is a larger chroma-smoothing radius.
   - With A=0, the usable values are only 1..4. B=4 (Gauss17, ±8 px) is the strongest.
   - **Do not** use A=0 with B=5, or A=1 with B=1..4: wrong border, reads invalid pixels.
   - B > 5 or negative is undefined: no kernel runs, and S2 is garbage.
2. **A=1 with B=5 (0x20c + 0x310)** is the strongest valid setting, as stock ISO 2500 uses it.
   - It adds luma (green) smoothing (pass 1) on top of Gauss21.
   - Pass 1 is the only luminance NR in this stage. It is a 3×3 blur blended by the same curve, so it is mild but visible on fine detail.
   - Border 14 + sharpness 2 = 16 just fits [I].
3. **Lower curve values (0x4f0, 256 bytes)** [V arithmetic]. The weight is w = d·curve/16.
   - A smaller curve means more pixels fall under T2, and each is blended more towards the smoothed value.
   - curve = 0 gives X = xs everywhere: the full kernel, no edge protection.
   - Valid range is **0..127**. Values ≥ 128 are negative (int8) and make (T2−w) > T2, which overshoots.
   - The curve is shared by all ISOs. Halving it makes every ISO smoother.
4. **Larger s264 (0x47c[ISO])** [V formula]. This raises T2 (and T1) in powers of two.
   - It moves T2 up a step when a_R² + a_G² crosses 4^(m−1). Doubling s264 doubles T2 roughly.
   - A larger T2 raises the threshold *and* the blend fraction.
   - Keep T2 ≤ 2^14 so that (T2−w)·xs stays in 32 bits and the blend in int16 [I].
   - Only the CalculateNoiseParameter call in `Run` reads it (0xffa10f54; 0xff610c34 is the same code in another copy) [I: all readers found by grep].
5. C (LUTS 0x208) only changes the outlier desaturation (and CS). Leave it alone: LUTS 0x200..0x208 also feed the DNG path.

Example on a 160×224 central crop of an owner ISO 800 photo (firmware GI planes). The measure is the high-pass residual of the R colour difference (std, 14-bit units); input 28.0.

| Setting | Residual |
|---|---|
| stock B=2 | 6.4 |
| B=4 | 4.5 |
| A=1/B=5 | 4.3 (and G smoothed) |
| B=2 with curve/2 | 6.1 |
| B=4 with curve/2 | 3.6 |

So the kernel size matters more than the curve. This is a statistic, not a visual judgement [I].

Use `nrsim.apply(G, X, p)` with a modified `p` (for example `p['B']=4`, `p['curve']=bytes(c//2 for c in p['curve'])`) to preview.

## 6. Speed [V instruction counts, simulator]

Counts are per pixel of a 160×64 block with b = 4, using `python3 tools/nrsim.py bench`.

| Setting | insns / block px |
|---|---|
| A=0 B=1 Gauss5CDI | 15.6 |
| A=0 B=2 ASMBox9CDI (hand-written asm) | 10.6 |
| A=0 B=3 Gauss13CDI | 19.1 |
| A=0 B=4 Gauss17CDI | 19.3 |
| A=1 B=5 Gauss21 + pass 1 | 43.3 |
| A=1 B=0 pass 1 only | 21.7 |
| GreenInterpolationWithCo (for comparison) | 11.8 |

- Camera blocks are 64 rows (32 + 2×16) for 32 output rows. One frame (~18.3 M px) therefore costs about 2 × 18.3 M × the per-px figure.
  - ISO 800 stock: ≈ 0.39 G instructions.
  - B=4: ≈ 0.71 G.
  - A=1/B=5: ≈ 1.6 G.
- These are instructions, not cycles: stalls and external-memory waits are not modelled [I].
- Going from B=2 to B=4 roughly doubles this stage's time. A=1/B=5 is about 4× [I].

## 7. Simulator note

GDB's Blackfin sim (emu/build-sim) executes the 32-bit slot of a parallel instruction before the 16-bit slots read their
registers. On hardware all reads happen first. Process_Noise depends on this in
`R3 = R6 - R4 (NS) || W[P2 ++ P5] = R3.L`; the stock sim corrupts G there [V].
`python3 tools/nrsim.py buildsim` builds a fixed private copy in work/nrsim/ (patch in `nrsim.SIM_PATCH_NEW`). The same bug affects the
emulator. Consider adding the patch to emu/patch-sim.sh; this was not done, since emu/ was off-limits.

The harness also redirects `DMAmemcpy` (0xffa1160e) to `direct_memcpy`, in the loaded image only, because the BF547 model has no BF561 MDMA.

## 8. Tests

`python3 tools/nrsim.py test 4` covers 34 blocks:
- every kernel, pass 1 on and off, and A=0/B=0;
- random, smooth+noise, edge and extreme (full int16) inputs;
- random WB-derived and odd T/S values, and stock params for 6 ISOs;
- block sizes 36..64 × 36..88, b = 2/4/6.

Result: **0 mismatches** in X, G and border. CalculateNoiseParameter: 163 cases, 0 mismatches.
Real-image check: §4 (ISO 800 DNG crop, firmware GI, 0 mismatches).

Not modelled exactly: G > 16383 with A=1 (curve index past the table). This does not occur after GI [I].


## Preview on the owner's photos (`tools/nrprev.py`)

DNG → `dng_bayer` → firmware GI (simulator) → `apply` with stock or modified per-ISO parameters → bilinear R/B from X (approximate)
→ matrix + tone (tonesim) → unsharp mask 0.45 on luma (stand-in for `Process_Sharpness`). Two 192-px crops per photo (flat, detailed);
page work/refset/noise/index.html (private). Noise = luma std of the residual to a 5×5 box, chroma = Cb/Cr std of the residual to a 15×15 box (8-bit levels).

Mean over the 24 usable ISO 800 flat crops:

| | luma | chroma |
|---|---|---|
| real camera JPG | 1.78 | 1.43 |
| simulated stock (A=0, B=2) | 1.74 | 1.40 |
| B=3 | 1.74 | 1.06 |
| B=4 | 1.74 | 0.77 |
| A=1, B=5 (the stock ISO 2500 setting) | 1.01 | 0.66 |

The simulated stock matches the real JPG, so the pipeline is trusted for comparing options. On the detailed crops chroma barely
changes (edge-preserving), and luma only drops with A=1. Raising s264 ×2..×8 on top of A=1/B=5 changed almost nothing
(luma 1.00 → 0.98, chroma 0.64 → 0.55 on L1000729). The curve (0x4f0) is shared by all ISOs, so it is not a per-ISO knob.
