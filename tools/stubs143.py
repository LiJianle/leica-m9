#!/usr/bin/env python3
"""Step 143 (two users, 2026-12-28: 「都是在调节胶片模式的那个删除菜单里的时候去卡住的」): holding an arrow key froze the camera, on nearly every page.

    python3 tools/stubs143.py mods/m9-plus/mod-menu142.json mods/m9-plus/mod-menu143.json

Two small factory functions are only reached through method tables. tools/deadcode.py took them for unused, because the name table gives them a start two
bytes after the real one (each starts with a NOP), and pieces of ours were put over their end:
- 0x57714, the default handler for a key that is held (returns -12, "not handled"; in 26 method tables): over it the text s_ok1 of step 118 at 0x57718.
  Held ~0.7 s, an arrow key ran into the text: exception 0x21, the screen stays, only the battery helps. In every build from 118 on, also v1.4 (140-142).
- 0x9bbdc, a method of the USB mass-storage part (returns 0; in a method table at 0xff41c): over it q_rec of step 100 at 0x9bbe0.
Nothing of ours moves. The four bytes left of each function now jump to a twin the factory has anyway: 0x57704 (the same default for another kind of key
event) and 0x35a88 (another method that only returns 0). deadcode.py knows about it now (its point 7), codecheck.py refuses such a piece.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import BASE, ROOT, built_image

STEP_NAME = '第 143 步：长按方向键不再死机（第 118、100 步盖住的两个原厂小函数改为跳到相同的另一个）'
BODY = lambda r0: bytes.fromhex('0000' '00e80000') + r0 + bytes.fromhex('01e80000' '1000')      # NOP; LINK 0; R0 = x; UNLINK; RTS
MINUS12, ZERO = bytes.fromhex('a063'), bytes.fromhex('0060')
FIX = ((0x57714, 0x57704, MINUS12, '长按键的默认处理（返回 -12）→ 相同的 0x57704'), (0x9bbdc, 0x35a88, ZERO, 'USB 读卡模式的一个函数（返回 0）→ 相同的 0x35a88'))


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert '第 142 步' in m['name'] and '第 143 步' not in m['name']
    img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    for old, twin, r0, note in FIX:
        n = len(BODY(r0)); assert at(stock, old, n) == at(stock, twin, n) == at(img, twin, n) == BODY(r0) and at(img, old, 4) == at(stock, old, 4) and at(img, old, n) != BODY(r0), (hex(old), at(stock, old, n).hex(), at(stock, twin, n).hex())
        a = Asm(old); a.jump_l(twin); c = bytes(a.assemble()); assert len(c) == 4
        m['patches'].append(dict(file='BF547', addr=hex(old), orig=at(stock, old, 4).hex(), new=c.hex(), note=f'第 143 步：{note}'))
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
