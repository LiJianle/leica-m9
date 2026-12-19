#!/usr/bin/env python3
"""Step 55 (replaces the first version, step 53): zooming into a picture that is still being saved shows the small picture, enlarged (the owner, 2026-12-17:
with a film look, DNG + JPG, the zoomed view first showed the picture without look and date, and the right JPG only
"after a good while"; asked for: 「用小图放大」).

Why: an unsaved shot is drawn by the "unstored" renderer (vtable 0xfd404, unstored_render 0x5bf90): for every zoomed
view it asks the image chips for a rendering of the raw data in memory (bfif_render_preview 0x6ce48, command 0x0c).
That path has no look correction, grain or date. The small picture (320 x 216, made with all of them except grain and
date) is already in the entry's preview buffer (imgstore_fill_unstored_entry 0x5a7f8, entry + 0x1c).

How: playview_render_image 0x4cf8c (the view's erase method; a thunk at 0x4d1c0 also jumps into it) calls
gallery_render at 0x4d022. That call -> uz_render: gallery_render as before, then, if the current gallery entry is
an unsaved one (name "Storing") and the zoom level is above 1, the visible part of the small picture is scaled
(nearest neighbour) over what the image chips drew.
    Z = active zoom object ([gallery + 0x42f58]): picture size W, H at +0x10 / +0x14 (5216 x 3472), level at +0x28
    (1 = whole picture), read in the emulator.
    visible rectangle in picture pixels = pbzoom_compute_rect 0x8d8fc (Z, out, scratch)
    small picture x = x0 * 320 / W + column * (x1 - x0) * 320 / (W * view width), the same for y with 216 and H
As soon as the files are written the entry is a file entry and the JPG is shown as before.

Step 53 (name test "Storing", zoom only) did nothing visible on the camera (the owner, 2026-12-17, JPG only: the
small picture turns into "a big picture without the look", and only after a while into the final one, also in the
full view). So now, when 仿色 is on:
- unstored_render itself returns at once (uz_un at its entry): the raw data are not drawn at all;
- uz_render paints the small picture in the full view too (level 1: the whole picture), and it recognises the
  unsaved picture by its renderer (the render method in the active zoom object's vtable is unstored_render), not by
  the name.
仿色 off: everything as in the stock firmware (sharp zoom into the raw data right after the shot).

UNZOOM_TEST=1 (emulator only, never for the camera): every entry, so that stored pictures can be used to check the
geometry (the emulator cannot shoot).

    python3 tools/unzoom.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
REG = (0xc1b1c, 0xc1c6c)                 # cyg_thread_counted_sleep_timed (tools/deadcode.py: no caller; not used by steps 1-52)
REG2 = (0xc31f8, 0xc3354)                # sched_rotate_queue / schedthread_to (the same)
SITE, RENDER = 0x4d022, 0x5a500           # playview_render_image: CALL gallery_render
GALLERY_PTR, CUR_ENTRY, ENTRY_NAME, ENTRY_PREV, ZOOM = 0xe2f84, 0x8a18, 0x1b0, 0x1c, 0x42f58
CANVAS, ROW_PTR, IS_VISIBLE, UDIV, RECT = 0x25676c, 0x5940c, 0x57800, 0xb4a4c, 0x8d8fc
TW, TH = 320, 216
UNSTORED = 0x5bf90                        # unstored_render: [--SP] = (R7:4, P5:3); LINK 0x6c
LOOK = 0xc0a6c                           # 仿色 setting (tools/filmmenu.py fm_set): 0 = off
TEST = os.environ.get('UNZOOM_TEST') == '1'
DEBUG = TEST and os.environ.get('UNZOOM_DEBUG') == '1'     # prints numbers into the emulator log
STEP_NAME = '第 55 步：开着仿色时，没存完的照片一直显示小图（放大时是放大的小图），不再先显示没调色的大图；存完后照常显示 JPG'


def code(render, stock_entry):
    a = Asm(REG[0]); b = Asm(REG2[0])
    DBG = 0
    if DEBUG:                                                # emulator test builds only: uz_dbg(R0 = number) at the start of REG2
        b.push(4, 3); b.link(0x20); b.st32('FP', -4, 'R1'); b.st32('FP', -8, 'R2'); b.st32('FP', -12, 'R3'); b.st32('FP', -16, 'P0'); b.st32('FP', -20, 'P1')
        b.mov('R2', 'R0'); b.li('R0', 0xf4f20); b.li('R1', 0xf4f3c); b.call(0xbccac)
        b.ld32('R1', 'FP', -4); b.ld32('R2', 'FP', -8); b.ld32('R3', 'FP', -12); b.ld32('P0', 'FP', -16); b.ld32('P1', 'FP', -20)
        b.unlink(); b.pop(4, 3); b.rts()
        DBG = len(b.assemble())

    def dbg(x, val):
        if DEBUG:
            x.st32('FP', -0x30, 'R0'); x.mov('R0', val); x.call(REG2[0]); x.ld32('R0', 'FP', -0x30)
    # in the place of CALL gallery_render in playview_render_image (0x4d022): R0 gallery, R1 view rectangle, R2 canvas,
    # three more arguments on the caller's stack, P5 = view (the caller's register)
    a.label('uz_render')
    a.push(4, 3); a.link(0x48)
    a.mov('R6', 'R0')
    for k in range(3):
        a.ld32('R3', 'FP', 0x30 + 4 * k); a.st32('SP', 0xc + 4 * k, 'R3')
    a.call(render); a.st32('FP', -4, 'R0')
    a.mov('P0', 'R6'); a.li('P1', CUR_ENTRY); a.add('P0', 'P0', 'P1'); a.ld32('P4', 'P0', 0); a.cmp('P4', '==', 0); a.if_cc('uz_out')
    a.ld32('R0', 'P4', ENTRY_PREV); a.cmp('R0', '==', 0); a.if_cc('uz_out'); a.st32('FP', -8, 'R0')
    a.mov('P0', 'R6'); a.li('P1', ZOOM); a.add('P0', 'P0', 'P1'); a.ld32('P3', 'P0', 0); a.cmp('P3', '==', 0); a.if_cc('uz_out')
    if not TEST:                                             # the unsaved-picture renderer (its render method), and a look is on
        a.ld32('P0', 'P3', 0); a.ld32('R0', 'P0', 0x30); a.li('R1', UNSTORED); a.cmp('R0', '==', 'R1'); a.if_cc('uz_out', neg=True)
        a.li('P0', LOOK); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('uz_out')
    a.ld32('R0', 'P3', 0x10); a.cmp('R0', '<=', 0); a.if_cc('uz_out'); a.ld32('R0', 'P3', 0x14); a.cmp('R0', '<=', 0); a.if_cc('uz_out')
    # view size -> FP-0x10 (w), FP-0xc (h)
    a.ld32('R0', 'P5', 0x2c); a.ld32('R1', 'P5', 0x24); a.sub('R0', 'R0', 'R1'); a.st32('FP', -0x10, 'R0')
    a.ld32('R2', 'P5', 0x30); a.ld32('R1', 'P5', 0x28); a.sub('R2', 'R2', 'R1'); a.st32('FP', -0xc, 'R2')
    a.cmp('R0', '<=', 0); a.if_cc('uz_out'); a.cmp('R2', '<=', 0); a.if_cc('uz_out')
    # visible part of the picture, picture pixels: FP-0x20 x0, -0x1c y0, -0x18 x1, -0x14 y1 (FP-0x40: window size, by the method)
    a.li('R0', 0); a.st32('FP', -0x20, 'R0'); a.st32('FP', -0x1c, 'R0')        # level 1: the whole picture
    a.ld32('R0', 'P3', 0x10); a.st32('FP', -0x18, 'R0'); a.ld32('R0', 'P3', 0x14); a.st32('FP', -0x14, 'R0')
    a.ld32('R0', 'P3', 0x28); a.cmp('R0', '<=', 1); a.if_cc('uz_go')
    a.mov('R0', 'P3'); a.mov('R1', 'FP'); a.add7('R1', -0x20); a.mov('R2', 'FP'); a.add7('R2', -0x40); a.call(RECT)
    a.label('uz_go')
    for off in (-0x20, -0x1c, -0x18, -0x14):
        a.ld32('R1', 'FP', off); dbg(a, 'R1')
    a.jump_l(REG2[0] + DBG)
    a.label('uz_out')
    a.ld32('R0', 'FP', -4); a.unlink(); a.pop(4, 3); a.rts()

    # uz_ax: R4 first, R5 last picture pixel of the window, R7 = small-picture size << 8, [FP-0x44] picture size,
    # [FP-0x48] view size -> R0 start, R5 step (16.16 small-picture pixels); no frame of its own
    a.label('uz_ax')
    a._emit(2, lambda pc: [0x0167], '[--SP] = RETS;')
    a.sub('R0', 'R5', 'R4'); a.mul('R0', 'R7'); a.ld32('R1', 'FP', -0x44); a.call(UDIV); a.shl('R0', 8); a.ld32('R1', 'FP', -0x48); a.call(UDIV); a.mov('R5', 'R0')
    a.mov('R0', 'R4'); a.li('R1', 0); a.cmp('R0', '<', 0); a.movcc('R0', 'R1'); a.mul('R0', 'R7'); a.ld32('R1', 'FP', -0x44); a.call(UDIV); a.shl('R0', 8)
    a._emit(2, lambda pc: [0x0127], 'RETS = [SP++];')
    a.rts()
    a.assemble()
    a0, a = a, b
    # for x then y: FP-0x24 / -0x28 = step, FP-0x34 / -0x38 = start, 16.16 small-picture pixels
    for lo, hi, dim, n, view, st, start in ((-0x20, -0x18, 0x10, TW, -0x10, -0x24, -0x34), (-0x1c, -0x14, 0x14, TH, -0xc, -0x28, -0x38)):
        a.ld32('R4', 'FP', lo); a.ld32('R5', 'FP', hi); a.li('R7', n << 8)
        a.ld32('R0', 'P3', dim); a.st32('FP', -0x44, 'R0'); a.ld32('R0', 'FP', view); a.st32('FP', -0x48, 'R0')
        a.call(a0.labels['uz_ax']); a.st32('FP', start, 'R0'); a.st32('FP', st, 'R5')
    a.mov('R0', 'FP'); a.add7('R0', -0x2c); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R6'); a.mov('R1', 'P5'); a.add7('R1', 0x24); a.li('P0', CANVAS); a.ld32('R2', 'P0', 0); a.call(ROW_PTR)
    a.mov('R5', 'R0')                                        # canvas line
    a.ld32('R7', 'FP', -0x38)                                # y position
    a.ld32('R6', 'FP', -0xc)                                 # lines left
    a.label('uz_row')
    a.mov('R0', 'R7'); a.lsr('R0', 16); a.li('R1', TH - 1); a.cmp('R0', '<=', 'R1'); a.movcc('R0', 'R1', neg=True)
    a.li('R1', TW * 3); a.mul('R0', 'R1'); a.ld32('R1', 'FP', -8); a.add('R0', 'R0', 'R1'); a.mov('P4', 'R0')        # preview line
    a.ld32('R4', 'FP', -0x34); a.ld32('R3', 'FP', -0x24)
    a.mov('P3', 'R5'); a.ld32('R2', 'FP', -0x10)
    a.label('uz_px')
    a.mov('R0', 'R4'); a.lsr('R0', 16); a.li('R1', TW - 1); a.cmp('R0', '<=', 'R1'); a.movcc('R0', 'R1', neg=True)
    a.mov('R1', 'R0'); a.shl('R1', 1); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P4')
    a.ldb('R0', 'P0', 0); a.stb('P3', 0, 'R0'); a.ldb('R0', 'P0', 1); a.stb('P3', 2, 'R0'); a.ldb('R0', 'P0', 2); a.stb('P3', 1, 'R0')   # R,G,B -> R,B,G
    a.add7('P3', 3); a.add('R4', 'R4', 'R3'); a.add7('R2', -1); a.cmp('R2', '==', 0); a.if_cc('uz_px', neg=True)
    a.ld32('R0', 'FP', -0x2c); a.add('R5', 'R5', 'R0'); a.ld32('R0', 'FP', -0x28); a.add('R7', 'R7', 'R0')
    a.add7('R6', -1); a.cmp('R6', '==', 0); a.if_far('uz_row', neg=True)
    a.ld32('R0', 'FP', -4); a.unlink(); a.pop(4, 3); a.rts()
    # uz_un: entry of unstored_render (R0-R2 and the stack arguments kept). With a look on, the raw data are not drawn
    # (they have no look, grain or date and would cover the small picture); else the stock function.
    a.label('uz_un')
    a.li('P1', LOOK); a.ld32('R3', 'P1', 0); a.cmp('R3', '==', 0); a.if_cc('un_skip', neg=True)
    a.data(stock_entry); a.jump_l(UNSTORED + 6)
    a.label('un_skip'); a.li('R0', 0); a.rts()
    return a0, b


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    assert call_target(img, SITE) == RENDER and img[SITE - BASE:SITE - BASE + 4] == stock[SITE - BASE:SITE - BASE + 4]
    import jpegencodetest as je
    assert je.fm_set(img) == LOOK
    ent = bytes(img[UNSTORED - BASE:UNSTORED - BASE + 6]); assert ent == stock[UNSTORED - BASE:UNSTORED - BASE + 6] == bytes.fromhex('e30500e81b00')
    for vt in (0xfd404, 0xff584): assert struct.unpack_from('<I', img, vt + 0x30 - BASE)[0] == UNSTORED
    a, b = code(RENDER, ent)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    n = 0
    for (lo, hi), x_ in ((REG, a), (REG2, b)):
        c = x_.assemble(); n += x_.verify(); assert lo + len(c) <= hi, (hex(lo), len(c), hi - lo)
        assert all(q <= lo or p >= hi for p, q in spans) and img[lo - BASE:lo - BASE + len(c)] == stock[lo - BASE:lo - BASE + len(c)]
        for p, q in spans:
            for x in range(p, q - 3, 2):
                assert not (struct.unpack_from('<H', img, x - BASE)[0] >> 8 in (0xe2, 0xe3) and lo <= call_target(img, x) < hi), hex(x)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': stock[lo - BASE:lo - BASE + len(c)].hex(), 'new': c.hex(),
                             'note': f'第 55 步：uz_erase（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）' + ('【测试版：所有照片】' if TEST else '')})
        print(hex(lo), len(c), 'of', hi - lo)
    t = Asm(SITE); t.call(a.labels['uz_render']); nb = t.assemble(); t.verify()
    m['patches'].append({'file': 'BF547', 'addr': hex(SITE), 'orig': stock[SITE - BASE:SITE - BASE + 4].hex(), 'new': nb.hex(), 'note': '第 55 步：回放画面渲染后，未存照片放大时贴放大的小图'})
    t = Asm(UNSTORED); t.jump_l(b.labels['uz_un']); nb = t.assemble(); t.verify(); nb += bytes(2)
    m['patches'].append({'file': 'BF547', 'addr': hex(UNSTORED), 'orig': ent.hex(), 'new': nb.hex(), 'note': '第 55 步：开着仿色时，未存照片不再用原始数据画（uz_un）'})
    m['name'] += '；' + STEP_NAME + ('（模拟器测试版，不能上机）' if TEST else '')
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(n, 'instructions verified', 'TEST' if TEST else '')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
