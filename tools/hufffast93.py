#!/usr/bin/env python3
"""第 93 步：JPEG 霍夫曼 AC 熵编码加速

AC 系数循环合并读表与计算、32 位输出时减少寄存器保存，保留 FF 补零与块结束处理；
与第 91 步量化分组同源（Mac RC20，熵编码占该步节省约 82%）。
入口适配（与 Mac 版的差异）：原厂尾零扫描保留，0x22baa 起换新 AC 循环；
入口从 state 读回比特累加器 R2/R3（DC writer flush 后寄存器不是累加器状态，
原厂循环每步从 state 读，Mac 版假设寄存器有效会在 DC flush 时出错）；
扫描段 N=0 的 EOB 跳转（0x22b92）改指新 EOB 入口 eob0（先读 state 再发 EOB），
原厂 EOB 区已被新循环覆盖；EOB 改走原厂 writer 0x22db8。
模拟验证（128x96 合成图，相对第 92 步）：colour 957628→940024、neutral
804799→795656、grain2 10409381→10279730 指令，输出逐字节一致。未真机验证。

    python3 tools/hufffast93.py mods/m9-plus/mod-menu92.json mods/m9-plus/mod-menu93.json
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import ROOT, built_image, put
BASE = 0x20000
STEP_NAME = '第 93 步：JPEG霍夫曼AC熵编码加速'
PATCHES = [(0x22b92, 'a718', '扫描段N=0的EOB跳转改指新入口eob0'),
           (0x22baa, 'e83274aff0ae029143a00032400c821862905060fd63a2e07a00958f060c761c20e19f008508171cf0ae029343b00f322ae1a100515a935c08991195f0ae00e3e80020e1a0004553f8678508f113f0ae029143a007c4308082c60e8305c600408e530452455001320f32835c415a0ace060c1195000002ce01820d99000028507156c3502b493e14f0ae2b300567e8529a4031306e40b25682ac0ace290cc1ac0000006024e1ff00915a82c6428782ce4284139a000023080214109a82c6428782ce4284139a000023080214109a82c6428782ce4284139a000023080214109a82c6428782ce4284139a000023080214109a7c6042304930485281b016301d30032082408a565060ad6304cc280a6290000070ae46e53f00f0ae029343b0060c0f1017322de1a000aa5aeb5c1099199500e36f000520f0ae029143a0eb2f00000000000000000000000000000000000000000000000000000000', '霍夫曼AC循环（入口读state、EOB走writer，尾部零填充到原厂epilogue）')]

def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    for addr, new_hex, note in PATCHES:
        new = bytes.fromhex(new_hex); old = img[addr-BASE:addr-BASE+len(new)]
        assert old != new, hex(addr)
        try:
            put(m, addr, old, new, '第 93 步：' + note)
        except SystemExit:
            m['patches'].append({'file':'BF547','addr':hex(addr),'orig':stock[addr-BASE:addr-BASE+len(new)].hex(),'new':new_hex,'note':'第 93 步：'+note})
        img = built_image(m)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod,'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod} patches={len(m["patches"])}')

if __name__ == '__main__':
    assert len(sys.argv) == 3; build(sys.argv[1], sys.argv[2])

# ASM source (gas syntax, assembled with bfin gas, writer calls patched to 0x22db8):
# setup:
#  P5 = B0;
#  P4 = [SP+52];
#  P0 = [SP+44];
#  R2 = [P0];
#  R3 = [P0+4];
#  P0 = R0;
#  // AC count in P0. R5 = 10 * zero run minus one.
#  CC = P0 == 0;
#  IF CC JUMP eob;
#  P2 = [P4++];
#  R0 = 10;
#  R5 = -1;
#  LSETUP(acloop,advance) LC0 = P0;
# acloop:
#  R6 = W[P5++P2] (X);
#  CC = R6 == 0;
#  IF CC JUMP advance (BP);
#  R0 = 159;
#  CC = R5 < R0;
#  IF CC JUMP code (BP);
#  P0 = [SP+44];
#  [P0] = R2;
#  [P0+4] = R3;
# zrl:
#  P1 = R7;
#  P2 = 161;
#  P1 = P1 + P2;
#  P2 = P3 + (P2 << 1);
#  R0 = B[P1] (Z);
#  R1 = W[P2] (Z);
#  P0 = [SP+44];
# writer:
#  CALL end;
#  R0 = 160;
#  R5 = R5 - R0;
#  R0 += -1;
#  CC = R5 < R0;
#  IF !CC JUMP zrl;
#  P0 = [SP+44];
#  R2 = [P0];
#  R3 = [P0+4];
# code:
#  R0 = ABS R6;
#  R1 = R6 >> 31;
#  R0.L = SIGNBITS R0.L;
#  R6 = R6 - R1;
#  R0 = R4 - R0;
#  R1 = R5 + R0;
#  P0 = R1;
#  P1 = R7;
#  P2 = P3 + (P0 << 1);
#  P1 = P1 + P0;
#  R6 = EXTRACT(R6,R0.L) (Z) || R1 = W[P2] (Z);
#  R1 = LSHIFT R1 BY R0.L || R5 = B[P1] (Z);
#  R0 = R0 + R5;
#  R1 = R1 | R6;
#  R3 = R3 + R0;
#  CC = BITTST(R3,5);
#  IF !CC JUMP shortbits (BP);
#  P0 = [SP+44];
#  R5 = R3;
#  R5 += -32;
#  R3 = R0 - R5;
#  R2 <<= R3;
#  R6 = R1;
#  R6 >>= R5;
#  R2 = R2 | R6;
#  P2 = [P0+8];
#  R6 = EXTRACT(R1,R5.L) (Z) || P1 = [P0+12];
#  R0 = 0;
#  R4 = 255;
#  P2 = P1 + P2;
# .macro emit
#  R3 = R2 >> 24;
#  R2 = R2 << 8 || B[P2++] = R3;
#  CC = R3 == R4;
#  IF !CC JUMP next\@ (BP);
#  B[P2++] = R0;
# next\@:
# .endm
#  emit
#  emit
#  emit
#  emit
#  R4 = 15;
#  R0 = P2;
#  R1 = P1;
#  R1 = R0 - R1;
#  [P0+8] = R1;
#  R2 = R6;
#  R3 = R5;
#  JUMP reset;
# shortbits:
#  R2 <<= R0;
#  R2 = R2 | R1;
# reset:
#  R0 = 10;
#  R5 = -11;
# advance:
#  R5 = R5 + R0 (NS) || P2 = [P4++];
# eob:
#  P0 = [SP+36];
#  R6 = W[P0+126] (X);
#  P0 = [SP+44];
#  [P0] = R2;
#  [P0+4] = R3;
#  CC = R6 == 0;
#  IF !CC JUMP end;
#  P2 = R7;
#  P5 = 160;
#  P2 = P2 + P5;
#  P3 = P3 + (P5 << 1);
#  R0 = B[P2] (Z);
#  R1 = W[P3] (Z);
# writer2:
#  CALL end;
#  JUMP end;
# eob0:
#  P0 = [SP+44];
#  R2 = [P0];
#  R3 = [P0+4];
#  JUMP eob;
# end:
