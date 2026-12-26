#!/usr/bin/env python3
"""Step 101 (the owner, 2026-12-22): 「做一下测光优化 你在扩大一点二次测光的范围 更准确点」.

二次测光 (step 91) already meters 600 points over the whole frame, no centre weight. A denser source (the 320 x 214 preview)
was simulated: the correction changes by 0.03 EV on average, > 0.2 EV on 3 % of the shots, so the grid stays. Changed:

- Fault of step 91: rm_end measured the grid at the END of thumbproc_compute_awb. With automatic / preset white balance the
  stock loop at 0xb014a has by then subtracted the black level and applied the lens-shading gains to the grid in place, so
  the black level was taken off twice (dark shots brightened up to 0.5 EV too much) and the corners counted too bright
  (0.05 - 0.25 EV too dark, depending on the lens). With manual white balance the loop does not run, so the result also
  depended on the white-balance setting. Now rm_meas runs at 0xb00c8 (the CALL just before that loop, made in every white
  balance mode): the grid is still as the FPGA delivered it, and the lens-shading table (object + 0x50e8, filled by the
  call at 0xb006c) is ready. rm_hist applies black and shading to each cell itself, exactly as the stock loop does, without
  writing the grid. So the metering sees the brightness of the finished picture, whatever the white balance is.
  0xb023c goes back to hl_end.
- Rule. Step 91 pulled every shot to one average, so a white wall or a sky was darkened by up to 1.3 EV; the owner on the
  comparison: 「开了明显变暗了 错了」. Now (x = T8 - mean):
    brighten (x > 0): 3/4 of x, at most 2 EV (was 1.5), and the brightest 2 % of the cells stay below 53 % of white (55 %);
                      a night scene stays darker than a day scene, clouds and white clothes keep their detail
    darken  (x < 0): only as far as the median cell is above 31 % of white, at most 1 EV: only a picture that is too
                     bright as a whole. 3 of the owner's 459 shots, none of the 9 public ones.
- Mean of L clamped to [P2, P98] instead of [P10, P90]: nearly every cell counts in full; T8 2590 -> 2555 (median of the
  owner's 459 aperture-priority shots with this mean, on the grids the camera itself stored in the DNG maker note 0x3903:
  each cell is one 8 x 8 pixel patch every 174 pixels, 0.98 x the DNG value over the
  whole frame; stored after that loop, so with black and shading corrected; step 91 had assumed whole-cell averages).
Not changed: switch, DNG only (BaselineExposure), JPG, preview, thumbnail, RAW data.

    python3 tools/remeter101.py BASE.json OUT.json
"""
import json
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put
import remeter91 as R
import remeter91model as RM

BASE = 0x20000
STEP_NAME = '第 101 步：二次测光更准（量到的亮度和成片一致，不受白平衡设置影响；暗的提亮 3/4、最多 2 档，整张过曝才压暗、最多 1 档）'
T8 = 2555
MEAS_SITE, NEXT = 0xb00c8, 0x3d344           # CALL thumb_set_geometry, just before the stock black / shading loop; R0-R2 = arguments, P3 = object
SHADE = 0x50e8                               # 600 x {R, G, B} u16 Q14 lens-shading gains in the object


def meas(G):
    def emit(a):
        a.label('rm_meas')
        a.li('P0', G['rm_on']); a.ld32('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_cc('m_go')
        a.push(4, 5); a.link(0xc)
        a.mov('R4', 'R0'); a.mov('R5', 'R1'); a.mov('R6', 'R2')
        a.ld32('P5', 'P3', 0x4200); a.mov('R0', 'P5')
        a.call(G['rm_calc'])
        a.li('P0', G['rm_last']); a.st32('P0', 0, 'R0')
        a.ld32('R1', 'P5', 0x498); a.mul('R1', 'R0'); a.asr('R1', 8)
        a.ld32('R2', 'P5', 0x494); a.add('R2', 'R2', 'R1'); a.st32('P5', 0x494, 'R2')
        a.mov('R0', 'R4'); a.mov('R1', 'R5'); a.mov('R2', 'R6')
        a.unlink(); a.pop(4, 5)
        a.label('m_go')
        a.jump_l(G['prev_meas'])
    return emit


def calc(G):                                 # R0 = rec, P3 = object -> R0 = c8; like step 91's rm_calc, the rule itself is in rm_rule
    def emit(a):
        a.label('rm_calc')
        a.push(4, 3); a.link(0x208)
        a.li('P1', SHADE + 2); a.add('P3', 'P3', 'P1')
        a.mov('P2', 'R0'); a.ldw('R5', 'P2', 0x4c); a.st32('FP', -0x204, 'R5')
        a.li('P0', R.GRIDP); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('c_d')
        a.ld32('R1', 'P2', 0x35c); a.li('R2', R.GRID_STEP); a.mul('R1', 'R2'); a.add('R0', 'R0', 'R1')
        a.li('R1', R.GRID_OFF + 2); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0')
        a.mov('P4', 'FP'); a.li('P1', -0x200); a.add('P4', 'P4', 'P1')
        a.call(G['rm_hist']); a.call(G['rm_stat'])
        a.mov('R0', 'R7'); a.li('R1', 1748); a.mul('R0', 'R1'); a.lsr('R0', 16)
        a.li('R1', T8); a.sub('R7', 'R1', 'R0')
        a.ld32('R0', 'FP', -0x204); a.call(G['rm_rule'])
        a.label('c_d')
        a.unlink(); a.pop(4, 3); a.rts()
    return emit


def hist(G):                                 # P5 = green of cell 0, P3 = its shading gain, R5 = black, P4 = 256 x u16 histogram
    def emit(a):
        a.label('rm_hist')
        a.link(0)
        a.mov('P0', 'P4'); a.li('R0', 0); a.li('R4', 128)
        a.label('hz_l')
        a.st32('P0', 0, 'R0'); a.add7('P0', 4); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('hz_l', neg=True)
        a.li('R4', 600)
        a.label('h_l')
        a.ldw('R0', 'P5', 0); a.add7('P5', 6); a.sub('R0', 'R0', 'R5')
        a.li('R1', 0); a.cmp('R0', '<', 'R1'); a.movcc('R0', 'R1')
        a.ldw('R1', 'P3', 0); a.add7('P3', 6); a.mul('R0', 'R1'); a.asr('R0', 14)                       # rm_log limits to 0x3fff
        a.call(G['rm_log'])
        a.shl('R0', 1); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P4')
        a.ldw('R1', 'P0', 0); a.add7('R1', 1); a.stw('P0', 0, 'R1')
        a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('h_l', neg=True)
        a.unlink(); a.rts()
    return emit


def rule(G):                                 # R0 = black, R5 = median, R6 = P98, R7 = x8 = T8 - mean -> R0 = c8
    def emit(a):
        a.label('rm_rule')
        a.link(0)
        a.li('R1', 15883); a.sub('R0', 'R1', 'R0')
        a.li('R1', RM.CAP101); a.cmp('R7', '<=', 0); a.if_cc('u_1', neg=True); a.li('R1', RM.MID101)
        a.label('u_1')
        a.mul('R0', 'R1'); a.asr('R0', 14); a.call(G['rm_log'])
        a.li('R3', 0); a.cmp('R7', '<=', 0); a.if_cc('u_dn')
        a.sub('R0', 'R0', 'R6'); a.shl('R0', 4); a.cmp('R0', '<', 'R3'); a.movcc('R0', 'R3')           # room for the highlights
        a.li('R2', RM.UP34); a.mul('R7', 'R2'); a.asr('R7', 2)
        a.li('R2', RM.UPLIM8); a.cmp('R2', '<', 'R0'); a.movcc('R0', 'R2')
        a.cmp('R7', '<', 'R0'); a.movcc('R0', 'R7'); a.jump_s('u_r')
        a.label('u_dn')
        a.sub('R0', 'R0', 'R5'); a.shl('R0', 4); a.cmp('R3', '<', 'R0'); a.movcc('R0', 'R3')           # <= 0: median above the limit
        a.li('R2', RM.DNLIM8); a.cmp('R0', '<', 'R2'); a.movcc('R0', 'R2')
        a.cmp('R0', '<', 'R7'); a.movcc('R0', 'R7')
        a.label('u_r')
        a.unlink(); a.rts()
    return emit


def labels(m, img):
    """addresses of step 91's pieces, from the patch notes and the code itself"""
    at = {re.search(r'第 91 步：(rm_\w+)（', p['note']).group(1): int(p['addr'], 16) for p in m['patches']
          if p['file'] == 'BF547' and re.search(r'第 91 步：rm_\w+（', p['note'])}
    G = {k: 0x100000 for k in R.LABELS}; G.update(hl_end=0x473d4, fm_pack=0, fm_unpack=0, fm_live=0, prev_des=0, prev_reset=0, prev_get=0, prev_disp=0)
    a = Asm(at['rm_data']); dict(R.chunks(G))['rm_data'](a); a.assemble(); G.update({k: v for k, v in a.labels.items() if k in R.LABELS})
    G.update({k: at[k] for k in ('rm_log', 'rm_hist', 'rm_stat', 'rm_calc', 'rm_cap', 'rm_end')})
    return G


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    G = labels(m, img)

    def asm(name):
        a = Asm(G[name]); dict(R.chunks(G))[name](a); c = a.assemble(); a.verify(); return c
    old = {k: asm(k) for k in ('rm_log', 'rm_hist', 'rm_stat', 'rm_calc', 'rm_cap', 'rm_end')}
    for k, c in old.items():
        assert at(img, G[k], len(c)) == c, f'{k} is not step 91 as built'
    assert RM.tune101() == T8
    c = asm('rm_stat'); assert len(c) == len(old['rm_stat']) and c != old['rm_stat']
    put(m, G['rm_stat'], old['rm_stat'], c, '第 101 步：第 2 / 50 / 98 百分位，平均截到第 2–98')
    # rm_hist, rm_calc, rm_cap, rm_end: Leica's bytes back, their space is free again
    assert call_target(img, R.AWB_END) == G['rm_end']
    for k in ('rm_hist', 'rm_calc', 'rm_cap', 'rm_end'):
        p, = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) == G[k]]
        assert bytes.fromhex(p['new']) == old[k] and bytes.fromhex(p['orig']) == at(stock, G[k], len(old[k]))
        m['patches'].remove(p)
    img2 = bytes(built_image(m)); tmp = out_mod + '.tmp'; json.dump(m, open(tmp, 'w')); regions = [list(r) for r in free(tmp, 32)]; os.remove(tmp)
    G['prev_meas'] = call_target(img, MEAS_SITE); assert G['prev_meas'] == NEXT, hex(G['prev_meas'])
    for name, mk in (('rm_hist', hist), ('rm_rule', rule), ('rm_calc', calc), ('rm_meas', meas)):
        probe = Asm(0x100000); mk(G)(probe); n = len(probe.assemble())
        r = min((r for r in regions if r[1] - r[0] >= n), key=lambda r: r[1] - r[0]); lo = r[0]; r[0] = (lo + n + 3) & ~3
        a = Asm(lo); mk(G)(a); code = a.assemble(); a.verify(); assert len(code) == n
        assert at(img2, lo, n) == at(stock, lo, n); G[name] = lo
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, n).hex(), 'new': code.hex(),
                             'note': f'第 101 步：{name}（{n} 字节，没人调用的原厂代码，tools/deadcode.py）'})
        print(name, hex(lo), n)

    def call(site, target, note):
        c = Asm(site); c.call(target); nb = c.assemble(); c.verify(); assert len(nb) == 4 and img[site + 1 - BASE] == 0xe3
        if any(p['file'] == 'BF547' and int(p['addr'], 16) <= site < int(p['addr'], 16) + len(p['new']) // 2 for p in m['patches']):
            put(m, site, at(img, site, 4), nb, '第 101 步：' + note)
        else:
            assert at(img, site, 4) == at(stock, site, 4)
            m['patches'].append({'file': 'BF547', 'addr': hex(site), 'orig': at(stock, site, 4).hex(), 'new': nb.hex(), 'note': '第 101 步：' + note})
    call(MEAS_SITE, G['rm_meas'], '原厂减黑电平、补暗角之前先经过 rm_meas（二次测光，自己按同样的办法补，不改测光格），再到原来的函数')
    call(R.AWB_END, G['hl_end'], '不再经过 rm_end，直接到 hl_end')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
