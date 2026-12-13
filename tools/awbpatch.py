#!/usr/bin/env python3
"""Refined auto white balance for the M9 (BF547), as code for tools/bfasm.py.

Hook: the single `CALL awb_estimate_from_grid` (0xaba68) at 0xb01ba in thumbproc_compute_awb is
redirected to `awb` below (docs/awb-path.md section 7, option A). `awb` first runs the stock
estimator unchanged, so every non-Auto mode, the grey-card path, DNG AsShotNeutral, the LCD gains,
the "WB ready" flag and the BF561 settings send all stay stock. Only in Auto mode, and only while the
switch word `awb_on` is not 0 (MENU item, see tools/infopatch.py), it then refines the stock gains:

  1. Valid cells: like stock, every channel in (thr, 13499], thr = 100 / 300 (ISO idx 11..14) /
     500 (ISO idx >= 15).
  2. Near-grey pass 1: cells whose colour, balanced with the stock gains, is within +-30 % of grey
     in R/G and B/G. Sum R, G, B over them -> grey estimate r = SG/SR, b = SG/SB (Q14 gains).
  3. Pass 2: the same with +-15 % around the pass-1 estimate (kept only if it has >= 12 cells).
  4. The correction (estimate / stock - 1) is split into the warm/cool part, kept, and the
     green/magenta part, cut to 1/4 (daylight, shade and tungsten differ almost only warm/cool, so
     this resists being pulled by a large coloured surface). Each channel is clamped to -20 % .. +25 %,
     then the result goes 3/4 of the way from stock: at most about -15 % .. +19 % per channel.
     (2026-12-11, step 11: +-15 % and 3/4 chosen on the owner's library with tools/awblib.py; before:
     +-20 % and 1/2.)
  5. Fewer than 12 near-grey cells (of 600): stock gains are kept.
  6. Gains normalised like stock: smaller of R/B (or G) = 1.0, all in [0x4000, 0xffff].

Integer only, two passes over 600 cells (well inside the 500-tick budget). No settings, flash,
calibration or hardware access. Python reference: `model()`; tools/awbtest.py runs the assembled
code in the GDB Blackfin simulator against it.
"""

AWB_STOCK = 0xaba68
AWB_CALL_SITE = 0xb01ba
UDIV = 0xb4a4c
NCELLS = 600
MIN_CELLS = 12


def emit(a, edge=False):
    """Append the AWB code to Asm `a`. Needs label 'awb_on' (u32 switch, 0 = off) defined by the caller.
    edge=True: the `R5 = 0x4000` (R5.L + R5.H, 8 bytes) before the normalisation becomes `CALL awb_edge; NOP; NOP`
    (step 33, tools/awbedge.py; same length, so nothing else moves)."""
    # locals (LINK 0x50): ret -4, cr -8, cb -0xc, thr -0x10, rs -0x14, bs -0x18, rn -0x1c, bn -0x20,
    # tmp -0x24, tmp2 -0x28.  Outgoing args at SP+0..0x13 (= FP-0x50..-0x3d).
    a.label('awb')
    a.push(4, 3); a.link(0x50)
    a.mov('P5', 'R0'); a.mov('P4', 'R2')
    a.ld32('R3', 'FP', 0x30); a.st32('SP', 0xc, 'R3')       # tuning (4th arg; 7 saved regs)
    a.ld32('R3', 'FP', 0x34); a.st32('SP', 0x10, 'R3')      # work (5th arg)
    a.call(AWB_STOCK)                                      # R0..R2 untouched: stock args
    a.st32('FP', -4, 'R0')
    a.ldb('R0', 'P5', 0x19); a.cmp('R0', '==', 0); a.if_far('awb_out', neg=True)   # Auto only
    a.la('P2', 'awb_on'); a.ld32('R0', 'P2', 0); a.cmp('R0', '==', 0); a.if_far('awb_out')   # switch off

    def ld16(d, off):      # unaligned u16 from sb
        a.ldb(d, 'P5', off); a.ldb('R3', 'P5', off + 1); a.shl('R3', 8); a.or_(d, d, 'R3')

    # stock gains -> ratios relative to G (Q14): rs = sR*2^14/sG, bs = sB*2^14/sG
    ld16('R1', 0x11)                                       # sG
    a.cmp('R1', '==', 0); a.if_far('awb_out')
    a.st32('FP', -0x24, 'R1')
    ld16('R0', 0xf); a.shl('R0', 14); a.call(UDIV); a.st32('FP', -0x14, 'R0'); a.st32('FP', -0x8, 'R0')
    ld16('R0', 0x13); a.shl('R0', 14); a.ld32('R1', 'FP', -0x24); a.call(UDIV)
    a.st32('FP', -0x18, 'R0'); a.st32('FP', -0xc, 'R0')

    # validity threshold, as stock awb_grid_to_cells
    a.ldb('R0', 'P5', 9)
    a.li('R1', 100)
    a.li('R2', 11); a.cmp('R0', '<', 'R2'); a.if_cc('thr_ok')
    a.li('R1', 300)
    a.li('R2', 15); a.cmp('R0', '<', 'R2'); a.if_cc('thr_ok')
    a.li('R1', 500)
    a.label('thr_ok')
    a.st32('FP', -0x10, 'R1')

    for p, k, m in ((1, 3, 10), (2, 3, 20)):    # window +-30 %, then +-15 %
        L = lambda s: f'p{p}_{s}'
        a.li('R4', 0); a.li('R5', 0); a.li('R6', 0); a.li('R7', 0)
        a.mov('P3', 'P4')
        a.li('P1', NCELLS)
        a.label(L('loop'))
        a.ldw('R0', 'P3', 0); a.ldw('R1', 'P3', 2); a.ldw('R2', 'P3', 4)
        a.add7('P3', 6)
        a.ld32('R3', 'FP', -0x10)
        for r in ('R0', 'R1', 'R2'):
            a.cmp(r, '<=u', 'R3'); a.if_cc(L('skip'))
        a.li('R3', 13499)
        for r in ('R0', 'R1', 'R2'):
            a.cmp('R3', '<u', r); a.if_cc(L('skip'))
        a.st32('FP', -0x28, 'R2')                         # keep B
        for ch, cen in (('R0', -0x8), ('R2', -0xc)):       # R test, then B test
            if ch == 'R2':
                a.ld32('R2', 'FP', -0x28)
            a.ld32('R3', 'FP', cen); a.mul('R3', ch); a.lsr('R3', 14)       # balanced value
            a.cmp('R3', '<u', 'R1'); a.if_cc(L(f'neg{ch}'))
            a.sub('R3', 'R3', 'R1'); a.jump_s(L(f'abs{ch}'))
            a.label(L(f'neg{ch}')); a.sub('R3', 'R1', 'R3')
            a.label(L(f'abs{ch}'))
            a.li('R2', m); a.mul('R3', 'R2')               # m*|d|
            a.li('R2', k); a.mul('R2', 'R1')               # k*G
            a.cmp('R2', '<u', 'R3'); a.if_cc(L('skip'))
        a.ld32('R2', 'FP', -0x28)
        a.add('R4', 'R4', 'R0'); a.add('R5', 'R5', 'R1'); a.add('R6', 'R6', 'R2'); a.add7('R7', 1)
        a.label(L('skip'))
        a.add7('P1', -1); a.cmp('P1', '==', 0); a.if_cc(L('loop'), neg=True)
        # enough cells?
        a.li('R0', MIN_CELLS); a.cmp('R7', '<', 'R0'); a.if_far('awb_out' if p == 1 else 'awb_mix')
        # scale sums so SG << 14 fits in 31 bits
        a.label(L('scale'))
        a.li('R0', 0x20000); a.cmp('R5', '<u', 'R0'); a.if_cc(L('scaled'))
        a.lsr('R4', 1); a.lsr('R5', 1); a.lsr('R6', 1)
        a.jump_s(L('scale'))
        a.label(L('scaled'))
        a.cmp('R4', '==', 0); a.if_far('awb_out' if p == 1 else 'awb_mix')
        a.cmp('R6', '==', 0); a.if_far('awb_out' if p == 1 else 'awb_mix')
        a.shl('R5', 14)
        a.mov('R0', 'R5'); a.mov('R1', 'R4'); a.call(UDIV); a.st32('FP', -0x1c, 'R0'); a.st32('FP', -0x8, 'R0')
        a.mov('R0', 'R5'); a.mov('R1', 'R6'); a.call(UDIV); a.st32('FP', -0x20, 'R0'); a.st32('FP', -0xc, 'R0')

    # correction relative to stock, d = estimate/stock - 1 (Q14, signed). Keep the warm/cool part
    # u = (dr - db)/2 fully and only 1/4 of the green/magenta part v = (dr + db)/2; clamp each to
    # -20 % .. +25 %; then go 3/4 of the way from stock towards it.
    a.label('awb_mix')
    for n_off, s_off, dst in ((-0x1c, -0x14, 'R6'), (-0x20, -0x18, 'R7')):
        a.ld32('R0', 'FP', n_off); a.shl('R0', 14); a.ld32('R1', 'FP', s_off); a.call(UDIV)
        a.li('R1', 16384); a.sub(dst, 'R0', 'R1')
    a.sub('R0', 'R6', 'R7'); a.asr('R0', 1)                # u
    a.add('R1', 'R6', 'R7'); a.asr('R1', 3)                # v / 4
    a.add('R6', 'R0', 'R1')                                # dr' = u + v/4
    a.sub('R7', 'R1', 'R0')                                # db' = v/4 - u
    for r in ('R6', 'R7'):
        a.li('R0', -3277); a.cmp(r, '<', 'R0'); a.if_cc(f'mx_lo{r}', neg=True)
        a.mov(r, 'R0')
        a.label(f'mx_lo{r}')
        a.li('R0', 4096); a.cmp('R0', '<', r); a.if_cc(f'mx_hi{r}', neg=True)
        a.mov(r, 'R0')
        a.label(f'mx_hi{r}')
    for r, s_off in (('R6', -0x14), ('R7', -0x18)):
        a.li('R0', 16384); a.add(r, r, 'R0')
        a.ld32('R1', 'FP', s_off); a.mul(r, 'R1'); a.lsr(r, 14)     # target = stock * (1 + d')
        a.sub('R0', r, 'R1'); a.asr('R0', 2); a.sub(r, r, 'R0')     # 3/4 of the way: target - (target - stock)/4
    # normalise: min(gR, gB) = 1.0 (G raised to match), like stock
    if edge:
        a.call('awb_edge'); a.nop(); a.nop()               # step 33: R6/R7 blended, R5 = 0x4000
    else:
        a.li('R5', 0x4000)                                 # gG
    a.mov('R0', 'R6'); a.cmp('R7', '<u', 'R0'); a.if_cc('nm_min', neg=True)
    a.mov('R0', 'R7')
    a.label('nm_min')                                      # R0 = min
    a.cmp('R0', '==', 0); a.if_far('awb_out')
    a.li('R1', 0x4000); a.cmp('R0', '<u', 'R1'); a.if_cc('nm_done', neg=True)
    a.mov('R1', 'R0'); a.li('R0', 0x10000000); a.call(UDIV)
    a.li('R1', 0xffff); a.cmp('R1', '<u', 'R0'); a.if_cc('nm_g', neg=True)
    a.mov('R0', 'R1')
    a.label('nm_g')
    a.mov('R5', 'R0')
    for r in ('R6', 'R7'):
        a.lsr(r, 2); a.mul(r, 'R5'); a.lsr(r, 12)
    a.label('nm_done')
    # clamp to [0x4000, 0xffff] (0x4001 snaps to 0x4000 as stock) and store u16 LE at sb+0xf/0x11/0x13
    for r, off in (('R6', 0xf), ('R5', 0x11), ('R7', 0x13)):
        a.li('R1', 0x4001); a.cmp(r, '<=u', 'R1'); a.if_cc(f'st_lo{r}', neg=True)
        a.li(r, 0x4000)
        a.label(f'st_lo{r}')
        a.li('R1', 0xffff); a.cmp('R1', '<u', r); a.if_cc(f'st_hi{r}', neg=True)
        a.mov(r, 'R1')
        a.label(f'st_hi{r}')
        a.stb('P5', off, r); a.mov('R0', r); a.lsr('R0', 8); a.stb('P5', off + 1, 'R0')
    a.label('awb_out')
    a.ld32('R0', 'FP', -4)
    a.unlink(); a.pop(4, 3); a.rts()


def model(sb_gains, iso_idx, grid, edge=None):
    """Python reference of exactly the integer algorithm above. sb_gains = (sR, sG, sB) from the stock
    estimator; grid = 600 (R, G, B). Returns the gains the code stores (or the stock ones)."""
    sR, sG, sB = sb_gains
    if sG == 0:
        return sb_gains
    rs = (sR << 14) // sG
    bs = (sB << 14) // sG
    thr = 100 if iso_idx < 11 else 300 if iso_idx < 15 else 500
    cr, cb = rs, bs
    rn = bn = None
    for k, mm in ((3, 10), (3, 20)):
        SR = SG = SB = N = 0
        for R, G, B in grid:
            if R <= thr or G <= thr or B <= thr or R > 13499 or G > 13499 or B > 13499:
                continue
            ok = True
            for v, c in ((R, cr), (B, cb)):
                t = ((v * c) & 0xffffffff) >> 14
                d = t - G if t >= G else G - t
                if ((k * G) & 0xffffffff) < ((mm * d) & 0xffffffff):
                    ok = False
                    break
            if ok:
                SR += R; SG += G; SB += B; N += 1
        if N < MIN_CELLS:
            if mm == 10:
                return sb_gains
            break
        while SG >= 0x20000:
            SR >>= 1; SG >>= 1; SB >>= 1
        if SR == 0 or SB == 0:
            if mm == 10:
                return sb_gains
            break
        rn = ((SG << 14) & 0xffffffff) // SR
        bn = ((SG << 14) & 0xffffffff) // SB
        cr, cb = rn, bn
    dr = ((rn << 14) & 0xffffffff) // rs - 16384
    db = ((bn << 14) & 0xffffffff) // bs - 16384
    u = (dr - db) >> 1
    v4 = (dr + db) >> 3
    out = []
    for s, d in ((rs, u + v4), (bs, v4 - u)):
        d = max(-3277, min(4096, d))
        t = (s * (16384 + d)) >> 14
        out.append(t - ((t - s) >> 2))
    gR, gB = out
    if edge:                                   # step 33 (tools/awbedge.py)
        gR, gB = edge(gR, gB, grid, thr)
    gG = 0x4000
    m = min(gR, gB)
    if m == 0:
        return sb_gains
    if m < 0x4000:
        gG = min(0x10000000 // m, 0xffff)
        gR = (((gR >> 2) * gG) & 0xffffffff) >> 12
        gB = (((gB >> 2) * gG) & 0xffffffff) >> 12
    res = []
    for g in (gR, gG, gB):
        if g <= 0x4001:
            g = 0x4000
        if g > 0xffff:
            g = 0xffff
        res.append(g)
    return tuple(res)
