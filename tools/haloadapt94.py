#!/usr/bin/env python3
"""第 94 步：800T 红晕加暗调自适应（全图暗调增益 + ±6 环形八点局部高反差门控）。

第 64 步的红晕源表 35% 以下全是零：暗场景里不够亮的灯点、金属高光一点红晕都出不来，
把阈值整体降低又会让白天的大片亮面跟着染红。这步不动表、不动模糊和权重，只在
hs_end 把 lamp 粗图（320x214，三通道最小值）喂进源表之前先看一眼画面：

- 全图平均 sum(lamp)>>16 >= 50（亮调）：原路走，输出和第 93 步逐字节一致；
- 暗调：extra_q8 = min(448, (50-mean)*16)，画面越暗增益越大；
  每个格子再看 ±6 环形八点的局部均值 local_bg，
  gate_q8 = clamp((v-local_bg-8)*10, 0, 256)，只有比周围明显亮的格子才吃增益，
  大片均匀亮面（白墙、白猫毛）gate 接近 0，不染；
  v <= 54 直接写 0（源表在 54 以下本来就是 0，和原路等价）；
  其余 v_eff = min(255, v + ((v-54)*extra_q8>>8)*gate_q8>>8)，再查原源表。

算法来自本地除碳 5219 红晕研究（RC23-C2，2026-12-22，真机刷过的是 5219 版；
5219 的阈值/指数/IIR/权重参数没有带过来，上游 800T 的表和参数原样保留）。
新代码 358 字节：钩子在 hs_end 查表循环头（0x5a022，4 字节 JUMP.L），
四段放在红晕自己死代码区的尾巴和一块 sdwrite 重复构造器死区里
（原研究放 dark1 的 0xa8340 在上游被第 88 步 EXIF 镜头表占了，改放 0x3ab3c）。
只读既有 lamp 缓冲，栈只用 hs_end 帧内 FP-12..FP-28，不多占。

adapt() 是与固件逐位一致的整数模型，model_map94() = 第 64 步 model_map(adapt(raw))。
验证：tools/haloadapt94test.py（模拟器暗调/亮调/均匀场 + 模型对照）。

    python3 tools/haloadapt94.py mods/m9-plus/mod-menu93.json mods/m9-plus/mod-menu94.json
"""
import json
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import halo
import look800 as l8
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 94 步：800T 红晕暗调自适应（全图暗调增益 + ±6 环形八点局部高反差门控）'
MEAN_THR, EXTRA_MAX, FLOOR, RAD = 50, 448, 54, 6
HOOK = 0x5a022                     # hs_end 查表循环的 LSETUP，换成 JUMP.L entry
HOOK_OLD = bytes.fromhex('a2e00620')
HS_MID = halo.REGS[9][0]           # 0x9f4c8，ch_mid 入口
# (名字, 地址, 容量, 说明)；容量是该死区尾巴在第 93 步还空着的字节数
CAVES = [('entry', 0x5a044, 76, '红晕 end 死区尾巴 0x5a044–0x5a090'),
         ('dark1', 0x3ab3c, 168, 'sdwrite_ring_ctor_dup + sdwrite_ctor_dup 死区 0x3ab3c–0x3abe4'),
         ('dark2', 0x69878, 100, '红晕 cel 死区尾巴 0x69878–0x698dc'),
         ('dark3', 0x96d48, 80, '红晕 sc 死区尾巴 0x96d48–0x96d98')]


# ------------------------------------------------------------------ model
def adapt(raw):
    """lamp 粗图（H x W，8 位）-> 喂源表前的有效值，与固件逐位一致"""
    v = np.asarray(raw, dtype=np.int32)
    mean = int(v.sum()) >> 16
    if mean >= MEAN_THR:
        return v.astype(np.uint8)
    extra = min(EXTRA_MAX, (MEAN_THR - mean) * 16)
    h, w = v.shape
    ys, xs = np.arange(h), np.arange(w)
    yu, yd = np.maximum(0, ys - RAD)[:, None], np.minimum(h - 1, ys + RAD)[:, None]
    xl, xr = np.maximum(0, xs - RAD)[None, :], np.minimum(w - 1, xs + RAD)[None, :]
    yc, xc = ys[:, None], xs[None, :]
    ring = (v[yu, xc] + v[yd, xc] + v[yc, xl] + v[yc, xr]
            + v[yu, xl] + v[yu, xr] + v[yd, xl] + v[yd, xr])
    gate = np.clip((v - (ring >> 3) - 8) * 10, 0, 256)
    boost = (((np.maximum(0, v - FLOOR) * extra) >> 8) * gate) >> 8
    return np.where(v > FLOOR, np.minimum(255, v + boost), v).astype(np.uint8)


def model_map94(raw):
    return halo.model_map(adapt(raw))


# ------------------------------------------------------------------ code
def assemble():
    """四段新代码 + 钩子；入口寄存器同 hs_end 查表循环头：
    P4=lamp 基址，P5=预览+FIRST，P3=源表，R7=214，P2=320，P0=16"""
    out = {}
    a = halo.fx.FAsm(HOOK); a.jump_l(CAVES[0][1]); out['hook'] = a.assemble(); a.verify()
    assert len(out['hook']) == 4

    # entry：全图求和判暗调；亮调原速跑原循环
    a = halo.fx.FAsm(CAVES[0][1])
    a.st32('FP', -12, 'P4'); a.mov('P0', 'P4'); a.li('P1', l8.N); a.li('R0', 0)
    a.loop('sum_c', 'sum_e', 0, 'P1'); a.label('sum_c'); a.ldi('R1', 'P0', 1)
    a.label('sum_e'); a.add('R0', 'R0', 'R1')
    a.lsr('R0', 16); a.li('R1', MEAN_THR); a.cmp('R0', '<', 'R1'); a.if_cc('go_dark')
    a.li('P0', 16); a.label('br_r'); a.loop('br_c', 'br_ce', 0, 'P2')
    a.label('br_c'); a.ldi('R0', 'P4', 1); a.mov('P1', 'R0'); a.idx('P1', 'P3', 'P1', 1); a.ldw('R0', 'P1', 0)
    a.label('br_ce'); a.sti('P5', 'R0', 2)
    a.add('P5', 'P5', 'P0'); a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('br_r', neg=True)
    a.jump_l(HS_MID)
    a.label('go_dark'); a.jump_l(CAVES[1][1])
    out['entry'] = a.assemble(); a.verify()

    # dark1：extra_q8、逐行环形行指针、v<=54 快速写 0
    a = halo.fx.FAsm(CAVES[1][1])
    a.li('R1', MEAN_THR); a.sub('R1', 'R1', 'R0'); a.shl('R1', 4)
    a.li('R2', EXTRA_MAX); a.min_('R1', 'R1', 'R2'); a.st32('FP', -16, 'R1')
    a.li('R7', 0)
    a.label('dk_y'); a.ld32('R4', 'FP', -12)
    a.mov('R0', 'R7'); a.add7('R0', -RAD); a.li('R1', 0); a.max_('R0', 'R0', 'R1')
    a.li('R2', l8.W); a.mul('R0', 'R2'); a.add('R0', 'R0', 'R4'); a.st32('FP', -20, 'R0')
    a.mov('R0', 'R7'); a.add7('R0', RAD); a.li('R1', l8.H - 1); a.min_('R0', 'R0', 'R1')
    a.mul('R0', 'R2'); a.add('R0', 'R0', 'R4'); a.st32('FP', -24, 'R0')
    a.st32('FP', -28, 'P4'); a.li('R6', 0)
    a.label('dk_x'); a.ldi('R0', 'P4', 1); a.li('R1', FLOOR); a.cmp('R0', '<=', 'R1'); a.if_cc('dk_zero')
    a.mov('R4', 'R6'); a.add7('R4', -RAD); a.li('R1', 0); a.max_('R4', 'R4', 'R1')
    a.mov('R5', 'R6'); a.add7('R5', RAD); a.li('R1', l8.W - 1); a.min_('R5', 'R5', 'R1')
    a.jump_l(CAVES[2][1])
    a.label('dk_zero'); a.li('R0', 0); a.sti('P5', 'R0', 2)
    a.label('dk_nextx'); a.add7('R6', 1); a.li('R1', l8.W); a.cmp('R6', '==', 'R1'); a.if_cc('dk_x', neg=True)
    a.add7('P5', 16); a.add7('R7', 1); a.li('R1', l8.H); a.cmp('R7', '==', 'R1'); a.if_cc('dk_y', neg=True)
    a.jump_l(HS_MID)
    out['dark1'] = a.assemble(); a.verify()
    nextx = a.labels['dk_nextx']

    # dark2：±6 环形八点求和 -> R2
    a = halo.fx.FAsm(CAVES[2][1])
    for off in (-28, -20, -24):                       # row_c / row_up / row_dn
        a.ld32('R1', 'FP', off)
        for col in ('R4', 'R6', 'R5') if off != -28 else ('R4', 'R5'):
            a.add('R3', 'R1', col); a.mov('P0', 'R3'); a.ldb('R3', 'P0', 0)
            if off == -28 and col == 'R4':
                a.mov('R2', 'R3')
            else:
                a.add('R2', 'R2', 'R3')
    a.jump_l(CAVES[3][1])
    out['dark2'] = a.assemble(); a.verify()

    # dark3：门控、提权、查表写回
    a = halo.fx.FAsm(CAVES[3][1])
    a.lsr('R2', 3); a.sub('R2', 'R0', 'R2'); a.add7('R2', -8)
    a.li('R3', 0); a.max_('R2', 'R2', 'R3'); a.li('R3', 10); a.mul('R2', 'R3')
    a.li('R3', 256); a.min_('R2', 'R2', 'R3')
    a.mov('R1', 'R0'); a.add7('R1', -FLOOR); a.ld32('R3', 'FP', -16)
    a.mul('R1', 'R3'); a.lsr('R1', 8); a.mul('R1', 'R2'); a.lsr('R1', 8)
    a.add('R0', 'R0', 'R1'); a.li('R3', 255); a.min_('R0', 'R0', 'R3')
    a.mov('P1', 'R0'); a.idx('P1', 'P3', 'P1', 1); a.ldw('R0', 'P1', 0); a.sti('P5', 'R0', 2)
    a.jump_l(nextx)
    out['dark3'] = a.assemble(); a.verify()

    for name, va, cap, _ in CAVES:
        assert len(out[name]) <= cap, (name, len(out[name]), cap)
    return out


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    assert img[HOOK - BASE:HOOK - BASE + 4] == HOOK_OLD, 'hs_end 循环头不是预期的 LSETUP'
    code = assemble()
    put(m, HOOK, HOOK_OLD, code['hook'], '第 94 步：红晕暗调自适应钩子（hs_end 查表循环头改跳 entry）')
    for name, va, cap, where in CAVES:
        seg = img[va - BASE:va - BASE + cap]
        assert seg == stock[va - BASE:va - BASE + cap], f'{name} 死区 {va:#x} 在基线里已被占用'
        m['patches'].append({'file': 'BF547', 'addr': hex(va),
                             'orig': stock[va - BASE:va - BASE + len(code[name])].hex(),
                             'new': code[name].hex(),
                             'note': f'第 94 步：红晕暗调自适应 {name}（{len(code[name])} 字节，{where}）'})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    total = 4 + sum(len(code[n]) for n, *_ in CAVES)
    print(f'wrote {out_mod} patches={len(m["patches"])} new code {total} bytes '
          + ' '.join(f'{n} {len(code[n])}/{c}' for n, _, c, _ in CAVES))


if __name__ == '__main__':
    assert len(sys.argv) == 3, __doc__
    build(sys.argv[1], sys.argv[2])
