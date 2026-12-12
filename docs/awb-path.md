# BF547 white-balance path (firmware 1.216)

How the stock M9 decides the white-balance gains that the BF561 applies (`Process_WB`) and that the DNG stores as AsShotNeutral. Everything here runs on the BF547. Addresses are BF547 (binary loaded at 0x20000). Tags: **[V]** verified from instructions/data, **[I]** inferred.

Read-only analysis: no firmware file was changed. Function names were added or updated in `docs/bf547-names/*.tsv`.

## 0. Summary

- **AUTO uses the real image** [V]. During sensor readout the **FPGA** produces two things per shot: a 320x214 RGB u16 preview and a **30x20 grid of R,G,B cell values**. Handshake DMA moves both into BF547 SDRAM. AWB runs on that grid in the thumbnail thread (`thumbproc_compute_awb` 0xb0004) **after the exposure and before the JPEG settings (SPORT cmd 4) go to the BF561**. The JPEG save job blocks on the "WB ready" flag 0x2505e8.
- It does **not** use the BODY controller, an external sensor, the BF561 FastPreview or `LUTS/WBPARAM` [V].
- Tuning comes from **built-in constants** (`awb_default_params` 0xabd78, 0xdc8 bytes). Per-camera calibration is the **16-byte factory item AWBCALI** (item 9) [V].
- **Algorithm** (integer maths):
  1. Black-subtract and lens-shade the grid.
  2. Map each valid cell from sensor ratios R/(2G), B/(2G) to a camera-independent plane (x,y), using the two AWBCALI reference points.
  3. Classify each cell into illuminant zones with a 2-D zone map.
  4. Weight the zones with curves of scene brightness Bv, then take a weighted estimate.
  5. Blend the estimate toward a default, limit the shift, and clamp it to an allowed region.
  6. Map back through AWBCALI to Q14 gains with min(gR,gB) = 1.0.
- **Best landing point:** the `CALL awb_estimate_from_grid` at **0xb01ba** (section 7).

## 1. Settings block (37 bytes, SPORT cmd 4)

The block is **embedded in the acquisition record at rec+0x12c** (record = 0x57c bytes, 7 slots, slot index at rec+0x35c) [V]. It is sent unchanged by `bfif_send_capture_settings` 0x6d0a0, which calls `bfcmd_transact(cmd 4, len 0x25)` once per BF561 (obj+0x433c and obj+0x43c8). The caller is `fsf_job_fill_fileinfo` 0x39f74 [V].

| Bytes | Name (from `bfif_dump_settings` 0x6c940) | Written by |
|---|---|---|
| 0..3 | "3141" marker | `acqrec_fill_proc_settings` 0x37070 [V] |
| 4 | Format (0 Raw, 1 RawTotal, 2 Dng, 3 Jpg) | `fsf_job_fill_fileinfo` [V] |
| 9 | nIso | 0x37070 [V] |
| **0xf, 0x11, 0x13** | **WB gains R, G, B, u16 LE Q14** | `awb_compute_gains` 0xab588 / `awb_greycard_measure` 0xa98d4 / `thumbproc_compute_awb` 0xb0004. For JPEG they are copied again from rec+0x40c/0x414/0x41c by `fsf_job_fill_fileinfo` 0x39fe0 [V] |
| 0x16 | iLens | 0x37070 [V] |
| **0x19** | nWhiteBalanceMode = table 0xe30d0[ws].b8 | 0x370fa [V] |
| **0x1a** | nWhiteBalanceTemp = Kelvin index (rec+0x3f8) | 0x37102 [V] |
| **0x1b** | nWhiteBalancePreset = table 0xe30d0[ws].b4 | 0x3710a [V] |
| **0x1c** | WSetActiv = rec+0x358 (this is a grey-card measuring shot) | 0x37116 [V] |
| **0x1d** | Mwb_Status (0 at fill; set by the grey-card code) | 0x37112, 0xa98d4 [V] |
| **0x1e** | Flash fired (status word bit 0) | 0x37120 [V] |
| 0x1f / 0x21 / 0x23 | Av / Bv / Tv, s16 | 0x37124..0x37162 [V] |

`ws` is the WB menu setting (settings index 0x22, profile +0x88), copied to rec+0x3f4 by `acqrec_fill_metadata` 0x37956 [V]. Mapping table 0xe30d0 (stride 12) [V]:

| ws | Menu (strings 0xf4d90..) | mode 0x19 | preset 0x1b |
|---|---|---|---|
| 0 | Auto | 0 | - |
| 1 | Tungsten | 1 | 3 |
| 2 | Fluorescent 1 | 1 | 4 |
| 3 | Fluorescent 2 | 1 | 5 |
| 4 | Daylight | 1 | 0 |
| 5 | Flash | 1 | 6 |
| 6 | Cloudy | 1 | 1 |
| 7 | Shade | 1 | 2 |
| 8 | Manual (grey card, "WB: M") | 2 | - |
| 9 | Kelvin ("WB: M %d K") | 3 | - |

The Kelvin index (settings 0x23, profile +0x8c) has 63 values matching the strings 2000 K..13100 K at 0xd3bd8 [V for the count; I for the index-to-string order].

## 2. Data flow and timing

| Step | Where | What |
|---|---|---|
| 1 | `acq_msg_44c_take_picture` 0x35664 -> `acq_record_copy_shot_info` 0x354a4 -> `acqrec_fill_metadata` 0x37778 | Record gets the WB setting (rec+0x3f4), Kelvin index (+0x3f8), stored manual gains (+0x420/0x424/0x428 via `settings_get_wb_custom_values` 0x74c74, profile +0x90/+0x94/+0x98) and measure flag (+0x358) [V] |
| 2 | `acq_capture_thumbnail_wait` 0x355fc -> `acq_request_thumbnail` 0x355c8 -> `thumbproc_request` 0x3cf70, then `fpga_setup_readout` 0x68488 | The thumbproc thread runs `thumbproc_convert` 0x3ce70 -> `thumb_fpga_dma_setup` 0x3cc14 [V] |
| 3 | `thumb_fpga_dma_setup` | HMDMA0 (0xffc04500, BCINIT 0x40) plus MDMA stream 2 (D 0xffc01f00, S 0xffc01f40) in descriptor-array mode. The source is the FPGA window **0x24001000** (Y_MODIFY -0x77e, so the same 960-word window is re-read per line). Descriptor 1: 960x214 u16 to **0x181c700 + slot\*0x64500** (preview, 320x214 RGB). Descriptor 2: 1856 u16 (0xe80 bytes) to **0x1adaa00 + slot\*0xe80**, the first 3600 bytes being the **30x20 grid of {R,G,B} u16, row-major** [V for addresses and counts; I for the channel order and the 112-byte tail]. Completion: FPGA IRQ handler 0x3ce0c [V] |
| 4 | after the exposure: `acq_msg_2711_process_image` 0x35330 -> `acq_fill_record_status` 0x352bc -> `acqrec_fill_exposure_data` 0x37514 -> `acqrec_fill_proc_settings` 0x37070 | Settings bytes 0x19..0x24 filled; readout kicked (`fpga_set_reg13_bit8` 0x685ac) [V for calls; I for "kicked"] |
| 5 | `thumbload_thread_main` 0x3d608 -> `thumbload_process` 0x3d398 -> vtable 0xff548 slot 0x28 = **`thumbproc_compute_awb` 0xb0004**, then slot 0x30 `thumbproc_render_rgb` 0xafd94 | AWB, then the LCD/thumbnail render with the AWB gains [V] |
| 6 | end of 0xb0004 | `acqrec_signal_flag_5e8` 0x372d0 sets the "WB ready" bit [V] |
| 7 | `acqrec_preview_done` 0x37350 | Sets the preview-ready bit (flag 0x2505e0) and forwards the record. The DNG/JPEG writers wait on it in `acqrec_get_preview_buffer` 0x372f4 (1000 ticks) [V] |
| 8 | `fsf_job_fill_fileinfo` 0x39f74 | **JPEG (byte 4 == 3): waits up to 500 ticks on flag 0x2505e8** (`acqrec_wait_flag_5e8` 0x37288, -18 on timeout), copies the gains into settings 0xf/0x11/0x13, then sends cmd 4. DNG jobs do not wait; the BF561 does not apply WB on the DNG path [V] |

The BF561 already holds the RAW stripe when cmd 4 arrives (`SetNextImage` happens before `AppendSettings`, see bf561-map.md). So the gains are computed from this exposure's FPGA preview and grid, and the BF561 JPEG job waits for them [V for the ordering of the flag and cmd 4; I that the BF561 idles meanwhile]. The full-resolution frame is never on the BF547 before cmd 4 for JPEG [I].

## 3. `thumbproc_compute_awb` 0xb0004 (obj = thumbproc 0xff548 object, rec = [obj+0x4200], sb = rec+0x12c)

1. Copies the tone LUT and calls `thumb_shading_setup`. Sets an identity 3x3 matrix at obj+0x42cc. Sets fallback LCD gains obj+0x42b0..b8 = 0xb300 / 0x4000 / 0x5700 [V].
2. If tables are loaded (obj+0x42bc != 0) [V]:
   - **ws = Manual and not measuring** (sb[0x19]==2 && rec+0x358==0): copies the stored manual gains rec+0x420/0x424/0x428 into sb 0xf/0x11/0x13. No statistics are used.
   - **Otherwise**: for each of the 600 grid cells and channels, `v = min(max(v - black, 0) * shade >> 14, 0x3fff)`. `black` = u16 rec+0x4c. `shade` = Q14 per-cell lens-shading gains at obj+0x50e8 (`shading_grid_gains` 0xb1710). Then it calls `awb_estimate_from_grid(sb, calib = obj+0x42f0, grid, tuning = obj+0x4300, work = rec+0x1db)` [V].
3. Grey-card shot (mode 2 and measuring): rec+0x42c = sb[0x1d]. If status == 0, calls `settings_set_wb_custom_values` 0x759b8 (profile 0x24..0x26 := gains). Otherwise calls `settings_set_white_balance(…, 0)` 0x76298 [V]. That 0 is ws 0, so the setting probably goes back to Auto [I].
4. For k = R, G, B [V]:
   - rec+0x408+8k = 0x4000 and rec+0x40c+8k = g_k. These are the **AsShotNeutral RATIONAL[3] = 16384/g_k**. `dng_write_ifd0_tags` 0x678fe writes tag 0xc628 from info+0xa8, count 3, and imgw info = rec+0x360 [V for the code; I for the pointer link].
   - obj+0x42b0+4k = ceil(g_k \* 0x3fff / (0x3fff - n\*black)), n = 2 if a partner buffer is present (obj+0x4204), else 1. These are the LCD/thumbnail gains used by `thumb_line_to_rgb` 0xafa24.
5. `acqrec_signal_flag_5e8(rec)`, return 0 [V].

## 4. Mode dispatcher `awb_estimate_from_grid` 0xaba68

It copies the 16-byte calib into work[0..0xf] and switches on sb[0x19] [V]:

| Mode | Input | Code |
|---|---|---|
| 0 Auto | grid | `awb_run` 0xab7bc (section 5) |
| 1 Preset | tuning point (x,y), jump table 0xf10a4 | `awb_compute_gains` |
| 2 Manual | only if sb[0x1c]==1: grid centre | `awb_greycard_measure` 0xa98d4 |
| 3 Kelvin | x = tuning[0xd6+2i], y = tuning[0x156+2i], i = sb[0x1a] | `awb_compute_gains` |

After the switch, any gain equal to 0x3fff or 0x4001 is snapped to 0x4000 [V].

Default preset points (x,y): Daylight (276,236), Cloudy (295,268), Shade (308,292), Tungsten (116,114), Fluor 1 (214,142), Fluor 2 (305,230), Flash (271,245) [V].

The Kelvin table runs x -71..337, y 55..364 over 63 entries [V]. Tungsten ≈ 2850 K and Daylight ≈ 5500 K on it [I].

With the default calibration the presets give R/G/B gains of, for example, Daylight 2.07/1/1.40 and Tungsten 1.36/1/2.20 [V by recomputing the integer code; real cameras use their own AWBCALI].

### Point -> gains, `awb_compute_gains` 0xab588 [V]
Calib = u16 h0..h7. Point A = (h0,h1,h2,h3) = R,B,G1,G2; point B = (h4..h7). Tuning coordinates of A/B: xA = t[2] = 300, xB = t[4] = 185, yA = t[6] = 280, yB = t[8] = 149.

```
rA=(h0<<13)/(h2+h3)  bA=(h1<<13)/(h2+h3)  rB=(h4<<13)/(h6+h7)  bB=(h5<<13)/(h6+h7)
r = rB + ((x-xB) * (((rA-rB)<<8)/(xA-xB)) >> 8)      // R/(G1+G2), Q13, stored work+0x168
b = bB + ((y-yB) * (((bA-bB)<<8)/(yA-yB)) >> 8)      // B/(G1+G2), Q13, stored work+0x16c
gR=min(2^26/r,0x10000)  gB=min(2^26/b,0x10000)       // Q14, 1.0 when R = (G1+G2)/2
if (gR<0x4000 || gB<0x4000) { k=min(2^28/min(gR,gB),0x10000); gR=min(gR*k>>14,0x10000); gB=min(gB*k>>14,0x10000); gG=k } else gG=0x4000
each gain < 0x4000 -> 0x4000;  store u16 to sb 0xf/0x11/0x13
```

So **all gains are >= 1.0, and the smaller of gR/gB (or G) is exactly 1.0** [V]. A value of 0x10000 would be truncated to 0 when stored as u16 [V code; I that it never happens in practice].

The default calib (no AWBCALI) is A = 1857,3353,4152,4171 and B = 1550,1306,2453,2492 (`awb_default_calib` 0xabd08) [V].

### Grey card `awb_greycard_measure` 0xa98d4 [V]
- Averages the 4 centre cells (14,10), (15,10), (14,11), (15,11): offsets 0x75c/0x762/0x810/0x816.
- Status (Mwb_Status, sb[0x1d]):

| Status | Condition |
|---|---|
| 0 | OK |
| 1 | a channel is above 0x36af |
| 2 | a channel is at or below 300 |
| 3 | a gain is above 0xfffe (clamped to 0xffff) |

- Gains: gR = (G<<14)/R and gB = (G<<14)/B, with the same min = 1.0 normalisation.

## 5. AUTO, `awb_run` 0xab7bc

Arguments: sb, calib, grid, work buffer 600x16 bytes on the stack, tuning, out = rec+0x1db, count 600 [V].

| # | Function | Does |
|---|---|---|
| a | copy | out+0x152..0x15d = tuning +0x1dc..+0x1e7 (0, 210, 150, 125, 230, 0) [V] |
| b | `awb_grid_to_cells` 0xa9af4 | Cell {R,G,G,B}. Valid only if every channel is in (thr, 13499]. thr = 100, or 300 / 500 for high ISO (sb[9] 11..14 / >=15). Invalid cells get class 20 [V] |
| c | `awb_cells_to_xy` 0xa9c14 | Per cell, the inverse of the line above: x = t[4] + (R/(G1+G2) - rB)·(xA-xB)/(rA-rB), and y likewise. Stored as cell +8/+0xa (s16) [V] |
| d | `awb_classify_cells` 0xa9ef4 + `awb_zone_lookup` 0xa9e14 | Valid cells get class = zone(x,y) from a run-length 2-D map at tuning +0x208: n = 50, offsets[n+1], xkeys[n], ykeys[m = 325], class[m]. Classes present in the defaults: 0, 1, 3, 10, 12, 13 [V for the layout; I for "illuminant zones"] |
| e | `awb_eval_curves` 0xaa1a4 / `awb_interp_curve` 0xaa03c | Eight 6-point piecewise-linear curves of **Bv** (sb[0x21]) from tuning +0x60..0xd5 -> work +0x1a..0x2b. With flash (sb[0x1e]==1) the input is Av + Tv - 0x9b3 (and that minus Bv) [V for the inputs; I for the meaning as zone weights] |
| f | `awb_interp_param` 0xaa368 / `awb_eval_params` 0xaa5a0 / `awb_scale_params` 0xaa7f8 | Per zone: counts its cells and averages their (x,y). Confidence ramps up to 10 cells (/10), and the result is scaled by percentages from the curves [I] |
| g | `awb_stage_a..d` 0xaa974 / 0xaab6c / 0xaaf64 / 0xab1e8 | Combine zones into the estimate (x,y) at out+0x14a/+0x14c. stage_d sets the blend percentage out+0x160 from tuning +0x1d6.. (50, 80, 90) [I] |
| h | blend and limit | x' = ((100-p)·x + p·out[0xd8])/100 and y' = ((100-p)·y + p·out[0xf4])/100. The shift is limited to ±90 in x and ±50 in y. This is not a per-frame rate limit: each shot is computed once [V] |
| i | `awb_fallback_estimate` 0xab2b0 | Used instead of (h) when the flash fired [V] |
| j | `awb_finalize_estimate` 0xab3f0 | Clamps the point to the region from (a) and writes work +0x10/+0x12 [I] |
| k | `awb_compute_gains` | As in section 4 [V] |

## 6. WBPARAM and other tables

- `ccdproc_load_wbparam` 0xb345c stores the LUTS `WBPARAM` pointer and size at ccdproc+0xa204/0xa208. The only reader is `ccdproc_copy_wbparam` 0xb3218, vtable 0xff650 slot 0x20, which copies up to 0xde8 bytes. **No call site was found** [V for no direct reference; a virtual call cannot be fully excluded].
- `thumbproc_prepare` 0xafe6c **always** fills the tuning block from `awb_default_params` 0xabd78 [V].
- The tuning block is 0xdc8 bytes, close to the 0xde8 copy limit, so WBPARAM was probably once meant as an AWB tuning file [I]. Its on-card format (floats, see luts-formats.md section 8) does not match the packed integer block [V].
- AWB calibration: `ccdcal_read_awbcali` 0x710d0 reads factory item 9 (16 bytes) into obj+0x42f0 [V].

## 7. Landing points for a new AWB

| Option | Change | Pros / cons |
|---|---|---|
| **A (recommended)** | Redirect the 32-bit `CALL 0xaba68` at **0xb01ba** to new code with the same signature: R0 = sb, R1 = calib (16 B), R2 = grid (600 x {R,G,B} u16), [SP+0xc] = tuning, [SP+0x10] = work. When sb[0x19] == 0 (Auto) and the feature is on, write u16 Q14 gains to sb+0xf/0x11/0x13 (byte stores, unaligned) and return 0. Otherwise tail-jump to 0xaba68. | AsShotNeutral, LCD/thumbnail gains, the 0x2505e8 flag, cmd 4 and the grey-card/manual paths all stay stock. One instruction is patched and the change is easy to switch off. Your code must do the 0x3fff/0x4001 snap itself and keep gains in [0x4000, 0xffff] |
| B | Replace vtable 0xff548 slot 0x28 (0xb0004) | Full control (preview pixels, black). You must redo the rationals, LCD gains, settings writes and `acqrec_signal_flag_5e8`; missing the flag stalls JPEG saving for 5 s and fails the job |
| C | Override in `fsf_job_fill_fileinfo` | Not recommended: JPEG only. The DNG, LCD review and EXIF would disagree |

Data available at 0xb01ba [V unless marked]:

| Data | Location | Notes |
|---|---|---|
| 30x20 grid | R2 | Black-subtracted, lens-shading-corrected, clipped at 0x3fff, ~174 px cells, sensor centre (2635,1758) |
| 320x214 preview | 0x181c700 + rec[0x35c]\*0x64500, rec = sb-0x12c | 960 u16 per line, RGB. Raw: no black subtraction or shading, blemishes already fixed [I] |
| Exposure context | sb | ISO sb[9], Av/Bv/Tv sb[0x1f..0x24], flash sb[0x1e], lens sb[0x16] |
| Calibration | R1 | AWBCALI |
| Stock tuning | [SP+0xc] | Built-in constants |

The full-resolution image is on the BF561 and cannot be used before cmd 4.

## 8. Safety notes

- **Do not touch** `thumb_fpga_dma_setup` 0x3cc14, `thumbproc_convert` 0x3ce70 or `acq_request_thumbnail` 0x355c8. The last one tail-calls `fpga_setup_readout` 0x68488. The HMDMA/MDMA2 handshake paces the FPGA readout window. These are sensor-readout and timing paths [V for the code; I for the stall risk].
- `acq_msg_2711_process_image` 0x35330 (AFE ISO gains, FPGA registers, exposure counter) and `acq_msg_44c_take_picture` set shutter/readout timing: no changes there.
- AWBCALI is factory calibration. **Only read it** (`ccdcal_read_awbcali` 0x710d0). Never call `ccdcal_write_awbcali` 0x7105c. Do not modify obj+0x42f0.
- The AWB code itself is pure integer computation: no MMR, FPGA or flash access [V].
- The grey-card path writes **persistent profile settings** (`settings_set_wb_custom_values`, `settings_set_white_balance`). A new auto algorithm must not call them.
- **Timing budget**: the JPEG job waits at most **500 ticks** on flag 0x2505e8, and the writers wait 1000 ticks for preview-ready. Keep the new AWB short. It runs in the thumbnail thread and delays the next save.
- Gains below 1.0 would leave clipped highlights coloured. The BF561 clamps to 0x3fff after the multiply. The stock code always keeps min gain = 1.0.
- Correction for fpga-interface.md section 2: the direct access to 0x24001000 at 0x3cc5a is an **MDMA source address (a read)** of the FPGA preview/statistics window, not a table write [V].
