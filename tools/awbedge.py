#!/usr/bin/env python3
"""Step 33: 自动白平衡细调 gets a second, independent estimate (owner, 2026-12-13: 「继续优化白平衡」).

The step-11 refinement (tools/awbpatch.py) finds near-grey cells in the 30x20 metering grid. That
fails when the scene has few grey surfaces. A second estimate that works on a different principle is
"grey edge" (van de Weijer et al. 2007): the average colour *difference* between neighbouring
cells points to the light colour, because edges between two surfaces of the same light are mostly
neutral even when the surfaces are not.

  - every pair of horizontally or vertically neighbouring cells where both cells are valid (each
    channel in (thr, 13499], the same rule as stock): SR += |R1 - R2|, SG += |G1 - G2|, SB += |B1 - B2|
  - fewer than 40 pairs, or SR / SB = 0: nothing changes
  - edge gains re = SG / SR, be = SG / SB (Q14, relative to G)
  - the step-11 result (R/G and B/G gains after its 3/4 step) moves 5/16 of the way towards the edge
    gains; the difference is first limited to +-1/2 of the step-11 gain, so one shot changes by at
    most about 16 %.

Chosen on the owner's library (tools/awblib.py, 250 auto-WB DNGs) against two references from the full
RAW that work in different ways (grey pixels, shades of grey); the blend is better than step 11 against
both, and at every weight from 4/16 to 6/16 (docs/m9-plus.md, step 33).

Only reached inside the refinement, so it is off when 自动白平衡细调 is off, and in every WB mode other
than Auto. No new setting.

Code: the `R5 = 0x4000` (R5.L + R5.H, 8 bytes) in the AWB code right before its normalisation becomes
`CALL awb_edge; NOP; NOP` (8 bytes; nothing moves). awb_edge is put in the free end of the dead code
0xd65d0-0xd68f0 (cyg_stdiostream ctors; step 32 uses 0xd65d0-0xd6664). It ends with R5 = 0x4000.

    python3 tools/awbedge.py mods/m9-plus/mod-menu32.json mods/m9-plus/mod-menu33.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
import awbpatch

BASE = 0x20000
REG = (0xd6680, 0xd68f0)
W16 = 5            # blend weight / 16
MIN_PAIRS = 40
UDIV = awbpatch.UDIV


def edge_model(gR, gB, grid, thr):
    """Python reference of awb_edge: gR / gB = step-11 gains relative to G (Q14)."""
    ok = [thr < c[0] <= 13499 and thr < c[1] <= 13499 and thr < c[2] <= 13499 for c in grid]
    S = [0, 0, 0]; n = 0
    for y in range(20):
        for x in range(30):
            i = y * 30 + x
            if not ok[i]:
                continue
            for j in ((i + 1) if x < 29 else None, (i + 30) if y < 19 else None):
                if j is None or not ok[j]:
                    continue
                for k in range(3):
                    S[k] += abs(grid[i][k] - grid[j][k])
                n += 1
    if n < MIN_PAIRS:
        return gR, gB
    SR, SG, SB = S
    while SG >= 0x20000:
        SR >>= 1; SG >>= 1; SB >>= 1
    if SR == 0 or SB == 0:
        return gR, gB
    est = (((SG << 14) & 0xffffffff) // SR, ((SG << 14) & 0xffffffff) // SB)
    out = []
    for base, e in zip((gR, gB), est):
        d = e - base
        lim = base >> 1
        d = max(-lim, min(lim, d))
        out.append(base + ((d * W16) >> 4))
    return tuple(out)


def model(sb_gains, iso_idx, grid):
    return awbpatch.model(sb_gains, iso_idx, grid, edge=edge_model)


def emit_edge(a):
    """awb_edge: called from inside `awb` (its FP frame: thr at FP-0x10, P4 = grid); R6 / R7 in and out;
    returns R5 = 0x4000. Clobbers R0-R4, P0-P3 (awb saved R4-R7, P3-P5 and does not need them after)."""
    # locals (LINK 0x18): gR -4, gB -8, thr -0xc, re -0x10, be -0x14
    a.label('awb_edge')
    a.link(0x18)
    a.ld32('P0', 'FP', 0)                                  # awb's FP
    a.ld32('R0', 'P0', -0x10)                              # thr
    a.st32('FP', -4, 'R6'); a.st32('FP', -8, 'R7'); a.st32('FP', -0xc, 'R0')
    a.li('R4', 0); a.li('R5', 0); a.li('R6', 0); a.li('R7', 0)
    a.mov('P1', 'P4')
    a.li('P2', 20)
    a.label('ae_row')
    a.li('P3', 30)
    a.label('ae_cell')
    a.mov('P0', 'P1'); a.call('ae_ok'); a.cmp('R0', '==', 0); a.if_cc('ae_next')
    a.cmp('P3', '==', 1); a.if_cc('ae_down')               # last column: no right neighbour
    a.mov('P0', 'P1'); a.add7('P0', 6); a.call('ae_ok'); a.cmp('R0', '==', 0); a.if_cc('ae_down')
    a.call('ae_add')
    a.label('ae_down')
    a.cmp('P2', '==', 1); a.if_cc('ae_next')               # last row: no neighbour below
    a.mov('P0', 'P1'); a.add7('P0', 60); a.add7('P0', 60); a.add7('P0', 60)
    a.call('ae_ok'); a.cmp('R0', '==', 0); a.if_cc('ae_next')
    a.call('ae_add')
    a.label('ae_next')
    a.add7('P1', 6)
    a.add7('P3', -1); a.cmp('P3', '==', 0); a.if_cc('ae_cell', neg=True)
    a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc('ae_row', neg=True)
    # enough pairs?
    a.li('R0', MIN_PAIRS); a.cmp('R7', '<', 'R0'); a.if_cc('ae_keep')
    a.label('ae_scale')
    a.li('R0', 0x20000); a.cmp('R5', '<u', 'R0'); a.if_cc('ae_scaled')
    a.lsr('R4', 1); a.lsr('R5', 1); a.lsr('R6', 1)
    a.jump_s('ae_scale')
    a.label('ae_scaled')
    a.cmp('R4', '==', 0); a.if_cc('ae_keep')
    a.cmp('R6', '==', 0); a.if_cc('ae_keep')
    a.shl('R5', 14)
    a.mov('R0', 'R5'); a.mov('R1', 'R4'); a.call(UDIV); a.st32('FP', -0x10, 'R0')
    a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.call(UDIV); a.st32('FP', -0x14, 'R0')
    for est, base, dst in ((-0x10, -4, 'R6'), (-0x14, -8, 'R7')):
        a.ld32('R2', 'FP', base); a.ld32('R3', 'FP', est); a.sub('R3', 'R3', 'R2')    # d = est - gain
        a.mov('R1', 'R2'); a.lsr('R1', 1)                                              # lim = gain / 2
        a.cmp('R1', '<', 'R3'); a.if_cc(f'ae_hi{dst}', neg=True)
        a.mov('R3', 'R1')
        a.label(f'ae_hi{dst}')
        a.li('R0', 0); a.sub('R0', 'R0', 'R1')                                         # -lim
        a.cmp('R3', '<', 'R0'); a.if_cc(f'ae_lo{dst}', neg=True)
        a.mov('R3', 'R0')
        a.label(f'ae_lo{dst}')
        a.li('R0', W16); a.mul('R3', 'R0'); a.asr('R3', 4)
        a.add(dst, 'R2', 'R3')
    a.jump_s('ae_ret')
    a.label('ae_keep')
    a.ld32('R6', 'FP', -4); a.ld32('R7', 'FP', -8)
    a.label('ae_ret')
    a.li('R5', 0x4000)
    a.unlink(); a.rts()

    # R0 = 1 if every channel of the cell at P0 is in (thr, 13499], else 0 (keeps P0)
    a.label('ae_ok')
    a.ldw('R0', 'P0', 0); a.ldw('R1', 'P0', 2); a.ldw('R2', 'P0', 4)
    a.ld32('R3', 'FP', -0xc)
    for r in ('R0', 'R1', 'R2'):
        a.cmp(r, '<=u', 'R3'); a.if_cc('ae_bad')
    a.li('R3', 13499)
    for r in ('R0', 'R1', 'R2'):
        a.cmp('R3', '<u', r); a.if_cc('ae_bad')
    a.li('R0', 1); a.rts()
    a.label('ae_bad')
    a.li('R0', 0); a.rts()

    # sums += |cell P1 - cell P0| per channel (R4, R5, R6), pairs R7 += 1
    a.label('ae_add')
    for off, acc in ((0, 'R4'), (2, 'R5'), (4, 'R6')):
        a.ldw('R0', 'P1', off); a.ldw('R1', 'P0', off)
        a.cmp('R0', '<u', 'R1'); a.if_cc(f'ae_n{acc}')
        a.sub('R2', 'R0', 'R1'); a.jump_s(f'ae_a{acc}')
        a.label(f'ae_n{acc}'); a.sub('R2', 'R1', 'R0')
        a.label(f'ae_a{acc}')
        a.add(acc, acc, 'R2')
    a.add7('R7', 1)
    a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    # where `awb` is: the redirected CALL at 0xb01ba
    w0, w1 = struct.unpack('<HH', img[awbpatch.AWB_CALL_SITE - BASE:awbpatch.AWB_CALL_SITE - BASE + 4])
    assert w0 & 0xff00 == 0xe300, 'no CALL at the AWB site'
    off = ((w0 & 0xff) << 16 | w1)
    off -= (1 << 24) if off & 0x800000 else 0
    awb = awbpatch.AWB_CALL_SITE + 2 * off
    # find the R5 = 0x4000 that becomes CALL awb_edge: the only place the two versions differ
    plain = Asm(awb); awbpatch.emit(plain); plain.label('awb_on'); cp = plain.assemble()
    withe = Asm(awb); awbpatch.emit(withe, edge=True); withe.label('awb_on'); withe.label('awb_edge'); ce = withe.assemble()
    assert len(cp) == len(ce)
    diff = [i for i in range(len(cp)) if cp[i] != ce[i]]
    site = awb + diff[0] - diff[0] % 2
    assert diff and diff[-1] - diff[0] < 8, diff
    # the image holds exactly the step-11 AWB code apart from the switch address (la of awb_on)
    la_on = set()
    for i in range(0, len(cp), 2):
        if cp[i:i + 4] != img[awb - BASE + i:awb - BASE + i + 4]:
            la_on.add(i)
    assert img[site - BASE:site - BASE + 8] == cp[site - awb:site - awb + 8], 'unexpected bytes at the site'
    assert len(la_on) <= 8, f'{len(la_on)} differing words: not the step-11 AWB code'
    # new code
    a = Asm(REG[0]); emit_edge(a); code = a.assemble(); a.verify()
    assert REG[0] + len(code) <= REG[1], f'{len(code)} bytes do not fit'
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= REG[0] or a0 >= REG[1], f'{p["addr"]} overlaps {REG[0]:#x}'
    m['patches'].append({"file": "BF547", "addr": hex(REG[0]), "orig": stock[REG[0] - BASE:REG[0] - BASE + len(code)].hex(),
                         "new": code.hex(),
                         "note": f"第 33 步：白平衡细调加灰边缘估计（{len(code)} 字节，放在没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）"})
    c = Asm(site); c.call(a.labels['awb_edge']); c.nop(); c.nop(); nb = c.assemble(); c.verify()
    assert nb[4:] == ce[site - awb + 4:site - awb + 8]
    put(m, site, img[site - BASE:site - BASE + 8], nb, f'第 33 步：{site:#x} R5 = 0x4000 → CALL awb_edge; NOP; NOP')
    m['name'] += '；第 33 步：自动白平衡细调加「灰边缘」第二估计（灰色少的画面更准）'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'awb at {awb:#x}, site {site:#x}; awb_edge {a.labels["awb_edge"]:#x} + {len(code)}/{REG[1] - REG[0]}; '
          f'{len(a.listing)} instructions verified')
    return awb, site, a


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
