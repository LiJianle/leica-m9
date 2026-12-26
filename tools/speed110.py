#!/usr/bin/env python3
"""Step 110: faster JPEG encoding, same bytes out (GitHub PR #5 by ZexinLiu725, steps 89-93 there).

The routines and their machine code are the pull request's work (its scripts carry the assembly source). This file only
puts them on our newest build: the PR was made on the public step 88, where the numbers 89-93 were still free.

One change: our step 98 (pn_kids) put code at 0xe2634, inside the last 4 bytes the PR's halo routine "lit" uses. lit is made
4 bytes shorter here: R0 = R4 << 7 (4 bytes) becomes R4 <<= 7 (2 bytes; R4 is not read afterwards), and the NOP in
front of its helper goes.

    python3 tools/speed110.py mods/m9-plus/mod-menu109.json mods/m9-plus/mod-menu110.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import ROOT, built_image, put

BASE = 0x20000
LIT, LIT_FREE = 0xe2514, 0xe2634                     # lit has to end before our own code
PIECES = [                                           # (address, what it does, machine code)
    (0xa71d6, '红晕：插值两端相等时直接取值',
     '080882c6c087404304c60300071882c6c187494304c60b020420100000000000'),
    (0xb8402, '红晕：pair 寻址缩短',
     '19604154415010490210e1650132455b2899a9e40100085021e1cc01880822100530804e084fc1b90850103228e19002105a109551a41530424e5243ffe3cc762030009541a4ffe3c77608300430b2b9ffe3d2760b4fc354030c0418a0bb01e256502701100000000000000000000000000000000000000000000000'),
    (0xe19d4, '红晕：光强小于 2 不混合',
     '920d'),
    (0xe2514, '红晕：lit 跳过没有贡献的绿色',
     '21e180000c538e5320e16701f040404d90bb20e1580021e1b700e040f1400850404d804380bb04600660a1ad1268a2e02d20289991b903600850a1b907c40300494300e35100145172bba1b9814e0260910c0918289982b9105007c4030000e34300965120e19600c24071b920e14d00c14020e18000515041502899414e085021e1ff0007c40140289a3456000c2818a86221e1abffe040f14022e10001085099e480001050484d085021e1ff0007c4030007c4014098e6800082c63c8021e195fff140085099e4c0001050484d0850fa6707c4030007c4024098e6c00027011000000022e1e8009008031c026010000cc3800082e140d2c9409a52ca40824e9a5023e100109a080518224e23e1000f9a50124e0232085a03600299825207c413041000'),
    (0x211b8, '色度块全是 128 时跳过 DCT 和量化（两遍色度合成一个循环）',
     'f643236c0732009001e1808041e180800808121479680260a2e00410009008588256020c091021e5680000600269a2e0022008921620073021e4680048e10f0008e130290134a16b4268000000e3cf0b21e41f0022e4170020e4680000e3220e21e5680010321891153049950152089749e10f0009e1f41f915c19931195f1b041e10f0001e1f41e4ae10f0020e468000ae1742071b10d6c21b832bd00e36e0c20e43d0055301009e751ad17860c0910f643965182c63680b1b8c8510568a22fc36f1e200034093470057068009c18ccc04d009c00000e9ea2e0060018ccc04d009c0f9e0e9e18ccc04d0f9e00000e9e0f9e300510000000000000000000'),
    (0xb8190, '颗粒：两个像素一起算',
     'b030b93000600034083444682568a4e01c402ce1f001b2e014500890119000cc01001990000004ca01e00295000082c6428604c61a0417c4020018c403000096615a046fa25a046d06340f3484041000000000000000000000000000000000000000'),
    (0xd1d74, '色彩查表：4×2 一组',
     '020047e102008030e0bb8130d0bb00600034083429e18000415a2ae14000555b4268b2e076201268a2e06e20009182a015c442092c5182c6848be4422c51246408a449e4200004c601000aa54be4240004c6130415c4c20204c60b0404c60bc08250ba50ffe36a5682c6308b056704c62d0a82c68889204e04c6200801e17f0041e17f000c5501e1c0ff41e1c0ff00c42108050c14180530029137c4020a17c40206454e434f5d57059382a037c4020a17c40206454e434f5d5785b0040c221804300aa44be4200004c6130437c4020a17c40206454e434f5d570db4854e4de620000aa54be4240004c6130437c4020a17c40206454e434f5d570db5854e4de62400206c116c406c68080210216e616ce0b90034d0b9083400e2390000000000000000000000'),
    (0x22e6c, '量化：每 8 个系数一组找最后一个非零',
     '42684095105200978168415aa2e0232003c80018009c099c04ca81e0009c099c04cac1e0029200009a5603c80018009c099c04ca01e003920000825603c80018039c099c04cad9e00092000003929a56020cc806e16f0891000c0a10e16f0891000c0610e16f0891000c0210e16fc1303038106049300850d0304ba8030c0107105282c6f8011000'),
    (0x21136, '调用改到融合入口',
     '48e10f0008e130290134a16b4268000000e32e0c'),
    (0x213fa, '调用改到融合入口',
     '48e10f0008e130290134a16b4268000000e3cc0a'),
    (0x21486, '调用改到融合入口',
     '48e10f0008e130290134a16b4268000000e3860a'),
    (0x21500, '调用改到融合入口',
     '48e10f0008e130290134a16b4268000000e3490a'),
    (0x215cc, '调用改到融合入口',
     '48e10f0008e130290134a16b4268000000e3e309'),
    (0x22960, 'DCT：8 位展开和第一遍行变换合在一起，入口 0x229a2',
     'ffe28ef4600530b1003401326064083434e10e00689f35e11200a16b4268a2e05c208b9c04ce1b46819c000004ce0942009d00000a9d1c20e62f0000000000000000600531b14164093434e10a0035e10e00a3e042201032109018cc40401290000018c4d04404c6094204c61b4601c403c601c44ac4'),
    (0x22b92, '霍夫曼：没有 AC 时跳到新入口',
     'a718'),
    (0x22baa, '霍夫曼：AC 循环，累加器留在寄存器里',
     'e83274aff0ae029143a00032400c821862905060fd63a2e07a00958f060c761c20e19f008508171cf0ae029343b00f322ae1a100515a935c08991195f0ae00e3e80020e1a0004553f8678508f113f0ae029143a007c4308082c60e8305c600408e530452455001320f32835c415a0ace060c1195000002ce01820d99000028507156c3502b493e14f0ae2b300567e8529a4031306e40b25682ac0ace290cc1ac0000006024e1ff00915a82c6428782ce4284139a000023080214109a82c6428782ce4284139a000023080214109a82c6428782ce4284139a000023080214109a82c6428782ce4284139a000023080214109a7c6042304930485281b016301d30032082408a565060ad6304cc280a6290000070ae46e53f00f0ae029343b0060c0f1017322de1a000aa5aeb5c1099199500e36f000520f0ae029143a0eb2f00000000000000000000000000000000000000000000000000000000'),
]


def shorten_lit(b):
    """the PR's lit, 4 bytes shorter (see above)"""
    b = bytes(b); at = lambda x: x - LIT
    def sub(b, x, old, new):
        o = at(x); old = bytes.fromhex(old); assert b[o:o + len(old)] == old, hex(x); return b[:o] + bytes.fromhex(new) + b[o + len(old):]
    b = sub(b, 0xe25f6, '0000', '')                  # NOP before the helper
    b = sub(b, 0xe25d8, '0850', '0c50')              # R0 = R0 + R1   ->  R0 = R4 + R1
    b = sub(b, 0xe25ce, '82c63c80', '3c4f')          # R0 = R4 << 7   ->  R4 <<= 7
    b = sub(b, 0xe25a2, '2818', '2718')              # jump to the end, 2 bytes nearer
    b = sub(b, 0xe2572, '00e34300', '00e34100')      # the two calls of the helper, 4 bytes nearer
    b = sub(b, 0xe2556, '00e35100', '00e34f00')
    assert LIT + len(b) == LIT_FREE; return b


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work/unpacked/BF547'), 'rb').read()
    for x, note, h in PIECES:
        new = bytes.fromhex(h); note = '第 110 步：' + note
        if x == LIT: new = shorten_lit(new)
        s = slice(x - BASE, x - BASE + len(new)); ours = [p for p in m['patches'] if p.get('file') == 'BF547' and 'addr' in p and int(p['addr'], 16) < x + len(new) and x < int(p['addr'], 16) + len(p['new']) // 2]
        if ours:
            assert len(ours) == 1, hex(x); p = ours[0]; o = int(p['addr'], 16); end = o + len(p['new']) // 2; more = stock[end - BASE:s.stop].hex()
            assert o <= x and img[end - BASE:s.stop].hex() == more, hex(x); p['new'] += more; p['orig'] += more      # lit: 2 stock bytes more
            put(m, x, img[s], new, note)
        else:
            assert img[s] == stock[s], hex(x)
            m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': stock[s].hex(), 'new': new.hex(), 'note': note})
    m['name'] += '；第 110 步：JPEG 编码、颗粒、红晕提速，输出不变（GitHub PR #5，ZexinLiu725）'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print('wrote', out_mod, len(m['patches']), 'patches')


if __name__ == '__main__':
    build(*sys.argv[1:3])
