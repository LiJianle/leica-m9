#!/usr/bin/env python3
"""Step 120 (the owner, 2026-12-24: 「有发现的 bug 都修了」): 反差 低 and 中低 are Leica's curves again.

Step 42 put our curves for 动态范围优化 into the two tone tables of 反差 低 and 中低 (LUTS hdr[1] + 2048 (5 family + 0 / 1)),
because the tables were only addressed by the contrast. Since steps 44 / 75 a picture taken with 动态范围优化 uses tables of
its own (codes 20 and up), and the same curves are also there (codes 42 and 22). So the eight tables go back to the factory's.
The one user left of a table of 中低 was the playback of a DNG with 标准 (tt_get, tools/autotone.py: b = 1): it now takes
code 22, the same table bit for bit. Pictures with 反差 标准, 中高 and 高 do not change by one bit.

    python3 tools/contrast120.py mods/m9-plus/mod-menu119.json mods/m9-plus/mod-menu120.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import m9fw
from pixopts import ROOT, built_image
from swprof118 import Asm, put

BASE = 0x20000
STEP_NAME = '第 120 步：反差「低」「中低」恢复原厂曲线'
ADD, STD, MID = 0x61018, 22, 42                            # tt_add; codes of 标准 and of the middle level of 增强


def get(a):
    a.li('P0', at.TONE); a._emit(2, lambda pc: [0x9103], 'R3 = [P0];')         # the short form: this must end where tt_add starts
    a.cmp('R3', '==', 0); a.if_cc('go'); a.cmp('R2', '==', 2); a.if_cc('go', neg=True)
    a.cmp('R3', '==', 2); a.li('R3', MID); a.if_cc('add'); a.li('R3', STD); a.jump_s('add')
    a.label('go'); a.jump_l(at.GET)
    a.label('add')


def before(a):                                             # steps 43 / 44 / 71
    a.li('P0', at.TONE); a.ld32('R3', 'P0', 0)
    a.cmp('R3', '==', 0); a.if_cc('go'); a.cmp('R2', '==', 2); a.if_cc('go', neg=True)
    a.cmp('R3', '==', 2); a.if_cc('mid'); a.li('R2', 1)
    a.label('go'); a.jump_l(at.GET)
    a.label('mid'); a.li('R3', MID)


def stock_luts(): return m9fw.find(m9fw.Firmware.load(os.path.join(ROOT, 'firmware', 'stock', 'm9-1_216.upd')).tree, 'LUTS/PROCESS/LUTS').data


def tables(old):
    """our LUTS with the factory's tables for contrast 0 and 1"""
    st = stock_luts(); a, b = (struct.unpack_from('<I', x, 4)[0] for x in (st, old)); T = lambda d, h, i: d[h + 2048 * i:h + 2048 * (i + 1)]; new = bytearray(old)
    assert [i for i in range(20) if T(st, a, i) != T(old, b, i)] == [5 * f + k for f in range(4) for k in (0, 1)]
    for f in range(4):
        for k, code in ((0, 44), (1, STD)):
            i = 5 * f + k; assert T(old, b, i) == T(old, b, 5 * f + code), i       # our curve stays, under its code
            new[b + 2048 * i:b + 2048 * (i + 1)] = T(st, a, i)
    assert all(T(new, b, i) == T(st, a, i) for i in range(20)); return bytes(new)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); d = os.path.dirname(os.path.abspath(out_mod)); img = built_image(m); lo = at.REG[0]
    a = Asm(lo); get(a); new = a.assemble(); a.verify(); assert a.addr('add') == ADD and len(new) == ADD - lo
    o = Asm(lo); before(o); old = o.assemble(); assert len(old) == len(new)       # put() compares it with the program
    put(m, lo, old, new, '第 120 步：tt_get：DNG 回放的「标准」用编号 22 的曲线，不再借用反差「中低」的位置')
    luts = tables(open(os.path.join(d, m['replace']['LUTS/PROCESS/LUTS']), 'rb').read()); open(os.path.join(d, 'LUTS-t120'), 'wb').write(luts); m['replace']['LUTS/PROCESS/LUTS'] = 'LUTS-t120'
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print('tt_get', len(new), 'bytes; LUTS', len(luts), 'bytes')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
