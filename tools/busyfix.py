#!/usr/bin/env python3
"""Step 23: the 「正在检测坏点」 box (tools/pixguide.py BUSY) showed two empty button frames.

pixguide hides both buttons of the box (widget visible flag B[button + 0x44] = 0, 0x57810), but the
question-box button draw of step 4 (tools/menupatch.py `fl_button`, 0x29dd2 in the built image) draws
the frame without looking at that flag - and the stock layout shows the buttons again after msgbox_open
anyway (first try with only the flag still drew them). Fix: the first two instructions of fl_button (R0 = P5; R1 = P4)
-> JUMP.L bf_chk; bf_chk returns like fl_ret (0x29a70: R0 = 0, UNLINK, pop, RTS) when the box is BUSY
(id [box + 0x64] = 0x3e) or the button is hidden,
else runs the two instructions and goes back to 0x29dd6. Stock question boxes (both buttons visible) draw
exactly as before.

    python3 tools/busyfix.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm

SITE, BACK, FL_RET = 0x29dd2, 0x29dd6, 0x29a70
SITE_OLD = '45304c30'                               # R0 = P5; R1 = P4
FL_RET_OLD = '006001e8 0000a305 1000'.replace(' ', '')
ID_BUSY = 0x3e                                      # tools/pixguide.py; box id at [box + 0x64]
CODE = 0x50d10                                      # after step 22's lens code (0x50b64 + 424) in the dead region
REGION_END = 0x51140
STEP_NAME = '第 23 步：「正在检测坏点」框不再画两个空按钮框'


def mod_image(m, addr, n):
    """bytes at addr from the mod's own patches (the image as built), None if not covered"""
    for p in m['patches']:
        if p['file'] != 'BF547':
            continue
        a = int(p['addr'], 16); b = bytes.fromhex(p['new'])
        if a <= addr and addr + n <= a + len(b):
            return b[addr - a:addr - a + n]
    return None


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    assert mod_image(m, SITE, 4).hex() == SITE_OLD, 'fl_button moved'
    assert mod_image(m, FL_RET, 10).hex() == FL_RET_OLD, 'fl_ret moved'
    for p in m['patches']:
        if p['file'] == 'BF547':
            a = int(p['addr'], 16); n = len(p['new']) // 2
            assert a >= REGION_END or a + n <= CODE, f'space at {CODE:#x} used by {p["addr"]}'
    img = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'work', 'unpacked', 'BF547'), 'rb').read()

    a = Asm(CODE)
    a.ld32('R0', 'P4', 0x64); a.li('R1', ID_BUSY); a.cmp('R0', '==', 'R1'); a.if_cc('bf_skip')
    a.ldb('R0', 'P5', 0x44); a.cmp('R0', '==', 0); a.if_cc('bf_draw', neg=True)
    a.label('bf_skip')
    a.jump_l(FL_RET)
    a.label('bf_draw')
    a.mov('R0', 'P5'); a.mov('R1', 'P4'); a.jump_l(BACK)
    code = a.assemble(); a.verify()
    assert CODE + len(code) <= REGION_END
    c = Asm(SITE); c.jump_l(CODE); site = c.assemble(); c.verify()
    old = img[CODE - 0x20000:CODE - 0x20000 + len(code)]
    # the site lives inside step 4's code: replace that patch's bytes in place
    for p in m['patches']:
        if p['file'] == 'BF547':
            pa = int(p['addr'], 16); b = bytearray.fromhex(p['new'])
            if pa <= SITE and SITE + 4 <= pa + len(b):
                b[SITE - pa:SITE - pa + 4] = site
                p['new'] = b.hex()
                p['note'] += '；第 23 步：fl_button 开头改跳 bf_chk（按钮隐藏就不画）'
                break
    m['patches'].append({'file': 'BF547', 'addr': hex(CODE), 'orig': old.hex(), 'new': code.hex(),
                         'note': f'bf_chk：「正在检测坏点」框（id 0x3e）或按钮隐藏时不画按钮框（{len(code)} 字节）'})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'bf_chk {CODE:#x} ({len(code)} B), site {SITE:#x}; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
