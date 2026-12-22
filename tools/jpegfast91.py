#!/usr/bin/env python3
"""JPEG量化分组找末项（霍夫曼AC部分见第93步 hufffast93.py）

模拟指令数（Mac 报告，未真机验证）：组合相对上一步 -3.94%，关胶片关颗粒 -5.71%，输出逐字节一致。
补丁为等长原地替换：已有 patch 内部用 pixopts.put（校验旧字节），其余追加 patch（orig 为原厂字节）。
汇编源码见文件末尾 ASM 注释（gas 语法，字节已汇编并逐字节核对）。

    python3 tools/jpegfast91.py mods/m9-plus/mod-menu90.json mods/m9-plus/mod-menu91.json
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import ROOT, built_image, put
BASE = 0x20000
STEP_NAME = '第 91 步：JPEG量化分组找末项（霍夫曼AC部分见第93步 hufffast93.py）'
PATCHES = [(142936, '1e310b36434a3338003400360032093422e1000442684095105200978168415aa2e0232003c80018009c099c04ca81e0009c099c04cac1e0029200009a5603c80018009c099c04ca01e003920000825603c80018039c099c04cad9e00092000003929a56020cc806e16f0891000c0a10e16f0891000c0610e16f0891000c0210e16fc1303038106049300850d0304ba8030c0107105282c6f801100000000000', '量化分组找末项')]

def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    for addr, new_hex, note in PATCHES:
        new = bytes.fromhex(new_hex); old = img[addr-BASE:addr-BASE+len(new)]
        assert old != new, hex(addr)
        try:
            put(m, addr, old, new, f'第 91 步：' + note)
        except SystemExit:
            m['patches'].append({'file':'BF547','addr':hex(addr),'orig':stock[addr-BASE:addr-BASE+len(new)].hex(),'new':new_hex,'note':f'第 91 步：'+note})
        img = built_image(m)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod,'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod} patches={len(m["patches"])}')

if __name__ == '__main__':
    assert len(sys.argv) == 3; build(sys.argv[1], sys.argv[2])

# ASM source (gas syntax):
# --- rc20/ac.s ---
# .text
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
#  CC = R6 == 0;
#  IF !CC JUMP save;
#  P2 = R7;
#  P5 = 160;
#  P2 = P2 + P5;
#  P3 = P3 + (P5 << 1);
#  R0 = B[P2] (Z);
#  R1 = W[P3] (Z);
#  R6 = R3 + R0;
#  CC = BITTST(R6,5);
#  IF CC JUMP flush;
#  R3 = R6;
#  R2 <<= R0;
#  R2 = R2 | R1;
# save:
#  [P0] = R2;
#  [P0+4] = R3;
#  JUMP end;
# flush:
#  [P0] = R2;
#  [P0+4] = R3;
# writer2:
#  CALL end;
#  JUMP end;
#  .org 356
# end:
# --- rc20/quant.s ---
# .text
#  R3 = ASTAT;
#  B1 = R3;
#  BITSET(R3,8);
#  ASTAT = R3;
#  I0 = R0;
#  B0 = R0;
#  P0 = R0;
#  I1 = R1;
#  R2 = 1024;
#  P2 = 8;
#  R0 = W[P0] (X);
#  R0 = R0 - R2;
#  W[P0] = R0;
#  P1 = 16;
#  P1 = P1 + P0;
#  LSETUP(first,last) LC0 = P2;
# first:
#  MNOP || R0 = [I0++] || R1 = [I1++];
#  R2.H = R0.H * R1.H, R2.L = R0.L * R1.L || R0 = [I0++] || R1 = [I1++];
#  R3.H = R0.H * R1.H, R3.L = R0.L * R1.L || [P0++] = R2;
#  R2 = R2 | R3;
#  MNOP || R0 = [I0++] || R1 = [I1++];
#  R0.H = R0.H * R1.H, R0.L = R0.L * R1.L || [P0++] = R3;
#  R2 = R2 | R0;
#  MNOP || R3 = [I0++] || R1 = [I1++];
#  R3.H = R3.H * R1.H, R3.L = R3.L * R1.L || [P0++] = R0;
#  [P0++] = R3;
#  R2 = R2 | R3;
#  CC = R2 == 0;
# last:
#  IF !CC P1 = P0;
#  P1 += -4;
#  .rept 3
#  R0 = [P1];
#  CC = R0 == 0;
#  IF !CC JUMP hit;
#  P1 += -4;
#  .endr
# hit:
#  R0 = B1;
#  ASTAT = R0;
#  R0 = 2;
#  R1 = P1;
#  R0 = R0 + R1;
#  R2 = B0;
#  R3 = W[P1+2] (X);
#  CC = R3 == 0;
#  IF CC R0 = R1;
#  R0 = R0 - R2;
#  R0 = R0 >>> 1;
#  RTS;
