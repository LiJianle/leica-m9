#!/usr/bin/env python3
"""Step 83a: the INFO cards stop at the first / last value again, no ring (the owner, 2026-12-19:
「info 页面卡片不要上下无限循环了」; step 67 made them a ring on request).

Changes only step 67's ro_opt (ic_opt(item, -1/0/+1) -> option entry), same length, three places:
- past the first value going back: 0 (was: the last value);
- past the last value going on: 0 (was: the first value; for the lens list: 自动);
- lens card while 镜头检测 is not 手动, going back: 0 (was: the last lens).
0 is what ic_opt already returns for "no such value": the key handler then changes nothing, and the card's wheel
draws no line above the first / below the last value (instead of the same value twice).
Unchanged: 自动 -> first lens, 关闭 -> 自动, before the first lens -> 自动 (the order 自动, lens 1 .. n), the
grey-card WB value still skipped (the first and last WB values are not it, so no endless skipping).

    python3 tools/inforing83.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import infocells as ic
import setpage
from filmfx import FAsm
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 83 步：INFO 卡片调值到头就停，不再循环'


def ch_opt_stop(a, X):
    """setpage.ch_opt with the three ring jumps changed (same length)"""
    a.label('ro_opt')
    a.push(4, 3); a.link(0xc)
    a.mov('R6', 'R0'); a.mov('R7', 'R1'); a.call(X['ic_rec']); a.mov('P3', 'P0'); a.ld32('P4', 'P3', 8); a.mov('P5', 'P4'); a.ld32('R0', 'P4', 0); a.cmp('R0', '==', 0); a.if_far('ro_none')
    a.li('R0', ic.LENS); a.cmp('R6', '==', 'R0'); a.if_cc('ro_gen', neg=True)
    a.li('R0', ic.ID_LENS_DET); a.call(X['ic_getv']); a.li('R1', ic.LENS_MANUAL); a.cmp('R0', '==', 'R1'); a.if_cc('ro_gen')
    a.li('R1', 20); a.mul('R1', 'R0'); a.li('R2', ic.DET_TAB); a.add('R1', 'R1', 'R2')
    a.cmp('R7', '<', 0); a.if_far('ro_none'); a.cmp('R7', '==', 0); a.if_cc('ro_lm')                   # back: nothing before
    a.cmp('R0', '==', 0); a.if_far('ro_ret', neg=True)                                                  # 自动 -> the first lens
    a.li('R1', ic.DET_AUTO)                                                                             # 关闭 -> 自动
    a.label('ro_lm'); a.mov('P5', 'R1'); a.jump_l('ro_ret')
    a.label('ro_gen')
    a.ld32('R0', 'P3', 4); a.call(X['ic_getv']); a.mov('R5', 'R0')
    a.label('ro_find')
    a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('ro_none'); a.ld32('R0', 'P5', 4); a.cmp('R0', '==', 'R5'); a.if_cc('ro_found'); a.add7('P5', 20); a.jump_s('ro_find')
    a.label('ro_found'); a.cmp('R7', '==', 0); a.if_cc('ro_ret')
    a.label('ro_step')
    a.cmp('R7', '<', 0); a.if_cc('ro_up', neg=True)
    a.add7('P5', -20); a.cmp('P5', '<u', 'P4'); a.if_cc('ro_chk', neg=True); a.li('R0', ic.LENS); a.cmp('R6', '==', 'R0'); a.if_cc('ro_auto')
    a.label('ro_last'); a.jump_s('ro_none'); [a.li('R0', 0) for _ in range(5)]              # before the first: nothing (filler never run)
    a.label('ro_up')
    a.add7('P5', 20); a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 0); a.if_cc('ro_chk', neg=True); a.jump_s('ro_none'); [a.li('R0', 0) for _ in range(3)]  # after the last: nothing (filler never run)
    a.label('ro_chk')
    a.cmp('R6', '==', ic.WB); a.if_cc('ro_ret', neg=True); a.ld32('R0', 'P5', 4); a.li('R1', ic.WB_SKIP); a.cmp('R0', '==', 'R1'); a.if_cc('ro_step'); a.jump_s('ro_ret')
    a.label('ro_auto'); a.li('R0', ic.DET_AUTO); a.mov('P5', 'R0')
    a.label('ro_ret'); a.mov('R0', 'P5'); a.unlink(); a.pop(4, 3); a.rts()
    a.label('ro_none'); a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def locate(img):
    """-> (ro_opt address, X) from step 67's jump at the start of ic_opt"""
    pat = setpage.bits(lambda a: (a.push(4, 3), a.link(0xc), a.mov('R6', 'R0'), a.mov('R7', 'R1')))
    hits = []
    for x in range(0xca000, 0xd6000, 2):
        if img[x + 1 - BASE] in (0xe2,) and img[x + 6 - BASE:x + 6 - BASE + 4] == pat[6:10]:
            hits.append(x)
    assert len(hits) == 1, [hex(h) for h in hits]
    old_opt = hits[0]; ro = call_target(img, old_opt)
    ic_rec = call_target(img, old_opt + 10)
    pat2 = setpage.Asm_bits(lambda a: (a.mov('R1', 'R0'), a.li('R0', -1), a.st32('FP', -4, 'R0')))
    i = bytes(img).find(pat2); assert i >= 0 and bytes(img).find(pat2, i + 1) < 0
    return ro, dict(ic_rec=ic_rec, ic_getv=i + BASE - 4)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); ro, X = locate(img)
    old = FAsm(ro); setpage.ch_opt(old, X); ob = old.assemble(); old.verify()
    assert bytes(img[ro - BASE:ro - BASE + len(ob)]) == ob, 'ro_opt is not step 67\'s'
    new = FAsm(ro); ch_opt_stop(new, X); nb = new.assemble(); new.verify()
    keep = ('ro_opt', 'ro_gen', 'ro_find', 'ro_found', 'ro_step', 'ro_up', 'ro_chk', 'ro_auto', 'ro_ret', 'ro_none', 'ro_lm', 'ro_last')
    assert len(nb) == len(ob) and all(new.labels[k] == old.labels[k] for k in keep), (len(nb), len(ob))
    diff = [i for i in range(len(ob)) if ob[i] != nb[i]]
    put(m, ro, ob, nb, '第 83 步：ro_opt 到头就停（第 67 步的循环去掉，长度不变）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    for line in new.listing:
        print(line)
    print(f'ro_opt {ro:#x}, {len(nb)} bytes, {len(diff)} bytes changed at {sorted({hex(ro + i) for i in diff})}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
