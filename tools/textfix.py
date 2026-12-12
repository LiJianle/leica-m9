#!/usr/bin/env python3
"""Step 28: English MENU label too long. 「暗部高光细节」 was "Shadow & highlight" (step 26), which the
stock row draws cut to "Shadow & highligh" with its value pushed down a line. Now "Tone detail".

The English text is also the GUI/TRANS key, so the zh_s / zh entries (mod "text_add") move to the new key;
Chinese screens are unchanged. The string sits in place (0x282d3), the shorter text is NUL-padded.

    python3 tools/textfix.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import built_image, put

BASE = 0x20000
RENAMES = ((0x282d3, 'Shadow & highlight', 'Tone detail'),)
STEP_NAME = '第 28 步：英文菜单「Shadow & highlight」太长，改为「Tone detail」'


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    for addr, old, new in RENAMES:
        o = old.encode() + b'\0'
        assert img[addr - BASE:addr - BASE + len(o)] == o, hex(addr)
        assert len(new) < len(old)
        put(m, addr, o, new.encode().ljust(len(o), b'\0'), f'第 28 步：英文 {new!r}')
        for code, table in m['text_add'].items():
            if old in table:
                assert new not in table
                table[new] = table.pop(old)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'renamed {len(RENAMES)}; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
