#!/usr/bin/env python3
"""第 92 步：8位像素展开与 DCT 第一遍行变换融合

6 个调用点改走融合入口 0x229a2，旧展开例程挪到 0x2127c（第90步中性色度区零填充处），
L1 映射旧入口保留。模拟：全尺寸相对 RC17 累计 -6.30%，输出逐字节一致，未真机验证。
依赖第 90 步（中性色度区）与第 91 步后的镜像状态，须按步序运行。

    python3 tools/dctfast92.py mods/m9-plus/mod-menu91.json mods/m9-plus/mod-menu92.json
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import ROOT, built_image, put
BASE = 0x20000
STEP_NAME = '第 92 步：8位展开与DCT第一遍行变换融合'
FUSED = 'ffe28ef4600530b1003401326064083434e10e00689f35e11200a16b4268a2e05c208b9c04ce1b46819c000004ce0942009d00000a9d1c20e62f0000000000000000600531b14164093434e10a0035e10e00a3e042201032109018cc40401290000018c4d04404c6094204c61b4601c403c6'
ENTRY = '48e10f0008e130290134a16b42680000'
SITES = [0x21136,0x211f4,0x213fa,0x21486,0x21500,0x215cc]

def apply(m, addr, new, note):
    img = built_image(m); old = img[addr-BASE:addr-BASE+len(new)]
    stock = open(os.path.join(ROOT,'work','unpacked','BF547'),'rb').read()
    try: put(m, addr, old, new, '第 92 步：'+note)
    except SystemExit:
        m['patches'].append({'file':'BF547','addr':hex(addr),'orig':stock[addr-BASE:addr-BASE+len(new)].hex(),'new':new.hex(),'note':'第 92 步：'+note})

def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    assert img[0x2127c-BASE:0x2127c-BASE+58] == bytes(58), 'old-expand slot not zero (step 90 first)'
    apply(m, 0x2127c, img[0x22960-BASE:0x22960-BASE+50], '旧展开例程挪位')
    apply(m, 0x22960, bytes.fromhex(FUSED), '融合展开+DCT行变换')
    for addr in SITES:
        a = Asm(addr+16); a.call(0x229a2)
        apply(m, addr, bytes.fromhex(ENTRY) + a.assemble(), '调用点改走融合入口')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod,'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod} patches={len(m["patches"])}')

if __name__ == '__main__':
    assert len(sys.argv) == 3; build(sys.argv[1], sys.argv[2])

# ASM source (gas syntax):
# --- rc21/entry.s ---
# .text
#  P0.H = 0xf;
#  P0.L = 0x2930;
#  I0 = R1;
#  P1 = -12;
#  P2 = 8;
#  NOP;
# --- rc21/fused.s ---
# .text
#  .org 4
# // Standalone 16-bit input uses the same row calculations as RC20.
# standalone:
#  [--SP] = (R7:4);
#  [SP+16] = R0;
#  I0 = R0;
#  P0 = R1;
#  R0 += 12;
#  I1 = R0;
#  M0 = 14;
#  I0 += 4;
#  M1 = 18;
#  P1 = -12;
#  P2 = 8;
#  LSETUP(wide,last) LC0 = P2;
# wide:
#  R3 = [I1--];
#  R3 = PACK(R3.L,R3.H) || R1 = [I0--];
#  R1 = PACK(R1.L,R1.H) || R0 = [I0];
#  R2 = [I1];
#  JUMP butterfly;
#  .org 56
# original:
#  JUMP standalone;
#  .org 0x42
# fused:
#  [--SP] = (R7:4);
#  [SP+16] = R1;
#  R1 += 8;
#  I1 = R1;
#  M0 = 10;
#  M1 = 14;
#  LSETUP(row,last) LC0 = P2;
#  P2 = R0;
# row:
#  R0 = [P2++];
#  (R1,R0) = BYTEUNPACK R1:0 || R2 = [P2++];
#  (R3,R2) = BYTEUNPACK R3:2;
#  R1 = PACK(R1.L,R1.H);
#  R3 = PACK(R3.L,R3.H);
# butterfly:
#  R0 = R0 +|+ R3, R3 = R0 -|- R3 (ASL);
#  R1 = R1 +|+ R2, R2 = R1 -|- R2 (ASL);
#  .org 0xd6
# last:
#  NOP;
