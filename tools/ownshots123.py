#!/usr/bin/env python3
"""Step 123 (the owner, 2026-12-24): 「之前的版本有时候有些人不成功 只有格式化了卡才行 这个修了吗」.

检测坏点 looked for its pictures itself (find3, step 14): the DCIM folder with the highest number, in it the three DNGs with the highest
numbers. The camera does not do it that way: it only knows folders NNN + its own suffix (LEICA, or the folder name of the profile,
0x85b90) and in them only files L + the folder number + 4 digits (0x85c10). So on a card with
- a folder of another camera with a higher number (101CANON, 999APPLE ..),
- a folder with another suffix and a higher number (another Leica, or a folder name used before),
- a DNG that was copied back or into a folder with another number,
the detection read those: 「失败」 every time, until the card was formatted.

Now it uses exactly the three pictures it has just taken: while step 122 runs, the name of every picture file is noted when the
camera opens it for writing (bf2sd_open_file, 0x3c62e: au_open, the last three), and the detection opens these names. No search any more.

All of it is in the room of find3 (0x4a372, our own code of step 14): au_find (at the old address: how many names are noted), au_path (name number R7
-> the path in the context, called from ut_detect 0xd14c4), au_open, the names (3 x 48 bytes) and the place of the next one.

    python3 tools/ownshots123.py mods/m9-plus/mod-menu122.json mods/m9-plus/mod-menu123.json        test: tools/autoshot122test.py --only used
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autoshot122 as A
import pixdetect as pd
from infocells import call_target
from pixopts import built_image, put
from swprof118 import Asm

BASE = 0x20000
STEP_NAME = '第 123 步：检测坏点只用自己刚拍的三张'
OPEN = 0x3c62e                                             # CALL fopen(R0 name, R1 "wb") in bf2sd_open_file; P4, P5 live
SLOT = 48


def ptr(a, dst, off): a.mov(dst, 'P5'); a.li('P2', off); a.add(dst, dst, 'P2')


def code(lo, au):
    a = Asm(lo)
    a.label('au_find')                                     # -> R0 how many names are noted (0..3)
    a.la('P0', 'names'); a.li('R0', 0)
    for i in range(3): a.ldb('R1', 'P0', SLOT * i); a.cmp('R1', '==', 0); a.if_cc(f'n{i}'); a.add7('R0', 1); a.label(f'n{i}')
    a.rts()
    a.label('au_path')                                     # P5 context, R7 0..2: its name -> the path in the context (0x40 bytes)
    a.mov('R0', 'R7'); a.li('R1', SLOT); a.mul('R0', 'R1'); a.la('P0', 'names'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); ptr(a, 'P1', pd.F_PATH); a.li('P2', SLOT // 4)
    a.label('p_l'); a.ld32('R0', 'P0', 0); a.st32('P1', 0, 'R0'); a.add7('P0', 4); a.add7('P1', 4); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc('p_l', neg=True)
    a.rts()
    a.label('au_open')                                     # writer thread, in place of CALL fopen: R0 name, R1 mode; notes the name while step 122 takes its pictures
    a.li('P0', au); a.ld32('R2', 'P0', A.ST); a.cmp('R2', '==', 0); a.if_cc('o_r')
    a.la('P1', 'next'); a.ld32('R2', 'P1', 0); a.mov('R3', 'R2'); a.add7('R3', 1); a.cmp('R3', '==', 3); a.if_cc('o_s', neg=True); a.li('R3', 0)
    a.label('o_s'); a.st32('P1', 0, 'R3'); a.li('R3', SLOT); a.mul('R2', 'R3'); a.la('P1', 'names'); a.mov('P2', 'R2'); a.add('P1', 'P1', 'P2'); a.mov('P0', 'R0'); a.li('P2', SLOT - 1)
    a.label('o_l'); a.ldb('R2', 'P0', 0); a.stb('P1', 0, 'R2'); a.cmp('R2', '==', 0); a.if_cc('o_r'); a.add7('P0', 1); a.add7('P1', 1); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc('o_l', neg=True)
    a.li('R2', 0); a.stb('P1', 0, 'R2')
    a.label('o_r'); a.jump_l(pd.FS_FOPEN)
    a.align(4); a.label('next'); a.data(bytes(4)); a.label('names'); a.data(bytes(3 * SLOT))
    b = a.assemble(); a.verify(); return b, a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); at = lambda x, n: bytes(img[x - BASE:x - BASE + n])
    asm = lambda lo, f: (lambda a: (f(a), a.assemble(), a.verify())[1])(Asm(lo)); call = lambda x, t: asm(x, lambda a: a.call(t))
    one = lambda b: (lambda i: (i + BASE, img.find(b, i + 1))[0] if i >= 0 and img.find(b, i + 1) < 0 else None)(img.find(b))
    f3 = one(asm(BASE, lambda a: (a.push(4, 3), a.link(0x20), a.li('R0', -1), a.st32('P5', pd.F_KEYS, 'R0'))))
    def vote(a): a.push(4, 3); [(a.mov(p, 'P5'), a.lo('P3', o & 0xffff), a.hi('P3', o >> 16), a.add(p, p, 'P3')) for p, o in (('P0', pd.LISTS), ('P1', pd.LISTS + pd.LISTSZ))]
    end = one(asm(BASE, vote)); assert f3 and end and 0 < end - f3 < 0x400, (f3, end); assert at(end - 2, 2) == asm(BASE, lambda a: a.rts())
    calls = [x for x in range(BASE, BASE + len(img) - 4, 2) if img[x + 1 - BASE] == 0xe3 and f3 <= call_target(img, x) < end and not f3 <= x < end]; assert len(calls) == 1, [hex(x) for x in calls]
    au = [int(q['addr'], 16) for q in m['patches'] if q.get('note', '').startswith('第 122 步：au_data')]; assert len(au) == 1
    b, a = code(f3, au[0]); assert len(b) <= end - f3, (len(b), end - f3)
    put(m, f3, at(f3, end - f3), b + bytes(end - f3 - len(b)), '第 123 步：不再到卡上找照片（find3），改用刚拍的三张的文件名（au_find、au_path、au_open）')
    # ut_detect: the path of picture R7. From P0 = P5 + F_PATH .. up to the third CALL strcpy, then det_frame
    lo = calls[0] + 0xe; n = 0x4c; head = asm(lo, lambda a: (a.mov('P0', 'P5'), a.lo('P2', pd.F_PATH), a.hi('P2', 0), a.add('P0', 'P0', 'P2'))); assert at(lo, len(head)) == head
    after = asm(lo + n, lambda a: (a.mov('R0', 'P5'), a.mov('R1', 'P5'), a.lo('R3', pd.F_PATH), a.hi('R3', 0), a.add('R1', 'R1', 'R3'), a.mov('R2', 'R7'))); assert at(lo + n, len(after)) == after
    def new(a): a.call(a_path); a.jump_l(lo + n)
    a_path = a.addr('au_path'); c = asm(lo, new); put(m, lo, at(lo, n), c + bytes(n - len(c)), '第 123 步：第 k 张的路径 = 记下的文件名（au_path）')
    old = call(OPEN, pd.FS_FOPEN); assert at(OPEN, 4) == old; m['patches'].append({'file': 'BF547', 'addr': hex(OPEN), 'orig': old.hex(), 'new': call(OPEN, a.addr('au_open')).hex(), 'note': '第 123 步：自动拍的照片开始写卡时记下文件名（au_open）'})
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'find3 {f3:#x}-{end:#x}, new {len(b)} of {end - f3} bytes; ' + ', '.join(f'{k} {a.addr(k):#x}' for k in ('au_find', 'au_path', 'au_open', 'next', 'names')))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
