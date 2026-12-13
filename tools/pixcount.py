#!/usr/bin/env python3
"""Step 36: first 检测坏点 on a card without a defect table: the result page now appears, and the
坏点屏蔽 popup always lists exactly its options (bugs since step 24, tools/pixopts.py; found while testing
step 35, 2026-12-13).

What was wrong (emulator, traced):
- Step 24 offers 「开启」 only when there is a table: no table -> the option list of the 坏点屏蔽 row is
  [关闭, 检测坏点] (2 entries), with a table [关闭, 开启 N点, 检测坏点] (3). The list is rewritten by
  po_labels (step-24 pre-hook of set_labels) after every card mount and every detection.
- The stock MENU row widget (ctor 0x53aec) counts the options ONCE when it is built: row + 0x4c, and its
  popup (ctor 0x550a8, embedded at row + 0x50) again at popup + 0x4c = row + 0x9c. The rows are part of
  the permanent UI object, so later list changes were never seen:
  * built before the card was read (3) but no table: the popup had an empty third row (label NULL);
  * no table (2) and then a successful 检测坏点: the popup showed 关闭 / 开启 N点 only (检测坏点 gone)
    until power off.
- And on that first detection the result box was never painted: 「正在检测坏点」 stayed on screen
  (keys still worked, the table WAS written; pressing a key showed the result). No repaint request
  (screen object vt+0x18 = 0x48a80 with 0) came after msgbox_show, unlike with a table. People could
  think it hung / did nothing.

Fix (same-length patches, code in the free end of the dead region 0x50b64-0x51140, after step 26):
- po_labels' tail (register push + LINK, 6 bytes) -> JUMP.L pc_cnt + NOP: pc_cnt finds the
  坏点屏蔽 row in the MENU list (uiroot 0x256768 + 0x22f8: count +0x2328, entries +0x2260, entry +4 id,
  +0x18 row), sets row + 0x4c and row + 0x9c to the current option count (2 or 3, from the option
  table) and clamps the popup's selected index (+0xa0 / +0xa4) below it; then the replaced push + LINK
  and JUMP.L set_labels + 6 as before. Nothing is touched when the list is empty / not sane (> 64).
- pcl_ours (pixguide: detection, then the result box): its epilogue after `CALL msgbox_show` (UNLINK)
  -> JUMP.L pc_tail: [[0xe2f6c] + 0x4398].vt+0x18(R1 = 0), the same stock call as 0x40896..0x408a4
  (only arms the repaint timer, id 20001), then the original UNLINK / pop / RTS.

    python3 tools/pixcount.py mods/m9-plus/mod-menu35.json mods/m9-plus/mod-menu36.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
import pixdetect as PD
import pixfix

BASE = 0x20000
REG = (0x50f20, 0x51140)
UIROOT, MENU_OFF = 0x256768, 0x22f8
L_COUNT, L_ENTRIES = 0x2328, 0x2260
ROW_CNT, POP_CNT, POP_SEL = 0x4c, 0x9c, (0xa0, 0xa4)
GUIDE = (0xd2b80, 0xd3300)
PO_CODE = (0x50d30, 0x50dcc)    # po_labels (step 24)
UIROOT_UI = 0xe2f6c             # the UI root object (pixguide UIROOT; its box = + 0x2f64c)
SCREEN = 0x4398                 # uiroot + 0x4398: the screen object; vtable + 0x18 = 0x48a80 (vtable slot 0xfca60):
                                # R1.B = 0 -> arm the repaint timer (id 20001), as stock 0x40896 does
MB_SHOW = 0x40fec


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'BF547'), 'rb').read()
    asms, _ = PD.build_regions(stock)
    B, C = asms['B'].labels, asms['C'].labels
    img = built_image(m)
    ut_action = B['ut_action']
    # ut_orig (pixguide): ut_action's 6-byte prologue (replaced in the image by the hook), then JUMP.L ut_action + 6
    cands = []
    for x in range(GUIDE[0], GUIDE[1], 2):
        j = Asm(x + 6); j.jump_l(ut_action + 6)
        if img[x + 6 - BASE:x + 10 - BASE] == j.assemble():
            cands.append(x)
    assert len(cands) == 1, cands
    ut_orig = cands[0]
    sites = []
    for x in range(GUIDE[0], GUIDE[1], 2):
        c = Asm(x); c.call(ut_orig)
        if img[x - BASE:x - BASE + 4] == c.assemble():
            sites.append(x)
    assert len(sites) == 1, [hex(s) for s in sites]          # the only CALL ut_orig: pcl_ours (value 2)
    site = sites[0]
    li2 = Asm(site - 2); li2.li('R0', 2)
    assert img[site - 2 - BASE:site - BASE] == li2.assemble(), 'R0 = 2 before CALL ut_orig'

    opts = C['pix_opts']
    sl = B['set_labels']
    # po_labels (step 24, tools/pixopts.py) ends with the replaced set_labels prologue + JUMP.L set_labels + 6
    po_tail = []
    for x in range(PO_CODE[0], PO_CODE[1], 2):
        t = Asm(x); t.push(4, 3); t.link(0x10); t.jump_l(sl + 6); tb = t.assemble()
        if img[x - BASE:x - BASE + len(tb)] == tb:
            po_tail.append(x)
    assert len(po_tail) == 1, po_tail
    po_tail = po_tail[0]

    a = Asm(REG[0])
    # after po_labels rewrote the option table: the MENU row of 坏点屏蔽 and its popup get the new count
    a.label('pc_cnt')
    a.li('P2', UIROOT); a.ld32('P1', 'P2', 0)
    a.cmp('P1', '==', 0); a.if_far('pcc_out')
    a.ld32('R3', 'P1', MENU_OFF + L_COUNT)
    a.li('R0', 64); a.cmp('R0', '<u', 'R3'); a.if_far('pcc_out')            # not a sane list
    a.li('R0', MENU_OFF + L_ENTRIES); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P1')
    a.li('P2', opts); a.ld32('R2', 'P2', 40); a.li('R1', 2)                 # entry 2 label: 0 -> 2 options
    a.cmp('R2', '==', 0); a.if_cc('pcc_loop')
    a.li('R1', 3)
    a.label('pcc_loop')
    a.cmp('R3', '==', 0); a.if_far('pcc_out')
    a.ld32('P2', 'P0', 0); a.add7('P0', 4); a.add7('R3', -1)
    a.cmp('P2', '==', 0); a.if_cc('pcc_loop')
    a.ld32('R0', 'P2', 4); a.li('R2', pixfix.ID_PIX); a.cmp('R0', '==', 'R2'); a.if_cc('pcc_loop', neg=True)
    a.ld32('P2', 'P2', 0x18)
    a.cmp('P2', '==', 0); a.if_far('pcc_out')
    a.st32('P2', ROW_CNT, 'R1'); a.st32('P2', POP_CNT, 'R1')
    a.mov('R2', 'R1'); a.add7('R2', -1)
    for k, off in enumerate(POP_SEL):
        a.ld32('R0', 'P2', off); a.cmp('R0', '<u', 'R1'); a.if_cc(f'pcc_s{k}')
        a.st32('P2', off, 'R2')
        a.label(f'pcc_s{k}')
    a.label('pcc_out')
    a.push(4, 3); a.link(0x10)                                   # po_labels' tail: set_labels prologue
    a.jump_l(sl + 6)
    # after the result box opened (pcl_ours tail): ask the UI root for a repaint, then pcl_ours's own epilogue
    a.label('pc_tail')
    a.li('P2', UIROOT_UI); a.ld32('R0', 'P2', 0)
    a.cmp('R0', '==', 0); a.if_cc('pct_out')
    a.li('R1', SCREEN); a.add('R0', 'R0', 'R1')                 # the screen object, as stock 0x40896..0x408a4:
    a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x18)   # its vtable + 0x18 (= 0x48a80)
    a.li('R1', 0); a.call_p('P2')
    a.label('pct_out')
    a.unlink(); a.pop(7, 4); a.rts()
    code = a.assemble(); a.verify()
    assert REG[0] + len(code) <= REG[1], len(code)
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= REG[0] or a0 >= REG[0] + len(code), f'{p["addr"]} overlaps {REG[0]:#x}'
    m['patches'].append({"file": "BF547", "addr": hex(REG[0]), "orig": stock[REG[0] - BASE:REG[0] - BASE + len(code)].hex(),
                         "new": code.hex(), "note": f"第 36 步：菜单行选项数跟着坏点表更新 + 结果框重画（{len(code)} 字节，没人调用的原厂代码）"})
    h = Asm(po_tail); h.jump_l(a.labels['pc_cnt']); h.nop(); hb = h.assemble()
    put(m, po_tail, img[po_tail - BASE:po_tail - BASE + len(hb)], hb, '第 36 步：po_labels 改完选项表 → pc_cnt（菜单行和弹窗的选项数跟着改）')
    # pcl_ours: `R0 = P5; R1 = 0x3f (RESULT); ...; CALL msgbox_show; UNLINK; (R7:7, P5:4) = [SP++]; RTS`
    shows = []
    for x in range(site, site + 0x100, 2):
        c2 = Asm(x); c2.call(MB_SHOW)
        if img[x - BASE:x - BASE + 4] == c2.assemble():
            shows.append(x)
    tail = shows[0] + 4
    ep = Asm(tail); ep.unlink(); ep.pop(7, 4); ep.rts(); ep_b = ep.assemble()
    assert img[tail - BASE:tail - BASE + len(ep_b)] == ep_b, 'pcl_ours epilogue'
    r1 = Asm(shows[0] - 10); r1.li('R1', 0x3f)
    assert img[shows[0] - 10 - BASE:shows[0] - 8 - BASE] == r1.assemble(), 'R1 = RESULT before the show'
    j = Asm(tail); j.jump_l(a.labels['pc_tail'])
    put(m, tail, img[tail - BASE:tail - BASE + 4], j.assemble(), '第 36 步：结果框打开后请求重画（pc_tail）')
    m['name'] += '；第 36 步：没有坏点表时第一次检测坏点，结果页正常显示（菜单行选项数随坏点表更新）'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'ut_orig {ut_orig:#x}, call site {site:#x}, pix_opts {opts:#x}, code {REG[0]:#x}+{len(code)}; '
          f'{len(a.listing)} instructions verified')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
