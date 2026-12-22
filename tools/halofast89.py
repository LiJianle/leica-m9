#!/usr/bin/env python3
"""红晕插值跳过加速（相等端点直接取值、无贡献绿色跳过混合）

模拟指令数（Mac 报告，未真机验证）：红晕缩图 1280x848 -9.89%，输出逐字节一致。
补丁为等长原地替换：已有 patch 内部用 pixopts.put（校验旧字节），其余追加 patch（orig 为原厂字节）。
汇编源码见文件末尾 ASM 注释（gas 语法，字节已汇编并逐字节核对）。

    python3 tools/halofast89.py mods/m9-plus/mod-menu88.json mods/m9-plus/mod-menu89.json
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import ROOT, built_image, put
BASE = 0x20000
STEP_NAME = '第 89 步：红晕插值跳过加速（相等端点直接取值、无贡献绿色跳过混合）'
PATCHES = [(684502, '080882c6c087404304c60300071882c6c187494304c60b020420100000000000', '红晕插值相等端点跳过'), (924116, '920d', '红晕光强<2跳过绿色混合'), (754680, '6701d0b9fdb91832eb5a19604154415010490210e1650132455b2899a9e40100085021e1cc01880822100530804e084fc1b90850103228e19002105a109551a41530424e5243ffe3cc762030009541a4ffe3c77608300430b2b9ffe3d2760b4fc354030c0418a0bb01e256502701100000000000000000000000000000000000000000000000', '红晕pair缩短寻址'), (926988, '9ce480009ee4c00021e180000c538e5320e16701f040404d90bb20e1580021e1b700e040f1400850404d804380bb04600660a1ad1268a2e02d20289991b903600850a1b907c40300494300e35100145172bba1b9814e0260910c0918289982b9105007c4030000e34300965120e19600c24071b920e14d00c14020e18000515041502899414e085021e1ff0007c40140289a3456000c2818a86221e1abffe040f14022e10001085099e480001050484d085021e1ff0007c4030007c4014098e6800082c63c8021e195fff140085099e4c0001050484d0850fa6707c4030007c4024098e6c00027011000000022e1e8009008031c026010000cc3800082e140d2c9409a52ca40824e9a5023e100109a080518224e23e1000f9a50124e0232085a03600299825207c413041000', '红晕lit跳过无贡献绿色')]

def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    for addr, new_hex, note in PATCHES:
        new = bytes.fromhex(new_hex); old = img[addr-BASE:addr-BASE+len(new)]
        assert old != new, hex(addr)
        try:
            put(m, addr, old, new, f'第 89 步：' + note)
        except SystemExit:
            m['patches'].append({'file':'BF547','addr':hex(addr),'orig':stock[addr-BASE:addr-BASE+len(new)].hex(),'new':new_hex,'note':f'第 89 步：'+note})
        img = built_image(m)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod,'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod} patches={len(m["patches"])}')

if __name__ == '__main__':
    assert len(sys.argv) == 3; build(sys.argv[1], sys.argv[2])

# ASM source (gas syntax):
# --- rc18/interp.s ---
# .text
#  CC = R0 == R1;
#  R3 = R0 >> 8;
#  R0 = R0.B (Z);
#  R0 = PACK(R3.L,R0.L);
#  IF CC JUMP same;
#  R3 = R1 >> 8;
#  R1 = R1.B (Z);
#  R1 = PACK(R3.L,R1.L);
#  JUMP mix;
# same:
#  RTS;
#  .org 32
# mix:
# --- rc18/pair.s ---
# .text
#  [--SP] = RETS;
#  R0 = [FP-12];
#  P5 = [FP-4];
#  P3 = R0;
#  P3 = P3 + P5;
#  R1 = 3;
#  R1 = R1 & R0;
#  R1 = R1 + R0;
#  CC = BITTST(R0,2);
#  IF !CC JUMP first;
#  R1 += 60;
# first:
#  P0 = R1;
#  P5 = P5 + P0;
#  R0 = B[P5] (Z);
#  R1 = B[P5+1] (Z);
#  R0 = R0 + R1;
#  R1 = 460;
#  CC = R0 < R1;
#  IF !CC JUMP done;
#  R0 = R5;
#  R0 >>= 16;
#  R0 <<= 1;
#  R1 = [FP-16];
#  R0 = R0 + R1;
#  P2 = R0;
#  P0 = 656;
#  P0 = P0 + P2;
#  R0 = W[P2] (Z);
#  R1 = W[P2+2] (Z);
#  R2 = R5;
#  R2 >>= 8;
#  R2 = R2.B (Z);
# mix0:
#  CALL dark;
#  R4 = R0;
#  R0 = W[P0] (Z);
#  R1 = W[P0+2] (Z);
# mix1:
#  CALL dark;
#  R1 = R0;
#  R0 = R4;
#  R2 = [FP-20];
# mix2:
#  CALL dark;
#  R3 <<= 1;
#  R3 = R3 & R0;
#  CC = R3 == 0;
#  IF CC JUMP done;
#  [FP-24] = R0;
# lit:
#  JUMP.L dark;
# done:
#  RETS = [SP++];
# dark:
#  RTS;
# --- rc18/lit.s ---
# .text
# // JPEG only. P4 points to hs_v, P3 to chroma, P5 to luma.
# // Use the existing pair stack frame and saved return address.
#  R4 = B[P3+128] (Z);
#  R6 = B[P3+192] (Z);
#  R1 = 128;
#  R4 = R4 - R1;
#  R6 = R6 - R1;
#  R0 = 359;
#  R0 *= R6;
#  R0 >>>= 8;
#  [FP-28] = R0;
#  R0 = 88;
#  R1 = 183;
#  R0 *= R4;
#  R1 *= R6;
#  R0 = R0 + R1;
#  R0 >>>= 8;
#  R0 = -R0;
#  [FP-32] = R0;
#  R4 = 0;
#  R6 = 0;
#  P1 = [P4+24];
#  P2 = 2;
#  LSETUP(pixel, last) LC0 = P2;
# pixel:
#  R0 = B[P5] (Z);
#  R1 = [FP-28];
#  R3 = 0;
#  R0 = R0 + R1;
#  R1 = [FP-24];
#  R0 = MAX(R0,R3);
#  R1 = R1.B (Z);
#  CALL scale;
#  R4 = R4 + R2;
#  [FP-36] = R2;
#  R1 = [FP-24];
#  R1 >>= 16;
#  R2 = 0;
#  CC = R1 < 2;
#  IF CC JUMP noGreen;
#  R0 = B[P5] (Z);
#  R2 = [FP-32];
#  R0 = R0 + R2;
#  R0 = MAX(R0,R3);
#  CALL scale;
#  R6 = R6 + R2;
# noGreen:
#  R0 = 150;
#  R2 *= R0;
#  R1 = [FP-36];
#  R0 = 77;
#  R1 *= R0;
#  R0 = 128;
#  R1 = R1 + R2;
#  R1 = R1 + R0;
#  R0 = B[P5] (Z);
#  R1 >>= 8;
#  R0 = R0 + R1;
#  R1 = 255;
#  R0 = MIN(R0,R1);
# last:
#  B[P5++] = R0;
#  R0 = R4 | R6;
#  CC = R0 == 0;
#  IF CC JUMP done;
#  R0 = -43;
#  R1 = -85;
#  R0 *= R4;
#  R1 *= R6;
#  R2 = 256;
#  R0 = R0 + R1;
#  R1 = B[P3+128] (Z);
#  R0 = R0 + R2;
#  R0 >>>= 9;
#  R0 = R0 + R1;
#  R1 = 255;
#  R0 = MAX(R0,R3);
#  R0 = MIN(R0,R1);
#  B[P3+128] = R0;
#  R0 = R4 << 7;
#  R1 = -107;
#  R1 *= R6;
#  R0 = R0 + R1;
#  R1 = B[P3+192] (Z);
#  R0 = R0 + R2;
#  R0 >>>= 9;
#  R0 = R0 + R1;
#  R2 += -1;
#  R0 = MAX(R0,R3);
#  R0 = MIN(R0,R2);
#  B[P3+192] = R0;
# done:
#  RETS = [SP++];
#  RTS;
#  .org 236
# scale:
#  R2 = 232;
#  CC = R0 < R2;
#  IF CC JUMP calc (BP);
#  R2 = 0;
#  RTS;
# calc:
#  R3 = R0.L * R0.L (IS);
#  R2 = 53824 (Z);
#  R1 *= R1;
#  R2 = R2 - R3;
#  R2 *= R1;
#  R2 >>= 16;
#  R2 = R2 + R3;
#  R3 = 4096;
#  CC = R2 < R3;
#  IF CC JUMP small;
#  R2 >>= 4;
#  R3 = 3840;
#  R2 = R2 + R3;
# small:
#  R2 >>= 2;
#  P0 = R2;
#  P0 = P0 + P1;
#  R3 = 0;
#  R2 = B[P0] (Z);
#  R2 = R2 - R0;
#  R2 = MAX(R2,R3);
#  RTS;
# --- rc18/zero.s ---
# .text
#  CC = R2 < 2 (IU);
