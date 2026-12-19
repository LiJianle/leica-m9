#!/usr/bin/env python3
"""Step 83b: clearer names (the owner, 2026-12-19: 「有一些简写的有问题看不懂 比如超精细 然后设置里的超精细 jpg 改个名字吧
大概意思是压缩比较少的 jpg」; picked: 「高质量 jpg」, and on the INFO cards ISO 降噪 -> 高ISO降噪, 动态范围 -> 动态优化,
DNG+精细 -> DNG+JPG).

- menu row JPEG 超精细 -> 高质量 JPG (English key "JPEG super fine" -> "High quality JPG", written in place:
  the slot at 0x2c074 has 20 bytes before the code after it);
- INFO card title DR 动态范围 -> 动态优化;
- 高 ISO 降噪 and 高质量 JPG leave the INFO card list (the owner, after seeing that 高ISO降噪 / 高质量JPG are wider than
  a card: 「高质量 jpg 和高 iso 降噪都从 info 页去掉吧」). They were the last two of step 69's 15 items, so only the item
  count goes 15 -> 13 at step 69's three range tests (the table keeps its 15 rows; rows 13 and 14 are no longer read).
  A saved layout naming item 13 or 14 fails that range test and the cards fall back to SD卡 / 快门速度 / 镜头, as
  step 69 describes for older builds. Their title keys "ISO NR" / "JPEG+" leave text_add;
- INFO card value of 压缩格式: DNG+fine / DNG+bas. (DNG+精细 / DNG+基本) -> DNG+JPG for both (the owner accepted that
  the card no longer tells fine from basic; the menu still does).

    python3 tools/rename83.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put

BASE = 0x20000
ROW, OLD_EN, NEW_EN, SLOT = 0x2c074, 'JPEG super fine', 'High quality JPG', 20
ROW_ZH = ('高质量 JPG', '高質量 JPG')
CARDS = {'DR': ('动态优化', '動態優化'),
         'DNG+fine': ('DNG+JPG', 'DNG+JPG'), 'DNG+bas.': ('DNG+JPG', 'DNG+JPG')}
STEP_NAME = '第 83 步：JPEG 超精细改名高质量 JPG；INFO 卡片：动态优化、DNG+JPG，去掉高 ISO 降噪和高质量 JPG 两项'
LIMITS = ((0xcc9c6, 2, 0x0890), (0xcf73a, 3, 0x0998), (0xcf752, 2, 0x0993))   # step 69's item-count tests
N_OLD, N_NEW = 15, 13


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    o = bytes(img[ROW - BASE:ROW - BASE + SLOT]); assert o == OLD_EN.encode().ljust(SLOT, b'\0'), o
    assert img[ROW - BASE - 1] == 0 and len(NEW_EN) + 1 <= SLOT
    put(m, ROW, o, NEW_EN.encode().ljust(SLOT, b'\0'), f'第 83 步：{OLD_EN!r} → {NEW_EN!r}（原位，20 字节的位置）')
    for code, col in (('zh_s', 0), ('zh', 1)):
        t = m['text_add'][code]
        assert t.pop(OLD_EN) in ('JPEG 超精细', 'JPEG 超精細') and NEW_EN not in t
        t[NEW_EN] = ROW_ZH[col]
        for k, v in CARDS.items():
            assert k in t, (code, k); t[k] = v[col]
        for k in ('ISO NR', 'JPEG+'):
            assert k in t; del t[k]
    for x, r, cmp in LIMITS:
        c = Asm(x); c.li(f'R{r}', N_OLD); d = Asm(x); d.li(f'R{r}', N_NEW); o = c.assemble()
        assert bytes(img[x - BASE:x - BASE + len(o)]) == o and bytes(img[x + 2 - BASE:x + 4 - BASE]) == cmp.to_bytes(2, 'little'), hex(x)
        put(m, x, o, d.assemble(), f'第 83 步：INFO 项目数 {N_OLD} → {N_NEW}（去掉高 ISO 降噪、高质量 JPG）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
