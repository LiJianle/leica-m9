#!/usr/bin/env python3
"""Step 74: 动态范围优化 retuned again on the public sample page (the owner, 2026-12-18):
「标准的暗部是不是也根据我们调整增强的稍微调整一下」 -> 「标准用方案 1」, and for 增强 「增强至少比标准强一点 有个最低」,
「1004538 现在 f 的提升太多了」, 「增强比 h 再收一点点点」.

标准 (LUTS slot 1 + 5/10/15): lift 5.9 as before, deepest stops lifted half as much (toe T 1.3 -> 0.6), highlights no longer
    pulled down (dark 2.4 -> 0, i.e. the stock values 225 / 244 at -1 / -0.5 stop come back).
增强 (slot 0 = level 9, levels C_k of tools/autotone.py): 标准 + mid-shadow lift 3.5 + 1.5 j / 9 (level j = 0..9 from step 71's
    rule: dark area x light ratio). So every level is a little stronger than 标准, the strongest only a little more.
    Black point, deepest stops and highlights are those of 标准.
Only tables change; the code of steps 44 / 71 stays.

    python3 tools/tone74.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import tone42
import tone50
import tonemod

LUTS_IN, LUTS_OUT = 'LUTS-t72', 'LUTS-t74'
STD = (5.9, 0.0, 0.6)
E0, E1 = 3.5, 5.0
STEP_NAME = '第 74 步：动态范围优化重调（标准：最暗处少提一半、高光回原厂；增强：在标准上多提中间暗部一点，最低档也比标准强）'


def level_params(j):
    return STD[0] + E0 + (E1 - E0) * j / 9, STD[1], STD[2]


def make_luts(src):
    d = bytearray(src); h1 = struct.unpack_from('<I', d, 4)[0]; stock = open(tone42.STOCK, 'rb').read(); done = set()
    for slot, j in [(1, None), (0, 9)] + [(at.ck(j), j) for j in range(at.NLEV)]:
        for base, std in ((0, 2), (5, 7), (10, 12), (15, 17)):
            i = slot + base; assert i not in done; done.add(i)
            t = tonemod.table(stock, std)
            new = tone50.curve(t, *(STD if j is None else level_params(j)))
            sd = tone50.curve(t, *STD)
            assert all(n >= s for n, s in zip(new, sd)), (i, j)                              # 增强 never below 标准
            assert all(abs(n - o) <= 1 for n, o in zip(new[1024:], t[1024:])), (i, j)         # upper half = stock
            assert all(n >= o for n, o in zip(new, t)), (i, j)                                # never darker than stock
            d[h1 + 2048 * i:h1 + 2048 * (i + 1)] = new
    assert len(d) == len(src) and len(done) == 48
    return bytes(d)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read()
    out = make_luts(src)
    open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), LUTS_OUT), 'wb').write(out)
    h1 = struct.unpack_from('<I', src, 4)[0]
    ch = [i for i in range(len(src)) if out[i] != src[i]]
    tabs = sorted({(i - h1) // 2048 for i in ch}); assert all(i >= h1 for i in ch), 'only tone tables change'
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT; m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    t = tonemod.table(open(tone42.STOCK, 'rb').read(), 2); pts = [int(2047 * 2 ** -s) for s in (10, 8, 7, 6, 5, 4, 1, .5)]
    print('stock   ', [t[p] for p in pts])
    print('标准    ', [tone50.curve(t, *STD)[p] for p in pts])
    for j in (0, 9): print(f'增强 {j}  ', [tone50.curve(t, *level_params(j))[p] for p in pts])
    print('tables changed', tabs, '; wrote', out_mod, LUTS_OUT)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
