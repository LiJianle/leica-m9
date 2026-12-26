#!/usr/bin/env python3
"""Step 133: room for the lens information in the picture files (a fault of our step 94 = PR #4, found 2026-12-26).

LensMake and LensModel (step 94) are two more entries of the EXIF directory, but the factory code reserves exactly as many places as it needs itself
(DNG 21, JPG 34). With a coded lens, or a lens set by hand, the last two entries lay over what follows: in a DNG BitsPerSample and the resolution of the
small picture (IFD0), in a JPG the resolution and the first letters of DateTime. The photo itself, its size and DateTimeOriginal were right.
Now two places more are reserved; without a lens they stay empty (24 zero bytes).

    python3 tools/lensroom133.py mods/m9-plus/mod-menu132.json mods/m9-plus/mod-menu133.json        test: tools/captest.py (heads)
"""
import json
import struct
import sys

import os
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import built_image

BASE = 0x20000
MARK = '第 133 步'
STEP_NAME = MARK + '：DNG / JPG 文件头给镜头信息多留两格（装编码镜头或手动选镜头时，以前会压坏后面的分辨率、日期）'
ROOM = ((0x67828, 0x13, 'dng_writer_ctor：DNG 的 EXIF 目录 21 → 23 格'), (0x6595c, 0x18, 'exif_ifd_builder_ctor：JPG 的 EXIF 目录 34 → 36 格'))
li = lambda n: struct.pack('<H', 0x6000 | n << 3)           # R0 = n (X)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); assert '第 94 步' in m['name']
    for a, n, note in ROOM: o = bytes(img[a - BASE:a - BASE + 2]); assert o == li(n), (hex(a), o.hex()); assert not any(p['file'] == 'BF547' and int(p['addr'], 16) < a + 2 and int(p['addr'], 16) + len(p['new']) // 2 > a for p in m['patches']); m['patches'].append(dict(file='BF547', addr=hex(a), orig=o.hex(), new=li(n + 2).hex(), note=f'{MARK}：{note}'))
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod, len(ROOM), 'places')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
