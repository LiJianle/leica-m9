#!/usr/bin/env python3
"""Step 41: the stock notice boxes in the look of the step-4 question boxes (owner, 2026-12-14:
「提示页面你检查一下有没有漏优化 ui」, e.g. 「无有效图像可以播放」). Design: docs/msgbox-mockup.png.

The message box (vtable 0xfc638, draw 0x41c60, docs/menu-impl-notes.md section 5) has four styles
(B[box + 0x48]); step 4 restyled style 0 (questions). This step does styles 1-3:
  1 notice    ("注意": no SD card, card full, no image to play, battery low, ...)  stock: black, red frame
  2 titled    (sensor cleaning "press release", dust detection, format finished)   stock: grey, black box
  3 progress  (formatting, deleting images)                                        stock: red frame + bar
New look: black screen, a header card with the title (style 1: its 「注意」 heading, style 2: the
stock header bar, drawn by step 4's hb_draw), one message card below, text centred, white.
Boxes about firmware updates stay stock (the update path is how a camera is recovered), as step 4
keeps the update question stock.

Only drawing changes. Hooks (each runs the stock code for any other box):
  0x41c8a  CALL mb_bg      -> CALL m41_bg     black + cards (else step 4's mb_bg)
  0x41e1a  CALL mb_text    -> CALL m41_text   message centred in the card (else mb_text)
  0x41ef2  CALL DRAW_TEXT  -> CALL m41_att    style 1 heading: drawn in the header card by m41_bg
  0x41f4a, 0x4206e  CALL 0x89764 (frame)  -> CALL m41_frame   no red frame
  0x42030  CALL FILL_RECT (style 2 inner black box)          -> CALL m41_fill
  hb_ours: CALL mb_ours    -> CALL m41_any    step 4's header card also for styles 2 / 3

    python3 tools/msgstyle.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import infopatch
import menupatch
from menupatch import BLACK, WHITE, CARD, ROW, RED, FONT1, DRAW_TEXT, FILL_RECT, UI_TR, VT_MB

BASE = 0x20000
REG = (0xbc84c, 0xbcbc0)                   # diag_write_* (tools/deadcode.py: never called, no pointers)
REG2 = (0xd1bec, 0xd1f10)                  # link / rename / rmdir / mkdir (same)
FRAME = 0x89764                            # stock rectangle outline
BAR = 0x5c0                                # the box's progress bar (bar gauge, draw 0x5567c; parent [bar + 0x3c])
SITES = {0x41c8a: ('mb_bg', 'm41_bg'), 0x41e1a: ('mb_text', 'm41_text'),
         0x41ef2: (DRAW_TEXT, 'm41_att'), 0x41f4a: (FRAME, 'm41_frame'),
         0x4206e: (FRAME, 'm41_frame'), 0x42030: (FILL_RECT, 'm41_fill'),
         # bar gauge draw, style 0 (R7 = bar + 0x14): whole bar red, done part green, white frame
         0x556ea: (FILL_RECT, 'm41_bar_bg'), 0x556fa: (FILL_RECT, 'm41_bar_done'), 0x5570a: (FRAME, 'm41_bar_frame')}
# ids (box + 0x64) that stay stock: update file incompatible / battery too low for update / updating /
# update successful / update failed / update file corrupt / unexpected bootloader
KEEP = (0x0a, 0x17, 0x23, 0x24, 0x25, 0x26, 0x29)
HEAD_H = 40                                # message card top below a header (as step 4: y0 + 40)
BOTTOM = 8                                 # message card bottom margin
STEP_NAME = '第 41 步：「注意」提示框、带标题的说明框、进度框改成和确认框一样的卡片样式（固件升级相关的保持原厂）'


def mod_image(m, addr, n):
    for p in m['patches']:
        if p['file'] != 'BF547':
            continue
        a = int(p['addr'], 16); b = bytes.fromhex(p['new'])
        if a <= addr and addr + n <= a + len(b):
            return b[addr - a:addr - a + n]
    return None


def put(m, addr, new, note):
    """replace bytes inside an existing patch, or add a patch over stock code"""
    for p in m['patches']:
        if p['file'] == 'BF547':
            pa = int(p['addr'], 16); b = bytearray.fromhex(p['new'])
            if pa <= addr and addr + len(new) <= pa + len(b):
                b[addr - pa:addr - pa + len(new)] = new
                p['new'] = b.hex(); p['note'] += '；' + note
                return
    raise KeyError(hex(addr))


def call_bytes(site, target):
    c = Asm(site); c.call(target); b = c.assemble(); c.verify(); return b


def build_code(L, fillr_unused=None):
    a = Asm(REG[0])
    rr, rt4, rt6, vtx = L['rr'], L['rt4'], L['rt6'], L['vtx']

    # ------------------------------------------------ m41_ours(R0 box) -> R0 = 1 for a box restyled here. Leaf: R1, R2, P2
    a.label('m41_ours')
    a.mov('P2', 'R0'); a.cmp('P2', '==', 0); a.if_cc('mo_no')
    a.ld32('R1', 'P2', 0); a.li('R2', VT_MB); a.cmp('R1', '==', 'R2'); a.if_cc('mo_no', neg=True)
    a.ld32('R1', 'P2', 0x8c); a.cmp('R1', '==', 0); a.if_cc('mo_no', neg=True)
    a.ld32('R1', 'P2', 0x48); a.cmp('R1', '==', 0); a.if_cc('mo_no')
    a.li('R2', 3); a.cmp('R1', '<=u', 'R2'); a.if_cc('mo_no', neg=True)
    a.ld32('R1', 'P2', 0x64)
    for i in KEEP:
        a.li('R2', i); a.cmp('R1', '==', 'R2'); a.if_cc('mo_no')
    a.li('R0', 1); a.rts()
    a.label('mo_no')
    a.li('R0', 0); a.rts()

    # ------------------------------------------------ m41_any(R0 box): step 4's question boxes or ours (hb_ours)
    a.label('m41_any')
    a.link(0xc); a.st32('FP', -4, 'R0')
    a.call(L['mb_ours']); a.cmp('R0', '==', 0); a.if_cc('ma_ret', neg=True)
    a.ld32('R0', 'FP', -4); a.call('m41_ours')
    a.label('ma_ret')
    a.unlink(); a.rts()

    # ------------------------------------------------ m41_head(box P4) -> R0 = 1 when a header card is shown
    # style 1: its heading [+0x80] (we draw it); others: the stock header bar shows when
    # [+0x68] != 1 and any of [+0x7c] / [+0x80] / [+0x84] is set (0x41d4a), step 4 draws it. Leaf: R1
    a.label('m41_head')
    a.ld32('R1', 'P4', 0x68); a.cmp('R1', '==', 1); a.if_cc('mh_s1', neg=True)
    a.ld32('R0', 'P4', 0x80); a.jump_s('mh_any')
    a.label('mh_s1')
    a.ld32('R0', 'P4', 0x7c); a.ld32('R1', 'P4', 0x80); a.or_('R0', 'R0', 'R1')
    a.ld32('R1', 'P4', 0x84); a.or_('R0', 'R0', 'R1')
    a.label('mh_any')
    a.cmp('R0', '==', 0); a.li('R0', 0); a.if_cc('mh_ret')
    a.li('R0', 1)
    a.label('mh_ret')
    a.rts()

    # ------------------------------------------------ m41_top(box P4) -> R0 = message card top. Leaf: R1
    a.label('m41_top')
    a.link(0)
    a.call('m41_head'); a.ld32('R1', 'P4', 0x18)
    a.cmp('R0', '==', 0); a.li('R0', 2); a.if_cc('mt_no')
    a.li('R0', HEAD_H)
    a.label('mt_no')
    a.add('R0', 'R0', 'R1')
    a.unlink(); a.rts()

    # ================================================================ background (call at 0x41c8a)
    # in: R0 canvas, R1 rect (box + 0x14), R2 colour; P4 = the box
    a.label('m41_bg')
    a.push(4, 3); a.link(0x28)
    a.mov('R5', 'R0'); a.mov('R6', 'R1'); a.mov('R7', 'R2')
    a.mov('R0', 'P4'); a.call('m41_ours')
    a.cmp('R0', '==', 0); a.if_cc('mb_ours41', neg=True)
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.mov('R2', 'R7'); a.unlink(); a.pop(4, 3); a.jump_l(L['mb_bg'])
    a.label('mb_ours41')
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.li('R2', BLACK); a.call(FILL_RECT)
    # style 1 heading: a header card like step 4's hb_draw, on the header bar's rect (box + 0x90)
    a.ld32('R0', 'P4', 0x68); a.cmp('R0', '==', 1); a.if_far('mb_card', neg=True)
    a.ld32('R0', 'P4', 0x80); a.cmp('R0', '==', 0); a.if_far('mb_card')
    a.li('P5', 0x90); a.add('P5', 'P5', 'P4')
    a.ld32('R5', 'P5', 0x14); a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x1c); a.ld32('R0', 'P5', 0x20)
    a.st32('FP', -0x14, 'R0')
    a.li('R4', CARD)
    a.mov('R0', 'R5'); a.add7('R0', 2); a.mov('R1', 'R6'); a.add7('R1', 2)
    a.sub('R2', 'R7', 'R5'); a.add7('R2', -9); a.ld32('R3', 'FP', -0x14); a.sub('R3', 'R3', 'R6'); a.add7('R3', -2)
    a.li('P0', rt4); a.call(rr)
    a.ld32('R0', 'P4', 0x80); a.call(UI_TR)
    a.mov('R1', 'R5'); a.add7('R1', 10); a.mov('R2', 'R6'); a.add7('R2', 2); a.ld32('R3', 'FP', -0x14)
    a.li('R4', WHITE); a.li('P0', FONT1); a.li('P1', 7); a.li('P2', 320); a.call(vtx)
    # message card: below the header (or from the top), down to BOTTOM above the box's bottom
    a.label('mb_card')
    a.call('m41_top'); a.mov('R1', 'R0')
    a.ld32('R3', 'P4', 0x20); a.sub('R3', 'R3', 'R1'); a.add7('R3', -BOTTOM)
    a.ld32('R0', 'P4', 0x14); a.add7('R0', 2)
    a.ld32('R2', 'P4', 0x1c); a.ld32('R4', 'P4', 0x14); a.sub('R2', 'R2', 'R4'); a.add7('R2', -9)
    a.li('R4', CARD); a.li('P0', rt6); a.call(rr)
    a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()

    # ================================================================ message text (call at 0x41e1a)
    # in: R0 canvas, R1 text, R2 rect, [SP + 0xc] font, [SP + 0x10] colour, [SP + 0x14] flags; P4 = the box
    a.label('m41_text')
    a.link(0x40)
    a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R2')
    a.mov('R0', 'P4'); a.call('m41_ours')
    a.cmp('R0', '==', 0); a.if_cc('mt_ours', neg=True)
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -0xc); a.unlink(); a.jump_l(L['mb_text'])
    a.label('mt_ours')
    a.ld32('R0', 'P4', 0x14); a.add7('R0', 12); a.st32('FP', -0x20, 'R0')
    a.ld32('R0', 'P4', 0x1c); a.add7('R0', -19); a.st32('FP', -0x18, 'R0')
    a.ld32('R0', 'P4', 0x48); a.cmp('R0', '==', 3); a.if_cc('mt_card', neg=True)
    # progress box: centred between the card top and the bar
    a.li('P2', BAR); a.add('P2', 'P2', 'P4'); a.ld32('R0', 'P2', 0x18); a.add7('R0', -4); a.st32('FP', -0x14, 'R0')
    a.jump_s('mt_top')
    a.label('mt_card')
    a.ld32('R0', 'P4', 0x20); a.add7('R0', -(BOTTOM + 4)); a.st32('FP', -0x14, 'R0')
    a.label('mt_top')
    a.call('m41_top'); a.add7('R0', 4); a.st32('FP', -0x1c, 'R0')
    a.li('R0', 0xf); a.st32('SP', 0x14, 'R0')
    a.ld32('R0', 'FP', 8 + 0xc); a.st32('SP', 0xc, 'R0')
    a.li('R0', WHITE); a.st32('SP', 0x10, 'R0')
    a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.mov('R2', 'FP'); a.add7('R2', -0x20)
    a.call(DRAW_TEXT)
    a.unlink(); a.rts()

    return a


def build_code2(L):
    """second region: stock drawing skipped / recoloured for our boxes"""
    a = Asm(REG2[0])
    # P4 = the box at these message box call sites
    for lab, stock in (('m41_att', DRAW_TEXT), ('m41_frame', FRAME), ('m41_fill', FILL_RECT)):
        a.label(lab)
        a.link(0x10)
        a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R2')
        a.mov('R0', 'P4'); a.call(L['m41_ours'])
        a.cmp('R0', '==', 0); a.if_cc(lab + '_skip', neg=True)
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -0xc); a.unlink(); a.jump_l(stock)
        a.label(lab + '_skip')
        a.li('R0', 0); a.unlink(); a.rts()
    # bar gauge draw: R7 = bar + 0x14, the bar's parent [bar + 0x3c] is the box
    for lab, stock, colour in (('m41_bar_bg', FILL_RECT, ROW), ('m41_bar_done', FILL_RECT, RED), ('m41_bar_frame', FRAME, None)):
        a.label(lab)
        a.link(0x10)
        a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1'); a.st32('FP', -0xc, 'R2')
        a.mov('P2', 'R7'); a.ld32('R0', 'P2', 0x3c - 0x14); a.call(L['m41_ours'])
        a.cmp('R0', '==', 0)
        a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.ld32('R2', 'FP', -0xc)
        if colour is None:
            a.if_cc(lab + '_skip', neg=True)
            a.unlink(); a.jump_l(stock)
            a.label(lab + '_skip')
            a.li('R0', 0); a.unlink(); a.rts()
        else:
            a.if_cc(lab + '_go')
            a.li('R2', colour)
            a.label(lab + '_go')
            a.unlink(); a.jump_l(stock)
    return a


def build(base_mod, out_mod):
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    img = open(os.path.join(root, 'work', 'unpacked', 'BF547'), 'rb').read()
    a0 = infopatch.build(img); a0.assemble()
    menupatch.SET_POPUP_C = True
    a6 = menupatch.patches(img, 6)[0]; a6.assemble()
    L = a6.labels
    m = json.load(open(base_mod))
    for p in m['patches']:
        if p['file'] == 'BF547':
            pa = int(p['addr'], 16); n = len(p['new']) // 2
            for lo, hi in (REG, REG2):
                assert pa >= hi or pa + n <= lo, f'space at {lo:#x} used by {p["addr"]}'
    # every site must still hold the call this step expects (step 4's hooks or stock)
    for site, (old, _) in SITES.items():
        want = call_bytes(site, L[old] if isinstance(old, str) else old)
        have = mod_image(m, site, 4) or img[site - BASE:site - BASE + 4]
        assert have == want, f'{site:#x}: {have.hex()} != {want.hex()}'
    hb_call = None
    for x in range(L['hb_ours'], L['hb_draw'], 2):
        if mod_image(m, x, 4) == call_bytes(x, L['mb_ours']):
            hb_call = x
    assert hb_call, 'CALL mb_ours not found in hb_ours'

    a = build_code(L)
    code = a.assemble(); a.verify()
    assert REG[0] + len(code) <= REG[1], f'code {len(code)} B does not fit'
    b = build_code2(dict(L, **a.labels))
    code2 = b.assemble(); b.verify()
    assert REG2[0] + len(code2) <= REG2[1], f'code2 {len(code2)} B does not fit'
    labels = dict(a.labels, **b.labels)
    for site, (_, new) in SITES.items():
        nb = call_bytes(site, labels[new])
        if mod_image(m, site, 4) is not None:
            put(m, site, nb, f'第 41 步：{site:#x} 改调 {new}')
        else:
            m['patches'].append({'file': 'BF547', 'addr': hex(site), 'orig': img[site - BASE:site - BASE + 4].hex(),
                                 'new': nb.hex(), 'note': f'第 41 步：提示框 {site:#x} 改调 {new}'})
    put(m, hb_call, call_bytes(hb_call, a.labels['m41_any']), '第 41 步：hb_ours 改调 m41_any（提示框也画顶栏卡片）')
    m['patches'].append({'file': 'BF547', 'addr': hex(REG[0]), 'orig': img[REG[0] - BASE:REG[0] - BASE + len(code)].hex(),
                         'new': code.hex(), 'note': f'第 41 步：提示框卡片样式（{len(code)} 字节，原 diag_write_*）'})
    m['patches'].append({'file': 'BF547', 'addr': hex(REG2[0]), 'orig': img[REG2[0] - BASE:REG2[0] - BASE + len(code2)].hex(),
                         'new': code2.hex(), 'note': f'第 41 步：提示框里不画的原厂边框 / 进度条换色（{len(code2)} 字节，原 link / rename / rmdir / mkdir）'})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'code {REG[0]:#x}+{len(code)} (room {REG[1] - REG[0]}), {REG2[0]:#x}+{len(code2)} (room {REG2[1] - REG2[0]}); '
          f'hb_ours call {hb_call:#x}; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
