# LUTS archive: file formats and readers (firmware 1.216)

This document covers every file under `work/unpacked/LUTS`. It gives each file's byte layout, the meaning of its fields, and the code that reads them. `python3 -I tools/luts.py work/unpacked/LUTS` prints the same layouts from the data, with a byte-coverage check per file. Every file is covered 100 %, with no overlaps. Add `-v` to print long arrays in full.

Conventions:
- Every value is little-endian (Blackfin), except in the ICC profiles, which are big-endian by definition.
- `0xcc` padding is MSVC debug-heap fill: the generator wrote C structs with uninitialised gaps. BLEMISH also contains `0xcd` fill.
- **[verified]** means the statement was read from the disassembly or checked against the data. **[inferred]** means it is a reasoned guess.
- Function and data names for the BF561 come from **table 0** of `work/unpacked/BF561/bf0.map` (DP1) and `bf1.map` (DP2).
  - Each BF561 image holds two programs, one per core, and each core has its own copy of every symbol. Addresses are given as `bf0 A / bf0 B`. bf1 is listed only where it differs (see "bf0 vs bf1" below).
- BF547 addresses refer to `work/BF547.dis`. The names come from `tools/fnctx.py`.
- "L2" means `g_L2Parameter` (2832 bytes):
  - bf0: `0xfeb002d8` (A) and `0xfeb03190` (B);
  - bf1: `0xfeb002e8` (A).

## 1. Archive structure and how the BF561 gets it

| Path | Size | LUT id | Reader |
|---|---|---|---|
| `PROCESS/CREATE` | 20 | 0x10 | none found |
| `PROCESS/LUTS` | 427744 | 0x11 | BF561 `LoadLutDataL3` and others; BF547 `ccdproc_load_luts_entry` |
| `PROCESS/GAINMAP` | 20008 | 0x12 | none found |
| `PROCESS/LENS` | 3607756 | 0x13 | BF561 `LoadVignettingDataL3`; BF547 `ccdproc_load_lens_data` (locates it only) |
| `CCD/CREATE` | 20 | 0x00 | none found |
| `CCD/BLEMISH` | 1092 | 0x01 | BF561 `LoadBlemishDataL3`; BF547 `ccddata_add_blemish` |
| `CCD/WREF` | 147452 | 0x02 | BF561 `LoadShadingDataL3` |
| `CCD/LIN` | 22 | 0x03 | none found |
| `ICCPROF/ECI-RGB`, `sRGB`, `A-RGB` | 540, 3144, 560 | - | BF547 `ccdproc_load_iccprof` |
| `WBPARAM` | 20008 | - | BF547 `ccdproc_load_wbparam` |

- LUTS is a PWAD archive (format in `tools/m9fw.py`). Its top-level order is PROCESS, CCD, ICCPROF, WBPARAM. [verified]
- The BF547 sends the CCD sub-archive (or the camera's own factory CCDDATA archive in its place) and the PROCESS sub-archive to each BF561. `SPI_TransferArchive` (bf0 `0xffa12556`, bf1 `0xffa118ba`) carries them as SPI command 7, with payload byte 4 holding the archive index. [verified]
- `IM_GetLutSpace` (bf0 `0xffa125f8 / 0xff611928`) maps an archive index to its SDRAM base [verified]:

  | Archive index | Contents | SDRAM base |
  |---|---|---|
  | 0 | CCD | `0x0bd00000` |
  | 1 | PROCESS | `0x0b800000` |
  | 2 | a raw buffer | `0x0be00000` |
  | 3 | (unused) | `0x0bf00000` |

- **LUT id** = (archive index << 4) | (index in that archive's PWAD directory) [verified].
  - `IM_GetLut` (bf0 `0xffa12732 / 0xff6119c6`) reads the 16-byte directory entry at `base + 12 + 16*index` and caches it in `g_ArchiveEntries` (bf0 `0xfeb00e44 / 0xfeb03cdc`). It returns `base + entry.offset`.
  - Id 0x20 is special: it returns `0x0be00000` itself.
- `InitInterpolation` (bf0 `0xffa11c3c / 0xff611650`) is the only caller of `IM_GetLut` [verified]. It asks for these ids and stores the pointers in its own context:

  | Id | File | Stored at |
  |---|---|---|
  | 0x11 | LUTS | ctx+0x1c |
  | 0x01 | BLEMISH | ctx+0x24 |
  | 0x02 | WREF | ctx+0x28 |
  | 0x20 | raw buffer | ctx+0x2c |
  | 0x13 | LENS | ctx+0x20 |

  It never asks for 0x00, 0x03 (**LIN**), 0x10 or 0x12 (**GAINMAP**). No other code in bf0 or bf1 computes those ids. [verified]
- `Init` (bf0 `0xfeb16190 / 0xfeb1ca40`) then calls the loaders, provided the pointer is non-zero. Each failure has its own return code [verified]:

  | Order | Loader | Input | Error code |
  |---|---|---|---|
  | 1 | `LoadVignettingDataL3` | L2+0x8a0, LENS | 9 |
  | 2 | `LoadLutDataL3` | L2, LUTS | 2 |
  | 3 | `LoadBlemishDataL3` | BLEMISH | 4 |
  | 4 | `LoadShadingDataL3` | stripe mode, WREF | 5 |

**BF547 side.**
- The BF547 has no code that names LIN, GAINMAP or either CREATE. [verified by string search]
- **LIN and GAINMAP are dead data in this firmware.** GAINMAP is byte-identical to WBPARAM, which the BF547 does read (section 8). [verified with `cmp`]

## 2. `CCD/CREATE`, `PROCESS/CREATE` (20 bytes each)

| Off | Type | Value | Meaning |
|---|---|---|---|
| 0x00 | char[20] | `"23.10.2017 \r\n15:00\r\n"` | Date and time the archive was built (dd.mm.yyyy, hh:mm). No terminating NUL. [verified] No reader found. |

## 3. `CCD/BLEMISH` (1092 bytes): sensor defect list

The body is the file minus its first 8 bytes. The parse below ends exactly at EOF [verified].

`LoadBlemishDataL3` (bf0 `0xfeb13cd4 / 0xfeb1a584`) does the following:
- Copies u32 @4 into `LoadBlemishDataL3_len` (bf0 `0xfeb00ed8`).
- Checks that the version is 1.2.
- Copies the counts into a blemish descriptor B. Its first argument is L2+0x10.
- Stores the data pointer (file+0x28) at B+0x14. If nClusters = 0, it stores 0 there instead.

`CorrectionBlemishes` (bf0 `0xffa13348 / 0xff612268`) applies the list. [verified]

| Off | Type | Count | Value | Meaning | Reader |
|---|---|---|---|---|---|
| 0x00 | u16 | 2 | 1084, 1084 | Unknown. Both equal the body length. | not read [verified] |
| 0x04 | u32 | 1 | 1084 | Body length (file size - 8) | `LoadBlemishDataL3` -> `_len` [verified] |
| 0x08 | u16 | 1 | 1 | Version major, must be 1 | -> B+0 [verified] |
| 0x0a | u16 | 1 | 2 | Version minor, must be 2 | -> B+2 [verified] |
| 0x0c | u32 | 1 | 0x49be1e97 | Unknown. Probably a timestamp or ID. | not read [verified]; meaning [inferred] |
| 0x10 | u16 | 1 | 64 | nPoints (single pixels) | -> B+8 [verified] |
| 0x12 | u16 | 1 | 20 | nColumnsA | -> B+0xa [verified] |
| 0x14 | u16 | 1 | 0 | nColumnsB | -> B+0xe [verified] |
| 0x16 | u16 | 1 | 6 | nRows | -> B+0x10 [verified] |
| 0x18 | u16 | 1 | 64 | nClusters | -> B+0xc [verified] |
| 0x1a | u16 | 1 | 64 | Unknown (equals nClusters) | not read [verified] |
| 0x1c | u32 | 1 | 0 | Unknown | not read [verified] |
| 0x20 | u8 | 8 | 0xcd | MSVC heap fill | - |
| 0x28 | u16[2] | nPoints | e.g. (500,1000) | Point defects (x, y) | `CorrectionBlemishes` [verified] |
| 0x128 | u16[3] | nColumnsA | e.g. (100,300,2300) | Column defects (x, y0, y1) | [verified layout]; field order [inferred] |
| 0x1a0 | u16[3] | nColumnsB | - | Second column list (empty) | [inferred] |
| 0x1a0 | u16[3] | nRows | e.g. (100,100,110) | Row defects (y, x0, x1) | [inferred order] |
| 0x1c4 | var | nClusters | e.g. 500,2000,4,4,0xffff | Cluster: u16 x, y, w, h, then ceil(w*h/16) u16 bit-mask words | `CorrectionBlemishes`; the record length is [verified] by the size check |

Check: (body/2) - 2*nPoints - 3*(nColumnsA+nColumnsB+nRows) - 16 equals the number of cluster words. [verified]

The defect coordinates are round numbers (500, 1000, ...). This file is a placeholder, not a calibration of a real sensor. Each camera's own CCDDATA archive replaces it (see `ccddata_add_blemish`, BF547 `0x71448`). [inferred]

## 4. `CCD/WREF` (147452 bytes): white reference (flat field / shading)

`LoadShadingDataL3` (bf0 `0xfeb16f3c / 0xfeb1d7ec`) is called with the descriptor at L2+0x3c [verified]:
1. It copies the 44-byte header to L2+0x4c.
2. It requires version 3.
3. It stores the data pointer (file+0x2c) at L2+0x40.
4. In stripe modes 1 and 3 only (one core per DSP), it converts the table in place, one grid row at a time, through a DMA buffer: `v -> (u16)(2^28 / v)`. The constant is float `0x4d800000`.

The conversion turns each Q15 white level into a Q13 gain: 32768 becomes 8192 (gain 1.0), and the file minimum 21845 becomes 12288 (gain 1.5). [verified]

The gains are used by `CalculateWhiteRefImage2` (bf0 `0xfeb114c0 / 0xfeb182f8`), `CalculateWhiteRefBlock1` (`0xffa03658 / 0xff603898`) and `Process_Shading` (`0xffa03c52 / 0xff603e92`). [inferred from names and from the L2+0x4c..0x74 accesses]

| Off | Type | Count | Value | Meaning |
|---|---|---|---|---|
| 0x00 | u32 | 1 | 3 | Version, must be 3 [verified] |
| 0x04 | u32 | 1 | 166 | Grid columns nx [verified by size] |
| 0x08 | u32 | 1 | 111 | Grid rows ny [verified by size] |
| 0x0c | u32 | 1 | 16 | Cell width in 2x2 Bayer quads (32 px) [inferred] |
| 0x10 | u32 | 1 | 16 | Cell height in quads [inferred] |
| 0x14 | u32 | 1 | 8 | Grid x origin in quads [inferred] |
| 0x18 | u32 | 1 | 12 | Grid y origin in quads [inferred] |
| 0x1c | u32 | 4 | 8000 x4 | Per-channel reference level. L2+0x68..0x74 is read in `CalculateWhiteRefImage2`. [inferred] |
| 0x2c | u16[4] | 166*111 | 21845..32768 | Per-cell white level for each Bayer channel. Row-major, 4 channels interleaved. Ends exactly at EOF. [verified] |

Check: 166 x 16 x 2 = 5312 px wide and 111 x 32 = 3552 px tall. Both cover the 5268 x 3516 sensor. [verified arithmetic]

## 5. `CCD/LIN` (22 bytes): linearisation points (unused)

| Off | Type | Count | Value | Meaning |
|---|---|---|---|---|
| 0x00 | u16 | 1 | 5 | Number of points [inferred] |
| 0x02 | u16[2] | 5 | (0,0) (4000,4000) (8000,4500) (12000,12000) (16384,12000) | (input, output) knots [inferred] |

There is no reader in the BF561 (id 3 is never requested) or in the BF547 (no name reference). [verified]

## 6. `PROCESS/LUTS` (427744 bytes): image-processing parameters

**BF561 reader.** `LoadLutDataL3` (bf0 `0xfeb15d80 / 0xfeb1c630`) does the following [verified]:
- Stores the file base at L2+0x780.
- Copies 0x4c header bytes to `LutsFile` (bf0 `0xfeb15f1c`) and requires version 13.
- Copies these blocks:

  | File bytes | Size (B) | Destination |
  |---|---|---|
  | 0x4c..0x60 | 20 | L2+0x7b4 |
  | 0x60..0xac | 76 | L2+0x1e4 |
  | 0xac..0x200 | 340 | L2+0x88 |
  | 0x200..0x5f0 | 1008 | L2+0x268 |
  | 0x5f0..0x6fc | 268 | L2+0x66c |
  | 0x6fc..0x770 | 116 | L2+0x7c8 |
  | 0x770..0x8dc | 364 | `gsm` (bf0 `0xfeb15f68`) |
  | 0x8dc..0x998 | 188 | `gcl` (bf0 `0xfeb160d4`) |

- Sets these fields:

  | L2 offset | Value |
  |---|---|
  | +0x884 | base + hdr[11] |
  | +0x788 | hdr[2] |
  | +0x784 | hdr[1] |
  | +0x54c | hdr[5] |
  | +0x660 | hdr[4] |
  | +0x664 | base + hdr[4] |

- Computes the initial LUT pointer (L2+0x7a4) and matrix pointer (L2+0x7ac).

Nothing in bf0 or bf1 reads `gsm` or `gcl`. [verified]

**BF547 reader.** `ccdproc_load_luts_entry` (`0xb3388`) checks:
- version 13;
- hdr[9] = 22, hdr[6] = 20, hdr[7] = 0x800;
- hdr[2] + 0x318 <= size;
- hdr[1] + 0xa000 <= size.

It then does the following [verified]:
- `ccdproc_parse_coeff_records` (`0xb3188`) copies the **first** 3x3 matrix of each of the 11 pairs to obj+0x5da0, with a stride of 36.
- `ccdproc_set_lut_ptrs` (`0xb31dc`) stores 20 LUT pointers at obj+0x5f2c.
- `ccdproc_parse_vector` (`0xb331c`) copies the per-ISO black levels (ISO section +0x58) to obj+0x5f8c. It also stores the first black level at obj+0x5f7c..0x5f88.
- obj+0xa1f8 and obj+0xa1fc point to the two DNG matrix records. `ccdproc_get_matrix` (`0xb3250`) hands them to `dng_write_subifds` with denominator 10000.

### 6.1 Header and parameter blocks

| Off | Type | Count | Value | Meaning | Reader |
|---|---|---|---|---|---|
| 0x00 | u32 | 1 | 13 | Version | BF561, BF547 [verified] |
| 0x04 | u32 | 1 | 0xcf8 | hdr[1]: offset of the tone LUTs | both [verified] |
| 0x08 | u32 | 1 | 0xb44 | hdr[2]: offset of the colour-matrix pairs | both [verified] |
| 0x0c | u32 | 1 | 0xcd0 | hdr[3]: offset of the DNG matrices | BF547 [verified] |
| 0x10 | u32 | 1 | 0xacf8 | hdr[4]: offset of the sharpening tables | BF561 [verified] |
| 0x14 | u32 | 1 | 0x17d2c | hdr[5]: end of the sharpening tables | BF561 -> L2+0x54c [verified] |
| 0x18 | u32 | 1 | 20 | hdr[6]: number of tone LUTs | BF547 check [verified] |
| 0x1c | u32 | 1 | 0x800 | hdr[7]: bytes per tone LUT | BF547 check [verified] |
| 0x20 | u32 | 1 | 0 | hdr[8]: unknown | not read [verified] |
| 0x24 | u32 | 1 | 22 | hdr[9]: ISO block stride in words | BF547 check [verified] |
| 0x28 | u32 | 1 | 0xac | hdr[10]: offset of the ISO section | BF547 [verified]; the BF561 uses the constant 0xac |
| 0x2c | u32 | 1 | 0x17d2c | hdr[11]: offset of the dual-output row table | BF561 -> L2+0x884 [verified] |
| 0x30 | u32 | 1 | 0x648a4 | hdr[12]: offset of the weight table | BF547 `0x62598`: copies 0x4000 bytes from here for every dual-output table set [verified; the BF561 does not read it] |
| 0x34 | u8 | 24 | 0xcc | padding | - |
| 0x4c | u32 | 5 | 0, 2048, 2, 5, 5 | -> L2+0x7b4..0x7c4. +0x7b8 = LUT stride [verified]. +0x7c4 = matrices per group [verified]. +0x7bc = row of the mono matrix [verified use]. | `SetLutL3`, `SetMatrixL3` |
| 0x60 | u32 | 3 | 1, 128, 64 | -> L2+0x1e4: unknown | [verified copy] |
| 0x6c | u8 | 64 | 0xcc | padding (copied too) | - |
| 0xac | u32 | 1 | 13 | ISO count -> L2+0x88 | [verified] |
| 0xb0 | u32 | 13 | 160..2500 | ISO speeds (160, 200, ..., 2500), followed by 32 bytes of 0xcc | [verified values] |
| 0x104 | u32 | 13 | 44..624 | Black level per ISO. L2+0xe0; `LoadISODataL1` puts [ISO] in W[L2+0x7c]. The BF547 also copies it. | [verified] |
| 0x158 | u32 | 13 | 0 | Per-ISO value: L2+0x134 -> L2+0x80 | [verified]; meaning unknown |
| 0x1ac | u32 | 13 | 0 | Per-ISO value: L2+0x188 -> L2+0x84 | [verified]; meaning unknown |
| 0x200 | u32 | 3 | 31, 128, 64 | L2+0x268: unknown | [verified copy] |
| 0x20c | u32[5][13] | 65 | 0..1 | Param A [sharpness][ISO] -> L2+0x238 | `Set` [verified]; meaning (noise filter) [inferred] |
| 0x310 | u32[5][13] | 65 | 1..5 | Param B [sharpness][ISO] -> L2+0x23c | `Set` [verified]; meaning [inferred] |
| 0x414 | u32 | 13 | 0..2 | Mode per ISO -> L2+0x260 | `Set` [verified] |
| 0x448 | f32 | 13 | 0, 0.3 | Per-ISO float | no reader found |
| 0x47c | u32 | 13 | 256..1278 | Per-ISO value -> W[L2+0x264] | `Set` [verified]; noise strength [inferred] |
| 0x4b0 | u32 | 13 | 0..383 | Per-ISO value -> W[L2+0x266] | `Set` [verified] |
| 0x4e4 | u32 | 1 | 0x17d2c | Placeholder, overwritten with hdr[5] | [verified] |
| 0x4e8 | u32 | 1 | 0x17d2c | L2+0x550: unknown | - |
| 0x4ec | f32 | 1 | 1.5 | L2+0x554: unknown | - |
| 0x4f0 | u8 | 256 | 16..0 | L2+0x558: unknown decreasing curve | - |
| 0x5f0 | u32 | 1 | 32 | L2+0x66c: unknown | - |
| 0x5f4 | u32 | 1 | 2050 | L2+0x670: entries per sharpening table | `LoadAndModifySharpnessDa` [verified] |
| 0x5f8 | u32[5][13] | 65 | 1..7 | Sharpening mode [sharpness][ISO] -> L2+0x658 | `Set` [verified] |
| 0x6fc | u32 | 3 | 1024, 48, 40 | L2+0x7c8: dual-output parameters | `CorrectionDualOutput` [inferred] |
| 0x708 | f32 | 13 | 0.9..5.0 | Dual-output factor per ISO -> L2+0x83c | `CorrectionDualOutput` [verified] |
| 0x73c | f32 | 7 | -1.0 | Unused slots | - |
| 0x758 | u8 | 4 | 0xcc | padding | - |
| 0x75c | f64 | 2 | 2e-6, -0.0021 | Unknown | - |
| 0x76c | u32 | 1 | 0 | Unknown | - |
| 0x770..0x998 | mixed | | | `gsm` / `gcl` copies; see 6.2 | not read [verified] |
| 0x998..0xb44 | mixed | | | Never copied by the BF561; see 6.2 | not read [verified] |

The selections in `Set` (bf0 `0xfeb16904 / 0xfeb1d1b4`) are [verified]:
- ISO index = L2+0x78.
- Sharpness setting = L2+0x65c.
- Both come from `SetStructParameter` (bf0 `0xfeb167e0 / 0xfeb1d090`). That function maps the parameter block the BF547 sends; see 6.4.
- The sharpening mode (L2+0x658) selects the table post-processing in `LoadAndModifySharpnessDa` (bf0 `0xfeb11f10 / 0xfeb18d48`). [verified]
  - That function copies table [ISO] (2050 s16) and applies one operation per mode, then clamps to +-2048:

    | Mode | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
    |---|---|---|---|---|---|---|---|
    | Operation | >>2 | >>1 | x1 | x2 | x4 | x1.5 | x3 |

### 6.2 Double-precision block 0x770..0xb44 (generator data)

| Off | Type | Count | Value | Meaning |
|---|---|---|---|---|
| 0x770 | f32 | 1 | 1.75 | Unknown |
| 0x774 | u32 | 3 | 3516, 300, 123456 | Sensor height, number of dual-output patterns, and a magic value [inferred] |
| 0x780 | u8 | 4 | 0xcc | padding |
| 0x784 | f64[9] | 1 | | Camera-to-XYZ matrix [inferred] |
| 0x7cc, 0x814, 0x85c | f64[9] | 3 | | XYZ-to-RGB matrices for sRGB, Adobe RGB and ECI-RGB [inferred from the coefficients] |
| 0x8a4 | f64[9] | 1 | 0.856, ... | DNG ColorMatrix1 (same values as the s16 copy at 0xcd2) [verified] |
| 0x8ec | f64[9] | 1 | 0.626, ... | DNG ColorMatrix2 [verified] |
| 0x934 | u32 | 2 | 17, 21 | EXIF illuminants: Std A and D65 [verified] |
| 0x93c | f64 | 3 | 0.2127, 0.7152, 0.0721 | Rec.709 luma weights [verified] |
| 0x954 | u32 | 1 | 5 | Count |
| 0x958 | u8 | 4 | 0xcc | padding |
| 0x95c | f64 | 5 | 0.75, 0.9, 1, 1.25, 1.5 | Saturation factors for the 5 matrices of a group [inferred] |
| 0x984 | u32 | 1 | 2 | Unknown |
| 0x988 | u32 | 11 | 0..10 | Index list |
| 0x9b4 | u8 | 24 | 0xcc | padding |
| 0x9cc | f64[9] | 1 | | Alternative camera matrix [inferred] |
| 0xa14 | u32 | 1 | 5 | Count |
| 0xa18 | u8 | 4 | 0xcc | padding |
| 0xa1c | f64 | 5 | 0.18..0.34 | Unknown |
| 0xa44 | u32 | 6 | 0 | - |
| 0xa5c | f64 | 11 | | Unknown |
| 0xab4 | u32 | 12 | 0 | - |
| 0xae4 | u32 | 1 | 2 | Unknown |
| 0xae8 | i32 | 18 | 0,1,...,-1 | Index list, terminated by -1 |
| 0xb30 | u8 | 4 | 0xcc | padding |
| 0xb34 | f64 | 1 | 1.0 | Unknown |
| 0xb3c | u32 | 1 | 1 | Unknown |
| 0xb40 | u32 | 1 | 0xfaadfbc3 | Unknown, possibly a checksum [inferred] |

### 6.3 Tables

| Off | Type | Count | Meaning | Reader |
|---|---|---|---|---|
| 0xb44 (hdr[2]) | s16[2][3][3] | 11 | Colour matrix pairs, Q13 (8192 = 1.0), 36 bytes each. Rows of pairs 0..9 sum to 8182..8205 (about 8192). [verified] Pair 10 has rows 1742, 5858, 590: luma weights, so it is the monochrome matrix. Per pixel, the kernel uses the first 3x3 when G <= R and the second (+18 bytes) when G > R. It subtracts an offset with saturation and clamps at 0, then computes out = (sum of in x coef) >> 16 and clamps to 0..2047; 14-bit input and a Q13 matrix give 11-bit output. [verified: bf0 `0xffa00f70..0xffa01090`] | BF561 `SetMatrixL3` (bf0 `0xfeb15d1e / 0xfeb1c5ce`) -> L2+0x7ac; kernel `ASMExecuteColorMatrix_10` (bf0 `0xffa00f00 / 0xff601140`) [verified]. BF547 copies the first 3x3 of each pair [verified]. |
| 0xcd0 (hdr[3]) | {u16 illuminant; s16[9] x10000} | 2 | DNG ColorMatrix1 (17 = Std A) and ColorMatrix2 (21 = D65) | BF547 `ccdproc_get_matrix` -> DNG [verified] |
| 0xcf8 (hdr[1]) | u8[2048] | 20 | Tone (contrast/gamma) curves: 11-bit index -> 8-bit output. [verified] The kernel `ASMExecuteColorMatrix_10` clamps each matrix output to 0..0x7ff and then does byte loads `B[LUT + v]` (bf0 `0xffa0105c..0xffa010ee`). All 20 tables are monotonic 0..255 when read as bytes. LUTs 0..9 and 10..19 form two families of 2 x 5 (selection below). | BF561 `SetLutL3` (bf0 `0xfeb15d54 / 0xfeb1c604`) -> L2+0x7a4 [verified]. BF547 pointers [verified]. |
| 0xacf8 (hdr[4]) | s16[2050] | 13 | Sharpening (edge-gain) tables, one per ISO, values -1024..1025 | `LoadAndModifySharpnessDa` via L2+0x664 [verified] |
| 0x17d2c (hdr[11]) | u16[3516] | 1 | Sensor row -> dual-output pattern index (0..299) | `CorrectionDualOutput` (bf0 `0xfeb10004 / 0xff612efc`) via L2+0x884 [verified pointer]; use [inferred] |
| 0x198a4 | u8[300][1024] | 1 | 0/1 patterns, 44957 ones | Pointer derived from L2+0x884 (+0x888) [inferred] |
| 0x648a4 (hdr[12]) | u32[8] + u32[8] | 1 | (5, 512, 256, 128, 64, 32, 0, 0) and (1, 2, 4, 5, 6, 7, 8, 0). The records really start at 0x648e0 (u32[15] header) | BF547 `0x62598` [verified] |
| 0x648e4 | u32[4] | 991 | Records in blocks of 512/256/128/64/32. Counted from 0x648e0 the 992 records end exactly at the file end. Cubic B-spline weights (Q10, each record sums to 1021..1023) for the **dual-output correction table of the right half of the CCD** (FPGA register 0x0f), evaluated at `0x61ca8` together with the factory data DULOUTP. **Never overwrite**: build 45 did and the right half of every picture was noise. Check: `tools/dualouttest.py` | BF547 `0x62598` / `0x62184` [verified] |

Selection formulas [verified code; the meaning of the inputs is inferred]:
- `SetLutL3`: L2+0x7a4 = base + hdr[1] + 2048 * (10*L2[0x7a0] + 5*L2[0x78c] + L2[0x790]).
- `SetMatrixL3`: L2+0x7ac = base + hdr[2] + 36 * idx.
  - idx = 2*5 = 10 (mono) if L2[0x794] = 5;
  - otherwise idx = 5*L2[0x78c] + L2[0x794].

### 6.4 `SetStructParameter` mapping (BF547 parameter block -> L2), for reference

These mappings are [verified]; the meanings of the bytes are [inferred]:
- Byte 0xe -> L2+0x78c (group: LUT/matrix family).
- Byte 0xa -> L2+0x790 (LUT 0..4, contrast-like).
- Byte 0xb -> L2+0x798. `Set` copies it to L2+0x794 (matrix 0..4, or 5 = mono). A value of 6 becomes 2, with flag L2+0x79c set.
- Byte 0xc -> L2+0x65c (sharpness 0..4).
- Byte 9 is the ISO code:
  - The ISO index is (byte 9 - 4), clamped at 0, stored at L2+0x78.
  - Byte 9 = 1 instead gives ISO index 0 with L2+0x7a0 = 1, which selects LUTs 10..19.
- Byte 0x15 bit 0 -> L2+0x840 = 2, or -1 if the bit is clear. This is the dual-output enable that `CorrectionDualOutput` checks.

## 7. `PROCESS/LENS` (3607756 bytes): lens vignetting and colour shading

`LoadVignettingDataL3` (bf0 `0xfeb12140 / 0xfeb18f78`) does the following [verified]:
- Copies 0x224 header bytes to `g_lf` (bf0 `0xfeb00f24`) and requires version 10.
- Copies file 0x224..0x494 (624 B) to L2+0x8a0.
- Sets these pointers:

  | L2 offset | Points to |
  |---|---|
  | +0x9ac (0x8a0+0x10c) | file + 0x494 (lens records) |
  | +0x9b0 | file + 0x910c, a constant: the polynomial sets |
  | +0x9b4 | +0x9b0 + 72*hdr[4] (triplets) |
  | +0x9b8 | +0x9b4 + 12*hdr[5] (colour-shading tables) |

`IsVignettingNew_T` (bf0 `0xfeb126e8 / 0xfeb19520`) and `GetVignettingData_T` (`0xfeb12854 / 0xfeb1968c`) use the lens-code maps. They take the table stride from L2+0x8a0+0x26c. [verified]

On the BF547, `ccdproc_load_lens_data` (`0x739d4`) only locates the entry, at obj+0x5d90. [verified]

| Off | Type | Count | Value | Meaning |
|---|---|---|---|---|
| 0x00 | u32 | 1 | 10 | Version [verified] |
| 0x04 | u32 | 1 | 58 | Number of lens records [verified by size] |
| 0x08 | u32 | 1 | 11 | Rows per record (A) [verified by size] |
| 0x0c | u32 | 1 | 13 | Columns per row (B) [verified by size] |
| 0x10 | u32 | 1 | 50 | Number of polynomial sets [verified, used by the loader] |
| 0x14 | u32 | 1 | 780 | Number of triplets [verified, used by the loader] |
| 0x18 | u32 | 1 | 0x910c | Offset of the polynomial sets. Equals the constant the loader uses. [verified] |
| 0x1c | u32 | 1 | 0x9490 | = hdr[6] + 18*hdr[4]. The generator counted elements, not bytes. Not used. [verified] |
| 0x20 | u32 | 1 | 0xb920 | = hdr[7] + 12*hdr[5]. Not used. [verified] |
| 0x24 | char[256] | 1 | | Embedded Windows path of the source data file (`...\Datarecords_171023.txt`) |
| 0x124 | char[256] | 1 | | Embedded Windows path of the source data file (`...\Colorshading_170529_relativ.txt`) |
| 0x224 | u32 | 3 | 58, 11, 18 | -> L2+0x8a0: lens count, A, floats per polynomial set [verified copy] |
| 0x230 | u8 | 256 | | Lens code (6-bit lens ID, 0..255) -> record index; 0xff = none. 58 codes are mapped. [inferred meaning] |
| 0x330 | u32 | 4 | | Runtime pointers, overwritten by the loader [verified] |
| 0x340 | u32 | 12 | 0 | Runtime state (stale) [inferred] |
| 0x370 | u32 | 8 | f32, 1, 166, 111, 16, 16, 8, 12 | Runtime state. The grid matches WREF. [inferred] |
| 0x390 | u8 | 256 | 0..23 | Lens code -> colour-shading table index [inferred] |
| 0x490 | u32 | 1 | 37059 | Words per colour-shading table (stride), read from L2+0xb0c [verified] |
| 0x494 | record | 58 | | Lens record (620 B): u32 key (e.g. 0x300d3), then 11 x {u16 a, u16 poly-set index, 13 x (u16 b, u16 triplet index)} [verified size]. Field meaning: aperture/focus rows [inferred]. |
| 0x910c | f32[18] | 50 | | Polynomial coefficient sets [verified size] |
| 0x9f1c | f32[3] | 780 | | Triplets [verified size] |
| 0xc3ac | table | 24 | | Colour-shading table (37059 words): char[256] source file name (a lens name such as `Summaron-M_5.6_28_..._f_11.0_avg.bin`), f32[2][111][166] correction planes, f32[11][13] scalars. The last one ends exactly at EOF. [verified] |

## 8. `WBPARAM` and `PROCESS/GAINMAP` (20008 bytes each, identical)

The BF547 reader is `ccdproc_load_wbparam` (`0xb345c`). It is called virtually; it calls `ccdproc_load_lens_data` and then looks up the top-level entry `"WBPARAM"`, storing the pointer at obj+0xa204 and the size at obj+0xa208. [verified] The only consumer found is an unnamed routine at `0xb3218`, which has no static caller. It copies min(size, 0xde8 = 3560) bytes to a caller's buffer [verified]. So only bytes 0..0xde8 can reach anything.

GAINMAP has no reader anywhere. [verified]

| Off | Type | Count | Value | Meaning |
|---|---|---|---|---|
| 0x00 | u32 | 1 | 9 | Version or count [inferred] |
| 0x04 | f32 | 5 | 0.05, 0.9, 0, 0.99, 0.05 | Auto-WB parameters [inferred] |
| 0x18 | u16 | 4 | 0, 1, 1, 0 | Flags |
| 0x20 | f32 | 7 | ..., 5800, 13500 | Parameters. The last two are colour temperatures in K. [inferred] |
| 0x3c | u8 | 130 | 5 stale bytes, then 0 | Unused string buffer |
| 0xbe | char[128] | 1 | | Embedded Windows path of the source data file (`...\Spectrum_01.txt`) |
| 0x13e | char[128] | 1 | | Embedded Windows path of the source data file (`...\SB65_BlackRGBab_mitTint.txt`) |
| 0x1be | u8 | 14 | 0 | - |
| 0x1cc | u16 | 4 | 12, 12, 2, 2 | Unknown |
| 0x1d4 | u32 | 1 | 7 | Number of WB presets |
| 0x1d8 | u32[7] x 3 | | Q14 (16384 = 1.0) | Preset gains R, G, B (G is always 1.0) [inferred] |
| 0x22c | u32 | 7 | 3000..8000 | Preset colour temperature in K |
| 0x248 | u32 | 2 | 0, 1 | Unknown |
| 0x250 | u32 | 1 | 120 | Curve length N |
| 0x254 | f32 | 1 | 101.8 | Unknown |
| 0x258 | f32[N] x 3 | | | Gain curves vs. temperature (R gain, B gain, ?) [inferred] |
| 0x7f8 | u32 | N | 2800.. | Temperature in K for each curve entry |
| 0x9d8 | u8 | 128 | 0 | - |
| 0xa58 | f32 | 6 | 1.9, 3, 0.96, 1.99, 0.005, 0.003 | Parameters |
| 0xa70 | u32 | 2 | 9, 0 | Unknown |
| 0xa78 | u32 | 2 | 92, 172 | Map width and height |
| 0xa80 | u32 | 2 | 404, 407 | Unknown |
| 0xa88 | f32 | 1 | 0.005 | Unknown |
| 0xa8c | u8[172][92] | 1 | 1..255 | Chromaticity weight map ("gain map") [inferred] |
| 0x485c | u32 | 1 | 120 | Table length |
| 0x4860 | u32 / f32 / f32 | 120 each | | Temperature in K, then two chromaticity coordinates (Planckian locus?) [inferred] |
| 0x4e00 | u32 | 10 | 1, then 2918..10400 | Unknown, then temperatures in K. Ends at EOF. |

## 9. `ICCPROF/ECI-RGB` (540), `ICCPROF/sRGB` (3144), `ICCPROF/A-RGB` (560)

These are standard ICC v2.1 display profiles (class `mntr`, RGB -> XYZ), stored big-endian. [verified]

| Off | Type | Meaning |
|---|---|---|
| 0x00 | 128 B | ICC header. CMM is `ADBE` for A-RGB and ECI-RGB, `Lino` for sRGB. |
| 0x80 | u32 BE | Tag count: 10 for A-RGB and ECI-RGB, 17 for sRGB |
| 0x84 | 12 B each | Tag table: signature, offset, size |
| ... | | Tag data, 4-byte aligned with zero padding. In sRGB, rTRC, gTRC and bTRC share one 2060-byte `curv` of 1024 points. |

The profiles are the well-known Adobe RGB (1998), ECI-RGB and sRGB IEC61966-2.1. [inferred from size and tags]

Reader: BF547 `ccdproc_load_iccprof` (`0x73934`), called from `ccdproc_load_lens_data`. It opens the `ICCPROF` sub-archive and records each profile's pointer and size, presumably for embedding in JPEGs [inferred]. The BF561 never receives them. [verified: only archives 0 and 1 are transferred]

## 10. bf0 vs bf1 (DP1 vs DP2)

All loaders are byte-identical between bf0 and bf1, apart from the addresses of data symbols. [verified by normalised diff] This covers `LoadLutDataL3`, `LoadBlemishDataL3`, `LoadShadingDataL3`, `LoadVignettingDataL3`, `LoadISODataL1`, `SetStructParameter`, `LoadAndModifySharpnessDa`, `SetMatrixL3`, `SetLutL3`, `IM_GetLut`, `IM_GetLutSpace` and `SPI_TransferArchive`.

| Item | bf0 A | bf1 A |
|---|---|---|
| `LoadBlemishDataL3_len` | 0xfeb00ed8 | 0xfeb00f10 |
| `g_lf` | 0xfeb00f24 | 0xfeb00f60 |
| `g_ArchiveEntries` | 0xfeb00e44 | 0xfeb00e34 |
| `g_L2Parameter` | 0xfeb002d8 | 0xfeb002e8 |

The only behavioural difference is in `InitInterpolation`:
- It writes the stripe mode W[ctx+0x54]: 3 in bf0 core A, 1 in bf1 core A. [verified]
- Core B (`InitInterpolation` at 0xff611650) writes mode 4 in bf0 and mode 2 in bf1. [verified]
- It updates a different word of the inter-core semaphore (+0x4 vs +0xc).

Stripe modes 1 and 3 do the in-place WREF conversion (section 4), so each DSP converts its own copy once.

Core addresses (bf0):

| Function | Core A | Core B |
|---|---|---|
| `Init` | 0xfeb16190 | 0xfeb1ca40 |
| `Set` | 0xfeb16904 | 0xfeb1d1b4 |
| `SetStructParameter` | 0xfeb167e0 | 0xfeb1d090 |
| `LoadLutDataL3` | 0xfeb15d80 | 0xfeb1c630 |
| `LoadISODataL1` | 0xfeb16f10 | 0xfeb1d7c0 |

The bf1 core B addresses differ by 8 bytes for most of these (for example `LoadLutDataL3` is at 0xfeb1c638).
