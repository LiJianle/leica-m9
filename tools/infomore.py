#!/usr/bin/env python3
"""Step 69 (the owner, 2026-12-18: 「info 自定义的功能是不是覆盖全了 比如动态范围的优化是不是也能快速调了」).

The three INFO cards could take 11 items (step 31: ISO, 白平衡, 曝光补偿, 压缩格式, 分辨率, 镜头, 快门速度,
SD卡; step 45: 胶片风格, 颗粒效果, 日期水印). Four more, the switches of 画质设置 (白平衡偏移 is a two-axis
panel and stays in the menu):
  11 动态范围优化  id 0x10f1, options 关闭 / 标准 / 增强 (step 68)   card title key "DR"         动态范围
  12 AWB 增强      id 0x10f0, options 关闭 / 开启                    card title key "AWB+"       AWB 增强
  13 高 ISO 降噪   id 0x10f4, options 关闭 / 开启                    card title key "ISO NR"     ISO 降噪
  14 JPEG 超精细   id 0x10f6, options 关闭 / 开启                    card title key "JPEG+"      超精细
(short card titles: the menu names are wider than a card; 颗粒效果 gets the card key "Grain" too.) Values change through the same call as the
MENU popups (uiroot vt+0x0c), so they are stored and follow the user profiles as before.

- the item table (16 bytes per item) moves to 0xd2474 (dead dup / ioctl, tools/deadcode.py), 15 items;
  the old table at 0x42404 stays as it is (no longer read);
- the one load of the table (ic_rec, P0 = 0x42404 at 0xcf44c) points there;
- ic_free's end test and ic_des's two range tests: 11 -> 15 (as step 45 did 8 -> 11);
- the four title keys at 0x61204 (end of the dead region after step 44's tt_get).
A settings record that names item 11-14, read by an older build, fails its range test there and the
cards fall back to the default SD卡 / 快门速度 / 镜头 (the stock behaviour of that check).

    python3 tools/infomore.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import ROOT, built_image, put

BASE = 0x20000
OLD_TAB, OLD_N, LOAD = 0x42404, 11, 0xcf44c
NEW_TAB, NEW_END = 0xd2474, 0xd2568
STR, STR_END = 0x61204, 0x612d0
LIMITS = ((0xcc9c6, 2, 0x0890), (0xcf73a, 3, 0x0998), (0xcf752, 2, 0x0993))
OPTS_TONE, OPTS_ONOFF = 0xcb9e8, 0x27e04
NEW = [('DR', 0x10f1, OPTS_TONE, '动态范围', '動態範圍'), ('AWB+', 0x10f0, OPTS_ONOFF, 'AWB增强', 'AWB增強'),
       ('ISO NR', 0x10f4, OPTS_ONOFF, 'ISO 降噪', 'ISO 降噪'), ('JPEG+', 0x10f6, OPTS_ONOFF, '超精细', '超精細')]
GRAIN_ITEM, GRAIN_KEY = 9, ('Grain', '颗粒效果', '顆粒效果')    # card title: "Grain effect" is wider than a card
STEP_NAME = '第 69 步：INFO 下面三格加上 动态范围优化、AWB 增强、高 ISO 降噪、JPEG 超精细'


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    free = lambda lo, hi: all(q <= lo or p >= hi for p, q in spans) and at(img, lo, hi - lo) == at(stock, lo, hi - lo)
    assert free(NEW_TAB - 2, NEW_END) and free(STR, STR_END)

    old = at(img, OLD_TAB, 16 * OLD_N)
    assert struct.unpack_from('<I', old, 4)[0] == 0x2001 and struct.unpack_from('<I', old, 8 * 16 + 4)[0] == 0x10f8
    # rows of 画质设置: the ids and option tables used below
    for key, ident, opts, _, _ in NEW:
        assert any(struct.unpack_from('<8I', img, i)[1] == ident and struct.unpack_from('<8I', img, i)[5] == opts
                   for i in range(0x42344 - BASE, 0x423e4 - BASE, 32)), hex(ident)

    s, addr = b'', {}
    for key, *_ in NEW + [GRAIN_KEY]:
        addr[key] = STR + len(s); s += key.encode() + b'\0'
    assert STR + len(s) <= STR_END
    assert struct.unpack_from('<I', old, 16 * GRAIN_ITEM + 4)[0] == 0x10f9
    old = old[:16 * GRAIN_ITEM] + struct.pack('<I', addr['Grain']) + old[16 * GRAIN_ITEM + 4:]
    tab = old + b''.join(struct.pack('<4I', addr[k], ident, opts, 0) for k, ident, opts, _, _ in NEW)
    assert NEW_TAB % 4 == 0 and NEW_TAB + len(tab) <= NEW_END
    m['patches'] += [{'file': 'BF547', 'addr': hex(NEW_TAB), 'orig': at(stock, NEW_TAB, len(tab)).hex(), 'new': tab.hex(),
                      'note': f'第 69 步：INFO 下面三格的项目表，15 项（{len(tab)} 字节，放在没人调用的原厂代码 dup / ioctl {NEW_TAB:#x}–{NEW_END:#x}）'},
                     {'file': 'BF547', 'addr': hex(STR), 'orig': at(stock, STR, len(s)).hex(), 'new': s.hex(),
                      'note': f'第 69 步：四个卡片标题的英文 key（放在没人调用的原厂代码 {STR:#x}–{STR_END:#x}）'}]

    c = Asm(LOAD); c.li('P0', OLD_TAB); d = Asm(LOAD); d.li('P0', NEW_TAB)
    put(m, LOAD, c.assemble(), d.assemble(), '第 69 步：INFO 项目表 → 0xd2474（15 项）')
    for x, r, cmp in LIMITS:
        c = Asm(x); c.li(f'R{r}', OLD_N); d = Asm(x); d.li(f'R{r}', len(tab) // 16)
        assert at(img, x + 2, 2) == struct.pack('<H', cmp)
        put(m, x, c.assemble(), d.assemble(), f'第 69 步：INFO 项目数 {OLD_N} → {len(tab) // 16}')
    for code, col in (('zh_s', 3), ('zh', 4)):
        for row in NEW + [(GRAIN_KEY[0], 0, 0) + GRAIN_KEY[1:]]:
            assert row[0] not in m['text_add'][code]
            m['text_add'][code][row[0]] = row[col]
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod, len(tab) // 16, 'items')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
