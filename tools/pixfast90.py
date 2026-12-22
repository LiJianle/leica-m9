#!/usr/bin/env python3
"""颗粒并行、色彩查表分组、中性色度块跳过变换量化

模拟指令数（Mac 报告，未真机验证）：组合相对上一步 -4.23%；普通彩色样本 +0.58%/+0.65%（色度检查成本），开颗粒/灰度受益。
补丁为等长原地替换：已有 patch 内部用 pixopts.put（校验旧字节），其余追加 patch（orig 为原厂字节）。
汇编源码见文件末尾 ASM 注释（gas 语法，字节已汇编并逐字节核对）。

    python3 tools/pixfast90.py mods/m9-plus/mod-menu89.json mods/m9-plus/mod-menu90.json
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import ROOT, built_image, put
BASE = 0x20000
STEP_NAME = '第 90 步：颗粒并行、色彩查表分组、中性色度块跳过变换量化'
PATCHES = [(135608, 'f643236c0732009001e1808041e180800808121479680260a2e00410009008588256020c091021e5680000600269a2e0022008921620073021e4680000e3b60b41e10f0020e4680001e1302900e3ca0b21e41f0022e4170020e4680000e3220e21e5680010321891153049950152089749e10f0009e1f41f915c19931195f1b041e10f0001e1f41e4ae10f0020e468000ae1742071b10d6c21b832bd00e36e0c20e43d0055301009e751ad17860c0910f643965182c63680b1b8c8510568a22fc36f1e2000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000000', '中性色度块跳过变换量化'), (754062, 'c404b030b93000600034083444682568a4e01c402ce1f001b2e014500890119000cc01001990000004ca01e00295000082c6428604c61a0417c4020018c403000096615a046fa25a046d06340f3484041000000000000000000000000000000000000000', '颗粒并行像素运算'), (859498, '06e10f0046e10f0007e1020047e102008030e0bb8130d0bb00600034083429e18000415a2ae14000555b4268b2e076201268a2e06e20009182a015c442092c5182c6848be4422c51246408a449e4200004c601000aa54be4240004c6130415c4c20204c60b0404c60bc08250ba50ffe36a5682c6308b056704c62d0a82c68889204e04c6200801e17f0041e17f000c5501e1c0ff41e1c0ff00c42108050c14180530029137c4020a17c40206454e434f5d57059382a037c4020a17c40206454e434f5d5785b0040c221804300aa44be4200004c6130437c4020a17c40206454e434f5d570db4854e4de620000aa54be4240004c6130437c4020a17c40206454e434f5d570db5854e4de62400206c116c406c68080210216e616ce0b90034d0b9083400e2390000000000000000000000', '色彩查表4x2分组')]

def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    for addr, new_hex, note in PATCHES:
        new = bytes.fromhex(new_hex); old = img[addr-BASE:addr-BASE+len(new)]
        assert old != new, hex(addr)
        try:
            put(m, addr, old, new, f'第 90 步：' + note)
        except SystemExit:
            m['patches'].append({'file':'BF547','addr':hex(addr),'orig':stock[addr-BASE:addr-BASE+len(new)].hex(),'new':new_hex,'note':f'第 90 步：'+note})
        img = built_image(m)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod,'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod} patches={len(m["patches"])}')

if __name__ == '__main__':
    assert len(sys.argv) == 3; build(sys.argv[1], sys.argv[2])

# ASM source (gas syntax):
# --- rc19/neutral.s ---
# .text
# // Replace two chroma passes. Sign encodes first pass, restored at boundary.
#  R6 = ~R6;
# pass:
#  P3 += 4;
# block:
#  P0 = R7;
#  R0 = [P0++];
#  R1.L = 0x8080;
#  R1.H = 0x8080;
#  CC = R0 == R1;
#  IF !CC JUMP normal (BP);
#  P1 = 15;
#  R2 = 0;
#  LSETUP(test, last) LC0 = P1;
# test:
#  R0 = [P0++];
#  R0 = R0 ^ R1;
# last:
#  R2 = R2 | R0;
#  CC = R2 == 0;
#  IF !CC JUMP normal;
#  P1 = [P4+416];
#  R0 = 0;
#  P2 = 32;
#  LSETUP(clear,clear) LC0 = P2;
# clear:
#  [P1++] = R0;
#  JUMP quantized;
# normal:
#  R0 = R7;
#  R1 = [P4+416];
# load:
#  CALL end;
#  R1.H = 0xf;
#  R0 = [P4+416];
#  R1.L = 0x2930;
# transform:
#  CALL end;
#  R1 = [P4+124];
#  R2 = [P4+92];
#  R0 = [P4+416];
# quantize:
#  CALL end;
# quantized:
#  P1 = [P4+416];
#  P2 = R0;
#  R0 = [P3];
#  R2 = R5;
#  R1 = W[P1] (X);
#  R0 = R1 - R0;
#  W[P1] = R0;
#  P1.H = 0xf;
#  P1.L = 0x1ff4;
#  P2 = P1 + (P2 << 1);
#  [P3] = R1;
#  R1 = W[P2] (Z);
#  [SP+12] = R1;
#  R1.H = 0xf;
#  R1.L = 0x1ef4;
#  P2.H = 0xf;
#  R0 = [P4+416];
#  P2.L = 0x2074;
#  [SP+20] = R1;
#  P5 += 1;
#  R1 = [FP-120];
#  [SP+16] = P2;
# encode:
#  CALL end;
#  R0 = [P4+244];
#  R2 = P5;
#  CC = R0 <= R2;
#  R7 = R7 + R4;
#  IF !CC JUMP block (BP);
#  CC = R6 < 0;
#  IF !CC JUMP done;
#  R6 = ~R6;
#  R6 = R6 + R2;
#  R0 = R6 << 6;
#  R1 = [FP-84];
#  R7 = R0 + R1;
#  P5 = 0;
#  JUMP pass;
# done:
#  P3 += -8;
#  JUMP end;
#  .org 254
# end:
# --- rc19/grain.s ---
# .text
#  [--SP] = (P5:4);
#  R6 = I0;
#  R7 = I1;
#  R0 = 0;
#  I0 = R0;
#  I1 = R0;
#  P4 = 8;
#  P5 = 4;
#  LSETUP(row, rowend) LC0 = P4;
#  P4 = 496;
# row:
#  LSETUP(pixel, last) LC1 = P5;
# pixel:
#  R0 = [P1++];
#  R1 = [P2++];
#  R0 = R0 +|+ R1 || R1 = [P3++];
#  R0.H = R0.H * R1.H, R0.L = R0.L * R1.L || R2 = W[P0] (Z);
#  R3 = R2 << 8;
#  R2 = PACK(R2.L,R3.L);
#  R0 = BYTEOP3P (R1:0,R3:2) (LO);
#  R0 = BYTEPACK(R0,R3);
# last:
#  W[P0++] = R0;
#  P1 = P1 + P4;
#  P4 += -32;
#  P2 = P2 + P4;
# rowend:
#  P4 += 32;
#  I0 = R6;
#  I1 = R7;
#  (P5:4) = [SP++];
#  RTS;
# --- rc19/color.s ---
# .text
# // P0 and P5 point at MCU, P4 at lookup table. Preserve both DAG indices.
#  R6.L = 15;
#  R6.H = 15;
#  R7.L = 2;
#  R7.H = 2;
#  R0 = I0;
#  [FP-8] = R0;
#  R0 = I1;
#  [FP-12] = R0;
#  R0 = 0;
#  I0 = R0;
#  I1 = R0;
#  P1 = 128;
#  P1 = P1 + P0;
#  P2 = 64;
#  P5 = P5 + P2;
#  P2 = 8;
#  LSETUP(rows,rowend) LC1 = P2;
# rows:
#  P2 = 2;
#  LSETUP(group,last) LC0 = P2;
# group:
#  R0 = [P0];
#  R2 = [P0+8];
#  (R5,R4) = BYTEOP16P(R1:0,R3:2);
#  R4 = R4 + R5;
#  R5 = R4 >> 16;
#  R4 = R4.L (Z);
#  R4 = R4 + R5;
#  R4 += 4;
#  R0 = W[P1+0] (Z);
#  R1 = W[P1+64] (Z);
#  R0 = PACK(R1.L,R0.L);
#  R2 = W[P1+8] (Z);
#  R3 = W[P1+72] (Z);
#  R2 = PACK(R3.L,R2.L);
#  (R3,R1) = BYTEOP16P(R1:0,R3:2);
#  R2 = PACK(R3.L,R1.L);
#  R0 = PACK(R3.H,R1.H);
#  R2 = R2 + R0;
#  R2 = R2 + R7;
# lookup:
#  CALL finish;
#  R5 = R0 >> 26;
#  R5 += -32;
#  R5 = PACK(R5.L,R5.L);
#  R4 = R0 >> 15;
#  R0 >>= 4;
#  R4 = PACK(R0.L,R4.L);
#  R1.L = 127;
#  R1.H = 127;
#  R4 = R4 & R1;
#  R1.L = -64;
#  R1.H = -64;
#  R4 = R4 +|+ R1;
#  CC = R5 == 0;
#  IF CC JUMP chroma;
#  R0 = R5;
# .macro apply
#  R5 = BYTEOP3P (R1:0,R3:2) (HI);
#  R3 = BYTEOP3P (R1:0,R3:2) (LO);
#  R5 >>= 8;
#  R3 <<= 8;
#  R5 = R5 | R3;
# .endm
#  R2 = [P0];
#  apply
#  [P0] = R5;
#  R2 = [P0+8];
#  apply
#  [P0+8] = R5;
# chroma:
#  CC = R4 == 0;
#  IF CC JUMP restore;
#  R0 = R4;
#  R2 = W[P1+0] (Z);
#  R3 = W[P1+64] (Z);
#  R2 = PACK(R3.L,R2.L);
#  apply
#  W[P1+0] = R5;
#  R5 >>= 16;
#  W[P1+64] = R5;
#  R2 = W[P1+8] (Z);
#  R3 = W[P1+72] (Z);
#  R2 = PACK(R3.L,R2.L);
#  apply
#  W[P1+8] = R5;
#  R5 >>= 16;
#  W[P1+72] = R5;
# restore:
#  P0 += 4;
# last:
#  P1 += 2;
#  P0 += 8;
#  CC = P0 == P5;
#  IF !CC JUMP rowend;
#  P1 += -60;
# rowend:
#  P1 += 12;
#  R0 = [FP-8];
#  I0 = R0;
#  R0 = [FP-12];
#  I1 = R0;
# finish:
#  JUMP.L finish;
