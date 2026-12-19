#!/usr/bin/env python3
"""Step 80: the look 5207+ is gone (the owner, 2026-12-18: 「去掉 5207+吧」).

Done like STV MCY in step 73 (tools/nostv.py):
- the option list of 胶片风格 loses its row (0 关闭, 5 5207, 1 5207+, 2 800T -> 0, 5, 2); the INFO card goes round the same list.
- a stored 5207+ (value 1, also in user profiles) is read back as 5207 (5): step 73's sp_put2 gets one more line
  (still in the dead stock code 0x47660..0x476c8).
Its tables and matrices stay in LUTS, unused.

    python3 tools/no5207p.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nostv
from filmfx import FAsm
from pixopts import ROOT, built_image, put

BASE = 0x20000
REG = nostv.REG
PLUS, TO = 1, 5
STEP_NAME = '第 80 步：去掉胶片风格 5207+（存着的读成 5207）'


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    p73 = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) == REG[0]]
    assert len(p73) == 1 and '第 73 步：sp_put2' in p73[0]['note']
    old = bytes.fromhex(p73[0]['new'])
    # step 73's code, made again, must be what is there
    back = None
    for x in range(len(old) - 4, 0, -2):                       # the last instruction is JUMP.L back
        if old[x + 1] == 0xe2:
            a = FAsm(REG[0] + x); a.jump_l(0); off = (old[x] & 0xff) << 16 | struct.unpack_from('<H', old, x + 2)[0]
            off = off - (1 << 24) if off & (1 << 23) else off; back = REG[0] + x + 2 * off; break
    fm_set = struct.unpack_from('<H', old, 2)[0] | struct.unpack_from('<H', old, 6)[0] << 16

    def code(extra):
        a = FAsm(REG[0]); a.label('sp_put2')
        a.la('P0', fm_set); a.li('R0', 7); a.and_('R1', 'R1', 'R0')
        a.li('R0', 4); a.cmp('R1', '==', 'R0'); a.li('R0', 2); a.movcc('R1', 'R0')          # 500T -> 800T (step 67)
        a.li('R0', nostv.STV); a.cmp('R1', '==', 'R0'); a.li('R0', nostv.TO); a.movcc('R1', 'R0')   # STV MCY -> 5207 (step 73)
        if extra:
            a.li('R0', PLUS); a.cmp('R1', '==', 'R0'); a.li('R0', TO); a.movcc('R1', 'R0')  # 5207+ -> 5207
        a.jump_l(back)
        c = a.assemble(); a.verify(); return c
    assert code(False) == old, 'sp_put2 is not what step 73 made'
    c = code(True); assert REG[0] + len(c) <= REG[1]
    for p in m['patches']:
        if p['file'] == 'BF547' and p is not p73[0]:
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2; assert a1 <= REG[0] or a0 >= REG[0] + len(c), p['addr']
    assert at(img, REG[0] + len(old), len(c) - len(old)) == at(stock, REG[0] + len(old), len(c) - len(old))
    p73[0].update(orig=at(stock, REG[0], len(c)).hex(), new=c.hex())
    p73[0]['note'] += f'；第 80 步：5207+ 也读成 5207（{len(c)} 字节）'

    # option list: 0, 5, 1, 2, end -> 0, 5, 2, end
    s_at = lambda t: img.find(t + b'\0') + BASE
    B = lambda x: struct.unpack_from('<5I', img, x - BASE)
    hit = [x for x in range(BASE, BASE + len(img) - 120, 4) if [B(x + 20 * i)[1] for i in range(4)] == [0, 5, 1, 2]
           and B(x + 40)[0] == s_at(b'5207+') and B(x + 60)[0] == s_at(b'800T') and not any(B(x + 80))]
    assert len(hit) == 1, hit
    x = hit[0]; put(m, x + 40, at(img, x + 40, 40), at(img, x + 60, 20) + bytes(20), '第 80 步：胶片风格去掉 5207+')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'sp_put2 {len(old)} -> {len(c)} bytes, back {back:#x}; list at {x:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
