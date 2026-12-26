# MENU / SET / popup / dialog screens: implementation notes (BF547 1.216)

2026-12-10, read-only analysis for the "grid cards" (G2) restyle of the menus. [V] = read from the
instructions (disassembly, vtables, data tables); [I] = inferred. All addresses are BF547 run-time
addresses (image file offset = address − 0x20000). Drawing primitives, colour words, fonts, widget
base and the calling convention are in [info-impl-notes.md](info-impl-notes.md).

Key codes (letters passed to on_key, from the emulator key table `emu/m9hle.c`) [V]:
`m` MENU, `s` SET, `i` INFO, `u`/`d`/`l`/`r` arrows, `w` wheel clockwise (= next / down), `c` wheel
counter-clockwise (= previous / up), `e` = event from the body controller (shutter half-press) [I],
`t`/`x`/`v` other matrix keys.

Global objects [V]: `[0x25676c]` canvas; **`[0x256768]` = the root screen object ("uiroot",
vtable 0xfca18)**, installed by `gui_set_globals` 0x57534 at the end of `uiroot_ctor` 0x4acbc.
The menu code uses these uiroot virtuals:

| uiroot vt slot | function | role |
|---|---|---|
| +0x08 | 0x49bc0 | get value of setting id R1 → R0 (calls `menu_item_get_value` 0x42530) [V] |
| +0x0c | 0x48740 `uiroot_on_message` | apply (id R1, value R2, commit [SP+0xc]) [I: posts to main_msg_dispatch] |
| +0x1c | 0x4858c `uiroot_invalidate` | full-screen repaint (used when a popup closes) [V] |
| +0x24 | 0x49694 | open the option-list sub-page (optlistdlg at uiroot+0x3e0) [V] |
| +0x28 | 0x48500 | open the option-grid sub-page (optgrid at uiroot+0xa70) [V] |
| +0x2c | 0xdb570 | make a screen the main screen (used to show a menu list) [I] |

## 1. Data: menu table and option table

**Menu entry, 32 bytes** (main table 0x1029b4, stock 30 entries + terminator; m9-plus uses the copy at
0x27e40 with 32 entries; SET table 0x102dcc; Debug 0x102ecc; "Asm Setup" 0x10316c) [V]:

| off | content |
|---|---|
| +0x00 | label, English UTF-8 (drawn through `ui_tr` 0x40570); m9-plus items use Chinese literals |
| +0x04 | setting id (0 = no own value, e.g. "Date", "AUTO ISO setup", "Auto review") |
| +0x08 | state, written at run time: 0 normal, 1 hidden (not built into the list), 2 disabled (grey 0x323232 text, SET ignored) |
| +0x0c | mode mask; `menu_switch_set` 0x42f20 sets state 1 where `mask & mode == 0` |
| +0x10 | byte: 1 = action item (SET posts the id at once: Reset 0x1018, Sensor cleaning 0x1022, Firmware) |
| +0x11 | byte: 1 = live preview while scrolling the popup (Monitor brightness, Acoustic signal, Language) |
| +0x14 | option table (NULL for action items) |
| +0x18 | item widget pointer, written by `menulist_build` |
| +0x1c | value formatter callback `int f(char *buf)` (buf ≥ 100 bytes; < 0 = no text) — used instead of the option label (Date, Time, AUTO ISO setup, Bracketing setup, Histogram, Folder, Auto review, Firmware, WB, Set user profile…) |

**Option entry, 20 bytes** [V]: +0 label (English), +4 value, +8 prefix string drawn in **font 1**
(ROM symbol font: WB icons 'a'..'g', resolution icons 'V'..'Z'; first byte 0xaa–0xae = one of 5 arrow
markers via `draw_arrow_marker` 0x4e190), +0xc byte "select by value / action option" (f=0x101 in the
dump), +0xd byte translate label, +0x10 sub-page descriptor or NULL.

**Sub-page descriptor** (option +0x10) [V]: +0 title, +0xc setting id, **+0x10 type**, +0x14 byte,
+0x18 option table. On SET in the popup (`optsel_on_key` 0x54f10): type 0 → uiroot vt+0x24 (list
sub-page); type 2 → `main_msg_dispatch`(id, 0xff, 1) then vt+0x24; other (1) → uiroot vt+0x28 (grid,
e.g. "Max ISO"). Examples: Date→Sequence, Auto review→Duration/Histogram, Bracketing setup→No. of
exposures/Sequence/EV increments, Acoustic signal→Volume/Keyclick/SD card full, WB→Kelvin setting.

## 2. Classes and vtables

All four are used **only** inside uiroot (vtables installed only by `uiroot_ctor` 0x4acbc and its
never-run twin 0x49bec, plus the destructors) [V].

| class | vtable | +0x08 move_resize | +0x10 layout | +0x14 erase | **+0x18 draw (slot)** | +0x1c on_key | other |
|---|---|---|---|---|---|---|---|
| menu list `menulist` | **0xfcfa8** | 0x57998 | **0x545d4** (slot 0xfcfb8) | 0x542f0 `fb_clear_grey` | **0x542d0** (slot **0xfcfc0**): fill own rect black | **0x54500** (slot 0xfcfc4) | +0x24 0x540b4 key repeat (u/d → vt+0x1c); +0x38 **0x5447c** paint_tree (slot 0xfcfe0) |
| menu row `menuitem` | **0xfcf60** | **0x538f4** (slot 0xfcf68) | nop | **0x53ba0** (slot **0xfcf74**): frame + label | **0x53d38** (slot **0xfcf78**): frame + value | 0x53c30 (slot 0xfcf7c) | |
| option popup `optsel` | **0xfd038** | 0x57998 | nop | 0x54ac8 (= parent item's erase) | **0x55154** (slot **0xfd050**) | 0x54ea0 (slot 0xfd054) | +0x3c 0x54e70 show (closing → uiroot vt+0x1c full repaint) |
| scroll bar | **0xfd110** | 0x57998 | nop | 0x56008 (#282828 fill) | **0x55f44** (slot **0xfd128**) | default | |

### 2.1 Menu list object (size 0x2340) [V]

Built by `uiroot_build_menus` 0x48cac → `menulist_init` 0x54400 → `menulist_build` 0x5430c.

| instance | at uiroot + | table | colours set by build_menus |
|---|---|---|---|
| "Settings" = **MENU** | **0x22f8** | 0x1029b4 (m9-plus: 0x27e40) | rows 0x9b9b9b / 0x767676, row text 0 (black), popup bg 0x9b9b9b, popup text 0, style byte +0xc8 = 1 |
| "SetAcq" = **SET** | **0x4638** | 0x102dcc | none: rows 0/0 (black), row text default 0x9b9b9b, popup bg 0, popup text 0x9b9b9b |
| "Debug" | 0x6978 | 0x102ecc (36 entries) | none (factory menu) |
| "Asm Setup" | 0x8cb8 | 0x10316c | none (factory menu) |

| field | content |
|---|---|
| +0x14..+0x20 | rect (0,0,320,240) [I: set through uimgr] ; insets +4/+8/+0xc/+0x10 = top/bottom/left/right (`rect_set` 0x577e0: 0,0,0,5) |
| +0x24..+0x30 | client rect; **layout overwrites +0x28 (top margin) and +0x2c (x1 − 5 with scroll bar, x1 without)** |
| **+0x48** | scroll offset in pixels (0 or negative) |
| +0x4c + i·0xd8 | 40 inline menu-row widgets (→ max 40 entries per table, `menulist_build` assigns entry+0x18 from here) |
| **+0x220c** | scroll bar child (0x50 bytes) |
| +0x225c | menu table |
| **+0x2260** | array of entry pointers of the built (state ≠ 1) entries, 0-terminated |
| **+0x2328** | count of built entries |
| **+0x232c** | selected index |
| +0x2334 / +0x2338 | background colour of even / odd rows |
| **+0x233c** | row height |

**Layout** `menulist_layout` 0x545d4 [V]: `rowh = (y1−y0)/count`, if ≤ 33 → 34 (main menu: 34;
SET with 6 entries: 240/6 = 40). `perpage = 240/rowh`; spare = 240 − perpage·rowh; **top = spare/2**
(main: 240 − 7·34 = 2 → y = 1; SET: 0); scroll bar shown only if more than one page. Then for each
entry i: item+0xd4 = even/odd colour (alternation skips hidden entries); y = top + i·rowh + scroll;
if the row lies fully inside [top, bottom]: item+0xcc = visible height, `item->vt+0x08(x0=+0x24,
y, x1=+0x2c, y+rowh)`, **value refresh** `listitem_set_value_text` 0x538e0(item, id ? uiroot->vt+8(id)
: 0) = `optsel_select_value`(popup, v, commit 1), show item; else hide item (`widget_show` 0 →
invalidates the list = full repaint). Scroll bar at (+0x2c, +0x28, +0x2c+5, +0x30) → x 315–320.

**Keys** `menulist_on_key` 0x54500 [V]: key → selected item's on_key first; if that returns ≥ 0, done.
Else `d`/`w` → `menulist_next_index` 0x54004, `u`/`c` → `menulist_prev_index` 0x54078 (both ±1,
wrap around, skip entries with state 1), then `menulist_select` 0x5420c; nothing happens while that
item's popup is open. **`l`/`r` are not handled** (−0xc goes up to uiroot; what uiroot does with them
in the menu is not checked).

**Select** `menulist_select` 0x5420c [V]: clears +0x45 of the old item, sets it on the new one
(`widget_set_flag45_invalidate` 0x5388c → item state 2), `scrollbar_set_pos`, then scrolls: it checks
`widget_is_visible` of a **look-ahead** item (new+1 when moving down, new−1 when moving up, the item
itself at the ends) and while it is hidden changes +0x48 by ∓rowh and calls layout (vt+0x10).
Visibility is only ever decided by layout from +0x48 → **if a replacement layout decides visibility
some other way (pages), this loop can spin forever.** `menulist_select` is called only from
`menulist_on_key`; +0x232c/+0x48 are touched only in 0x5388c..0x547dc [V: grep].

**Paint** `menulist_paint_tree` 0x5447c [V]: finds the item whose popup is visible, runs the normal
`widget_paint_tree` on the list (list erase = `fb_clear_grey`, list draw = black fill, then the items
and the scroll bar), then invalidates that item (state 1) and paints it again so the popup is on top.

### 2.2 Menu row (`menuitem`, 0xd8 bytes; popup embedded at +0x50) [V]

`menuitem_init` 0x53aec: `widget_init`(self, parent list, insets top 0, bottom 0, **left 0xa0**, right
0, invisible) → **client rect +0x24..+0x30 = value column (x0+160 … x1)**.

| field | content |
|---|---|
| **+0x45** byte | selected |
| **+0x48** | menu entry |
| +0x4c | option count |
| **+0x50..+0xc8** | the option popup (so +0xa0 = popup current index, +0xac popup bg, +0xb0 popup text colour, +0xb4 popup row height, +0x94 popup visible byte) |
| +0xc8 byte | style: 1 in the main menu only (`menulist_set_items_font`); highlight starts at x0+4 |
| +0xcc | visible list height (layout), used to clamp the popup |
| +0xd0 | text colour, unselected (main 0, SET 0x9b9b9b); selected = white −0x100; disabled 0x32323200 |
| +0xd4 | background colour (from list +0x2334/+0x2338) |

Drawing [V]: `menuitem_erase` 0x53ba0 (state 2 only): `menuitem_draw_frame`(x0, x0+160, mode 0)
and the **label** `ui_tr(entry[0])` in {x0+4, y0, x0+160, y1}, font 3, flags 0x13 (→ x = 9/10).
`menuitem_draw` 0x53d38: `menuitem_draw_frame`(client x0, x1, mode 1), then the **value** in the client
rect (x = 165), font 3, flags 0x13: if the entry has no option table → formatter text only; else if the
popup is closed: prefix opt+8 (font 1, or arrow marker, x advanced by its width), then formatter text
if there is a formatter and it returns ≥ 0, else `ui_tr(opt[idx].label)`, idx = item+0xa0.

**Row colours and red selection frame** = `menuitem_draw_frame` 0x539e0: fill {x0,y0,x1,y1} with
+0xd4; if selected: fill red **0xff00** (immediate at **0x53a96**), then black inset 2 px (label part
inset left, value part inset right → one 2-px frame round the whole row); when the popup is open the
label part is plain black and the value part keeps a full red frame [V].

`menuitem_on_key` 0x53c30 [V]: popup open → key goes to `optsel_on_key` first. `s` with popup closed:
action item → uiroot vt+0x0c(id, …, 1); disabled → ignored; else popup+0x6c = entry+0x11 (live flag),
`optsel_show(popup, 1)`. `s` after the popup confirmed, `m`, `e` → `optsel_show(popup, 0)`.

`menuitem_move_resize` 0x538f4 (vt+0x08, called only from the list layout) [V]: sets the row, then
the popup: **x = row x0 + 160 … row x1**, popup row height (+0xb4) = row height h; if all options fit
on screen the popup starts at the row's y and is moved up by whole rows until it ends ≤ visible bottom;
if count ≥ 240/h it spans y 1..239; if count·h > 480 the popup is just the value cell (one-row
"spinner" mode).

### 2.3 Option popup (`optsel`, embedded in the row) [V]

`optsel_init` 0x550a8(R0 = item+0x50, R1 = item, R2 = options, [SP+0xc] = entry id, [SP+0x10] = entry label):

| field | content |
|---|---|
| +0x48 | option table, +0x4c count |
| **+0x50** | highlighted (current) index; **+0x54** committed index |
| +0x58 | setting id; +0x68 entry label (becomes the sub-page header text) |
| +0x5c / +0x60 | row background / text colour (unselected); selected row = black fill, white text |
| **+0x64** | row height (34 at init, then = row height) |
| +0x6c byte | live preview; +0x6d byte invert up/down (id 0x4001, exposure comp.) |
| +0x70 / +0x74 | first / last+1 visible option (window) |

Keys `optsel_on_key` 0x54ea0 (jump table 0xe8d94) [V]: `u`/`c` → `optsel_move_up` 0x54d58, `d`/`w` →
`optsel_move_down` 0x54de4 (index ±1; wrap only if the list fits in ≤ 2 screens; skip/value logic via
opt+0xc), `s` → sub-page (see 1) or `optsel_set_index`(idx, commit 1) → uiroot vt+0x0c → returns −2;
`m`/`e` → revert, −1; **every other key (also `l`/`r`) → revert and close**. Commit/live preview
goes through `optsel_set_index` 0x54bc8 (value 0xff = never posted).

**Hard-coded vertical assumptions** [V]: `optsel_window_after_up/down/centre` and `optsel_draw` use
**240 / (+0x64)** as rows per screen; `optsel_next/prev_index` divide the client height
(+0x30 − +0x28) by +0x64 and then divide by that result → **+0x64 must be > 0 and ≤ the popup client
height, or `__udivsi3` gets a zero divisor**.

Draw `optsel_draw` 0x55154 [V]: if (count−1)/(240/rowh)+1 > 2 → window = only the current option;
`optsel_draw_frame` 0x5500c: red 0xff00 fill (immediate at 0x5503a), inset 2 px (open at top/bottom
when the window continues) filled with +0x5c; rows from popup y0, height +0x64: current row black +
white text, others +0x5c / +0x60; prefix as in the row; label translated if opt+0xd, font 3, flags 0x13.

**Answer to "inline strip by changing only geometry and draw":** yes, with three conditions: (1) set
the popup rect (+0x14..+0x30 via `widget_move_resize` 0x57998 on item+0x50) to the card/strip and
keep popup +0x64 = its client height (so the divisions stay valid and next/prev wrap only for ≤ 2
options); (2) replace slot 0xfd050 with a horizontal draw that computes its own window from +0x50/+0x4c
(the stock +0x70/+0x74 window assumes 240-px columns); (3) left/right currently **cancel** the popup,
so translate `l`→`c`, `r`→`w` before the key reaches the item (in the list on_key wrapper, only while
the popup is open; `c`/`w` are never inverted by +0x6d). Up/down/wheel keep working.

### 2.4 Scroll bar [V]

Separate child widget (list+0x220c), not part of the list draw. `scrollbar_draw` 0x55f44: track
#282828 over the client rect, thumb white, vertical (+0x45 = 0), thumb height = (h−2)/range + 18,
y = range step × position; range +0x48 = item count (`scrollbar_set_range` 0x55f10 in build),
position +0x4c = selected index (`scrollbar_set_pos` 0x55edc in select). Hidden by layout when one page
is enough. The same class is also used by the factory "Registerlist" screen (`reglist_ctor` 0x55cd4).

## 3. Sub-pages ("日期 | 顺序", "自动回放 → 持续时间", "包围曝光设定") [V]

**Different class:** full-screen option-list dialog `optlistdlg`, **vtable 0xfd1a0**, one instance
at **uiroot+0x3e0**, built on demand by `optlistdlg_init` 0x56e98 from uiroot vt+0x24 (0x49694).

| slot | function |
|---|---|
| +0x10 (0xfd1b0) | layout 0x57174 (positions the value spinner only) |
| +0x14 (0xfd1b4) | erase 0x569d0 (returns 0) |
| **+0x18 (0xfd1b8)** | **draw 0x5723c** |
| +0x1c (0xfd1bc) | on_key 0x56c30 (u/d/wheel, SET confirms, other keys revert) |
| +0x24 / +0x30 / +0x3c | 0x569e0 repeat / 0x56c10 on_hide (repaint) / 0x54e70 show |

Fields: +0x78 options, +0x7c count, +0x80 current, +0x84 committed, +0x58 id, +0x88 desc title,
+0x8c = font_height(3)+15 (= 32, first row at y+37), +0x90 column width (widest label + prefix + 20),
**+0x94 background #9b9b9b**, +0x98 text 0, +0x688/+0x68c window, rows **30 px** (0x1e), column
right-aligned (x0 = x1 − width), +0x410 value spinner (shown instead of the list for very long lists,
except ids 0x1001/0x2001/0x1008). Draw: whole rect +0x94, red frame (`optlistdlg_draw_frame` 0x56db8),
selected row black/white, others +0x94/+0x98.

**Header bar:** child at optlistdlg+0x9c, class headerbar (**vtable 0xfce28**, `headerbar_init` 0x52a40,
draw **0x5251c, slot 0xfce40**: style +0x368 0 = black box inset 5 px, 1 = black strip + white 1-px
line; texts are label children +0x48/+0x110/+0x1d8/+0x2a0). Text1 = `ui_tr`(menu entry label, from
popup+0x68) = "日期", text2 = `ui_tr`(descriptor title) = "顺序". The headerbar class is shared by
the message boxes, date/time/folder/profile dialogs, playback, optgrid and the service pages.

Grid sub-pages (descriptor type 1, e.g. Max ISO): `optgrid`, **vtable 0xfd158**, draw 0x56814 (slot
0xfd170), one instance at uiroot+0xa70 (`optgrid_init` 0x565c4, only caller 0x48500).

The Date/Time setting, folder-name and profile-name editors are yet other classes (`datedlg_*`,
`timedlg_*`, …) drawn with `messagebox_draw` 0x4d5b0 (vtable 0xfcbb0, slot 0xfcbc8) [V].

## 4. SET menu [V]

**Same classes as MENU** (menulist 0xfcfa8, items 0xfcf60, popup 0xfd038), instance uiroot+0x4638,
table 0x102dcc. Only the colours differ (not set by `uiroot_build_menus`, so rows black, text grey,
popup black/grey) and the geometry falls out of the generic layout: 6 built entries (WB, Compression
(mask 4 or 2 variant), Resolution, Exposure comp., Exp. bracketing, Set user profile) → **6 × 40 px,
top 0, no scroll bar**. Exposure comp. (19 options × 40 > 480) uses the one-cell spinner popup with
inverted up/down (+0x6d).

## 5. Confirmation dialogs (Reset, Sensor cleaning, Format, Delete all, Firmware update) [V]

Message box class, **vtable 0xfc638**: +0x10 layout 0x41b6c (`yesno_draw` in the ledger is really the
layout), +0x14 erase 0x40fd0, **+0x18 draw 0x41c60 `msgbox_draw` (slot 0xfc650)**, +0x1c on_key
0x41a98, +0x24 0x40d78, +0x28 0x419e8, +0x40 init 0x420a0. Built by `msgbox_ctor` 0x42178 (called from
`uiroot_ctor`; vtable stores at 0x421a2 / 0x42362 = two objects). Children: header bar +0x90, "Yes"
+0x404 / "No" +0x4e0 (spinner-class labels, vtable 0xfcff0), progress bar +0x5c0, icon image.
Definitions: table **0x102068** (49 × 0x2c: id, style, keys, …, title +0x18, text +0x24); styles
**0x101fe8** (4 colour records). Question boxes (style 0): 0x19 Format SD card, 0x1a Sensor cleaning,
0x1f Reset, 0x20 Snapshot, 0x21 Delete all, 0xb Firmware update. Answers: `msgbox_on_answer` 0x41614.
**Every message box (attention, progress, USB, …, 49 kinds) goes through this one draw**, so a
replacement must handle all styles (412 instructions in stock).

## 6. Who shares what (consequence of repointing a slot) [V]

| slot repointed | affects |
|---|---|
| 0xfcfb8 / 0xfcfc0 / 0xfcfc4 (list) | MENU, SET, Debug, Asm Setup lists |
| 0xfcf68 / 0xfcf74 / 0xfcf78 (row) | every row of those 4 lists (160 objects) |
| 0xfd050 / 0xfd054 (popup) | every popup of those rows |
| 0xfd128 (scroll bar) | the 4 lists + "Registerlist" factory screen |
| 0xfd1b8 (option-list sub-page) | all list sub-pages (Date/Time/Auto review/Bracketing/Acoustic/Kelvin/Lens manual/Select folder…) |
| 0xfd170 (option grid) | grid sub-pages (Max ISO, …) |
| 0xfc650 (message box) | all 49 message boxes |
| 0xfce40 (header bar) | every screen with a header bar |

Telling the lists apart at run time [V]: `self == [0x256768] + 0x22f8` (MENU) / `+ 0x4638` (SET);
for a row compare its parent `[item+0x3c]`; for a popup `[[popup+0x3c]+0x3c]`. (B[item+0xc8] = 1
also marks MENU rows only.) New code should test this and tail-jump to the stock method otherwise,
so Debug/Asm Setup/Registerlist stay stock.

## 7. Free space

State of 2026-12-10; these ranges are in use by m9-plus now, ask `python3 tools/freespace.py MOD.json` for what is left.

| range | size | status |
|---|---|---|
| **0x282e8–0x2c0c0** | **15 832 B (0x3dd8)** | rest of the zero gap after the m9-plus code 0x27340–0x282e8 (INFO draw, MENU switch hooks, AWB, relocated menu table at 0x27e40, which the firmware writes at run time) [V: `infopatch.py` prints 0x27340..0x282e8; no other mod.json patch lands in the gap] |
| 0x49bec–0x4acbc | 4 304 B | `uiroot_ctor_dup`, never run (info-impl-notes §4) [V] |
| ezxml_* 0xca6d8–0xd0874 | ≈ 10 KB, in pieces | dead XML library [I] |
| `*_ctor_dup` / `*_copy` | 30–630 B each | [I] |

Estimated size of the plan below: ≈ 2–3 KB (card draw, grid layout, key wrapper, strip draw, page
dots) plus strings — fits in the remaining gap. Reuse the INFO helpers (`fillr`, `text`, `fittext`) by
building in the same `infopatch.py` assembly (labels, not fixed addresses).

## 8. Minimal plan

All new methods start with the "is this MENU/SET?" test (section 6) and `JUMP.L` to the stock function
otherwise. Restoring the listed words restores stock exactly.

| # | slot | stock → new | job |
|---|---|---|---|
| 1 | **0xfcfb8** list layout | 0x545d4 → `grid_layout` | page = sel / 6; for every built entry i (array +0x2260, count +0x2328): on the page → `widget_move_resize` 0x57998(item, card k = i mod 6: 2 columns × 3 rows) **directly** (skip the row's vt+0x08, whose popup maths assumes the 160-px value column), `widget_move_resize`(item+0x50, popup rect) and item+0xb4 = popup client height, value refresh exactly as stock (`id = [E+4]`; `v = id ? uiroot->vt+0x08(uiroot, id) : 0`; `0x538e0(item, v)`), `item->vt+0x3c(item, 1)`; off the page → `item->vt+0x3c(item, 0)`. Hide the scroll bar (`widget_set_visible_flag` 0x57810(list+0x220c, 0)). Return −9 for count 0, else 0. |
| 2 | **0xfcfc4** list on_key | 0x54500 → `grid_key` | popup of the selected item open (B[item+0x94]) → translate `l`→`c`, `r`→`w`, then stock 0x54500. Else `l`/`c` = prev, `r`/`w` = next, `u` = −2, `d` = +2 (via 0x54078/0x54004, which wrap and skip state 1); select by hand: `0x5388c(old,0)`, +0x232c = new, `0x5388c(new,1)`; if the page changed call vt+0x10 (layout hides items → list repaint). Other keys (`s`, `m`, …) → stock 0x54500. Never call stock `menulist_select` for these lists. |
| 3 | **0xfcf74** row erase | 0x53ba0 → `ret0` for MENU/SET rows | everything is drawn in #4 (popup erase 0x54ac8 calls this too) |
| 4 | **0xfcf78** row draw | 0x53d38 → `card_draw` | card at item +0x14..+0x20: bg, label `ui_tr([E])` (font 3, small/grey), value (formatter `[E+0x1c]`(buf 100 B) ≥ 0, else `ui_tr(opt[ [item+0xa0] ].label)`; prefix opt+8 in font 1), selected (B[item+0x45]) = Leica-red frame/fill, disabled ([E+8] = 2) dimmed; skip the value while the popup is open (B[item+0x94]). Needs a fit/trim like `fittext` (long German labels, formatter strings). |
| 5 | **0xfd050** popup draw | 0x55154 → `strip_draw` | over the card: option window computed from +0x50/+0x4c (e.g. 3 segments, arrows when more), current = red segment, labels translated if opt+0xd. |
| 6 | 0xfcfc0 list draw (optional) | 0x542d0 → `page_draw` | black fill (as stock) + page dots "page/pages" (list is repainted whenever the page changes). |
| — | 0xfcfcc key repeat (optional) | 0x540b4 | stock repeats only `u`/`d` (and calls vt+0x1c, i.e. #2); add `l`/`r` if wanted. |

(c) **SET**: the same six words cover it (list = uiroot+0x4638); 6 entries = one 2×3 page, no paging.
Exposure comp. has 19 options → the strip must window.
(d) Later, separately: sub-pages 0xfd1b8 (+ header bar 0xfce40), grid 0xfd170, message box 0xfc650.

**Colour-only alternative (no new code)** [V]: main-menu row colours are immediates in
`uiroot_build_menus`: even 0x48e38/0x48e46 (`R1.H = 0x9b9b`, `R1.L = 0x9b00`), odd 0x48e3c/0x48e40
(`R2.H = 0x7676`, `R2.L = 0x7600`); popup background 0x48e56/0x48e5c. The red is `R2 = 0xff00 (Z)` at
0x53a96 (row) and 0x5503a (popup): a 16-bit zero-extended immediate, so only pure reds (R channel)
fit without extra code. Text colour 0 at 0x48e50 is a 2-byte `R1 = 0 (X)` (range −64..63 only).

### Risks / unknowns

- **Infinite loop** if a paged layout is used with the stock `menulist_select` look-ahead scroll
  (0x5427e–0x542a8) → item #2 is mandatory together with #1 [V].
- **Division by zero** in `optsel_next/prev_index` / window functions if popup +0x64 is 0 or larger
  than the popup client height [V code; behaviour of `__udivsi3` by 0 not checked].
- Value refresh lives only in the list layout; skipping it leaves stale values after a change made
  elsewhere (SET menu, profiles, reset) [V].
- Closing the popup repaints the whole screen (uiroot vt+0x1c); opening it repaints only the row, and
  `menulist_paint_tree` draws that row last — keep the popup inside its card [V].
- `l`/`r` reach uiroot today; what uiroot does with them in the menu was not checked (consuming them
  in #2 hides that) [?]. Left/right do not auto-repeat unless 0xfcfcc is replaced [V].
- Live-preview items (Language) change all texts while the popup is open; language change also
  rebuilds menus [I].
- `uiroot_build_menus` re-runs `menuitem_init`/`menulist_build` (new rows invisible, selection kept
  unless the reset flag is set); layout runs again when the list is shown [I].
- Max 40 entries per list (inline rows) — m9-plus uses 32 [V].
- The `optlistdlg` code shows "0 ran in emulator" in the trace ledger, so sub-page details are from
  code only; check them in the emulator before restyling #d.
