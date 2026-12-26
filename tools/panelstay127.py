#!/usr/bin/env python3
"""Step 127 (the owner, 2026-12-26): 「我们那个 Delete页面好像消失太快了。我 ISO 按键按下去，那个页面过一会儿才消失 … 你跟 ISO 那个页面的时间对齐一下」.

The ISO page closes 2 s after its key is let go (0x493a2: timer of 200 ticks of 10 ms), the DELETE panel closed after 1 s (100 ticks,
tools/xpanel92.py). Only the number changes: 100 -> 200. It is also the time after the last adjustment, because each one starts the
timer again. (On the ISO page the wheel does nothing after the key is let go, so its 2 s always count from there.)

    python3 tools/panelstay127.py mods/m9-plus/mod-menu126.json mods/m9-plus/mod-menu127.json        test: tools/panelstay127test.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import built_image, put
from xpanel92 import EVT_MSG, TICKS, TIMER_START, Asm

BASE = 0x20000
STEP_NAME = '第 127 步：DELETE 面板松手后停留 2 秒，和 ISO 页面一样'
ISO_SITE, ISO_TICKS = 0x493a2, 200                          # factory: R2 = 200 before the call of timer_start for the ISO key


def imm(n): a = Asm(0); a.li('R2', n); return a.assemble()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    at = lambda x, n: img[x - BASE:x - BASE + n]
    old, new = imm(TICKS), imm(ISO_TICKS); assert at(ISO_SITE, 4) == bytes.fromhex('22e1') + ISO_TICKS.to_bytes(2, 'little'), at(ISO_SITE, 4).hex()
    p, = [q for q in m['patches'] if q.get('note', '').startswith('第 92 步：pn_timer2')]; a, n = int(p['addr'], 16), len(p['new']) // 2
    msg = Asm(0); msg.li('R1', EVT_MSG); msg = msg.assemble(); k = at(a, n).find(msg + old); assert k > 0 and at(a, n).count(old) == 1
    site = a + k + len(msg); c = Asm(site + len(old)); c.call(TIMER_START); assert at(site + len(old), 4) == c.assemble(), 'timer_start does not follow'
    put(m, site, old, new, '第 127 步：停留 1 秒 → 2 秒')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'{site:#x}: {TICKS} -> {ISO_TICKS} ticks')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
