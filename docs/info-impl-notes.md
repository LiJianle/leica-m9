# INFO screen redesign: implementation notes (BF547 1.216)

2026-12-10, read-only analysis for [info-page-design.md](info-page-design.md). [V] = read from the
instructions (or checked against emulator dumps/screenshots); [I] = inferred.
All addresses are BF547 run-time addresses (image file offset = address − 0x20000).

## 1. Colour format: direct 24-bit RGB, no palette

**Screen surface.** `[0x25676c]` is the LCD canvas built by `canvas_ctor` 0x400ec (it lives at
ui-thread object + 0x41fc, installed by `gui_set_globals` 0x57534). Vtable **0xfc5d8** [V]
(emulator dumps: object 0x20cdfc, vtable 0xfc5d8, w = 0x140, h = 0xf0). 0xfea84 / `gfx_surface_ctor`
is only the abstract base (its pixel slots 0x88750.. return −3); the screen never uses it.

| canvas vtable slot | function | role |
|---|---|---|
| +0x08 | 0x3ff28 | put pixel: `R1` = pixel ptr, `R2` = colour; returns ptr + 3 [V] |
| +0x0c | 0x3ff50 | get pixel (returns colour word in the same format) [V] |
| +0x10 | 0x3ff7c | pixel address = `[+0xe8] + 3*(y*[+0xec] + x)` [V] |
| +0x14 | 0x3ff9c | rect inside canvas test |
| +0x20 | 0x400cc | begin paint: `fb_get_info` writes the framebuffer address (0x9fe400) into `+0xe8` [V] |
| +0x24 | 0x400a8 | end paint: may reset `+0xe8` to 0xff000000, then `fb_flush` 0x6a300 [V] |

**Colour word → framebuffer bytes** (0x3ff28) [V]:

```
colour = (B << 24) | (G << 16) | (R << 8)      ; low byte ignored
fb[0] = bits 15..8  (R)
fb[1] = bits 31..24 (B)      -> memory order R,B,G as known
fb[2] = bits 23..16 (G)
```
i.e. the word is `0xBBGGRR00` (bytes in memory: 00 RR GG BB). There is **no palette**; any
24-bit colour can be drawn. Checks: white `-0x100` = 0xffffff00; spinner `0xff00` = red;
bar `0x00ff0000` = green (confirmed on the camera, emu/fb2png.py).

| design colour | word to pass |
|---|---|
| #000000 | 0x00000000 |
| #1e1e1e | 0x1e1e1e00 |
| #2a2a2a | 0x2a2a2a00 |
| #a0a0a0 | 0xa0a0a000 |
| #ffffff | 0xffffff00 (= −0x100) |
| #00ff00 | 0x00ff0000 |
| #ff0000 | 0x0000ff00 |
| general #RRGGBB | `(BB<<24)|(GG<<16)|(RR<<8)` |

**Correction to the design doc:** the small numbers 0x11 / 0xf / 0x13 at label **+0xb4 are alignment
flags, not colours** (see 2). `label_draw` 0x5742c passes font = `+0xc0`, **colour = `+0xac`**,
flags = `+0xb4`; `+0xb8` is the background fill colour; `+0xc4` = translate flag [V].
`label_init` defaults: `+0xac` 0 (black), `+0xb0`/`+0xb8` 0x9b9b9b00, `+0xb4` 0x13, font 3 [V].

**Fill details** (`gfx_fill_rect` 0x88a58: R0 canvas, R1 → {x0,y0,x1,y1} right/bottom exclusive,
R2 colour) [V]: returns −0xc if R1 is NULL or x1 ≤ x0 or y1 ≤ y0 (unsigned); **no clipping** to
320×240, so keep rectangles on screen. Glyph 0-bits are transparent (pixel read back and rewritten).
Only draw while a paint is in progress (from a draw method): `+0xe8` is valid then [V: emulator dumps
show 0xff000000 between paints, 0x9fe400 during one].

## 2. Fonts and `gfx_draw_text_in_rect`

`font_get_desc` 0x88cc4: `idx = min(idx,10)`; desc = canvas + 0x10 + idx*0x14; if its glyph table
(+0xc) or bitmap (+0x10) is 0, falls back to slot 0 [V]. Descriptor = the 20-byte trailer of the font
file: {f0, f1, glyph count, glyph table, bitmap base}.

| idx | font | f0 / f1 | glyphs | set by |
|---|---|---|---|---|
| 0 | built-in ROM | 11 / 2 | 0x100 (Latin-1) | `fontmgr_ctor2` from [0xea808] [V] |
| 1 | built-in ROM | 13 / 3 | 0x72 | `canvas_ctor` from [0xe5198] [V] |
| **2** | **FONT2** | **21 / 5** | 0x9fa6 (to U+9FA5, CJK included) | `ui_load_fonts` 0x40276 [V] |
| **3** | **FONT1** | **17 / 4** | 0xffa0 (CJK included) | `ui_load_fonts` 0x4024c [V]; default label font |
| 4 | built-in ROM | 8 / 0 | 0x65 | `fontmgr_ctor2` from [0xea80c] [V] |
| 5–9 | empty → fall back to slot 0 | | | [V] |
| ≥10 | clamps to 10 = other canvas fields (non-zero garbage) — **never use** | | | [V] |

(Old emulator dumps ddr*.bin show slots 2/3 empty: taken from runs where the GUI fonts were not
loaded [I]. If FONT1/2 fail to load, 2/3 silently fall back to slot 0, which has no CJK.)

**Glyph metrics** (12-byte entry per code point: b0 x-bearing, b1 signed y-offset, b2 width,
b3 height, b4 advance, u32 bitmap offset). `gfx_draw_char` 0x88ee0 draws at pen (x, y):
glyph top = `y + f0 − b1 − b3`, so the **baseline is at y + f0** (17 for FONT1, 21 for FONT2),
caps/digits occupy y+4..y+16 (FONT1) / y+5..y+20 (FONT2), descenders reach y+f0+f1. Newline pitch is
f0+f1 (21 / 26) [V; matches the stock INFO screenshot emu/work/t2/shots/cov-info.rgb: label rect y0=20,
"B" rows 24–36, "y" descender to 40]. **The design doc's "baseline = top + 17 − 4" is 4/5 px off** if
its text y is passed as the rect top: to put the baseline at B, pass y0 = B − f0.

**CJK:** no separate font. Code points ≥ glyph count fail (−0xc). For 0x4e00 ≤ cp ≤ 0x9fa5 the same
glyph is drawn a second time at x+1 (faux bold), advance unchanged [V]. All design strings
(电池 可拍 张 SD卡 快门速度 镜头 % MB digits) exist in both FONT1 and FONT2 [V].

**`gfx_draw_text_in_rect` 0x8928c** [V]:

| arg | content |
|---|---|
| R0 | canvas (`[0x25676c]`) |
| R1 | UTF-8 text (0-terminated) |
| R2 | → rect {x0,y0,x1,y1} (copied, not modified) |
| [SP+0x0c] | font index |
| [SP+0x10] | colour word |
| [SP+0x14] | flags |
| return R0 | drawn width, or < 0 on error |

There is **no translation argument**: callers call `ui_tr` 0x40570 (R0 = English text → R0 =
translated text) first, as `label_draw` does when `+0xc4` ≠ 0. Chinese UTF-8 literals can be passed
directly.

Flags (`gfx_align_text_origin` 0x89174) [V]:
- bits 0–1 vertical: 0 or 1 = top (y = y0), 2 = bottom (y = y1 − h), 3 = centre.
- bits 2–3 horizontal: 4 = left (x = x0), 8 = right (x = x1 − w), 0xc = centre (each line centred
  separately unless 0x80 is set), 0 = left; 0 with bit 0x10 = left inset (x = x0+5, width − 10).
- Text word-wraps at x1. For exact placement use **flags 0x05** (top-left, pen = (x0, y0)) with a wide rect.
- Stock: 0x11 = top + 5 px inset, 0x13 = v-centre + inset, 0x0f = centred both.

Helpers: `gfx_text_width` 0x89550 (R0 canvas, R1 text, R2 font) = sum of advances; `font_height`
0x89520 (R0 canvas, R1 non-NULL, R2 font) = f0 [V].

## 3. Children, visibility, redraw path, where the values are

**Widget base** (`widget_init` 0x57574) [V]: +0 vtable, +0x14..+0x20 absolute rect {x0,y0,x1,y1},
+0x34 next sibling, +0x38 first child, +0x3c parent, **+0x40 paint state** (2 = erase+draw,
1 = draw, 0 = clean), **+0x44 visible byte**. Text of label/spinner at **+0x45** (≤ 103 bytes).

**Paint** (`widget_paint_tree` 0x5767c, vtable +0x38) [V]: if `+0x44` = 0 → skip the widget *and*
its children; else state 2 → vt+0x14 (erase), state > 0 → vt+0x18 (draw), state := 0, then
paint every child. `widget_default_draw` 0x57618 draws nothing: it only clears +0x40. The
children are painted *after* the parent's draw, by the tree walk.

**Hiding the stock children:** set `B[child+0x44] = 0` (`widget_set_visible_flag` 0x57810 does
exactly this without repaint). Doing it at the top of the new draw method (every call, idempotent)
is enough, because the walk reads +0x44 after the parent's draw. Visible-byte addresses:

| child | offset | +0x44 at | value to read |
|---|---|---|---|
| label "Battery " | 0x48 | 0x8c | text +0x8d |
| label "SD card" | 0x110 | 0x154 | |
| label "Remaining pictures" | 0x1d8 | 0x21c | |
| spinner remaining shots | 0x2a0 | 0x2e4 | text **+0x2e5** ("%d" or "---") |
| label "Shutter speed" | 0x37c | 0x3c0 | |
| spinner shutter | 0x444 | 0x488 | text **+0x489** |
| label "Lens" | 0x520 | 0x564 | |
| spinner lens | 0x5e8 | 0x62c | text **+0x62d** |
| bargauge battery | 0x6c4 | 0x708 | value **+0x710** (%), max +0x70c (100) |
| bargauge card | 0x74c | 0x790 | value **+0x798** (free MB), max **+0x794** (total MB) |

Bargauge: max +0x48, value +0x4c (clamped to max by `bargauge_set_value` 0x5543c), 5 tick labels of
9 bytes at +0x54 + 9·i (`bargauge_set_label` copies 45 bytes) [V]. **Note:** the card bar's "%d MB"
string (label 4 at INFO+0x7c4, also global 0x103a91) is the **total card capacity**, not the free
space (`infoscr_on_event` 0x4f1a0 formats R5 = total MB) [V]. Free MB exists only as the integer
+0x798; format it yourself for the design's "卡剩余". Remaining shots as integer:
`[[0xe2f68] + 0x93f0]` (< 0 → "---") [V].

**Why values go stale after hiding:** every setter (`label_set_text` 0x573f4, `bargauge_set_value`,
`bargauge_set_max`) calls the *child's* `widget_invalidate` (vt+0x34, R1 = 0). `widget_invalidate`
0x5762c only propagates **down** to children, never to the parent [V]. With hidden children the
INFO object is not redrawn when a value changes.

**Fix:** also replace the on_event slot **0xfcd18** (currently 0x4f1a0) with a small wrapper that
calls 0x4f1a0 and then `self->vt[+0x34](self, 1)` (state 2). All value changes come through there
or through layout [V]: `infoscr_update_card` 0x4f0a8 is called only from on_event (events 3, 4,
0x15) and from `infoscr_layout` 0x4f280 (when shown, the screen is already in state 2).

Redraw chain [V]: `ui_broadcast_event` 0x5787c calls each listener's +0x28, then (if any listener
was called) uimgr vt+0x18 = 0xdb538 → vt+0x48 with R1 = 0 → posts message 0x4e21 (deferred) →
handler 0x4061c → root vt+0x48 with R1 = 1 = 0x48a80: canvas vt+0x20 (map fb) → `uimgr_paint`
0x5382c (main tree, then overlay) → canvas vt+0x24 (flush). Drawing therefore happens later in the UI
thread, with fresh values.

INFO vtable 0xfccf0 [V]: +0x08 0x57998 move_resize, +0x10 0x4f280 layout, +0x14 0x57604 erase,
+0x18 **0x4f254 draw (slot 0xfcd08)**, +0x1c 0x4f028 on_key, +0x28 **0x4f1a0 on_event (slot 0xfcd18)**,
+0x2c 0x4f084 on_show (ioctl 0x3008, 1), +0x30 0x4f060 on_hide (ioctl 0x3008, 0), +0x34 0x5762c
invalidate, +0x38 0x5767c paint_tree, +0x3c 0x5776c show, +0x40 0x4f5ec init.

## 4. Free space for new code

**App loading** [V]: the BF547 image is a raw binary. The updater (`update_write_app` 0x77d60) calls
`fis_create_image("app", data, flash 0x20020000/0x201a0000, mem_base 0x20000, size 0x180000,
entry 0x20000, data_length = file length)`; RedBoot copies data_length bytes to 0x20000 and jumps to
0x20000 [I: standard RedBoot `fis load`]. Startup (0x337d8): MDMA copies 0x20008–0x2733c into L1
instruction RAM 0xffa00000–0xffa07334, `hal_clear_bss` 0x2c790 zeroes **0x1056a8–0x4a48e0**,
constructors run from 0xff678..0xff71c. ICPLB entry 0 is a 4 MB page at address 0 (data 0x31103), so
everything in 0x0–0x3fffff is executable [V for entry 0].

**The image cannot simply grow** [V]: it ends at exactly 0x1056a8 (0xe56a8 bytes), and .bss starts at
that address. Appended bytes would be zeroed at boot and then used as variables. The flash partition
would hold 0x180000 bytes, but the RAM layout would not; growing needs relinking.

Candidates inside the image (state of 2026-12-10; all of them are in use by m9-plus now, ask `python3 tools/freespace.py MOD.json` for what is left):

| range | size | status |
|---|---|---|
| **0x2733c–0x2c0c0** | **19 844 B** | All zero in the file; just past the L1 copy source and before the first SDRAM code (0x2c0c0). No code loads an address in it (only the copy end 0x27334/LSETUP bound), no data word points into it (the 0x28000/0x2aa00 words are numeric tables). Still all-zero in all 4 emulator DDR dumps, and no byte of 0x20000–0xe3000 differs from the file in any dump. Inside the executable 4 MB page. **Best candidate** [V]. |
| 0x49bec–0x4acbc | 4 304 B | `uiroot_ctor_dup`: near-identical twin (4274/4304 bytes equal; the rest presumably PC-relative call offsets [I]) of `uiroot_ctor` 0x4acbc; 0 callers, no pointer to it, never ran [V]. |
| ezxml_* (0xca6d8–0xd0874, in pieces) | ≈ 10 KB | XML library, 0 direct callers, never ran, no pointers [I: dead library code]. |
| other `*_ctor_dup` / `*_copy` | 30–630 B each | unused C++ constructor variants (e.g. `acq_ctor_dup` 0x35c40 628 B) [I]. |
| **not usable** | | 0x20008–0x2733c (it *is* the L1 code: editing it changes L1); 0xff7ad–0x1007ed (boot stack, SP = 0x1007c0); other zero runs in .data (written at run time). |

To use the gap: put the new draw function (and the on_event wrapper and any string/glyph tables) at
e.g. 0x27340 (4-byte aligned), then change the words at 0xfcd08 (0x4f254 → new draw) and 0xfcd18
(0x4f1a0 → wrapper). Restoring those two words restores stock behaviour. `CALL`/`JUMP.L` are
PC-relative ±16 MB, so every target is reachable.

## 5. Calling convention as used in this binary [V]

- Args: R0, R1, R2; 4th, 5th, 6th… at caller's **[SP+0x0c], [SP+0x10], [SP+0x14]…** (bytes
  [SP+0..0xb] are a home area for R0–R2; callees may store R2 there, e.g. 0x89294). Return in R0
  (64-bit: R0 low, R1 high, e.g. `card_get_free_bytes`).
- Callee-saved: R4–R7, P3–P5, FP (and SP). Scratch: R0–R3, P0–P2, A0/A1; treat I/M/B and
  LC/LT/LB as clobbered too (library code such as memset uses LSETUP) and keep L0–L3 = 0 [I: GCC
  Blackfin ABI].
- Prologue/epilogue: `[--SP] = (R7:4, P5:3); LINK n; … UNLINK; (R7:4, P5:3) = [SP++]; RTS;`
  (save only what you use, e.g. `(R7:7, P5:5)`). `LINK n` saves RETS and FP and reserves n bytes;
  if the function calls anything, n ≥ 12 + 4·(stack args), plus locals at [FP−4…].
- Incoming stack args after the prologue: `[FP + 8 + 4·saved_regs + 0x0c + 4·k]` (e.g. 7 saved
  regs → 4th arg at [FP+0x30], as in `gfx_draw_text_in_rect`).
- Virtual call: `P2 = [R0obj]; P2 = [P2 + slot]; R0 = obj; CALL (P2);`
- 32-bit constants: `R0.H = hi; R0.L = lo;` (or Pn.H/Pn.L).

Wrapper for slot 0xfcd18 (sketch):

```
wrap:  [--SP] = (P5:5);
       LINK 0x10;              ; 12-byte home + one stack arg
       P5 = R0;
       R3 = [FP + 0x18];       ; incoming 4th arg (1 saved reg)
       [SP + 0xc] = R3;
       CALL 0x4f1a0;           ; stock on_event (R0..R2 unchanged)
       R0 = P5; R1 = 1;
       P2 = [P5]; P2 = [P2 + 0x34]; CALL (P2);   ; widget_invalidate(self, 1)
       R0 = 0;
       UNLINK; (P5:5) = [SP++]; RTS;
```

New draw (slot 0xfcd08): R0 = self. Clear the ten visible bytes above, fill the self rect
(`self + 0x14`) black, draw cards/digits with `gfx_fill_rect` and text with
`gfx_draw_text_in_rect` (canvas = `[0x25676c]`), then return (or `JUMP.L 0x57618`, harmless).
