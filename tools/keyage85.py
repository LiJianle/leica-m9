#!/usr/bin/env python3
"""Step 85a: fast up / down presses are no longer dropped (the owner, 2026-12-19:
「我在 menu 页快速按上下去选择的时候 有时候会失效 比如我按了 3 下快的 只生效了一次」).

Stock ui_msg_key_event (0x40804) drops a key PRESS that waited in the UI mailbox more than 49 RTC ticks (core timer
TSCALE 99 / TPERIOD 40000: about 10 ms a tick, so about 0.5 s); releases always go through. Our menus redraw slower
than stock (anti-aliased font, cards), so presses made during a redraw age past the limit and are lost.

Change: for 'u' / 'd' only, a press is kept if it waited up to LIMIT ticks (2 s). Every other key keeps the stock
0.5 s rule. Hook: 0x408b0 `R0 = 0x31; CC = R1 <= R0 (IU)` (4 bytes) + `IF CC JUMP 0x4083e` (2 bytes) become
`JUMP.L ka` + NOP; 0x408b6 (the stock stale path, also reached for ages >= 2^32 ticks) is untouched.
ka (dead stock code 0x5f770..0x5f840, tools/deadcode.py):
    age <= 49                      -> 0x4083e (stock: handle it)
    key 'u' / 'd' and age <= LIMIT -> 0x4083e
    else                           -> 0x408b6 (stock: drop the press)
Registers on entry (stock): R1 age (low word, high word 0), R7 press flag, P4 = message + 8 (byte key code);
R0 / R3 are free (both are reloaded on every path after).

    python3 tools/keyage85.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from filmfx import FAsm
from pixopts import ROOT, built_image

BASE = 0x20000
SITE, FRESH, STALE = 0x408b0, 0x4083e, 0x408b6
SITE_OLD = bytes.fromhex('8861010ac51f')          # R0 = 0x31 (X); CC = R1 <= R0 (IU); IF CC JUMP 0x4083e (BP)
REG = (0x5f770, 0x5f840)
LIMIT = 200
STEP_NAME = '第 85 步：快速按上下不再丢键（上下键在队列里等 2 秒内都算）'


def hook(a):
    a.label('ka')
    a.li('R0', 49); a.cmp('R1', '<=u', 'R0'); a.if_far(FRESH)
    a.ldb('R0', 'P4', 0)
    a.li('R3', ord('u')); a.cmp('R0', '==', 'R3'); a.if_cc('ka_ud')
    a.li('R3', ord('d')); a.cmp('R0', '==', 'R3'); a.if_cc('ka_ud')
    a.jump_l(STALE)
    a.label('ka_ud')
    a.li('R0', LIMIT); a.cmp('R1', '<=u', 'R0'); a.if_far(FRESH)
    a.jump_l(STALE)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    lo, hi = REG
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    for x, n in ((SITE, 6), (lo, hi - lo)):
        assert at(img, x, n) == at(stock, x, n) and all(q <= x or p >= x + n for p, q in spans), hex(x)
    assert at(img, SITE, 6) == SITE_OLD
    assert not any(lo <= struct.unpack_from('<I', img, i)[0] < hi for i in range(0, len(img) - 4, 2))
    a = FAsm(lo); hook(a); c = a.assemble(); a.verify(); assert lo + len(c) <= hi
    s = FAsm(SITE); s.jump_l(lo); s.nop(); sc = s.assemble(); assert len(sc) == 6
    m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(c)).hex(), 'new': c.hex(),
                         'note': f'第 85 步：ka 上下键等待上限 {LIMIT} 拍（{len(c)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}，tools/deadcode.py）'})
    m['patches'].append({'file': 'BF547', 'addr': hex(SITE), 'orig': SITE_OLD.hex(), 'new': sc.hex(),
                         'note': '第 85 步：按键超时判断先经过 ka（原厂：按下后等了 49 拍以上就丢掉）'})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('ka', hex(lo), len(c), 'of', hi - lo)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
