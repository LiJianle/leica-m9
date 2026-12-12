#!/usr/bin/env python3
"""Step 14: in-camera pixel mapping (「像素映射」 → 「检测坏点」), on top of step 13 (tools/pixfix.py).

The camera finds its own defects from 3 flat DNGs on the card and keeps the list in a file on the card
(\\PIXMAP.BIN). Nothing is written to the camera itself: the factory defect list and every calibration
stay untouched; the firmware ships an EMPTY user list (LUTS/PROCESS/GAINMAP, n = 0).

MENU 「像素映射」 options:  关闭 | 开启[ N点] | 检测坏点 | 清除坏点表
- 关闭 / 开启: the per-photo switch of step 13 (remembered, persist bit 4).
- 检测坏点: reads the 3 newest DNGs of the newest DCIM folder; a pixel that differs from ALL 8 nearest
  same-colour neighbours by more than 24 + v/4 (v = that neighbour, linear 14-bit, black subtracted;
  neighbours below 90 % of white; for dark points neighbours > 200) is a candidate - the rule of
  tools/pixmap.py. Candidates in >= 2 of the 3 frames are defects. They are merged with the current list
  (union, max 4096), written to \\PIXMAP.BIN and used at once; the switch turns on. The option text then
  shows the result (完成:新增N点 / 失败:...) until the menu is opened again. The screen does not redraw while it works (a few seconds).
- 清除坏点表: deletes \\PIXMAP.BIN and empties the list.

Where the list goes (BF547, all hooks are one CALL each):
- The BF547 keeps the PROCESS archive in RAM at 0x5abe80 (procload thread) and sends it to both BF561s
  from there (cmd 7) every time they boot. 0x73a1a `CALL bfif_queue_archive` (PROCESS) -> ut_queue_hook:
  copy the list into the archive's GAINMAP entry, then the stock call. So every transfer carries it.
- If the BF561s are already up (bfif event flag bits 0|1 set) the list is also written straight into
  their SDRAM copy (0x0b800000 + GAINMAP offset) with the stock debug command 2 (SPI_AccessMem, 32-bit
  write; the BF561 runs with caches off): n = 0 first, then the points, then magic and n.
- Card mount: 0x38a76 `CALL usb_notify_card_change` in card_mount -> ut_mount_hook: the stock call, then
  read \\PIXMAP.BIN (validated: magic, n <= 4096, exact size, every point inside the sensor), apply as above.
  No file = empty list.
- The BF561 side (pix_wrap, step 13) is unchanged: it fixes the points only when the switch is on.

DNG reading: TIFF little endian, IFD0 -> SubIFD 0x14a: 5216 x 3472, 1 strip, no compression, 8 bit with a
256-entry linearisation table or 16 bit; BlackLevel / WhiteLevel single values. Sensor = DNG + (26, 22).

    python3 tools/pixdetect.py ref DNG1 DNG2 DNG3 [OLD.BIN]   reference result (Python, same integer rule)
    python3 tools/pixdetect.py card OUT.BIN                  PIXMAP.BIN with the library list (27 points)
    python3 tools/pixdetect.py mod BASE.json OUT.json        build step 14
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import pixfix
from pixfix import MAGIC, MAX_POINTS, DNG_TO_SENSOR, ID_PIX, FLAG_ON

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# ---------------------------------------------------------------- firmware addresses (BF547 1.216)
FS_FOPEN, FS_READ, FS_WRITE, FS_FSEEK, FS_FCLOSE, FS_REMOVE = 0xa7c8c, 0xa81cc, 0xa96c8, 0xa7710, 0xa7a0c, 0xa7cf8
FS_FINDFIRST, FS_FINDNEXT, FS_FINDCLOSE = 0xa6014, 0xa5f14, 0xa5e8c
MALLOC, FREE = 0xc5540, 0xc558c
BFIF_CMD02, BFIF_PTR, BFIF_FLAG = 0x6c398, 0xe2f94, 0x4458
USB_NOTIFY, QUEUE_ARCHIVE = 0x7d9dc, 0x6c004
MOUNT_SITE, QUEUE_SITE = 0x38a76, 0x73a1a
PROC_RAM, BF561_PROC = 0x5abe80, 0x0b800000
DIR_GAIN = 0x2c                       # PWAD directory entry 2 {off, size, name[8]}
STR_OFF = 0xf45cc

# spare BF547 code (tools/deadcode.py SPARE, --check)
REGION_A = (0x49bec, 0x4aa00)        # detection core
REGION_B = (0xd103c, 0xd1a00)        # list handling, file search, menu
REGION_C = (0xd299c, 0xd3300)        # strings, option list, label buffers

W_DNG, H_DNG = 5216, 3472
SENSOR_W, SENSOR_H = 5268, 3516
CAP = 8192                            # candidates per frame (more = not flat)
PIXMAP = '\\PIXMAP.BIN'

ERR_READ, ERR_FMT, ERR_FLAT, ERR_MEM, ERR_NODNG, ERR_WRITE = -1, -2, -3, -4, -5, -6

# ---------------------------------------------------------------- work context (malloc'd)
F_FILE, F_W, F_H, F_BPS, F_BLACK, F_WHITE, F_CLIP, F_STRIP = 0x00, 0x04, 0x08, 0x0c, 0x10, 0x14, 0x18, 0x1c
F_ROWB, F_Y, F_RI, F_LP, F_LEND, F_LBASE, F_CNT, F_SUB = 0x20, 0x24, 0x28, 0x2c, 0x30, 0x34, 0x38, 0x44
F_KEYS, F_NAMES, F_FOLDER, F_DIRPATH, F_PATH, F_FD, F_NAMEB = 0x50, 0x80, 0xc0, 0xd0, 0x100, 0x140, 0x200
F_LUT, HDR, RAW = 0x400, 0x1000, 0x2000
ROWSZ = 0x2900
RING = 0x4900
LISTSZ = 0x8010
LISTS = RING + 5 * ROWSZ             # 0x11600
VOTE = LISTS + 3 * LISTSZ            # 0x29630
RES = VOTE + 0x4010
CTX_SIZE = RES + 0x4010 + 0x10
UT_SIZE = 8 + 4 * (MAX_POINTS + 1) + 4

# ---------------------------------------------------------------- texts (UTF-8)
T = {
    't_on': '开启', 't_pts': '点', 't_done': '完成:新增', 't_det': '检测坏点', 't_clr': '清除坏点表',
    't_cleared': '已清除', ERR_READ: '失败:读取错误', ERR_FMT: '失败:格式不对', ERR_FLAT: '失败:画面不平',
    ERR_MEM: '失败:内存不足', ERR_NODNG: '失败:无3张DNG', ERR_WRITE: '失败:写卡错误',
}


def glyph_text():
    return ''.join(T.values())


# ================================================================ small helpers
def addc(a, d, v, tmp):
    """d += v (any constant), tmp = same register group scratch"""
    if -64 <= v < 64:
        a.add7(d, v)
    else:
        a.li(tmp, v); a.add(d, d, tmp)


def ptr(a, d, base, off, tmp):
    """d = base + off  (P registers)"""
    a.mov(d, base); addc(a, d, off, tmp)


# ================================================================ region A: one frame
def emit_a(a, C):
    a.jump_l('det_frame')                  # A+0: entry

    # ---- find_tag: R0 IFD offset, R1 tag, P4 header -> P0 entry (0 = none). Uses R2, R3, P0, P1.
    a.label('find_tag')
    a.cmp('R0', '<', 0); a.if_cc('ft_none')
    a.li('R2', 0xf00); a.cmp('R2', '<', 'R0'); a.if_cc('ft_none')
    a.mov('P0', 'R0'); a.add('P0', 'P0', 'P4')
    a.ldw('R2', 'P0', 0)                    # entry count
    a.mov('R3', 'R2'); a.shl('R3', 3); a.add('R3', 'R3', 'R2'); a.add('R3', 'R3', 'R2'); a.add('R3', 'R3', 'R2'); a.add('R3', 'R3', 'R2')
    a.add('R3', 'R3', 'R0'); a.add7('R3', 2)  # end = off + 2 + 12 n
    a.li('R0', 0x1000); a.cmp('R0', '<', 'R3'); a.if_cc('ft_none')
    a.add7('P0', 2)
    a.label('ft_loop')
    a.cmp('R2', '==', 0); a.if_cc('ft_none')
    a.ldw('R3', 'P0', 0); a.cmp('R3', '==', 'R1'); a.if_cc('ft_found')
    a.add7('P0', 12); a.add7('R2', -1); a.jump_s('ft_loop')
    a.label('ft_none')
    a.li('P0', 0)
    a.label('ft_found')
    a.rts()

    # ---- entry_val: P0 entry -> R0 value (SHORT or LONG, inline), R1 count, R2 type.  Uses R3.
    a.label('entry_val')
    a.ldw('R2', 'P0', 2)                     # entries are only 2-byte aligned: 32-bit fields as two halves
    a.ldw('R1', 'P0', 4); a.ldw('R3', 'P0', 6); a.shl('R3', 16); a.or_('R1', 'R1', 'R3')
    a.ldw('R0', 'P0', 8); a.ldw('R3', 'P0', 10); a.shl('R3', 16); a.or_('R0', 'R0', 'R3')
    a.cmp('R2', '==', 3); a.if_cc('ev_done', neg=True)
    a.ldw('R0', 'P0', 8)
    a.label('ev_done')
    a.rts()

    # ---- det_frame: R0 ctx, R1 path, R2 k (0..2) -> R0 candidate count, or ERR_*
    a.label('det_frame')
    a.push(4, 3); a.link(0x30)
    a.mov('P5', 'R0'); a.st32('FP', -4, 'R2')
    a.mov('R0', 'R1'); a.la('R1', 's_rb'); a.call(FS_FOPEN)
    a.cmp('R0', '==', 0); a.if_far('fr_err_read0')
    a.st32('P5', F_FILE, 'R0')
    a.mov('R1', 'P5'); a.li('R2', HDR); a.add('R1', 'R1', 'R2'); a.li('R2', 0x1000); a.call(FS_READ)
    a.li('R1', 0x1000); a.cmp('R0', '==', 'R1'); a.if_far('fr_err_read', neg=True)
    # parse
    ptr(a, 'P4', 'P5', HDR, 'P0')
    a.ld32('R0', 'P4', 0); a.li('R1', 0x002a4949); a.cmp('R0', '==', 'R1'); a.if_far('fr_err_fmt', neg=True)
    a.ld32('R0', 'P4', 4); a.li('R1', 0x14a); a.call('find_tag')
    a.cmp('P0', '==', 0); a.if_far('fr_err_fmt')
    a.call('entry_val'); a.st32('P5', F_SUB, 'R0')

    def tag(t, field=None, want=None, count1=True):
        a.ld32('R0', 'P5', F_SUB); a.li('R1', t); a.call('find_tag')
        a.cmp('P0', '==', 0); a.if_far('fr_err_fmt')
        a.call('entry_val')
        if count1:
            a.cmp('R1', '==', 1); a.if_far('fr_err_fmt', neg=True)
        if want is not None:
            a.li('R1', want); a.cmp('R0', '==', 'R1'); a.if_far('fr_err_fmt', neg=True)
        if field is not None:
            a.st32('P5', field, 'R0')

    tag(0x100, F_W, W_DNG)
    tag(0x101, F_H, H_DNG)
    tag(0x102, F_BPS)
    tag(0x103, None, 1)
    tag(0x111, F_STRIP)
    tag(0xc61a, F_BLACK)
    tag(0xc61d, F_WHITE)
    a.ld32('R0', 'P5', F_WHITE); a.ld32('R1', 'P5', F_BLACK)
    a.cmp('R1', '<', 'R0'); a.if_far('fr_err_fmt', neg=True)
    a.sub('R0', 'R0', 'R1'); a.li('R2', 922); a.mul('R0', 'R2'); a.lsr('R0', 10); a.st32('P5', F_CLIP, 'R0')
    a.li('R2', W_DNG)
    a.ld32('R0', 'P5', F_BPS)
    a.li('R1', 16); a.cmp('R0', '==', 'R1'); a.if_cc('fr_bps16')
    a.li('R1', 8); a.cmp('R0', '==', 'R1'); a.if_far('fr_err_fmt', neg=True)
    # 8 bit: linearisation table -> LUT (value - black, >= 0)
    a.ld32('R0', 'P5', F_SUB); a.li('R1', 0xc618); a.call('find_tag')
    a.cmp('P0', '==', 0); a.if_far('fr_err_fmt')
    a.call('entry_val')
    a.li('R3', 256); a.cmp('R1', '==', 'R3'); a.if_far('fr_err_fmt', neg=True)
    a.cmp('R2', '==', 3); a.if_far('fr_err_fmt', neg=True)
    a.cmp('R0', '<', 0); a.if_far('fr_err_fmt')
    a.li('R3', 0x1000 - 512); a.cmp('R3', '<', 'R0'); a.if_far('fr_err_fmt')
    a.mov('P0', 'R0'); a.add('P0', 'P0', 'P4')           # lin table
    ptr(a, 'P1', 'P5', F_LUT, 'P2')
    a.ld32('R1', 'P5', F_BLACK); a.li('R3', 0)
    a.li('P2', 256)
    a.label('fr_lut')
    a.ldw('R0', 'P0', 0); a.sub('R0', 'R0', 'R1'); a.cmp('R0', '<', 0); a.movcc('R0', 'R3')
    a.stw('P1', 0, 'R0'); a.add7('P0', 2); a.add7('P1', 2); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc('fr_lut', neg=True)
    a.li('R2', W_DNG); a.jump_s('fr_rowb')
    a.label('fr_bps16')
    a.li('R2', 2 * W_DNG)
    a.label('fr_rowb')
    a.st32('P5', F_ROWB, 'R2')
    # seek to the strip
    a.ld32('R0', 'P5', F_FILE); a.ld32('R1', 'P5', F_STRIP); a.li('R2', 0); a.call(FS_FSEEK)
    a.cmp('R0', '==', 0); a.if_far('fr_err_read', neg=True)
    # candidate list k
    a.ld32('R0', 'FP', -4); a.li('R1', LISTSZ); a.mul('R0', 'R1'); a.li('R1', LISTS); a.add('R0', 'R0', 'R1')
    a.mov('R1', 'P5'); a.add('R0', 'R0', 'R1')
    a.st32('P5', F_LBASE, 'R0'); a.st32('P5', F_LP, 'R0')
    a.li('R1', CAP * 4); a.add('R0', 'R0', 'R1'); a.st32('P5', F_LEND, 'R0')
    a.li('R0', 0); a.st32('P5', F_Y, 'R0'); a.st32('P5', F_RI, 'R0')

    # ---- row loop
    a.label('fr_row')
    a.ld32('R0', 'P5', F_FILE); a.mov('R1', 'P5'); a.li('R2', RAW); a.add('R1', 'R1', 'R2')
    a.ld32('R2', 'P5', F_ROWB); a.call(FS_READ)
    a.ld32('R1', 'P5', F_ROWB); a.cmp('R0', '==', 'R1'); a.if_far('fr_err_read', neg=True)
    # dst = ring[RI]
    a.ld32('R0', 'P5', F_RI); a.call('ring_addr')           # -> P1
    ptr(a, 'P0', 'P5', RAW, 'P2')
    a.li('P3', W_DNG)
    a.ld32('R0', 'P5', F_BPS)
    a.li('R1', 16); a.cmp('R0', '==', 'R1'); a.if_cc('fr_c16')
    ptr(a, 'P2', 'P5', F_LUT, 'P4')
    a.mov('R2', 'P2')
    a.label('fr_c8')
    a.ldb('R0', 'P0', 0); a.add('R0', 'R0', 'R0'); a.add('R0', 'R0', 'R2'); a.mov('P2', 'R0')
    a.ldw('R1', 'P2', 0); a.stw('P1', 0, 'R1')
    a.add7('P0', 1); a.add7('P1', 2); a.add7('P3', -1); a.cmp('P3', '==', 0); a.if_cc('fr_c8', neg=True)
    a.jump_s('fr_conv_done')
    a.label('fr_c16')
    a.ld32('R2', 'P5', F_BLACK); a.li('R3', 0)
    a.label('fr_c16l')
    a.ldw('R0', 'P0', 0); a.sub('R0', 'R0', 'R2'); a.cmp('R0', '<', 0); a.movcc('R0', 'R3')
    a.stw('P1', 0, 'R0')
    a.add7('P0', 2); a.add7('P1', 2); a.add7('P3', -1); a.cmp('P3', '==', 0); a.if_cc('fr_c16l', neg=True)
    a.label('fr_conv_done')
    # scan the centre row y - 2 once rows y-4..y are in
    a.ld32('R0', 'P5', F_Y); a.li('R1', 4); a.cmp('R0', '<', 'R1'); a.if_far('fr_next')
    a.ld32('R0', 'P5', F_RI); a.add7('R0', 1); a.call('mod5'); a.call('ring_addr'); a.mov('R4', 'P1')   # up = y-4
    a.ld32('R0', 'P5', F_RI); a.add7('R0', 3); a.call('mod5'); a.call('ring_addr'); a.mov('R5', 'P1')   # cur = y-2
    a.ld32('R0', 'P5', F_RI); a.call('ring_addr')                                                        # dn = y
    a.mov('P2', 'P1'); a.mov('P1', 'R4'); a.mov('P0', 'R5')
    a.ld32('R5', 'P5', F_Y); a.add7('R5', -2 + DNG_TO_SENSOR[1]); a.shl('R5', 16); a.add7('R5', DNG_TO_SENSOR[0])
    a.ld32('R7', 'P5', F_CLIP)
    a.ld32('P4', 'P5', F_LP); a.ld32('P3', 'P5', F_LEND)
    a.call('scan_row')
    a.st32('P5', F_LP, 'P4')
    a.cmp('R0', '==', 0); a.if_far('fr_err_flat', neg=True)
    a.label('fr_next')
    a.ld32('R0', 'P5', F_RI); a.add7('R0', 1); a.call('mod5'); a.st32('P5', F_RI, 'R0')
    a.ld32('R0', 'P5', F_Y); a.add7('R0', 1); a.st32('P5', F_Y, 'R0')
    a.li('R1', H_DNG); a.cmp('R0', '<', 'R1'); a.if_far('fr_row')
    # done: close, sentinel, count
    a.ld32('R0', 'P5', F_FILE); a.call(FS_FCLOSE)
    a.ld32('P4', 'P5', F_LP); a.li('R0', 0x7fffffff); a.st32('P4', 0, 'R0')
    a.mov('R0', 'P4'); a.ld32('R1', 'P5', F_LBASE); a.sub('R0', 'R0', 'R1'); a.lsr('R0', 2)
    a.ld32('R1', 'FP', -4); a.shl('R1', 2); a.mov('P0', 'R1'); a.add('P0', 'P0', 'P5'); a.st32('P0', F_CNT, 'R0')
    a.jump_s('fr_ret')
    for lab, err in (('fr_err_read', ERR_READ), ('fr_err_fmt', ERR_FMT), ('fr_err_flat', ERR_FLAT)):
        a.label(lab)
        a.ld32('R0', 'P5', F_FILE); a.call(FS_FCLOSE)
        a.li('R0', err); a.jump_s('fr_ret')
    a.label('fr_err_read0')
    a.li('R0', ERR_READ)
    a.label('fr_ret')
    a.unlink(); a.pop(4, 3); a.rts()

    # ---- mod5: R0 (0..9) -> R0 mod 5
    a.label('mod5')
    a.li('R1', 5); a.cmp('R0', '<', 'R1'); a.if_cc('m5_done')
    a.sub('R0', 'R0', 'R1')
    a.label('m5_done')
    a.rts()

    # ---- ring_addr: R0 index -> P1 = ctx(P5) + RING + index * ROWSZ   (uses R1)
    a.label('ring_addr')
    a.li('R1', ROWSZ); a.mul('R1', 'R0'); a.li('R0', RING); a.add('R1', 'R1', 'R0')
    a.mov('P1', 'R1'); a.add('P1', 'P1', 'P5')
    a.rts()

    # ---- scan_row: P0 cur, P1 up, P2 dn (row starts), R5 = sensor (y << 16) + x offset, R7 clip,
    #      P4 list write pointer, P3 list end -> R0 0 / -1 (list full); P4 updated. Uses R0-R4, R6, P0-P2, P5.
    a.label('scan_row')
    a.push(4, 5)
    a.add7('P0', 4); a.add7('P1', 4); a.add7('P2', 4)
    a.li('R4', 2); a.li('R6', 200); a.li('P5', W_DNG - 4)
    a.label('sr_loop')
    a.ldw('R0', 'P0', 0); a.ldw('R1', 'P0', -4)
    a.mov('R2', 'R1'); a.lsr('R2', 2); a.add('R2', 'R2', 'R1'); a.add7('R2', 24)
    a.cmp('R2', '<', 'R0'); a.if_cc('sr_hot')
    a.mov('R2', 'R1'); a.lsr('R2', 2); a.sub('R3', 'R1', 'R2'); a.add7('R3', -24)
    a.cmp('R0', '<', 'R3'); a.if_cc('sr_dark')
    a.label('sr_next')
    a.add7('P0', 2); a.add7('P1', 2); a.add7('P2', 2); a.add7('R4', 1); a.add7('P5', -1)
    a.cmp('P5', '==', 0); a.if_cc('sr_loop', neg=True)
    a.li('R0', 0)
    a.label('sr_ret')
    a.pop(4, 5); a.rts()

    others = (('P0', 4), ('P1', -4), ('P1', 0), ('P1', 4), ('P2', -4), ('P2', 0), ('P2', 4))
    a.label('sr_hot')
    a.cmp('R7', '<=', 'R1'); a.if_far('sr_next')
    for p, off in others:
        a.ldw('R1', p, off)
        a.cmp('R7', '<=', 'R1'); a.if_far('sr_next')
        a.mov('R2', 'R1'); a.lsr('R2', 2); a.add('R2', 'R2', 'R1'); a.add7('R2', 24)
        a.cmp('R2', '<', 'R0'); a.if_far('sr_next', neg=True)
    a.jump_s('sr_rec')
    a.label('sr_dark')
    a.cmp('R7', '<=', 'R1'); a.if_far('sr_next')
    a.cmp('R1', '<=', 'R6'); a.if_far('sr_next')
    for p, off in others:
        a.ldw('R1', p, off)
        a.cmp('R7', '<=', 'R1'); a.if_far('sr_next')
        a.cmp('R1', '<=', 'R6'); a.if_far('sr_next')
        a.mov('R2', 'R1'); a.lsr('R2', 2); a.sub('R3', 'R1', 'R2'); a.add7('R3', -24)
        a.cmp('R0', '<', 'R3'); a.if_far('sr_next', neg=True)
    a.label('sr_rec')
    a.add('R2', 'R5', 'R4'); a.st32('P4', 0, 'R2'); a.add7('P4', 4)
    a.cmp('P4', '==', 'P3'); a.if_far('sr_next', neg=True)
    a.li('R0', -1); a.jump_s('sr_ret')

    # ---- strcpy: P0 dst, P1 src -> P0 at the copied NUL.  Uses R0.
    a.label('strcpy')
    a.ldb('R0', 'P1', 0); a.stb('P0', 0, 'R0'); a.cmp('R0', '==', 0); a.if_cc('sc_done')
    a.add7('P0', 1); a.add7('P1', 1); a.jump_s('strcpy')
    a.label('sc_done')
    a.rts()

    # ---- digits: P0 text, R1 count -> R0 decimal value or -1.  Uses R2, R3, P0.
    a.label('digits')
    a.li('R0', 0)
    a.label('dg_loop')
    a.cmp('R1', '==', 0); a.if_cc('dg_done')
    a.ldb('R2', 'P0', 0); a.add7('R2', -0x30)
    a.cmp('R2', '<', 0); a.if_cc('dg_bad'); a.li('R3', 9); a.cmp('R3', '<', 'R2'); a.if_cc('dg_bad')
    a.mov('R3', 'R0'); a.shl('R3', 3); a.add('R0', 'R0', 'R0'); a.add('R0', 'R0', 'R3'); a.add('R0', 'R0', 'R2')
    a.add7('P0', 1); a.add7('R1', -1); a.jump_s('dg_loop')
    a.label('dg_bad')
    a.li('R0', -1)
    a.label('dg_done')
    a.rts()

    # ---- find3: P5 ctx -> R0 number of DNGs found (0..3) in the newest DCIM folder; names in F_NAMES
    a.label('find3')
    a.push(4, 3); a.link(0x20)
    a.li('R0', -1); a.st32('P5', F_KEYS, 'R0'); a.st32('P5', F_KEYS + 4, 'R0'); a.st32('P5', F_KEYS + 8, 'R0')
    a.li('R7', -1)                                     # best folder number
    a.mov('R0', 'P5'); addc(a, 'R0', F_FD, 'R3')
    a.li('R1', C['s_dcim'])
    a.mov('R2', 'P5'); addc(a, 'R2', F_NAMEB, 'R3')
    a.mov('P0', 'SP'); a.li('R3', 0x100); a.st32('P0', 0xc, 'R3')
    a.call(FS_FINDFIRST)
    a.li('R1', 0xff); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0); a.if_far('f3_none', neg=True)
    a.label('f3_dir')
    ptr(a, 'P0', 'P5', F_FD, 'P1'); a.ldb('R0', 'P0', 0); a.btst('R0', 4); a.if_cc('f3_dnext', neg=True)
    ptr(a, 'P0', 'P5', F_NAMEB, 'P1')
    a.ldb('R0', 'P0', 8); a.cmp('R0', '==', 0); a.if_cc('f3_dnext', neg=True)     # 8 characters
    a.li('R1', 3); a.call('digits')
    a.li('R1', 100); a.cmp('R0', '<', 'R1'); a.if_cc('f3_dnext')
    a.cmp('R7', '<', 'R0'); a.if_cc('f3_dnext', neg=True)
    a.mov('R7', 'R0')
    ptr(a, 'P0', 'P5', F_FOLDER, 'P2'); ptr(a, 'P1', 'P5', F_NAMEB, 'P2'); a.call('strcpy')
    a.label('f3_dnext')
    ptr(a, 'P0', 'P5', F_FD, 'P1'); a.mov('R0', 'P0'); a.call(FS_FINDNEXT)
    a.li('R1', 0xff); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0); a.if_cc('f3_dir', neg=True)
    ptr(a, 'P0', 'P5', F_FD, 'P1'); a.mov('R0', 'P0'); a.call(FS_FINDCLOSE)
    a.cmp('R7', '<', 0); a.if_far('f3_none')
    # "\DCIM\" + folder
    ptr(a, 'P0', 'P5', F_DIRPATH, 'P2'); a.li('P1', C['s_dcim2']); a.call('strcpy')
    ptr(a, 'P1', 'P5', F_FOLDER, 'P2'); a.call('strcpy')
    a.mov('R0', 'P5'); addc(a, 'R0', F_FD, 'R3')
    a.mov('R1', 'P5'); addc(a, 'R1', F_DIRPATH, 'R3')
    a.mov('R2', 'P5'); addc(a, 'R2', F_NAMEB, 'R3')
    a.mov('P0', 'SP'); a.li('R3', 0x100); a.st32('P0', 0xc, 'R3')
    a.call(FS_FINDFIRST)
    a.li('R1', 0xff); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0); a.if_far('f3_none', neg=True)
    a.label('f3_file')
    ptr(a, 'P0', 'P5', F_FD, 'P1'); a.ldb('R0', 'P0', 0); a.btst('R0', 4); a.if_far('f3_fnext')
    ptr(a, 'P0', 'P5', F_NAMEB, 'P1')
    a.ldb('R0', 'P0', 8); a.li('R1', 0x2e); a.cmp('R0', '==', 'R1'); a.if_far('f3_fnext', neg=True)
    for i, ch in ((9, 'd'), (10, 'n'), (11, 'g')):
        a.ldb('R0', 'P0', i); a.li('R1', 0x20); a.or_('R0', 'R0', 'R1'); a.li('R1', ord(ch))
        a.cmp('R0', '==', 'R1'); a.if_far('f3_fnext', neg=True)
    a.ldb('R0', 'P0', 12); a.cmp('R0', '==', 0); a.if_far('f3_fnext', neg=True)
    a.add7('P0', 1); a.li('R1', 7); a.call('digits')
    a.cmp('R0', '<', 0); a.if_far('f3_fnext')
    a.mov('R6', 'R0')
    # insert into the top 3 (keys descending)
    a.ld32('R1', 'P5', F_KEYS); a.cmp('R1', '<', 'R6'); a.if_cc('f3_ins0')
    a.ld32('R1', 'P5', F_KEYS + 4); a.cmp('R1', '<', 'R6'); a.if_cc('f3_ins1')
    a.ld32('R1', 'P5', F_KEYS + 8); a.cmp('R1', '<', 'R6'); a.if_far('f3_fnext', neg=True)
    a.li('R5', 2); a.jump_s('f3_put')
    a.label('f3_ins0')
    a.li('R4', 1); a.call('f3_shift'); a.li('R4', 0); a.call('f3_shift'); a.li('R5', 0); a.jump_s('f3_put')
    a.label('f3_ins1')
    a.li('R4', 1); a.call('f3_shift'); a.li('R5', 1)
    a.label('f3_put')
    a.mov('R0', 'R5'); a.shl('R0', 2); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P5'); a.st32('P0', F_KEYS, 'R6')
    a.mov('R0', 'R5'); a.shl('R0', 4); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P5'); addc(a, 'P0', F_NAMES, 'P2')
    ptr(a, 'P1', 'P5', F_NAMEB, 'P2'); a.call('strcpy')
    a.label('f3_fnext')
    ptr(a, 'P0', 'P5', F_FD, 'P1'); a.mov('R0', 'P0'); a.call(FS_FINDNEXT)
    a.li('R1', 0xff); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 0); a.if_far('f3_file', neg=True)
    ptr(a, 'P0', 'P5', F_FD, 'P1'); a.mov('R0', 'P0'); a.call(FS_FINDCLOSE)
    # count keys >= 0
    a.li('R0', 0)
    for i in range(3):
        a.ld32('R1', 'P5', F_KEYS + 4 * i); a.cmp('R1', '<', 0); a.if_cc(f'f3_c{i}')
        a.add7('R0', 1)
        a.label(f'f3_c{i}')
    a.jump_s('f3_ret')
    a.label('f3_none')
    a.li('R0', 0)
    a.label('f3_ret')
    a.unlink(); a.pop(4, 3); a.rts()

    # f3_shift: slot R4 -> slot R4 + 1 (key and 16-byte name).  Uses R0-R3, P0, P1.
    a.label('f3_shift')
    a.mov('R0', 'R4'); a.shl('R0', 2); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P5')
    a.ld32('R1', 'P0', F_KEYS); a.st32('P0', F_KEYS + 4, 'R1')
    a.mov('R0', 'R4'); a.shl('R0', 4); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P5')
    for w in range(4):
        a.ld32('R1', 'P0', F_NAMES + 4 * w); a.st32('P0', F_NAMES + 16 + 4 * w, 'R1')
    a.rts()

    # ---- vote3: P5 ctx -> R0 count of points in >= 2 of the 3 lists, at ctx + VOTE (+ sentinel)
    a.label('vote3')
    a.push(4, 3)
    ptr(a, 'P0', 'P5', LISTS, 'P3'); ptr(a, 'P1', 'P5', LISTS + LISTSZ, 'P3'); ptr(a, 'P2', 'P5', LISTS + 2 * LISTSZ, 'P3')
    ptr(a, 'P3', 'P5', VOTE, 'P4')
    a.li('R7', 0x7fffffff); a.li('R6', 0); a.li('R5', MAX_POINTS)
    a.label('v3_loop')
    a.ld32('R0', 'P0', 0); a.ld32('R1', 'P1', 0); a.ld32('R2', 'P2', 0)
    a.mov('R3', 'R0'); a.cmp('R1', '<', 'R3'); a.movcc('R3', 'R1'); a.cmp('R2', '<', 'R3'); a.movcc('R3', 'R2')
    a.cmp('R3', '==', 'R7'); a.if_cc('v3_done')
    a.li('R4', 0)
    a.cmp('R0', '==', 'R3'); a.if_cc('v3_a', neg=True); a.add7('R4', 1); a.add7('P0', 4)
    a.label('v3_a')
    a.cmp('R1', '==', 'R3'); a.if_cc('v3_b', neg=True); a.add7('R4', 1); a.add7('P1', 4)
    a.label('v3_b')
    a.cmp('R2', '==', 'R3'); a.if_cc('v3_c', neg=True); a.add7('R4', 1); a.add7('P2', 4)
    a.label('v3_c')
    a.cmp('R4', '<', 2); a.if_cc('v3_loop')
    a.cmp('R6', '==', 'R5'); a.if_cc('v3_loop')
    a.st32('P3', 0, 'R3'); a.add7('P3', 4); a.add7('R6', 1); a.jump_s('v3_loop')
    a.label('v3_done')
    a.st32('P3', 0, 'R7'); a.mov('R0', 'R6')
    a.pop(4, 3); a.rts()

    # ---- merge: P0 list A, P1 list B (both sorted, sentinel-terminated), P2 out -> R0 count (union, <= MAX)
    a.label('merge')
    a.push(4, 3)
    a.li('R7', 0x7fffffff); a.li('R6', 0); a.li('R5', MAX_POINTS)
    a.label('mg_loop')
    a.ld32('R0', 'P0', 0); a.ld32('R1', 'P1', 0)
    a.cmp('R0', '<', 'R1'); a.if_cc('mg_a')
    a.cmp('R1', '<', 'R0'); a.if_cc('mg_b')
    a.cmp('R0', '==', 'R7'); a.if_cc('mg_done')
    a.mov('R2', 'R0'); a.add7('P0', 4); a.add7('P1', 4); a.jump_s('mg_put')
    a.label('mg_a')
    a.mov('R2', 'R0'); a.add7('P0', 4); a.jump_s('mg_put')
    a.label('mg_b')
    a.mov('R2', 'R1'); a.add7('P1', 4)
    a.label('mg_put')
    a.cmp('R6', '==', 'R5'); a.if_cc('mg_done')
    a.st32('P2', 0, 'R2'); a.add7('P2', 4); a.add7('R6', 1); a.jump_s('mg_loop')
    a.label('mg_done')
    a.mov('R0', 'R6')
    a.pop(4, 3); a.rts()

    a.align(4)
    a.label('s_rb'); a.data(b'rb\0')


# ================================================================ region B: lists, files, menu
def emit_b(a, A, C):
    """A, C: label dicts of regions A and C"""
    a.jump_l('ut_action')                  # B+0: R0 = menu value (2 detect, 3 clear) -> R0 1 = switch on
    a.jump_l('ut_mount_hook')              # B+4
    a.jump_l('ut_queue_hook')              # B+8

    # ---- ut_ensure: -> P3 = ut (malloc once, empty list) or 0.  Uses R0-R3, P0-P2.
    a.label('ut_ensure')
    a.link(0x10)
    a.li('P0', C['ut_ptr']); a.ld32('P3', 'P0', 0)
    a.cmp('P3', '==', 0); a.if_cc('ue_done', neg=True)
    a.li('R0', UT_SIZE); a.call(MALLOC)
    a.mov('P3', 'R0'); a.cmp('P3', '==', 0); a.if_cc('ue_done')
    a.li('R1', MAGIC); a.st32('P3', 0, 'R1'); a.li('R1', 0); a.st32('P3', 4, 'R1')
    a.li('P0', C['ut_ptr']); a.st32('P0', 0, 'P3')
    a.label('ue_done')
    a.unlink(); a.rts()

    # ---- gain_entry: -> P2 = PROC_RAM + GAINMAP offset, R3 = its size; P2 = 0 if the archive is not there
    a.label('gain_entry')
    a.li('P0', PROC_RAM)
    a.ld32('R0', 'P0', DIR_GAIN + 8); a.li('R1', struct.unpack('<I', b'GAIN')[0]); a.cmp('R0', '==', 'R1'); a.if_cc('ge_bad', neg=True)
    a.ld32('R0', 'P0', DIR_GAIN + 12); a.li('R1', struct.unpack('<I', b'MAP\0')[0]); a.cmp('R0', '==', 'R1'); a.if_cc('ge_bad', neg=True)
    a.ld32('R0', 'P0', DIR_GAIN); a.ld32('R3', 'P0', DIR_GAIN + 4)
    a.li('R1', 0x400000); a.cmp('R0', '<u', 'R1'); a.if_cc('ge_bad', neg=True)
    a.li('R1', UT_SIZE - 8); a.cmp('R3', '<u', 'R1'); a.if_cc('ge_bad')
    a.mov('P2', 'R0'); a.add('P2', 'P2', 'P0'); a.rts()
    a.label('ge_bad')
    a.li('P2', 0); a.rts()

    # ---- apply_ram: copy the list into the RAM PROCESS archive (sent to the BF561s from there)
    a.label('apply_ram')
    a.push(4, 3); a.link(0x10)
    a.li('P0', C['ut_ptr']); a.ld32('P3', 'P0', 0)
    a.cmp('P3', '==', 0); a.if_cc('ar_done')
    a.call('gain_entry'); a.cmp('P2', '==', 0); a.if_cc('ar_done')
    a.mov('R7', 'P2')
    a.ld32('R0', 'P3', 4); a.add7('R0', 2)          # words = n + 2
    a.mov('P1', 'R0')
    a.label('ar_copy')
    a.ld32('R1', 'P3', 0); a.st32('P2', 0, 'R1'); a.add7('P3', 4); a.add7('P2', 4); a.add7('P1', -1)
    a.cmp('P1', '==', 0); a.if_cc('ar_copy', neg=True)
    a.mov('R6', 'P2')                                # the archive is sent by DMA: write the cache back
    a.li('R0', -32); a.and_('R7', 'R7', 'R0'); a.mov('P2', 'R7')
    a.label('ar_flush')
    a.flush('P2'); a.add7('P2', 32); a.mov('R0', 'P2'); a.cmp('R0', '<u', 'R6'); a.if_cc('ar_flush')
    a.ssync()
    a.label('ar_done')
    a.unlink(); a.pop(4, 3); a.rts()

    # ---- wr561: R0 chip, R1 BF561 address, R2 value -> R0 (< 0 error). Stock debug command 2, 32-bit write.
    a.label('wr561')
    a.link(0x28)
    a.st32('FP', -4, 'R2')
    a.mov('R2', 'R1'); a.mov('R1', 'R0')
    a.li('P0', BFIF_PTR); a.ld32('R0', 'P0', 0)
    a.mov('P0', 'SP'); a.li('R3', 4); a.st32('P0', 0xc, 'R3'); a.li('R3', 0); a.st32('P0', 0x10, 'R3')
    a.mov('R3', 'FP'); a.add7('R3', -4); a.st32('P0', 0x14, 'R3')
    a.call(BFIF_CMD02)
    a.unlink(); a.rts()

    # ---- poke: if both BF561s are up, write the list into their SDRAM PROCESS archive too
    a.label('poke')
    a.push(4, 3); a.link(0x10)
    a.li('P0', C['ut_ptr']); a.ld32('P3', 'P0', 0)
    a.cmp('P3', '==', 0); a.if_far('pk_done')
    a.li('P0', BFIF_PTR); a.ld32('P0', 'P0', 0); a.cmp('P0', '==', 0); a.if_far('pk_done')
    a.li('P1', BFIF_FLAG); a.add('P0', 'P0', 'P1'); a.ld32('R0', 'P0', 0)
    a.li('R1', 3); a.and_('R0', 'R0', 'R1'); a.cmp('R0', '==', 'R1'); a.if_far('pk_done', neg=True)
    a.call('gain_entry'); a.cmp('P2', '==', 0); a.if_far('pk_done')
    a.li('R0', PROC_RAM); a.mov('R6', 'P2'); a.sub('R6', 'R6', 'R0'); a.li('R0', BF561_PROC); a.add('R6', 'R6', 'R0')   # BF561 address
    a.li('R7', 1)                                     # chip 1, then 0
    a.label('pk_chip')
    a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.add7('R1', 4); a.li('R2', 0); a.call('wr561')
    a.cmp('R0', '<', 0); a.if_far('pk_nextchip')
    a.ld32('R5', 'P3', 4)                            # n
    a.mov('P4', 'P3'); a.add7('P4', 8); a.mov('R4', 'R6'); a.add7('R4', 8)
    a.label('pk_pt')
    a.cmp('R5', '==', 0); a.if_cc('pk_head')
    a.mov('R0', 'R7'); a.mov('R1', 'R4'); a.ld32('R2', 'P4', 0); a.call('wr561')
    a.cmp('R0', '<', 0); a.if_far('pk_nextchip')
    a.add7('P4', 4); a.add7('R4', 4); a.add7('R5', -1); a.jump_s('pk_pt')
    a.label('pk_head')
    a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.li('R2', MAGIC); a.call('wr561')
    a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.add7('R1', 4); a.ld32('R2', 'P3', 4); a.call('wr561')
    a.label('pk_nextchip')
    a.add7('R7', -1); a.cmp('R7', '<', 0); a.if_cc('pk_chip', neg=True)
    a.label('pk_done')
    a.unlink(); a.pop(4, 3); a.rts()

    # ---- set_labels: option 1 = "开启" or "开启 N点" from the list
    a.label('set_labels')
    a.push(4, 3); a.link(0x10)
    a.li('P0', C['lab_on']); a.li('P1', C['t_on']); a.call(A['strcpy'])
    a.li('P1', C['ut_ptr']); a.ld32('P1', 'P1', 0); a.cmp('P1', '==', 0); a.if_cc('sl_done')
    a.ld32('R0', 'P1', 4); a.cmp('R0', '==', 0); a.if_cc('sl_done')
    a.li('R1', 0x20); a.stb('P0', 0, 'R1'); a.add7('P0', 1)
    a.call('itoa'); a.li('P1', C['t_pts']); a.call(A['strcpy'])
    a.label('sl_done')
    a.unlink(); a.pop(4, 3); a.rts()

    # ---- ut_names: the result texts go back to the option names.  Uses R0, P0, P1.
    a.label('ut_names')
    a.link(0x10)
    a.li('P0', C['lab_det']); a.li('P1', C['t_det']); a.call(A['strcpy'])
    a.li('P0', C['lab_clr']); a.li('P1', C['t_clr']); a.call(A['strcpy'])
    a.unlink(); a.rts()

    # ---- itoa: R0 (0..99999) -> decimal at P0, NUL-terminated, P0 at the NUL.  Uses R0-R3.
    a.label('itoa')
    a.li('R3', 0)                                     # 1 once a digit was written
    for div in (10000, 1000, 100, 10):
        lab = f'it_{div}'
        a.li('R2', 0); a.li('R1', div)
        a.label(lab)
        a.cmp('R0', '<', 'R1'); a.if_cc(lab + 'd')
        a.sub('R0', 'R0', 'R1'); a.add7('R2', 1); a.jump_s(lab)
        a.label(lab + 'd')
        a.or_('R3', 'R3', 'R2'); a.cmp('R3', '==', 0); a.if_cc(lab + 's')
        a.add7('R2', 0x30); a.stb('P0', 0, 'R2'); a.add7('P0', 1); a.li('R3', 1)
        a.label(lab + 's')
    a.add7('R0', 0x30); a.stb('P0', 0, 'R0'); a.add7('P0', 1)
    a.li('R0', 0); a.stb('P0', 0, 'R0')
    a.rts()

    # ---- ut_load (card mount): \PIXMAP.BIN -> list (validated), else empty; apply; labels
    a.label('ut_load')
    a.push(4, 3); a.link(0x20)
    a.call('ut_ensure'); a.cmp('P3', '==', 0); a.if_far('ul_done')
    a.li('R0', 0); a.st32('P3', 4, 'R0')
    a.li('R0', C['s_pixmap']); a.li('R1', A['s_rb']); a.call(FS_FOPEN)
    a.cmp('R0', '==', 0); a.if_far('ul_apply')
    a.mov('R7', 'R0')
    a.mov('R1', 'P3'); a.li('R2', UT_SIZE); a.call(FS_READ); a.mov('R6', 'R0')
    a.mov('R0', 'R7'); a.call(FS_FCLOSE)
    # validate
    a.ld32('R0', 'P3', 0); a.li('R1', MAGIC); a.cmp('R0', '==', 'R1'); a.if_far('ul_bad', neg=True)
    a.ld32('R5', 'P3', 4); a.li('R1', MAX_POINTS); a.cmp('R1', '<u', 'R5'); a.if_far('ul_bad')
    a.mov('R0', 'R5'); a.shl('R0', 2); a.add7('R0', 8); a.cmp('R0', '==', 'R6'); a.if_far('ul_bad', neg=True)
    a.mov('P4', 'P3'); a.add7('P4', 8); a.mov('R4', 'R5')
    a.li('R2', SENSOR_W); a.li('R3', SENSOR_H)
    a.label('ul_chk')
    a.cmp('R4', '==', 0); a.if_far('ul_apply')
    a.ldw('R0', 'P4', 0); a.cmp('R0', '<u', 'R2'); a.if_far('ul_bad', neg=True)
    a.ldw('R0', 'P4', 2); a.cmp('R0', '<u', 'R3'); a.if_far('ul_bad', neg=True)
    a.add7('P4', 4); a.add7('R4', -1); a.jump_s('ul_chk')
    a.label('ul_bad')
    a.li('R0', 0); a.st32('P3', 4, 'R0'); a.li('R0', MAGIC); a.st32('P3', 0, 'R0')
    a.label('ul_apply')
    a.call('apply_ram'); a.call('poke')
    a.call('set_labels')
    a.call('ut_names')
    a.label('ul_done')
    a.unlink(); a.pop(4, 3); a.rts()

    # ---- hooks
    a.label('ut_mount_hook')                # replaces CALL usb_notify_card_change (R0, R1) in card_mount
    a.link(0x10)
    a.call(USB_NOTIFY)
    a.call('ut_load')
    a.unlink(); a.rts()

    a.label('ut_queue_hook')                # replaces CALL bfif_queue_archive for PROCESS; args kept
    a.link(0x18)
    a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -12, 'R2')
    a.call('apply_ram')
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -12)
    a.unlink()
    a.jump_l(QUEUE_ARCHIVE)

    # ---- ut_detect -> R0 points added (>= 0) or ERR_*
    a.label('ut_detect')
    a.push(4, 3); a.link(0x20)
    a.li('P5', 0)
    a.call('ut_ensure'); a.cmp('P3', '==', 0); a.if_far('ud_mem')
    a.li('R0', CTX_SIZE); a.call(MALLOC); a.mov('P5', 'R0'); a.cmp('P5', '==', 0); a.if_far('ud_mem')
    a.call(A['find3']); a.cmp('R0', '<', 3); a.if_far('ud_nodng')
    a.li('R7', 0)
    a.label('ud_frame')
    ptr(a, 'P0', 'P5', F_PATH, 'P2'); a.li('P1', C['s_dcim2']); a.call(A['strcpy'])
    ptr(a, 'P1', 'P5', F_FOLDER, 'P2'); a.call(A['strcpy'])
    a.li('R0', 0x5c); a.stb('P0', 0, 'R0'); a.add7('P0', 1)
    a.mov('R0', 'R7'); a.shl('R0', 4); a.mov('P1', 'R0'); a.add('P1', 'P1', 'P5'); addc(a, 'P1', F_NAMES, 'P2'); a.call(A['strcpy'])
    a.mov('R0', 'P5'); a.mov('R1', 'P5'); addc(a, 'R1', F_PATH, 'R3'); a.mov('R2', 'R7')
    a.call(A['det_frame'])
    a.cmp('R0', '<', 0); a.if_far('ud_err')
    a.add7('R7', 1); a.cmp('R7', '<', 3); a.if_cc('ud_frame')
    a.call(A['vote3'])
    # union with the current list (P3 = ut): sentinel after its points
    a.li('P0', C['ut_ptr']); a.ld32('P3', 'P0', 0)
    a.ld32('R6', 'P3', 4)                             # old n
    a.mov('R0', 'R6'); a.shl('R0', 2); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P3'); a.li('R0', 0x7fffffff); a.st32('P0', 8, 'R0')
    a.mov('P0', 'P3'); a.add7('P0', 8)
    ptr(a, 'P1', 'P5', VOTE, 'P2'); ptr(a, 'P2', 'P5', RES + 8, 'P4')
    a.call(A['merge']); a.mov('R5', 'R0')                # new n
    ptr(a, 'P4', 'P5', RES, 'P0')
    a.li('R0', MAGIC); a.st32('P4', 0, 'R0'); a.st32('P4', 4, 'R5')
    # write the file
    a.li('R0', C['s_pixmap']); a.li('R1', C['s_wb']); a.call(FS_FOPEN)
    a.cmp('R0', '==', 0); a.if_far('ud_write')
    a.mov('R4', 'R0')
    a.mov('R1', 'P4'); a.mov('R2', 'R5'); a.shl('R2', 2); a.add7('R2', 8); a.call(FS_WRITE)
    a.mov('R3', 'R5'); a.shl('R3', 2); a.add7('R3', 8); a.sub('R7', 'R0', 'R3')
    a.mov('R0', 'R4'); a.call(FS_FCLOSE)
    a.cmp('R7', '==', 0); a.if_far('ud_write', neg=True)
    # take it: copy RES -> ut, apply
    a.mov('R0', 'R5'); a.add7('R0', 2); a.mov('P1', 'R0')
    ptr(a, 'P0', 'P5', RES, 'P2'); a.mov('P2', 'P3')
    a.label('ud_copy')
    a.ld32('R0', 'P0', 0); a.st32('P2', 0, 'R0'); a.add7('P0', 4); a.add7('P2', 4); a.add7('P1', -1)
    a.cmp('P1', '==', 0); a.if_cc('ud_copy', neg=True)
    a.call('apply_ram'); a.call('poke')
    a.sub('R7', 'R5', 'R6')                           # added
    a.jump_s('ud_free')
    for lab, err in (('ud_mem', ERR_MEM), ('ud_nodng', ERR_NODNG), ('ud_write', ERR_WRITE)):
        a.label(lab)
        a.li('R0', err); a.jump_s('ud_err')
    a.label('ud_err')
    a.mov('R7', 'R0')
    a.label('ud_free')
    a.cmp('P5', '==', 0); a.if_cc('ud_ret')
    a.mov('R0', 'P5'); a.call(FREE)
    a.label('ud_ret')
    a.mov('R0', 'R7')
    a.unlink(); a.pop(4, 3); a.rts()

    # ---- ut_action: R0 menu value: 2 detect, 3 clear -> R0 1 if the switch should turn on
    a.label('ut_action')
    a.push(4, 3); a.link(0x10)
    a.cmp('R0', '==', 3); a.if_far('ua_clear')
    a.call('ut_detect'); a.mov('R7', 'R0')
    a.li('P0', C['lab_det'])
    a.cmp('R7', '<', 0); a.if_cc('ua_fail')
    a.li('P1', C['t_done']); a.call(A['strcpy'])
    a.mov('R0', 'R7'); a.call('itoa'); a.li('P1', C['t_pts']); a.call(A['strcpy'])
    a.li('R7', 1); a.jump_s('ua_labels')
    a.label('ua_fail')
    # error text: C['t_err'] + 16 * (-err - 1)
    a.li('R0', 0); a.sub('R0', 'R0', 'R7'); a.add7('R0', -1); a.shl('R0', 5)
    a.li('R1', C['t_err']); a.add('R0', 'R0', 'R1'); a.mov('P1', 'R0'); a.call(A['strcpy'])
    a.li('R7', 0); a.jump_s('ua_labels')
    a.label('ua_clear')
    a.call('ut_ensure'); a.cmp('P3', '==', 0); a.if_cc('ua_cl2')
    a.li('R0', 0); a.st32('P3', 4, 'R0')
    a.li('R0', C['s_pixmap']); a.call(FS_REMOVE)
    a.call('apply_ram'); a.call('poke')
    a.label('ua_cl2')
    a.li('P0', C['lab_clr']); a.li('P1', C['t_cleared']); a.call(A['strcpy'])
    a.li('R7', 0)
    a.label('ua_labels')
    a.call('set_labels')
    a.mov('R0', 'R7')
    a.unlink(); a.pop(4, 3); a.rts()


# ================================================================ region C: data
def emit_c(a):
    a.align(4)
    a.label('ut_ptr'); a.data(bytes(4))
    a.label('pix_opts')                    # stock option layout: label, value, 0, 0x100, 0
    a.data(lambda: struct.pack('<5I', STR_OFF, 0, 0, 0x100, 0) + struct.pack('<5I', a.labels['lab_on'], 1, 0, 0x100, 0)
           + struct.pack('<5I', a.labels['lab_det'], 2, 0, 0x100, 0) + struct.pack('<5I', a.labels['lab_clr'], 3, 0, 0x100, 0)
           + bytes(20), 100)
    a.label('lab_on'); a.data((T['t_on'].encode() + b'\0').ljust(32, b'\0'))
    a.label('lab_det'); a.data((T['t_det'].encode() + b'\0').ljust(32, b'\0'))
    a.label('lab_clr'); a.data((T['t_clr'].encode() + b'\0').ljust(32, b'\0'))
    for k in ('t_on', 't_pts', 't_done', 't_det', 't_clr', 't_cleared'):
        a.label(k); a.data(T[k].encode() + b'\0')
    a.align(4)
    a.label('t_err')                       # 32 bytes each, ERR_READ .. ERR_WRITE
    for e in (ERR_READ, ERR_FMT, ERR_FLAT, ERR_MEM, ERR_NODNG, ERR_WRITE):
        s = T[e].encode() + b'\0'
        assert len(s) <= 32
        a.data(s.ljust(32, b'\0'))
    a.label('s_pixmap'); a.data(PIXMAP.encode() + b'\0')
    a.label('s_wb'); a.data(b'wb\0')
    a.label('s_dcim'); a.data(b'\\DCIM\0')
    a.label('s_dcim2'); a.data(b'\\DCIM\\\0')


# ================================================================ build the three regions
def build_regions(img):
    out = []
    asms = {}
    c = Asm(REGION_C[0]); emit_c(c); cc = c.assemble(); asms['C'] = c
    a = Asm(REGION_A[0]); emit_a(a, c.labels); ca = a.assemble(); a.verify(); asms['A'] = a
    b = Asm(REGION_B[0]); emit_b(b, a.labels, c.labels); cb = b.assemble(); b.verify(); asms['B'] = b
    for (lo, hi), code, name in ((REGION_A, ca, '机内检测坏点：读 DNG、找候选点'),
                                 (REGION_B, cb, '机内检测坏点：找文件、投票合并、存卡、载入、写给 BF561、菜单'),
                                 (REGION_C, cc, '机内检测坏点：文字、选项表、坏点表指针')):
        assert lo + len(code) <= hi, f'{name}: {len(code)} bytes > {hi - lo}'
        orig = img[lo - 0x20000:lo - 0x20000 + len(code)]
        out.append({"file": "BF547", "addr": hex(lo), "orig": orig.hex(), "new": code.hex(),
                    "note": f"{name}（{len(code)} 字节，放在没人调用的原厂代码 {lo:#x}–{hi:#x}，tools/deadcode.py）"})
    return asms, out


# ================================================================ step-14 extra module for hotpatch.patches
_REG = {}


def _persist():
    return pixfix._persist()


def items(a):
    return _persist().items(a) + [lambda: struct.pack('<8I', a.labels['pix_label'], ID_PIX, 0, 6, 0,
                                                       _REG['C'].labels['pix_opts'], 0, 0)]


def chain(L):
    return L['get13'], L['disp13']


def emit(a, L0, L6):
    pixfix._L0.update(L0)
    _persist().emit(a, L0, L6)
    B = _REG['B'].labels
    a.align(4)
    a.label('get13')                         # R0 obj, R1 id, R2 -> u32 out
    a.li('R3', ID_PIX); a.cmp('R1', '==', 'R3'); a.if_far('get9', neg=True)
    a.link(0x10); a.st32('FP', -4, 'R2')
    a.call(B['ut_names'])                    # menu (re)read: result texts back to the option names
    a.ld32('R2', 'FP', -4); a.unlink()
    a.la('P0', 'pix_on'); a.ld32('R3', 'P0', 0); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()
    a.label('disp13')                        # R0 obj, R1 id, R2 value
    a.li('R3', ID_PIX); a.cmp('R1', '==', 'R3'); a.if_far('disp9', neg=True)
    a.cmp('R2', '<', 2); a.if_cc('d13_sw')
    a.link(0x10)
    a.mov('R0', 'R2'); a.call(B['ut_action'])
    a.unlink()
    a.cmp('R0', '==', 0); a.if_cc('d13_ret')
    a.mov('R2', 'R0')
    a.label('d13_sw')
    a.la('P0', 'pix_on')
    a.cmp('R2', '==', 0); a.li('R3', 0); a.if_cc('d13_store')
    a.li('R3', 1)
    a.label('d13_store')
    a.st32('P0', 0, 'R3')
    a.label('d13_ret')
    a.li('R0', 0); a.rts()

    a.label('pix_hook')
    a.push(7, 3)
    a.la('P3', 'pix_on'); a.ld32('R7', 'P3', 0)
    a.ldb('R0', 'P4', 0x1c, signed=True)
    a.cmp('R7', '==', 0); a.if_cc('pix_set', neg=True)
    a.li('R7', FLAG_ON - 0x100); a.cmp('R0', '==', 'R7'); a.if_cc('pix_done', neg=True)
    a.add7('R0', -1)
    a.jump_s('pix_done')
    a.label('pix_set')
    a.lo('R0', FLAG_ON); a.hi('R0', 0)
    a.label('pix_done')
    a.pop(7, 3); a.rts()

    a.align(4)
    a.label('pix_on'); a.data(struct.pack('<I', pixfix.PIX_DEFAULT))
    a.label('pix_label'); a.data(pixfix.MENU_LABEL.encode() + b'\0')


def finish(img, L, out):
    import infopatch
    out = pixfix.finish(img, L, out)
    B = _REG['B'].labels
    out.append(infopatch.site_patch(img, MOUNT_SITE, lambda c: c.call(USB_NOTIFY), lambda c: c.call(B['ut_mount_hook']),
                                    '插卡挂载完成：原厂通知之后读卡上的 \\PIXMAP.BIN（坏点表）并生效'))
    out.append(infopatch.site_patch(img, QUEUE_SITE, lambda c: c.call(QUEUE_ARCHIVE), lambda c: c.call(B['ut_queue_hook']),
                                    '把 PROCESS 参数包发给 BF561 之前：把坏点表写进包里的 GAINMAP'))
    return out + _REG['out']


STEP_NAME = '第 14 步：机内检测坏点（像素映射里选「检测坏点」，读卡上最新 3 张 DNG，坏点表存卡上 PIXMAP.BIN）'


def check_glyphs(fw_dir):
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    missing = sorted({ch for ch in glyph_text() if not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'


def empty_gainmap():
    return (struct.pack('<II', MAGIC, 0)).ljust(pixfix.GAINMAP_SIZE, b'\0')


def build_mod(base_mod, out_mod, fw_dir):
    import hotpatch, infopatch, wbshift, nrmod
    img = open(os.path.join(fw_dir, 'BF547'), 'rb').read()
    hotpatch.check_glyphs(fw_dir); wbshift.check_glyphs(fw_dir); nrmod.check_glyphs(fw_dir)
    pixfix.check_glyphs(fw_dir); check_glyphs(fw_dir)
    asms, rout = build_regions(img)
    _REG.update(asms); _REG['out'] = rout
    a, org, out, n = hotpatch.patches(img, fw_dir, sys.modules[__name__])
    end = org + len(a.code)
    print(f'{n} BF547 instructions verified with objdump; m9-plus code {org:#x}..{end:#x} ({len(a.code)} bytes), '
          f'{infopatch.GAP_END - end} bytes of the gap left')
    for k, (lo, hi) in (('A', REGION_A), ('B', REGION_B), ('C', REGION_C)):
        sz = len(asms[k].assemble())
        print(f'  region {k} {lo:#x}..{lo + sz:#x} ({sz} of {hi - lo} bytes)')
    out += pixfix.bf561_patches(fw_dir)
    m = json.load(open(base_mod))
    m['name'] += '；' + STEP_NAME
    m['patches'] = out
    gm = os.path.join(ROOT, 'mods', 'm9-plus', 'GAINMAP-empty')
    open(gm, 'wb').write(empty_gainmap())
    m['replace'] = dict(m['replace'], **{'LUTS/PROCESS/GAINMAP': 'GAINMAP-empty'})
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod, len(out), 'patches')
    return asms


# ================================================================ Python reference (same integer rule)
def ref_frame(path):
    import numpy as np, m9tiff as tiff
    b = open(path, 'rb').read()
    d = dict(tiff.ifds(b)[0]); raw = d['SUB0']
    W, H, bps = raw[0x100], raw[0x101], raw[0x102]
    assert (W, H) == (W_DNG, H_DNG)
    so = raw[0x111]; so = so[0] if isinstance(so, list) else so
    black = raw[0xc61a]; black = black[0] if isinstance(black, list) else black
    white = raw[0xc61d]; white = white[0] if isinstance(white, list) else white
    if bps == 8:
        a = np.frombuffer(b, np.uint8, W * H, so).reshape(H, W)
        lut = np.maximum(np.array(raw[0xc618], np.int64) - black, 0)
        v = lut[a]
    else:
        v = np.maximum(np.frombuffer(b, '<u2', W * H, so).reshape(H, W).astype(np.int64) - black, 0)
    clip = ((white - black) * 922) >> 10
    p = v[2:-2, 2:-2]
    nb = [v[2 + dy:H - 2 + dy, 2 + dx:W - 2 + dx] for dy, dx in ((0, -2), (0, 2), (-2, -2), (-2, 0), (-2, 2), (2, -2), (2, 0), (2, 2))]
    hot = np.ones_like(p, bool); dark = np.ones_like(p, bool)
    for n in nb:
        hot &= (n < clip) & (n + (n >> 2) + 24 < p)
        dark &= (n < clip) & (n > 200) & (p < n - (n >> 2) - 24)
    ys, xs = np.nonzero(hot | dark)
    keys = ((ys + 2 + DNG_TO_SENSOR[1]) << 16) + xs + 2 + DNG_TO_SENSOR[0]
    keys = np.sort(keys)
    if len(keys) >= CAP:
        return None
    return keys.astype(np.int64)


def ref(paths, old=None):
    """-> (list of sensor words after voting + union with old, error)"""
    import numpy as np
    from collections import Counter
    lists = []
    for p in paths:
        k = ref_frame(p)
        if k is None:
            return None, ERR_FLAT
        lists.append(k)
    c = Counter()
    for l in lists:
        c.update(l.tolist())
    vote = sorted(k for k, n in c.items() if n >= 2)[:MAX_POINTS]
    allp = sorted(set(old or []) | set(vote))[:MAX_POINTS]
    return allp, 0


def pixmap_bin(words):
    return struct.pack('<II', MAGIC, len(words)) + b''.join(struct.pack('<I', w) for w in words)


if __name__ == '__main__':
    cmd = sys.argv[1:2]
    if cmd == ['mod']:
        build_mod(sys.argv[2], sys.argv[3], os.path.join(ROOT, 'work', 'unpacked'))
    elif cmd == ['ref']:
        old = None
        if len(sys.argv) > 5:
            bb = open(sys.argv[5], 'rb').read(); n = struct.unpack_from('<I', bb, 4)[0]
            old = list(struct.unpack_from(f'<{n}I', bb, 8))
        w, err = ref(sys.argv[2:5], old)
        print('error', err) if err else print(len(w), 'points', [(x & 0xffff, x >> 16) for x in w][:40])
    elif cmd == ['card']:
        pts = pixfix.points()
        words = sorted((y & 0xffff) << 16 | x for x, y in pts)
        open(sys.argv[2], 'wb').write(pixmap_bin(words))
        print('wrote', sys.argv[2], len(words), 'points')
    else:
        print(__doc__)
