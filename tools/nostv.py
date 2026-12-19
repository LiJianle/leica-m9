#!/usr/bin/env python3
"""Step 73: the look STV MCY is gone (the owner, 2026-12-18: 「stv 不要了 去掉这个预设」).

Done like 500T in step 67 (tools/setpage.py):
- the option list of 胶片风格 loses its row (values in menu order 0 关闭, 3 STV MCY, 5 5207, 1 5207+, 2 800T -> 0, 5, 1, 2);
  the INFO card goes round the same list.
- a stored STV MCY (value 3, also in user profiles) is read back as 5207 (5). Step 67's sp_put (500T -> 800T) is replaced by
  sp_put2, which does both, in dead stock code after step 71's kd (0x47660..0x476c8).
Its tables and matrices stay in LUTS, unused.

    python3 tools/nostv.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from filmfx import FAsm
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
REG = (0x47660, 0x476c8)
STV, TO = 3, 5
STEP_NAME = '第 73 步：去掉胶片风格 STV MCY（存着的读成 5207）'


def bits(f, org=0x80000):
    a = FAsm(org); f(a); return a.assemble()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])

    def one(pat, lo=BASE, hi=0xe3000):
        i = img.find(pat, lo - BASE, hi - BASE); assert i >= 0 and img.find(pat, i + 1, hi - BASE) < 0, pat.hex(); return i + BASE

    # step 67's sp_put, reached from fm_put
    put_x = one(bits(lambda a: (a.li('R0', 7), a.and_('R1', 'R1', 'R0'), a.cmp('R1', '<u', 6)))) - 8
    sp = call_target(img, put_x); back = put_x + 8
    fm_set = struct.unpack_from('<H', img, sp + 2 - BASE)[0] | struct.unpack_from('<H', img, sp + 6 - BASE)[0] << 16
    old_sp = lambda a: (a.la('P0', fm_set), a.li('R0', 7), a.and_('R1', 'R1', 'R0'), a.li('R0', 4), a.cmp('R1', '==', 'R0'), a.li('R0', 2), a.movcc('R1', 'R0'), a.jump_l(back))
    assert at(img, sp, len(bits(old_sp, sp))) == bits(old_sp, sp), 'sp_put is not what step 67 made'
    # new code
    a = FAsm(REG[0]); a.label('sp_put2')
    a.la('P0', fm_set); a.li('R0', 7); a.and_('R1', 'R1', 'R0')
    a.li('R0', 4); a.cmp('R1', '==', 'R0'); a.li('R0', 2); a.movcc('R1', 'R0')          # 500T -> 800T (step 67)
    a.li('R0', STV); a.cmp('R1', '==', 'R0'); a.li('R0', TO); a.movcc('R1', 'R0')       # STV MCY -> 5207
    a.jump_l(back)
    c = a.assemble(); a.verify(); assert REG[0] + len(c) <= REG[1]
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2; assert a1 <= REG[0] or a0 >= REG[0] + len(c), p['addr']
    assert at(img, REG[0], len(c)) == at(stock, REG[0], len(c))
    assert not any(REG[0] <= struct.unpack_from('<I', img, i)[0] < REG[1] for i in range(0, len(img) - 4, 2))
    assert not any(img[x + 1 - BASE] in (0xe2, 0xe3) and REG[0] <= call_target(img, x) < REG[1] for x in range(BASE, 0xe3000, 2))
    m['patches'].append({'file': 'BF547', 'addr': f'{REG[0]:#x}', 'orig': at(stock, REG[0], len(c)).hex(), 'new': c.hex(),
                         'note': f'第 73 步：sp_put2，存着的 500T 读成 800T、STV MCY 读成 5207（{len(c)} 字节，没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）'})
    old_j = at(img, put_x, 8); new_j = bits(lambda a: a.jump_l(REG[0]), put_x); new_j += bytes(8 - len(new_j))
    put(m, put_x, old_j, new_j, '第 73 步：fm_put → sp_put2')

    # option list: 0, 3, 5, 1, 2, end -> 0, 5, 1, 2, end
    s_at = lambda t: img.find(t + b'\0') + BASE
    B = lambda x: struct.unpack_from('<5I', img, x - BASE)
    hit = [x for x in range(BASE, BASE + len(img) - 140, 4) if [B(x + 20 * i)[1] for i in range(5)] == [0, 3, 5, 1, 2]
           and B(x + 20)[0] == s_at(b'STV MCY') and B(x + 80)[0] == s_at(b'800T') and not any(B(x + 100))]
    assert len(hit) == 1, hit
    x = hit[0]; put(m, x + 20, at(img, x + 20, 80), at(img, x + 40, 60) + bytes(20), '第 73 步：胶片风格去掉 STV MCY')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'sp_put {sp:#x} -> sp_put2 {REG[0]:#x}+{len(c)}; list at {x:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
