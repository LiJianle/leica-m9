#!/usr/bin/env python3
"""Step 19: 回放快速预览 (fast playback preview), on top of step 18 (mods/m9-plus/mod-menu18.json).

Stock: stepping to a DNG in playback shows nothing until the whole raw strip (about 18 MB) is read
from the card and rendered, about 2-3 s. Every M9 DNG has a small RGB preview in IFD0 (320 x 216,
8 bit, uncompressed, about 207 KB). With the switch on, the camera reads that preview first and puts
it on the screen. Then the stock load runs unchanged, and the stock picture replaces the preview
when it is ready.

BF547 1.216, where (each hook is one CALL or one word; put the stock bytes back = stock):
- Playback load job (pbjob_run 0x8e724, job thread "fileLoader"): 0x8e890..0x8e897
  `[SP+0xc] = R4; R0 = P1; P2 = [P2+0x14]; CALL (P2)` (the source's load method) -> `CALL fp_job; NOP; NOP`.
  fp_job: if the method is the DNG load (dngprev_src_load 0x602d0) and the switch is on, fp_thumb(path);
  then the stock call with the same registers and stack argument; when it returns (loaded, failed or
  cancelled) the preview is switched off (fp_state = 0). Its result goes back to the job as before.
- fp_thumb (job thread): fp_state = 0; buffer (malloc 207360 bytes once, kept); path -> fp_tag;
  fopen, read the first 4 KB, check: "II*", IFD0 even and inside, 0x100 = 320, 0x101 = 216,
  0x102 = 8,8,8, 0x103 = 1, 0x106 = 2, 0x115 = 3, 0x11c = 1 if present, one strip (0x111 / 0x117 count 1)
  of exactly 207360 bytes. fseek, read 207360 bytes, fclose, change R,G,B to the screen's R,B,G,
  fp_state = 1, post UI event 0x18 (repaint, the same event the blink timer posts). Anything else:
  fp_state stays 0 = stock.
- Playback image view erase method (vtable 0xfcad4 + 0x14 = slot 0xfcae8, stock 0x4cf8c, UI thread)
  -> fp_erase: the stock method first (it renders the gallery image), then, if the switch is on,
  fp_state = 1, the view is the normal full view (+0x50 = 0, +0x51 != 0, visible, +0x4f = 0, +0x48 = 0),
  the gallery's current entry ([[0xe2f84] + 0x8a18] + 0x1b0) is the same path as fp_tag and the view
  rectangle is 320 wide and 214..216 high: copy the preview into the canvas rows (centre rows) and set
  the view's "image shown" flags (+0x4d = 1, +0x4e = 0) so the "cannot show" text is not drawn on it.
  The overlays (INFO bar, histogram, ...) are children and are drawn after it as before.
- MENU: 「回放快速预览」 关闭 / 开启 at the bottom (item 0x10f6), remembered (persist bit 5, stored as
  "off" so a record written by step 18 or earlier, bit 5 = 0, means 开启 = the default).

Free space (tools/deadcode.py SPARE, after what the earlier steps use; 0xd2b80-0xd3300 is reserved for
tools/pixguide.py and not used): load code + variables behind step 14's region B (up to 0xd1a00),
fp_erase behind step 14's region A (up to 0x4aa00).
MENU row, switch and get/disp in the m9-plus gap (hotpatch module, behind step 14).

    python3 tools/fastplay.py mods/m9-plus/mod-menu18.json mods/m9-plus/mod-menu19.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import infopatch
import pixdetect
import pixfix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------- firmware addresses (BF547 1.216)
FS_FOPEN, FS_READ, FS_FSEEK, FS_FCLOSE = 0xa7c8c, 0xa81cc, 0xa7710, 0xa7a0c
MALLOC, MEMCPY = 0xc5540, 0xbf61c
S_RB = 0xf4f6c                       # "rb"
UI_POST_EVENT, EV_REPAINT = 0x5326c, 0x18
DNG_LOAD = 0x602d0                   # dngprev_src_load (vtable +0x14 of the DNG preview source)
JOB_SITE = 0x8e890                   # pbjob_run: [SP+0xc] = R4; R0 = P1; P2 = [P2+0x14]; CALL (P2)
VT_VIEW = 0xfcad4                    # playback image view
SLOT_ERASE, STOCK_ERASE = VT_VIEW + 0x14, 0x4cf8c
IS_VISIBLE = 0x57800
GALLERY_PTR, CUR_ENTRY, ENTRY_PATH = 0xe2f84, 0x8a18, 0x1b0
CANVAS = 0x25676c
ROW_PTR = 0x5940c                    # gallery_canvas_row_ptr(gallery, rect, canvas, [SP+0xc] = &stride bytes)

THREAD_DELAY = 0xc0030              # cyg_thread_delay (ticks), only in emulator test builds
TEST_DELAY = int(os.environ.get('FASTPLAY_TEST_DELAY', '0'))   # test builds only: wait before the stock load

TW, TH = 320, 216
TSIZE = TW * TH * 3                  # 207360
HDR = 0x1000

REGION_LOAD = (0xd16d0, 0xd1a00)   # fp_job, fp_thumb, variables (behind step 14's region B)
REGION_SHOW = (0x4a754, 0x4aa00)   # fp_erase (behind step 14's region A)
RESERVED = [(0xd2b80, 0xd3300)]      # tools/pixguide.py (main session)

ID_FAST = 0x10f6
MENU_LABEL = '回放快速预览'
STEP_NAME = '第 19 步：回放快速预览（先显示 DNG 里的小预览图，原厂完整图好了再替换；默认开启，关机后保持）'

# fp_vars layout
V_STATE, V_BUF, V_TAG, TAGLEN = 0, 4, 8, 64


# ================================================================ region code
def emit_load(a, L, A):
    """L: labels of the m9-plus gap (fastoff_on), A: labels of step 14's region A (find_tag, entry_val)"""
    OFF = L['fastoff_on']

    # ---- fp_job: CALL at 0x8e890. In: P1 = source, P2 = its vtable, R1 = path, R2 = destination,
    # R4 = the stack argument (size pointer). Out: R0 = result of the source's load method.
    a.label('fp_job')
    a.st32('SP', 0xc, 'R4')                  # the displaced store (caller's outgoing argument slot)
    a.link(0x18)
    a.st32('FP', -4, 'R1'); a.st32('FP', -8, 'R2'); a.st32('FP', -12, 'P1')
    a.ld32('R0', 'P2', 0x14); a.li('R3', DNG_LOAD); a.cmp('R0', '==', 'R3'); a.if_cc('fj_stock', neg=True)
    a.li('P0', OFF); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('fj_stock', neg=True)
    a.mov('R0', 'R1'); a.call('fp_thumb')
    if TEST_DELAY:                           # emulator test builds only (never flashed): keep the preview up
        a.li('R0', TEST_DELAY); a.li('R1', 0); a.call(THREAD_DELAY)   # 64-bit tick count
    a.label('fj_stock')
    a.ld32('R1', 'FP', -4); a.ld32('R2', 'FP', -8); a.ld32('P1', 'FP', -12)
    a.st32('SP', 0xc, 'R4')                  # stack argument of the load method
    a.mov('R0', 'P1'); a.ld32('P2', 'P1', 0); a.ld32('P2', 'P2', 0x14); a.call_p('P2')
    a.la('P0', 'fp_vars'); a.li('R1', 0); a.st32('P0', V_STATE, 'R1')
    a.unlink(); a.rts()

    # ---- fp_thumb: R0 = path. Reads the IFD0 preview into the buffer; fp_state = 1 when it is good.
    a.label('fp_thumb')
    a.push(4, 3); a.link(0x10)
    a.mov('P3', 'R0')
    a.la('P5', 'fp_vars')
    a.li('R0', 0); a.st32('P5', V_STATE, 'R0')
    a.ld32('R0', 'P5', V_BUF); a.cmp('R0', '==', 0); a.if_cc('ft_have', neg=True)
    a.li('R0', TSIZE); a.call(MALLOC); a.st32('P5', V_BUF, 'R0')
    a.cmp('R0', '==', 0); a.if_cc('ft_ret')
    a.label('ft_have')
    a.mov('P0', 'P3'); a.mov('P1', 'P5'); a.add7('P1', V_TAG); a.li('R1', TAGLEN - 1)
    a.label('ft_cp')                         # path -> fp_tag (at most 63 characters)
    a.ldb('R0', 'P0', 0); a.stb('P1', 0, 'R0'); a.cmp('R0', '==', 0); a.if_cc('ft_open')
    a.add7('P0', 1); a.add7('P1', 1); a.add7('R1', -1); a.cmp('R1', '==', 0); a.if_cc('ft_cp', neg=True)
    a.jump_l('ft_ret')
    a.label('ft_open')
    a.mov('R0', 'P3'); a.li('R1', S_RB); a.call(FS_FOPEN)
    a.mov('R7', 'R0'); a.cmp('R0', '==', 0); a.if_cc('ft_ret')
    a.ld32('P4', 'P5', V_BUF)
    a.mov('R0', 'R7'); a.mov('R1', 'P4'); a.li('R2', HDR); a.call(FS_READ)
    a.li('R1', HDR); a.cmp('R0', '==', 'R1'); a.if_cc('ft_close', neg=True)
    a.ld32('R0', 'P4', 0); a.li('R1', 0x002a4949); a.cmp('R0', '==', 'R1'); a.if_cc('ft_close', neg=True)
    a.ldw('R6', 'P4', 4); a.ldw('R0', 'P4', 6); a.cmp('R0', '==', 0); a.if_cc('ft_close', neg=True)
    a.btst('R6', 0); a.if_cc('ft_close')     # IFD0 offset < 64 K and even (find_tag reads 16-bit words)

    a.la('P3', 'fp_tags')                    # every IFD0 entry in the table: count and value must match
    a.label('ft_tl')
    a.ld32('R1', 'P3', 0); a.cmp('R1', '==', 0); a.if_cc('ft_tdone')
    a.mov('R0', 'R6'); a.call(A['find_tag'])
    a.cmp('P0', '==', 0); a.if_cc('ft_close')
    a.call(A['entry_val'])
    a.ld32('R3', 'P3', 4); a.cmp('R1', '==', 'R3'); a.if_cc('ft_close', neg=True)
    a.ld32('R3', 'P3', 8); a.cmp('R0', '==', 'R3'); a.if_cc('ft_close', neg=True)
    a.add7('P3', 12); a.jump_s('ft_tl')
    a.label('ft_tdone')
    a.mov('R0', 'R6'); a.li('R1', 0x11c); a.call(A['find_tag'])      # PlanarConfiguration: 1 if present
    a.cmp('P0', '==', 0); a.if_cc('ft_bps')
    a.call(A['entry_val']); a.cmp('R0', '==', 1); a.if_cc('ft_close', neg=True)
    a.label('ft_bps')
    a.mov('R0', 'R6'); a.li('R1', 0x102); a.call(A['find_tag'])      # BitsPerSample 8, 8, 8
    a.cmp('P0', '==', 0); a.if_cc('ft_close')
    a.call(A['entry_val']); a.cmp('R1', '==', 3); a.if_cc('ft_close', neg=True)
    a.btst('R0', 0); a.if_cc('ft_close')
    a.li('R1', HDR - 6); a.cmp('R1', '<', 'R0'); a.if_cc('ft_close')
    a.mov('P0', 'R0'); a.add('P0', 'P0', 'P4')
    for k in (0, 2, 4):
        a.ldw('R0', 'P0', k); a.li('R1', 8); a.cmp('R0', '==', 'R1'); a.if_cc('ft_close', neg=True)
    a.mov('R0', 'R6'); a.li('R1', 0x111); a.call(A['find_tag'])      # StripOffsets, one strip
    a.cmp('P0', '==', 0); a.if_cc('ft_close')
    a.call(A['entry_val']); a.cmp('R1', '==', 1); a.if_cc('ft_close', neg=True)
    a.mov('R1', 'R0'); a.mov('R0', 'R7'); a.li('R2', 0); a.call(FS_FSEEK)
    a.cmp('R0', '==', 0); a.if_cc('ft_close', neg=True)
    a.mov('R0', 'R7'); a.mov('R1', 'P4'); a.li('R2', TSIZE); a.call(FS_READ)
    a.li('R1', TSIZE); a.cmp('R0', '==', 'R1'); a.if_cc('ft_close', neg=True)
    a.mov('R0', 'R7'); a.call(FS_FCLOSE)
    # R,G,B -> R,B,G (the canvas / LCD byte order)
    a.mov('P0', 'P4'); a.li('P1', TW * TH)
    a.label('ft_swap')
    a.ldb('R0', 'P0', 1); a.ldb('R1', 'P0', 2); a.stb('P0', 1, 'R1'); a.stb('P0', 2, 'R0')
    a.add7('P0', 3); a.add7('P1', -1); a.cmp('P1', '==', 0); a.if_cc('ft_swap', neg=True)
    a.li('R0', 1); a.st32('P5', V_STATE, 'R0')
    a.li('R0', EV_REPAINT); a.li('R1', 0); a.li('R2', 0); a.call(UI_POST_EVENT)
    a.jump_s('ft_ret')
    a.label('ft_close')
    a.mov('R0', 'R7'); a.call(FS_FCLOSE)
    a.label('ft_ret')
    a.unlink(); a.pop(4, 3); a.rts()

    a.align(4)
    a.label('fp_vars')
    a.data(bytes(V_TAG + TAGLEN))
    a.label('fp_tags')                       # IFD0 tag, count, value
    for t, v in ((0x100, TW), (0x101, TH), (0x103, 1), (0x106, 2), (0x115, 3), (0x117, TSIZE)):
        a.data(struct.pack('<3I', t, 1, v))
    a.data(struct.pack('<I', 0))


def emit_show(a, L, D):
    """L: labels of the m9-plus gap, D: labels of the load code (fp_vars)"""
    OFF = L['fastoff_on']

    # ---- fp_erase: playback image view erase method (slot 0xfcae8). R0 = view.
    a.label('fp_erase')
    a.push(5, 3); a.link(0x18)
    a.mov('P5', 'R0')
    a.call(STOCK_ERASE)
    a.st32('FP', -8, 'R0')
    a.li('P0', OFF); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('fe_out', neg=True)
    a.li('P4', D['fp_vars']); a.ld32('R0', 'P4', V_STATE); a.cmp('R0', '==', 1); a.if_cc('fe_out', neg=True)
    a.ldb('R0', 'P5', 0x50); a.cmp('R0', '==', 0); a.if_cc('fe_out', neg=True)
    a.ldb('R0', 'P5', 0x51); a.cmp('R0', '==', 0); a.if_cc('fe_out')
    a.ldb('R0', 'P5', 0x4f); a.cmp('R0', '==', 0); a.if_cc('fe_out', neg=True)
    a.ld32('R0', 'P5', 0x48); a.cmp('R0', '==', 0); a.if_cc('fe_out', neg=True)
    a.mov('R0', 'P5'); a.call(IS_VISIBLE); a.cmp('R0', '==', 0); a.if_cc('fe_out')
    a.li('P0', GALLERY_PTR); a.ld32('R6', 'P0', 0); a.cmp('R6', '==', 0); a.if_cc('fe_out')
    a.mov('P0', 'R6'); a.ld32('P1', 'P0', CUR_ENTRY); a.cmp('P1', '==', 0); a.if_cc('fe_out')
    a.li('P2', ENTRY_PATH); a.add('P0', 'P1', 'P2')
    a.mov('P2', 'P4'); a.add7('P2', V_TAG); a.li('R2', TAGLEN)
    a.label('fe_cmp')                        # current entry's path == fp_tag ?
    a.ldb('R0', 'P0', 0); a.ldb('R1', 'P2', 0); a.cmp('R0', '==', 'R1'); a.if_cc('fe_out', neg=True)
    a.cmp('R0', '==', 0); a.if_cc('fe_same')
    a.add7('P0', 1); a.add7('P2', 1); a.add7('R2', -1); a.cmp('R2', '==', 0); a.if_cc('fe_cmp', neg=True)
    a.jump_l('fe_out')
    a.label('fe_same')
    a.mov('P3', 'P5'); a.add7('P3', 0x24)    # view rectangle {x0, y0, x1, y1}
    a.ld32('R0', 'P3', 8); a.ld32('R1', 'P3', 0); a.sub('R0', 'R0', 'R1')
    a.li('R1', TW); a.cmp('R0', '==', 'R1'); a.if_cc('fe_out', neg=True)
    a.ld32('R7', 'P3', 12); a.ld32('R1', 'P3', 4); a.sub('R7', 'R7', 'R1')
    a.li('R1', TH - 2); a.cmp('R7', '<', 'R1'); a.if_cc('fe_out')
    a.li('R1', TH); a.cmp('R1', '<', 'R7'); a.if_cc('fe_out')
    a.mov('R0', 'FP'); a.add7('R0', -4); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R6'); a.mov('R1', 'P3'); a.li('P0', CANVAS); a.ld32('R2', 'P0', 0); a.call(ROW_PTR)
    a.mov('R5', 'R0')
    a.li('R0', TH); a.sub('R0', 'R0', 'R7'); a.lsr('R0', 1); a.li('R1', TW * 3); a.mul('R0', 'R1')
    a.ld32('R1', 'P4', V_BUF); a.add('R6', 'R0', 'R1')
    a.label('fe_row')
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.li('R2', TW * 3); a.call(MEMCPY)
    a.ld32('R0', 'FP', -4); a.add('R5', 'R5', 'R0')
    a.li('R0', TW * 3); a.add('R6', 'R6', 'R0')
    a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('fe_row', neg=True)
    a.li('R0', 1); a.stb('P5', 0x4d, 'R0'); a.li('R0', 0); a.stb('P5', 0x4e, 'R0')
    a.label('fe_out')
    a.ld32('R0', 'FP', -8)
    a.unlink(); a.pop(5, 3); a.rts()


# ================================================================ module for hotpatch.patches (wraps step 14)
_L0 = {}
_FP = {}


def _persist():
    persist = pixdetect._persist()           # appends 'pix' (bit 4)
    if 'fastoff' not in persist.NAMES:
        persist.NAMES.append('fastoff')      # bit 5, 1 = 关闭
    assert persist.NAMES.index('fastoff') == 5
    return persist


def items(a):
    return pixdetect.items(a) + [lambda: struct.pack('<8I', a.labels['fast_label'], ID_FAST, 0, 6, 0,
                                                     _L0['opts_onoff'], 0, 0)]


def chain(L):
    return L['get19'], L['disp19']


def emit(a, L0, L6):
    _L0.update(L0)
    _persist()
    pixdetect.emit(a, L0, L6)
    a.align(4)
    a.label('get19')                         # R0 obj, R1 id, R2 -> u32 out
    a.li('R3', ID_FAST); a.cmp('R1', '==', 'R3'); a.if_far('get13', neg=True)
    a.la('P0', 'fastoff_on'); a.ld32('R3', 'P0', 0); a.li('R0', 1); a.sub('R3', 'R0', 'R3')
    a.mov('P0', 'R2'); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()
    a.label('disp19')                        # R0 obj, R1 id, R2 value (0 关闭, 1 开启)
    a.li('R3', ID_FAST); a.cmp('R1', '==', 'R3'); a.if_far('disp13', neg=True)
    a.la('P0', 'fastoff_on')
    a.cmp('R2', '==', 0); a.li('R3', 1); a.if_cc('d19_store')
    a.li('R3', 0)
    a.label('d19_store')
    a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()
    a.align(4)
    a.label('fastoff_on'); a.data(struct.pack('<I', 0))     # 0 = 开启 (default)
    a.label('fast_label'); a.data(MENU_LABEL.encode() + b'\0')


def regions():
    """first free bytes behind step 14's regions B and A (pixdetect), word aligned"""
    out = []
    for k, (lo, hi), mine in (('B', pixdetect.REGION_B, REGION_LOAD), ('A', pixdetect.REGION_A, REGION_SHOW)):
        at = lo + len(pixdetect._REG[k].assemble()); at += (-at) % 4
        assert hi == mine[1] and mine[0] <= at, (k, hex(at))
        out.append((at, hi))
    return out


def _place(img, lo, hi, emit_fn, what):
    a = Asm(lo); emit_fn(a)
    code = a.assemble(); n = a.verify()
    end = lo + len(code)
    assert end <= hi, f'{what}: {len(code)} bytes > {hi - lo}'
    for r0, r1 in RESERVED:
        assert end <= r0 or lo >= r1, f'{what} in a reserved range'
    p = {"file": "BF547", "addr": hex(lo), "orig": img[lo - 0x20000:end - 0x20000].hex(), "new": code.hex(),
         "note": f"回放快速预览：{what}（{len(code)} 字节，放在没人调用的原厂代码 {lo:#x}–{hi:#x}，tools/deadcode.py）"}
    return a, p, n, (lo, end)


def finish(img, L, out):
    out = pixdetect.finish(img, L, out)
    (l0, h0), (l1, h1) = regions()
    a, p0, n0, r0 = _place(img, l0, h0, lambda a: emit_load(a, L, pixdetect._REG['A'].labels), '读 DNG 小预览图')
    b, p1, n1, r1 = _place(img, l1, h1, lambda b: emit_show(b, L, a.labels), '把小预览图贴到回放画面')
    _FP.update(labels={**a.labels, **b.labels}, n=n0 + n1, ranges=[r0, r1])
    out += [p0, p1]
    stock = bytes.fromhex('f4b0413052ad6200')   # [SP+0xc] = R4; R0 = P1; P2 = [P2+0x14]; CALL (P2) (16-bit forms)
    assert img[JOB_SITE - 0x20000:JOB_SITE - 0x20000 + 8] == stock
    c = Asm(JOB_SITE); c.call(a.labels['fp_job']); c.nop(); c.nop(); site = c.assemble(); c.verify()
    out.append({"file": "BF547", "addr": hex(JOB_SITE), "orig": stock.hex(), "new": site.hex(),
                "note": '回放读图（pbjob_run 调读图方法）：DNG 先读小预览图并显示，再照原样读完整图（改回原字节即原厂）'})
    cur = struct.unpack_from('<I', img, SLOT_ERASE - 0x20000)[0]
    assert cur == STOCK_ERASE
    out.append({"file": "BF547", "addr": hex(SLOT_ERASE), "orig": struct.pack('<I', cur).hex(),
                "new": struct.pack('<I', b.labels['fp_erase']).hex(),
                "note": f"回放图像擦除方法槽 → 新代码：原厂画完后，完整图还没好时贴小预览图（改回 {STOCK_ERASE:#x} 即原厂）"})
    return out


def check_glyphs(fw_dir):
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    missing = sorted({ch for ch in MENU_LABEL if not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'


# ================================================================ build
def _chain_patches(img, fw_dir, module):
    import hotpatch
    asms, rout = pixdetect.build_regions(img)
    pixdetect._REG.clear(); pixdetect._REG.update(asms); pixdetect._REG['out'] = rout
    a, org, out, n = hotpatch.patches(img, fw_dir, module)
    out += pixfix.bf561_patches(fw_dir)
    return a, org, out, n


def _with_pinfo(base, patches, fw_dir, tmp):
    import pinfopatch
    m = dict(base); m['patches'] = patches
    json.dump(m, open(tmp, 'w'), ensure_ascii=False, indent=1)
    pinfopatch.apply_to_mod(tmp, tmp, fw_dir)
    return json.load(open(tmp))['patches']


def _ranges(patches):
    r = []
    for p in patches:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); r.append((a0, a0 + len(p['new']) // 2, p['note'][:40]))
    r.sort()
    for (a0, a1, n0), (b0, b1, n1) in zip(r, r[1:]):
        assert a1 <= b0, f'overlap {a0:#x}-{a1:#x} ({n0}) / {b0:#x}-{b1:#x} ({n1})'
    return r


def _relocated(p18, p19, L18, L19):
    """the same instruction / word with its gap target moved from an L18 label to the same L19 label"""
    rev = {v: k for k, v in L18.items()}
    o, n = bytes.fromhex(p18['new']), bytes.fromhex(p19['new'])
    if len(o) != len(n):
        return False
    at = int(p18['addr'], 16)
    if len(o) == 4 and at >= 0xf0000:                        # method-table word
        t = struct.unpack('<I', o)[0]
        return t in rev and struct.unpack('<I', n)[0] == L19[rev[t]]
    w = struct.unpack_from('<2H', o)
    if (w[0] >> 8) in (0xe2, 0xe3):                          # CALL / JUMP.L (+ NOP)
        off = ((w[0] & 0xff) << 16 | w[1]); off -= (1 << 24) if off & 0x800000 else 0
        t = at + 2 * off
        if t not in rev:
            return False
        c = Asm(at)
        name = {'get13': 'get19', 'disp13': 'disp19'}.get(rev[t], rev[t])     # new head of the MENU chain
        (c.call if w[0] >> 8 == 0xe3 else c.jump_l)(L19[name])
        rest = o[4:]
        return c.assemble() + rest == n
    if (w[0] & 0xffc0) in (0xe100, 0xe140):                  # .L / .H of the menu table address
        L, H = L18['menu7'], L19['menu7']
        if (w[0] & 0xffc0) == 0xe100:
            return w[1] == L & 0xffff and struct.unpack_from('<H', n, 2)[0] == H & 0xffff
        return w[1] == L >> 16 and struct.unpack_from('<H', n, 2)[0] == H >> 16
    return False


def build_mod(base_mod, out_mod, fw_dir):
    import hotpatch, wbshift, nrmod, persist
    img = open(os.path.join(fw_dir, 'BF547'), 'rb').read()
    hotpatch.check_glyphs(fw_dir); wbshift.check_glyphs(fw_dir); nrmod.check_glyphs(fw_dir)
    pixfix.check_glyphs(fw_dir); pixdetect.check_glyphs(fw_dir); check_glyphs(fw_dir)
    base = json.load(open(base_mod))
    tmp = out_mod + '.tmp'

    # 1. the step-18 chain again (proves the pipeline reproduces the base mod byte for byte)
    assert 'fastoff' not in persist.NAMES
    a18, _, out18, _ = _chain_patches(img, fw_dir, pixdetect)
    p18 = _with_pinfo(base, out18, fw_dir, tmp)
    key = lambda ps: [(p['file'], p.get('addr', p.get('offset')), p['orig'], p['new']) for p in ps]
    assert key(p18) == key(base['patches']), 'tools no longer rebuild the base mod exactly'
    L18 = dict(a18.labels)

    # 2. step 19
    a19, org, out19, n = _chain_patches(img, fw_dir, sys.modules[__name__])
    p19 = _with_pinfo(base, out19, fw_dir, tmp)
    os.remove(tmp)
    L19 = a19.labels
    print(f'{n} gap instructions + {_FP["n"]} step-19 instructions verified with objdump; '
          f'gap code {org:#x}..{org + len(a19.code):#x}, {infopatch.GAP_END - org - len(a19.code)} bytes of the gap left; '
          'step-19 code ' + ', '.join(f'{lo:#x}..{hi:#x} ({hi - lo} bytes)' for lo, hi in _FP['ranges']))

    # 3. compare with the base: same sites, same stock bytes; changed only by the gap growing
    where = lambda p: (p['file'], p.get('addr', p.get('offset')))
    by18 = {where(p): p for p in base['patches']}
    by19 = {where(p): p for p in p19}
    assert set(by18) <= set(by19)
    new = [k for k in by19 if k not in by18]
    gap = ('BF547', hex(org))
    moved = []
    for k, p in by18.items():
        q = by19[k]
        if k == gap:
            assert set(q['orig']) == {'0'} and len(q['new']) > len(p['new'])
            continue
        assert p['orig'] == q['orig'], k
        if p['new'] == q['new']:
            continue
        assert _relocated(p, q, L18, L19), f'{k} changed for another reason'
        moved.append(k[1])
    print(f'  same as step 18: {len(by18) - len(moved) - 1} patches; gap code rebuilt (+1 menu row, +switch); '
          f'{len(moved)} hooks only follow the moved gap labels')
    print('  new:', ', '.join(f'{k[1]} ({len(by19[k]["new"]) // 2} bytes)' for k in new))
    _ranges(p19)
    for k in new:
        a0 = int(k[1], 16); a1 = a0 + len(by19[k]['new']) // 2
        for r0, r1 in RESERVED:
            assert a1 <= r0 or a0 >= r1
    L = _FP['labels']
    for k in ('fp_job', 'fp_thumb', 'fp_erase', 'fp_vars'):
        print(f'  {k:9s} {L[k]:#x}')
    for k in ('get19', 'disp19', 'fastoff_on', 'fast_label'):
        print(f'  {k:9s} {L19[k]:#x}')

    m = dict(base)
    m['name'] = base['name'] + '；' + STEP_NAME + (f'；仅模拟器测试：读完小图后等 {TEST_DELAY} 个节拍' if TEST_DELAY else '')
    m['patches'] = p19
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod, len(p19), 'patches')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build_mod(sys.argv[1], sys.argv[2], os.path.join(ROOT, 'work', 'unpacked'))
