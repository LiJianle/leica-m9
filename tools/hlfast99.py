#!/usr/bin/env python3
"""Step 99: a fast path for the highlight reconstruction in the BF561 white balance stage (battery: step 51's
Process_WB costs 20-34 instructions per pixel on every DNG+JPG shot with 动态范围优化 on, stock 3.75).

Same results as step 78 for every input; only quads that cannot be touched by the reconstruction skip it.

Per picture (once): with black b in 0..0x3fff and red / blue gains in 0..0xffff (else no fast path at all)
    K1' = min(K1, 0x3fff - b)
    TR  = min(number of raw r in 0..0x7ffe with ((r - b) gR) >> 14 <= K1', T_RAW)      (bit-by-bit search)
    TB  = the same with gB
    TG  = min(K1 + b + 1, T_RAW)
((r - b) g) >> 14 never overflows there and grows with r, so r < TR means: r is not clipped and R <= K1'.
Per RGGB quad: r < TR, b < TB, g1 < TG, g2 < TG (all unsigned, so raw values >= 0x8000 never qualify)
    -> step 78 writes max(R + b, 0) and max(B + b, 0) (knee(x) = x up to K1, and R + b <= 0x3fff), and both
       greens unchanged (g < T_RAW, g - b <= K1, 0 <= g <= 0x3fff): the fast path writes exactly that, as stock does.
    -> otherwise the step 78 code for this quad, unchanged.

Where: the Process_WB slot (bf0 / bf1, core A / B) keeps every byte up to its reconstruction branch, which becomes
JUMP.L to the new code; the new code goes after pix_wrap (step 13) in Process_DualOutputCorrec variant 0, never run
by 1.216: only its entry (RTS since step 13) is called from outside, no 32-bit word points into it (checked here).

    python3 tools/hlfast99.py mods/m9-plus/mod-menu98.json mods/m9-plus/mod-menu99.json
"""
import json
import os
import re
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
import hlrec
from bfasm import Asm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
T_RAW = hlrec.T_RAW
VAR0 = {0xffa02e90: 0xffa01118, 0xff6030d0: 0xff601358}       # Process_WB -> Process_DualOutputCorrec variant 0, same core
VAR0_SIZE, PIX_WRAP = 1198, 298                                 # pix_wrap (step 13) fills the first 298 bytes
SLOT_STEP = '第 51 步：Process_WB'
STEP_NAME = '第 99 步：高光重建加快速路径（不会被重建改动的像素直接按原厂公式写，结果和第 78 步逐位相同，省电）'
FREE = 4                                                        # offset of the new code from the end of pix_wrap, aligned


def x_addr(wb):
    return (VAR0[wb] + PIX_WRAP + 3) & ~3


def _h(a):
    """the raw-word helpers of hlrec.wb_code, on Asm a"""
    R = lambda r: int(r[1])
    raw = lambda w, t: a._emit(2 * len(w), lambda pc: list(w), t)
    h = dict(raw=raw)
    h['ldx'] = lambda d, p: raw([0x9540 | R(p) << 3 | R(d)], f'{d} = W[{p}] (X);')
    h['stp'] = lambda p, s: raw([0x8a00 | R(s) << 6 | 4 << 3 | R(p)], f'W[{p} ++ P4] = {s}.L;')
    h['mx'] = lambda d, x, y: raw([0xc407, R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MAX ({x}, {y});')
    h['mn'] = lambda d, x, y: raw([0xc407, 0x4000 | R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MIN ({x}, {y});')
    h['spl'] = lambda d, off: raw([(0xac00 if d[0] == 'P' else 0xa000) | (off // 4) << 6 | 0x30 | R(d)], f'{d} = [SP + {off:#x}];')
    h['sps'] = lambda off, s: raw([0xb000 | (off // 4) << 6 | 0x30 | R(s)], f'[SP + {off:#x}] = {s};')
    h['step'] = lambda p: raw([0x5c00 | R(p) << 6 | 3 << 3 | R(p)], f'{p} = {p} + (P3 << 0x1);')

    def lsetup(lc, top, end):
        def enc(pc):
            so, eo = (a.addr(top) - pc) >> 1, (a.addr(end) - pc) >> 1
            assert 0 < so < 16 and 0 < eo < 1024
            return [0xe0a0 | lc << 4 | so, 3 << 12 | eo]
        a._emit(4, enc, lambda pc: f'LSETUP({a.addr(top):#x}, {a.addr(end):#x}) LC{lc} = P3;')
    h['lsetup'] = lsetup
    return h


def slot_code(stock_fn, wb):
    """510 bytes: hlrec.wb_code's bytes up to the reconstruction branch, then JUMP.L to the new code, zeros"""
    a = Asm(wb); h = _h(a); ldx, stp, mx, mn, spl, sps, step, raw = (h[k] for k in ('ldx', 'stp', 'mx', 'mn', 'spl', 'sps', 'step', 'raw'))

    def loops(name, body, last):
        h['lsetup'](1, name + '_o', name + '_oe')
        a.label(name + '_o'); spl('P3', 0x24)
        h['lsetup'](0, name + '_i', name + '_ie')
        a.label(name + '_i'); body()
        a.label(name + '_ie'); last()
        spl('P3', 0x20)

    def site(p, g, last=False):
        ldx('R0', p); a.sub('R0', 'R0', 'R6'); a.mul('R0', g); a.asr('R0', 14); a.add('R0', 'R6', 'R0')
        mx('R0', 'R0', 'R4'); mn('R0', 'R0', 'R3')
        if not last:
            stp(p, 'R0')

    a.data(stock_fn[:hlrec.PRO])
    sps(0x20, 'R3')
    a.li('R0', 0x4000)
    a.cmp('R1', '<=', 0); a.if_cc('ret')
    a.cmp('R4', '<', 1); a.if_cc('ret')
    a.mov('P3', 'R1'); raw([0x6800 | 4 << 3 | 4], 'P4 = 0x4 (X);')
    a.li('R3', 0x3fff); a.li7('R4', 0)
    a.cmp('R5', '==', 'R0'); a.if_cc('gone')
    a.cmp('R2', '==', 'R0'); a.if_cc('gen')
    a.cmp('R7', '==', 'R0'); a.if_cc('gen')
    a.add7('R0', 1); a.cmp('R5', '==', 'R0'); a.if_cc('hl')
    a.mov('R3', 'R4')
    a.label('gen')
    loops('g', lambda: (site('P2', 'R2'), site('P1', 'R5'), site('P5', 'R5'), site('P0', 'R7', True)), lambda: stp('P0', 'R0'))
    step('P2'); step('P1'); step('P5'); a.label('g_oe'); step('P0')
    a.jump_s('ret')
    a.label('gone')
    loops('b', lambda: (site('P2', 'R2'), site('P0', 'R7', True)), lambda: stp('P0', 'R0'))
    step('P2'); a.label('b_oe'); step('P0')
    a.label('ret')
    raw([0x05a3], '(R7:4, P5:3) = [SP++];'); a.rts()
    a.label('hl')
    a.jump_l(x_addr(wb))
    code = a.assemble(); n = a.verify()
    hl = a.addr('hl') - wb
    return code + bytes(hlrec.WB_SIZE - len(code)), hl, n


FR = 12                                                         # own stack: [SP+0] TR, [SP+4] TB, [SP+8] TG


def x_code(wb):
    """the reconstruction with the fast path; entered by JUMP.L from the slot's 'hl' with the slot's registers"""
    K1, C1, K2P, C2 = hlrec.K1, hlrec.C1, hlrec.K2P, hlrec.C2         # the active knee (build() sets KNEE78)
    a = Asm(x_addr(wb)); h = _h(a); ldx, stp, mx, mn, spl, sps, step, raw = (h[k] for k in ('ldx', 'stp', 'mx', 'mn', 'spl', 'sps', 'step', 'raw'))
    a.label('hl99')
    a.add7('SP', -FR)
    raw([0x3107], 'R0 = RETS;'); sps(0x28 + FR, 'R0')
    a.li7('R0', 0); sps(0, 'R0'); sps(4, 'R0'); sps(8, 'R0')              # no fast path unless the checks pass
    a.li('R1', 0x3fff); a.cmp('R6', '<=u', 'R1'); a.if_cc('go', neg=True)
    a.li('R1', 0xffff); a.cmp('R2', '<=u', 'R1'); a.if_cc('go', neg=True)
    a.cmp('R7', '<=u', 'R1'); a.if_cc('go', neg=True)
    a.li('R1', 0x3fff); a.sub('R1', 'R1', 'R6'); a.li('R0', K1); mn('R4', 'R1', 'R0')                   # R4 = K1'
    a.li('R0', K1 + 1); a.add('R0', 'R0', 'R6'); a.li('R1', T_RAW); mn('R0', 'R0', 'R1'); sps(8, 'R0')   # TG
    for g, off in (('R2', 0), ('R7', 4)):
        L = f't{off}'
        a.li7('R1', 0); a.li7('R3', 1); a.shl('R3', 14)
        a.label(L)
        a.add('R0', 'R1', 'R3'); a.add7('R0', -1); a.sub('R0', 'R0', 'R6'); a.mul('R0', g); a.asr('R0', 14)
        a.cmp('R0', '<=', 'R4'); a.add('R0', 'R1', 'R3'); a.movcc('R1', 'R0')
        a.lsr('R3', 1); a.cmp('R3', '==', 0); a.if_cc(L, neg=True)
        a.li('R0', T_RAW); mn('R1', 'R1', 'R0'); sps(off, 'R1')
    a.label('go')
    spl('R3', 0); spl('R4', 4); spl('R5', 8)

    def body():
        ldx('R0', 'P2'); a.cmp('R0', '<u', 'R3'); a.if_cc('slow', neg=True)
        ldx('R1', 'P0'); a.cmp('R1', '<u', 'R4'); a.if_cc('slow', neg=True)
        ldx('R1', 'P1'); a.cmp('R1', '<u', 'R5'); a.if_cc('slow', neg=True)
        ldx('R1', 'P5'); a.cmp('R1', '<u', 'R5'); a.if_cc('slow', neg=True)
        a.sub('R0', 'R0', 'R6'); a.mul('R0', 'R2'); a.asr('R0', 14); a.add('R0', 'R0', 'R6'); a.li7('R1', 0); mx('R0', 'R0', 'R1'); stp('P2', 'R0')
        ldx('R0', 'P0'); a.sub('R0', 'R0', 'R6'); a.mul('R0', 'R7'); a.asr('R0', 14); a.add('R0', 'R0', 'R6'); mx('R0', 'R0', 'R1'); stp('P0', 'R0')
        a.add('P1', 'P1', 'P4')
        a.jump_s('join')
        a.label('slow')                                                    # step 78's quad, unchanged
        a.li('R5', T_RAW)
        ldx('R0', 'P2'); ldx('R1', 'P0')
        a.sub('R4', 'R0', 'R6'); a.mul('R4', 'R2'); a.asr('R4', 14)
        a.sub('R3', 'R1', 'R6'); a.mul('R3', 'R7'); a.asr('R3', 14)
        a.cmp('R5', '<=', 'R1'); mx('R1', 'R3', 'R4'); a.movcc('R3', 'R1')
        a.cmp('R5', '<=', 'R0'); mx('R0', 'R4', 'R3'); a.movcc('R4', 'R0')
        a.add('R1', 'R4', 'R3'); a.asr('R1', 1)
        a.mov('P3', 'R3')
        a.mov('R0', 'R4'); a.call('knee'); stp('P2', 'R0')
        a.mov('R0', 'P3'); a.call('knee'); stp('P0', 'R0')
        ldx('R0', 'P1'); a.call('gknee'); stp('P1', 'R0')
        ldx('R0', 'P5'); a.call('gknee'); a.stw('P5', 0, 'R0')
        spl('R3', 0); spl('R4', 4); spl('R5', 8)
        a.label('join')
        a.add('P5', 'P5', 'P4')

    h['lsetup'](1, 'h_o', 'h_oe')
    a.label('h_o'); spl('P3', 0x24 + FR)
    h['lsetup'](0, 'h_i', 'h_ie')
    a.label('h_i'); body()
    a.label('h_ie'); a.nop()                                               # loop bottom: never a branch target
    spl('P3', 0x20 + FR)
    step('P2'); step('P1'); step('P5'); a.label('h_oe'); step('P0')
    spl('R0', 0x28 + FR); raw([0x3838], 'RETS = R0;')
    a.add7('SP', FR)
    raw([0x05a3], '(R7:4, P5:3) = [SP++];'); a.rts()

    a.label('gknee')                                                       # as hlrec.wb_code
    a.cmp('R5', '<=', 'R0'); a.sub('R0', 'R0', 'R6'); mx('R4', 'R0', 'R1'); a.movcc('R0', 'R4')
    a.label('knee')
    for k, c in ((K1, C1), (K2P, C2)):
        a.li('R4', k); a.cmp('R0', '<=', 'R4'); a.if_cc('kfin')
        a.sub('R3', 'R0', 'R4'); a.li('R4', c); a.mul('R3', 'R4'); a.asr('R3', 15); a.sub('R0', 'R0', 'R3')
    a.label('kfin')
    a.add('R0', 'R0', 'R6'); a.li('R4', 0x3fff); mn('R0', 'R0', 'R4'); a.li7('R4', 0); mx('R0', 'R0', 'R4'); a.rts()
    code = a.assemble(); n = a.verify()
    assert len(code) <= VAR0[wb] + VAR0_SIZE - x_addr(wb), len(code)
    return code, n


def _check_free(name):
    """only the entry of variant 0 is reached from outside, and no 32-bit word points into it"""
    with tempfile.TemporaryDirectory() as tmp:
        dis = os.path.join(tmp, name + '.dis')
        subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'bf561.py'), 'dis', name, dis], check=True, capture_output=True)
        lines = open(dis).read().splitlines()
    runs = [(ad, d if d is not None else bytes(c), f) for _, ad, c, f, d in bf561.blocks(name) if not f & 0x10]
    for lo in VAR0.values():
        hi = lo + VAR0_SIZE
        for line in lines:
            m = re.match(r'\s*([0-9a-f]+):\s.*?(?:JUMP|CALL)[^0]*0x0x([0-9a-f]+)', line)
            if m:
                s, d = int(m.group(1), 16), int(m.group(2), 16)
                assert not (lo < d < hi and not lo <= s < hi), (name, hex(s), hex(d))
        for lo2, hi2 in ((0xffa00000, 0xffa14000), (0xff600000, 0xff614000), (0xfeb00000, 0xfeb20000)):
            bb, _ = bf561.region_bytes(runs, lo2, hi2)
            for k in range(0, len(bb) - 3, 2):
                assert not lo <= struct.unpack_from('<I', bb, k)[0] < hi, (name, hex(lo2 + k))


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    assert '第 78 步' in m['name'] and '第 99 步' not in m['name']
    hlrec.set_knee(hlrec.KNEE78)
    blocks = {n: bf561.blocks(n) for n in ('bf0', 'bf1')}
    stock = next(d[hlrec.WB_ADDR[0] - a:][:hlrec.WB_SIZE] for o, a, c, fl, d in blocks['bf0'] if d is not None and a <= hlrec.WB_ADDR[0] < a + c)
    old78, _, size78 = hlrec.wb_code(stock)

    def off(name, addr, n):
        for o, ad, c, fl, d in blocks[name]:
            if d is not None and not fl & 0x10 and ad <= addr and addr + n <= ad + c:
                return o + 10 + addr - ad, d[addr - ad:addr - ad + n]
        raise SystemExit(hex(addr))
    slots = [p for p in m['patches'] if p.get('file', '').startswith('BF561') and p['note'].startswith(SLOT_STEP)]
    assert len(slots) == 4 and all(bytes.fromhex(p['new']) == old78 for p in slots)
    total = 0
    for name in ('bf0', 'bf1'):
        _check_free(name)
        for wb in hlrec.WB_ADDR:
            o, orig = off(name, wb, hlrec.WB_SIZE)
            assert orig == stock                                   # all four copies hold Leica's bytes
            new, hl, n1 = slot_code(stock, wb)
            assert new[:hl] == old78[:hl], 'the slot must not change before the branch'
            p, = [p for p in slots if p['file'] == f'BF561/{name}' and int(p['offset'], 16) == o]
            p['new'] = new.hex()
            p['note'] = f"{SLOT_STEP}（{name} {'核 A' if wb == hlrec.WB_ADDR[0] else '核 B'}）：原厂各条路径结果不变；绿色增益 0x4001 时跳到第 99 步的高光重建（前 {hl} 字节同第 78 步）"
            x, n2 = x_code(wb); xa = x_addr(wb)
            # pix_wrap (step 13) ends before the new code
            v0, = [q for q in m['patches'] if q.get('file') == f'BF561/{name}' and int(q['offset'], 16) == off(name, VAR0[wb], 4)[0]]
            assert len(bytes.fromhex(v0['new'])) == PIX_WRAP and VAR0[wb] + PIX_WRAP <= xa
            ox, origx = off(name, xa, len(x))
            assert not any(int(q['offset'], 16) < ox + len(x) and ox < int(q['offset'], 16) + len(bytes.fromhex(q['new']))
                           for q in m['patches'] if q.get('file') == f'BF561/{name}' and q is not p)
            m['patches'].append({'file': f'BF561/{name}', 'offset': hex(ox), 'orig': origx.hex(), 'new': x.hex(),
                                 'note': f"第 99 步：高光重建 + 快速路径（{name} {'核 A' if wb == hlrec.WB_ADDR[0] else '核 B'} {xa:#x}，"
                                         f"Process_DualOutputCorrec 变体 0 里 pix_wrap 后面，1.216 从不执行；{len(x)} 字节）"})
            total = len(x)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'slot: JUMP.L at +{hl:#x}; new code {total} bytes per copy (free {VAR0_SIZE - PIX_WRAP - FREE}); wrote {out_mod}')


if __name__ == '__main__':
    build(*sys.argv[1:3])
