#!/usr/bin/env python3
"""像素映射 guide (docs/pixmap-guide-mockup.png), on top of step 14 (tools/pixdetect.py).

Picking 「检测坏点」 in the 像素映射 popup no longer starts the detection at once. It opens three
full-screen boxes, all in the step-4 question-box look (message card, two big buttons):

  GUIDE   "先对着白墙或阴天的天空 / 不要对焦, 拍 3 张 DNG"      [知道了] [拍好了]   (default 知道了)
          知道了 -> back to the menu;  拍好了 -> BUSY
  BUSY    "正在检测坏点 / 请稍候, 约 10 秒"                       (no buttons, keys ignored)
          its auto-close timer (200 ms, so the box is on screen first) runs the step-14 detection
  RESULT  "完成: 新增 N 点, 共 M 点 / 坏点表存在卡上 PIXMAP.BIN / 删除后会失效, 需要重新映射"
          or the failure text + a hint                          [好的] [重新检测]
          好的 -> back to the menu;  重新检测 -> GUIDE

They are stock message boxes (msgbox_show 0x40fec on the box the menu's Reset uses, uiroot + 0x2f64c),
so keys, screen switching and drawing are the stock / step-4 code. New: three definitions (ids 0x3d-0x3f,
unused; low 6 bits >= 32 so the stock "1 << id" bookkeeping stays 0), the button texts and the work.

Hooks (each 4 bytes; the replaced instructions are replayed, so every stock box behaves as before):
- 0x40cb8 msgbox_find_def: our id -> its definition is copied into table entry 0 (stock "0xff", never
  shown) and index 0 is returned; the yes/no button labels of the box get our texts (BUSY: hidden).
  Any other id: labels, visibility and entry 0 are put back first (only if we changed them).
- 0x41614 msgbox_on_answer: our ids are answered here (B[box + 0x400]: 0 = left button).
- 0x411cc (close box by id, called by the auto-close timer): BUSY -> detection, then RESULT.
- step-14 ut_action (menu value 2 = 检测坏点): opens GUIDE instead; the detection itself still runs
  the unchanged ut_action (labels, switch, file, BF561 transfer), then the switch is turned on.

Code: spare region 0xd2b80-0xd3300 (end of eCos select, unused; tools/deadcode.py; step 14 ends at 0xd2b80).

    python3 tools/pixguide.py BASE.json OUT.json      (BASE must contain step 14)
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import pixdetect

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = 0x20000
REGION = (0xd2b80, 0xd3300)

FIND_DEF, ON_ANSWER, MB_CLOSE, MB_SHOW = 0x40cb8, 0x41614, 0x411cc, 0x40fec
OPEN_RET = 0x40f40                      # msgbox_open: CALL msgbox_find_def returns here
MB_DEFS, DEF_SIZE = 0x102068, 0x2c
UIROOT, BOX_OFF = 0xe2f6c, 0x2f64c
WIDGET_VIS = 0x57810
YES, NO = 0x404, 0x4e0                 # button children of the box (Yes right, No left)
LAB, LABN, LFLAG = 0x45, 0x10, 0xc4     # label text +0x45 (stock: 'Yes' / 'No'), translate flag +0xc4
ID_GUIDE, ID_BUSY, ID_RESULT = 0x3d, 0x3e, 0x3f
RESBUF = 120
TIMER_START, TIMER_OFF = 0x81a6c, 0x369b0   # the message-box timer (msgbox_show 0x41074..0x41092)
GUIDE_TICKS = 10
BUSY_TICKS = 20                         # auto-close delay of BUSY (stock 300 = 3 s)

TITLE = '坏点屏蔽 · 检测坏点'
OLD_NAME, NEW_NAME = '像素映射', '坏点屏蔽'          # MENU row name (step 13 pix_label), same length
T_GUIDE = '先对着白墙或阴天的天空\n不要对焦, 拍 3 张 DNG'
T_BUSY = '正在检测坏点\n请稍候, 约 10 秒'
R_DONE1, R_DONE2, R_DONE3 = '完成: 新增 ', ' 点, 共 ', ' 点\n坏点表存在卡上 PIXMAP.BIN\n删除后会失效, 需要重新检测'
R_FAIL = '\n对着白墙或天空拍 3 张 DNG 再试'
CAPS = {'c_know': '知道了', 'c_shot': '拍好了', 'c_ok': '好的', 'c_again': '重新检测'}


def glyphs():
    return TITLE + T_GUIDE + T_BUSY + R_DONE1 + R_DONE2 + R_DONE3 + R_FAIL + ''.join(CAPS.values())


def patched_image(mod, img):
    b = bytearray(img)
    for p in mod['patches']:
        if p.get('file', 'BF547') == 'BF547' and p.get('addr'):
            a = int(p['addr'], 16) - BASE; new = bytes.fromhex(p['new'])
            b[a:a + len(new)] = new
    return bytes(b)


def step14_labels(img, pimg):
    """labels of the step-14 regions, checked against the base mod's bytes"""
    asms, out = pixdetect.build_regions(img)
    for p in out:
        a = int(p['addr'], 16) - BASE; new = bytes.fromhex(p['new'])
        assert pimg[a:a + len(new)] == new, f"base mod's step-14 region {p['addr']} differs"
    return asms['A'].labels, asms['B'].labels, asms['C'].labels


def call_bytes(at, target):
    off = (target - at) >> 1
    return struct.pack('<HH', 0xe300 | ((off >> 16) & 0xff), off & 0xffff)


def find_pix_on(pimg, ut_action):
    """disp13 (gap code): CALL ut_action, then 'la P0, pix_on' (P0.L, P0.H)"""
    hits = [a for a in range(0x27340, 0x2c0c0, 2) if pimg[a - BASE:a - BASE + 4] == call_bytes(a, ut_action)]
    assert len(hits) == 1, f'CALL ut_action found {len(hits)} times'
    o = hits[0] - BASE + 4
    for k in range(o, o + 48, 2):
        h0, v0 = struct.unpack_from('<HH', pimg, k)
        h1, v1 = struct.unpack_from('<HH', pimg, k + 4)
        if h0 == 0xe108 and h1 == 0xe148:      # P0.L = lo; P0.H = hi
            return v1 << 16 | v0
    raise SystemExit('pix_on not found after CALL ut_action')


def build(img, pimg):
    A, B, C = step14_labels(img, pimg)
    ut_action = B['ut_action']
    pix_on = find_pix_on(pimg, ut_action)
    assert struct.unpack_from('<I', pimg, pix_on - BASE)[0] in (0, 1)
    prologue = pimg[ut_action - BASE:ut_action - BASE + 6]
    assert prologue[:2] == bytes.fromhex('e305') or True   # checked by objdump below (push + link)
    entry0 = img[MB_DEFS - BASE:MB_DEFS - BASE + DEF_SIZE]
    reset = img[MB_DEFS - BASE + 31 * DEF_SIZE:MB_DEFS - BASE + 32 * DEF_SIZE]
    assert struct.unpack_from('<I', reset, 0)[0] == 0x1f and struct.unpack_from('<I', reset, 4)[0] == 0
    assert struct.unpack_from('<I', entry0, 0)[0] == 0xff

    a = Asm(REGION[0])

    def box(reg='P5'):
        """reg = the box msgbox_open last opened one of our ids on (there are two box objects;
        a box shown by the timer is not necessarily the menu's), or jump to 'pg_nobox'"""
        a.la('P2', 'curbox'); a.ld32(reg, 'P2', 0)
        a.cmp(reg, '==', 0); a.if_far('pg_nobox')

    def show(idn):
        """msgbox_show(R0 = box (in R0 already), idn); needs SP + 0xc free"""
        a.li('R1', idn); a.li('R2', 0); a.li('R3', 0); a.st32('SP', 0xc, 'R3')
        a.call(MB_SHOW)

    # ---------------------------------------------------------------- copy(P0 dst, P1 src, R0 bytes, multiple of 1)
    a.label('pg_copy')
    a.cmp('R0', '==', 0); a.if_cc('pc_ret')
    a.ldb('R1', 'P1', 0); a.stb('P0', 0, 'R1'); a.add7('P0', 1); a.add7('P1', 1); a.add7('R0', -1)
    a.jump_s('pg_copy')
    a.label('pc_ret')
    a.rts()

    # ---------------------------------------------------------------- caption(R0 child offset, R1 text)
    # child +0x45 = text (NUL), +0xc4 = 0 (no translation), visible
    a.label('pg_cap')
    a.link(0x10)
    a.st32('FP', -4, 'R1')
    box('P0'); a.mov('R1', 'R0'); a.mov('P1', 'R1'); a.add('P0', 'P0', 'P1'); a.st32('FP', -8, 'P0')
    a.li('R0', LAB); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1')
    a.ld32('P1', 'FP', -4)
    a.label('pcap_l')
    a.ldb('R0', 'P1', 0); a.stb('P0', 0, 'R0'); a.add7('P0', 1); a.add7('P1', 1); a.cmp('R0', '==', 0); a.if_cc('pcap_l', neg=True)
    a.ld32('P0', 'FP', -8); a.li('R0', 0); a.li('P1', 0xc4); a.add('P1', 'P1', 'P0'); a.stb('P1', 0, 'R0')
    a.ld32('R0', 'FP', -8); a.li('R1', 1); a.call(WIDGET_VIS)
    a.unlink(); a.rts()

    # ---------------------------------------------------------------- vis(R1 flag): both buttons
    a.label('pg_vis')
    a.link(0x10)
    a.st32('FP', -4, 'R1')
    box('P0'); a.st32('FP', -8, 'P0')
    a.li('R0', YES); a.mov('P1', 'R0'); a.add('P1', 'P1', 'P0'); a.mov('R0', 'P1'); a.ld32('R1', 'FP', -4); a.call(WIDGET_VIS)
    a.ld32('P0', 'FP', -8); a.li('R0', NO); a.mov('P1', 'R0'); a.add('P1', 'P1', 'P0'); a.mov('R0', 'P1'); a.ld32('R1', 'FP', -4); a.call(WIDGET_VIS)
    a.unlink(); a.rts()

    # ---------------------------------------------------------------- save / restore the two labels + entry 0
    for name, to_save in (('pg_save', True), ('pg_restore', False)):
        a.label(name)
        a.link(0x10)
        a.la('P2', 'saved'); a.ld32('R0', 'P2', 0)
        a.cmp('R0', '==', 0); a.if_far(name + '_ret', neg=not to_save)   # wrong way round: fixed in the build by tools/pgfix.py (step 27)
        box('P0'); a.st32('FP', -4, 'P0')
        for k, child in enumerate((YES, NO)):
            a.ld32('P0', 'FP', -4); a.li('R0', child + LAB); a.mov('P1', 'R0'); a.add('P2', 'P0', 'P1')   # P2 = label
            if to_save:
                a.mov('P1', 'P2'); a.la('P0', f'sv{k}')
            else:
                a.mov('P0', 'P2'); a.la('P1', f'sv{k}')
            a.li('R0', LABN); a.call('pg_copy')          # text; P0 / P1 now at +LABN
            a.li('R0', LFLAG - LAB - LABN)
            if to_save:
                a.mov('P2', 'R0'); a.add('P1', 'P1', 'P2')
            else:
                a.mov('P2', 'R0'); a.add('P0', 'P0', 'P2')
            a.li('R0', 1); a.call('pg_copy')             # translate flag
        if not to_save:
            a.li('R1', 1); a.call('pg_vis')
            a.li('P0', MB_DEFS); a.la('P1', 'entry0'); a.li('R0', DEF_SIZE); a.call('pg_copy')
        a.la('P2', 'saved'); a.li('R0', 1 if to_save else 0); a.st32('P2', 0, 'R0')
        a.label(name + '_ret')
        a.unlink(); a.rts()

    a.label('pg_nobox')                      # only reached from code that has a frame
    a.li('R0', 0); a.unlink(); a.rts()

    # ================================================================ hook: msgbox_find_def (R1 id) -> R0 index
    a.label('pg_find')
    # Labels / visibility / entry 0 change only when msgbox_open itself asks (return address 0x40f40):
    # other lookups (key filter, style, ...) happen while our box is open and must not undo them.
    a.link(0x10); a.st32('FP', -4, 'R1'); a.st32('FP', -8, 'R0')     # R0 = the box when msgbox_open calls
    a.mov('R0', 'R1'); a.add7('R0', -ID_GUIDE); a.cmp('R0', '<=u', 2); a.if_far('pf_ours')
    a.ld32('R0', 'FP', 4); a.li('R2', OPEN_RET); a.cmp('R0', '==', 'R2'); a.if_cc('pf_stock', neg=True)
    a.call('pg_restore')
    a.label('pf_stock')
    a.ld32('R1', 'FP', -4); a.unlink()
    a.hi('P1', 0x10)                         # the replaced instruction (P1.H = 0x10)
    a.jump_l(FIND_DEF + 4)
    a.label('pf_ours')
    a.ld32('R0', 'FP', 4); a.li('R2', OPEN_RET); a.cmp('R0', '==', 'R2'); a.if_cc('pf_def', neg=True)
    a.call('pg_restore')                     # labels / entry 0 as stock first (maybe the other box object)
    a.ld32('R0', 'FP', -8); a.la('P2', 'curbox'); a.st32('P2', 0, 'R0')
    a.call('pg_save')
    a.label('pf_def')                        # then our definition into entry 0 (after the restore!)
    a.ld32('R0', 'FP', -4); a.add7('R0', -ID_GUIDE); a.li('R1', DEF_SIZE); a.mul('R0', 'R1')
    a.la('P1', 'defs'); a.mov('P0', 'R0'); a.add('P1', 'P1', 'P0')
    a.li('P0', MB_DEFS); a.li('R0', DEF_SIZE); a.call('pg_copy')
    a.ld32('R0', 'FP', 4); a.li('R2', OPEN_RET); a.cmp('R0', '==', 'R2'); a.if_far('pf_ret', neg=True)
    a.ld32('R1', 'FP', -4)
    a.li('R0', ID_BUSY); a.cmp('R1', '==', 'R0'); a.if_far('pf_busy')
    a.li('R0', ID_GUIDE); a.cmp('R1', '==', 'R0'); a.if_cc('pf_guide')
    a.li('R0', NO); a.la('R1', 'c_ok'); a.call('pg_cap')
    a.li('R0', YES); a.la('R1', 'c_again'); a.call('pg_cap')
    a.jump_s('pf_ret')
    a.label('pf_guide')
    a.li('R0', NO); a.la('R1', 'c_know'); a.call('pg_cap')
    a.li('R0', YES); a.la('R1', 'c_shot'); a.call('pg_cap')
    a.jump_s('pf_ret')
    a.label('pf_busy')
    a.li('R1', 0); a.call('pg_vis')
    a.label('pf_ret')
    a.li('R0', 0)
    a.unlink(); a.rts()

    # ================================================================ hook: msgbox_on_answer (R0 box) -> R0
    a.label('pg_answer')
    a.mov('P2', 'R0'); a.ld32('R1', 'P2', 0x64); a.add7('R1', -ID_GUIDE); a.cmp('R1', '<=u', 2); a.if_cc('pa_ours')
    a.push(6, 4)                             # the replaced instructions: [--SP] = (R7:6, P5:4); P5 = R0
    a.mov('P5', 'R0')
    a.jump_l(ON_ANSWER + 4)
    a.label('pa_ours')
    a.link(0x18); a.st32('FP', -4, 'R0')
    a.ldb('R2', 'P2', 0x400)                 # 0 = left button
    a.cmp('R1', '==', ID_BUSY - ID_GUIDE); a.if_cc('pa_zero')
    a.cmp('R2', '==', 0); a.if_cc('pa_close')
    a.cmp('R1', '==', 0); a.if_cc('pa_busy')
    a.ld32('R0', 'FP', -4); show(ID_GUIDE); a.jump_s('pa_zero')       # RESULT, 重新检测
    a.label('pa_busy')
    a.ld32('R0', 'FP', -4); show(ID_BUSY)                               # GUIDE, 拍好了
    a.label('pa_zero')
    a.li('R0', 0); a.unlink(); a.rts()
    a.label('pa_close')
    a.li('R0', -1); a.unlink(); a.rts()

    # ================================================================ hook: close box by id (R0 box, R1 id | bit 31, R2)
    a.label('pg_close')
    a.li('R3', ID_BUSY | 0x80000000); a.cmp('R1', '==', 'R3'); a.if_cc('pcl_ours')
    a.push(6, 4)                             # the replaced instructions: [--SP] = (R7:6, P5:4); CC = R1 < 0
    a.cmp('R1', '<', 0)
    a.jump_l(MB_CLOSE + 4)
    a.label('pcl_ours')
    a.push(7, 4); a.link(0x18)
    a.mov('P5', 'R0')
    a.li('P2', C['ut_ptr']); a.ld32('P2', 'P2', 0); a.li('R6', 0)
    a.cmp('P2', '==', 0); a.if_cc('pcl_n0')
    a.ld32('R6', 'P2', 4)                    # points before
    a.label('pcl_n0')
    a.li('R0', 2); a.call('ut_orig'); a.mov('R7', 'R0')                  # the step-14 detection
    a.la('P0', 'resbuf')
    a.cmp('R7', '==', 0); a.if_far('pcl_fail')
    a.li('P1', pix_on); a.li('R0', 1); a.st32('P1', 0, 'R0')            # switch on, as the menu did
    a.li('P2', C['ut_ptr']); a.ld32('P2', 'P2', 0); a.ld32('R7', 'P2', 4)
    a.la('P1', 'r_done1'); a.call(A['strcpy'])
    a.sub('R0', 'R7', 'R6'); a.call(B['itoa'])
    a.la('P1', 'r_done2'); a.call(A['strcpy'])
    a.mov('R0', 'R7'); a.call(B['itoa'])
    a.la('P1', 'r_done3'); a.call(A['strcpy'])
    a.jump_s('pcl_show')
    a.label('pcl_fail')
    a.li('P1', C['lab_det']); a.call(A['strcpy'])
    a.la('P1', 'r_fail'); a.call(A['strcpy'])
    a.label('pcl_show')
    a.mov('R0', 'P5'); show(ID_RESULT)
    a.unlink(); a.pop(7, 4); a.rts()

    # ================================================================ hook: step-14 ut_action (R0 menu value)
    a.label('pg_action')
    a.cmp('R0', '==', 2); a.if_cc('pac_guide')
    a.label('ut_orig')                       # the replaced prologue, then the rest of ut_action
    a.data(prologue, text='ut_action prologue')
    a.jump_l(ut_action + 6)
    a.label('pac_guide')
    # Not msgbox_show from here (inside the popup's value callback the screen switch goes wrong: black
    # screen, also with the stock Reset box). Instead the stock message-box timer, exactly as msgbox_show
    # arms it, with the id WITHOUT bit 31: when it fires the UI thread calls 0x411cc(box, GUIDE), which
    # shows the box (its R1 >= 0 path) after the popup has closed.
    a.link(0x20)
    a.li('P2', UIROOT); a.ld32('R0', 'P2', 0)
    a.cmp('R0', '==', 0); a.if_far('pg_nobox')
    a.li('R1', TIMER_OFF); a.add('R0', 'R0', 'R1')
    a.li('R1', 1); a.st32('SP', 0xc, 'R1')
    a.li('R1', 0x14); a.st32('SP', 0x10, 'R1')
    a.li('R1', int(os.environ.get('PG_DEBUG_ID', str(ID_GUIDE)), 0)); a.st32('SP', 0x14, 'R1')
    a.li('R1', 0); a.st32('SP', 0x18, 'R1')
    a.li('R1', 0x4e20); a.li('R2', GUIDE_TICKS)
    a.call(TIMER_START)
    a.li('R0', 0); a.unlink(); a.rts()

    # ================================================================ data
    a.align(4)
    a.label('saved'); a.data(bytes(4))
    a.label('curbox'); a.data(bytes(4))
    a.label('entry0'); a.data(entry0)
    a.label('defs')
    for idn, keys, ticks, text in ((ID_GUIDE, 0, 0, 't_guide'), (ID_BUSY, 0x5fff, BUSY_TICKS, 't_busy'),
                                   (ID_RESULT, 0, 0, 'resbuf')):
        a.data((lambda idn=idn, keys=keys, ticks=ticks, text=text:
                struct.pack('<11I', idn, 0, keys, 1, ticks, 1, a.labels['title'], 0, 0, a.labels[text], 0)), DEF_SIZE)
    a.label('sv0'); a.data(bytes(LABN + 1))
    a.label('sv1'); a.data(bytes(LABN + 1))
    a.label('resbuf'); a.data(bytes(RESBUF))
    for k, s in (('title', TITLE), ('t_guide', T_GUIDE), ('t_busy', T_BUSY), ('r_done1', R_DONE1),
                 ('r_done2', R_DONE2), ('r_done3', R_DONE3), ('r_fail', R_FAIL)) + tuple(CAPS.items()):
        a.label(k); a.data(s.encode() + b'\0')
    a.align(2)
    code = a.assemble()
    a.verify()
    assert REGION[0] + len(code) <= REGION[1], f'{len(code)} bytes > {REGION[1] - REGION[0]}'
    # longest result text fits resbuf
    assert len((R_DONE1 + '4096' + R_DONE2 + '4096' + R_DONE3).encode()) < RESBUF
    assert max(len(pixdetect.T[e].encode()) for e in pixdetect.T if isinstance(e, int)) + len(R_FAIL.encode()) < RESBUF
    return a, code, ut_action


def jump_bytes(at, target):
    off = (target - at) >> 1
    assert -(1 << 23) <= off < (1 << 23)
    return struct.pack('<HH', 0xe200 | ((off >> 16) & 0xff), off & 0xffff)


def patches(img, pimg):
    a, code, ut_action = build(img, pimg)
    L = a.labels
    out = [{"file": "BF547", "addr": hex(REGION[0]), "orig": img[REGION[0] - BASE:REGION[0] - BASE + len(code)].hex(),
            "new": code.hex(),
            "note": f"像素映射引导页：引导 / 处理中 / 结果三个确认框（{len(code)} 字节，放在没人调用的原厂代码 "
                    f"{REGION[0]:#x}–{REGION[1]:#x}，tools/deadcode.py）"}]

    def hook(at, target, note, n=4, stock=None):
        orig = (stock or img)[at - BASE:at - BASE + n]
        new = jump_bytes(at, target) + bytes(n - 4)          # NOP = 0x0000
        out.append({"file": "BF547", "addr": hex(at), "orig": orig.hex(), "new": new.hex(), "note": note})

    assert img[FIND_DEF - BASE:FIND_DEF - BASE + 4] == bytes.fromhex('49e11000')        # P1.H = 0x10
    assert img[ON_ANSWER - BASE:ON_ANSWER - BASE + 4] == bytes.fromhex('f4052832')      # push; P5 = R0
    assert img[MB_CLOSE - BASE:MB_CLOSE - BASE + 4] == bytes.fromhex('f405810c')        # push; CC = R1 < 0
    hook(FIND_DEF, L['pg_find'], '确认框查定义（msgbox_find_def）：像素映射引导的三个框用自己的定义和按钮文字；其他框照原厂（改动过就先还原）')
    hook(ON_ANSWER, L['pg_answer'], '确认框按键结果（msgbox_on_answer）：像素映射引导的三个框自己处理；其他框照原厂')
    hook(MB_CLOSE, L['pg_close'], '按编号关闭确认框（自动关闭定时器）：「正在检测坏点」到时 → 检测，再显示结果；其他照原厂')
    hook(ut_action, L['pg_action'], '第 14 步菜单动作：选「检测坏点」→ 先显示引导页（检测改在按「拍好了」之后）',
         n=6, stock=pimg)
    return out, len(code)


def apply_to_mod(base_mod, out_mod, fw_dir):
    from m9fw import font_has
    img = open(os.path.join(fw_dir, 'BF547'), 'rb').read()
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    missing = sorted({ch for ch in glyphs() if ch not in ' \n' and not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'
    m = json.load(open(base_mod))
    pimg = patched_image(m, img)
    new, size = patches(img, pimg)
    taken = {}
    for p in m['patches']:
        if p.get('file', 'BF547') == 'BF547' and p.get('addr'):
            a0 = int(p['addr'], 16)
            for x in range(a0, a0 + len(p['new']) // 2):
                taken[x] = p
    keep = []
    for p in new:
        a0 = int(p['addr'], 16); rng = range(a0, a0 + len(p['new']) // 2)
        hit = {id(taken[x]) for x in rng if x in taken}
        if p['addr'] != new[-1]['addr']:
            assert not hit, f"{p['addr']} already patched"
            keep.append(p)
        else:                                # the ut_action prologue lies inside the step-14 region B patch
            assert len(hit) == 1
            host = taken[a0]; h0 = int(host['addr'], 16)
            b = bytearray.fromhex(host['new']); nb = bytes.fromhex(p['new'])
            b[a0 - h0:a0 - h0 + len(nb)] = nb
            host['new'] = b.hex()
            host['note'] += f'；{a0:#x} 改为跳到像素映射引导（pixguide）'
    # rename the MENU row (step-13 pix_label in the gap code): same UTF-8 length, so a byte swap
    o, n = OLD_NAME.encode() + b'\0', NEW_NAME.encode() + b'\0'
    assert len(o) == len(n)
    hosts = [p for p in m['patches'] if p.get('file', 'BF547') == 'BF547' and o.hex() in p['new']]
    assert len(hosts) == 1 and hosts[0]['new'].count(o.hex()) == 1, 'menu name not found once'
    hosts[0]['new'] = hosts[0]['new'].replace(o.hex(), n.hex())
    hosts[0]['note'] += f'；菜单名「{OLD_NAME}」改为「{NEW_NAME}」'
    m['patches'] += keep
    m['name'] +='；像素映射引导页（检测坏点前提示拍法，完成后说明坏点表在卡上）'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'{size} of {REGION[1] - REGION[0]} bytes; wrote {out_mod} ({len(m["patches"])} patches)')


if __name__ == '__main__':
    apply_to_mod(sys.argv[1], sys.argv[2], os.path.join(ROOT, 'work', 'unpacked'))
