#!/usr/bin/env python3
"""Step 47: the date print appears, playback shows the JPG, all INFO cards can be selected (owner, 2026-12-17).

1. 「用了仿色 回放的时候 缩略图和加载完的图颜色不一样」
   A DNG + JPG shot is one picture in playback. Stock: imgstore_file_type_name 0x5ab78 (it also picks the file,
   the loader and the renderer of the entry) looks for DNG first, then JPG, then RAW. So playback showed the
   small preview with the film look and then the DNG, which has no look, grain or date. Now JPG comes first:
   the finished JPG is shown whenever there is one. DNG only and JPG only shots: as before.
     0x5ab90 / 0x5ab9c  the two format numbers (1 DNG, 2 JPG) swapped; 0x5ab98 / 0x5aba4 the two branch targets too
   The stock JPEG loader shows the thumbnail inside the JPG first, so the fast preview for DNGs is not needed here.
2. 「info 页不能调整的也能左右选择高亮吧 下面那三个卡片」
   All three small cards of the INFO page can be selected. A card that cannot be changed (SD卡, 快门速度) is only
   highlighted: it keeps its normal text, up / down / wheel do nothing. The first arrow selects the left card.
     ic_key  two tests of ic_edit -> always taken      ic_cell  kind test -> JUMP.L pj_cell

3. 「开了日期 拍的 jpg 图右下角没有日期」
   tools/filmfx.py (step 45) counts 16 x 8 blocks per line from the encoder object's [+0x84]. Stock 0x63938 stores the
   blocks of a 16-line strip there = two lines, so the line counter only reached half the height: the date at the bottom
   was never drawn, and the grain jumped every 8 lines. fx_start now takes half of it. tools/jpegencodetest.py runs
   Leica's encoder on a whole picture and compares the JPG file.
     fx_start  P1 = R0; R1 = [P1 + 0x84] -> JUMP.L pj_mw

Code: 0xa70cc (fs_logvol_adddevice / _create, tools/deadcode.py).

    python3 tools/playjpg.py mods/m9-plus/mod-menu46.json mods/m9-plus/mod-menu47.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import infocells as ic
from bfasm import Asm
from infocells import call_target, word
from pixopts import ROOT, built_image, put

BASE = 0x20000
REG = (0xa70cc, 0xa7228)
PICK, SLOT_START = 0x5ab78, 0xfd6d0
STEP_NAME = '第 47 步：DNG+JPG 的照片回放显示 JPG（带仿色、颗粒、日期）；修好日期印不出来；INFO 下面三张卡片都能选中'


def bits(fn, at=0x80000):
    a = Asm(at); fn(a); return a.assemble()


def find(img, lo, hi, pat, what):
    hit = [x for x in range(lo, hi - len(pat), 2) if img[x - BASE:x - BASE + len(pat)] == pat]
    assert len(hit) == 1, (what, [hex(h) for h in hit]); return hit[0]


def short(x, target):
    """JUMP.S target"""
    d = (target - x) // 2; assert -2048 <= d < 2048
    return struct.pack('<H', 0x2000 | (d & 0xfff))


def cc_branch(img, x):
    """target of the 16-bit IF [!]CC JUMP at x"""
    w = struct.unpack_from('<H', img, x - BASE)[0]; assert w & 0xe000 == 0 and w & 0x1000, hex(w)
    d = w & 0x3ff; return x + 2 * (d - 1024 if d & 0x200 else d)


def code(img, wheel, lsel, plain, val, pf, start):
    a = Asm(REG[0])
    # fx_start: blocks per 16-line strip -> blocks per line
    a.label('pj_mw')
    a.mov('P1', 'R0'); a.ld32('R1', 'P1', 0x84); a.lsr('R1', 1); a.jump_l(start + 6)

    # ic_cell, selected card, P4 = kind: 0 wheel, 1 lens, 2 / 3 read only -> the normal text
    a.label('pj_cell')
    a.cmp('P4', '==', 1); a.if_far(lsel)
    a.cmp('P4', '==', 0); a.if_far(wheel)
    a.mov('R0', 'R7'); a.mov('R1', 'FP'); a.add7('R1', -0x30); a.call(val)          # ic_plain, but 82 px wide as
    a.mov('R1', 'R5'); a.add7('R1', 10); a.li('R2', 82); a.li('R4', ic.WHITE); a.jump_l(pf)     # step 5 (same font size)
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)

    at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    # ---- sites on the INFO page
    ed = bits(lambda a: (a.ld32('R0', 'P0', 12), a.cmp('R0', '<=', 1)))
    edits = [x - 8 for lo, hi in ic.REGIONS for x in range(lo + 8, hi - 4, 2) if img[x - BASE:x - BASE + len(ed)] == ed]
    assert len(edits) == 1, [hex(e) for e in edits]; ic_edit = edits[0]          # LINK (4), CALL ic_rec (4), ...
    assert img[ic_edit - BASE:ic_edit - BASE + 4] == bits(lambda a: a.link(0xc))
    test = bits(lambda a: a.cmp('R0', '==', 0)); calls = []
    for lo, hi in ic.REGIONS:
        for x in range(lo, hi - 8, 2):
            if img[x + 1 - BASE] in (0xe2, 0xe3) and call_target(img, x) == ic_edit and img[x + 4 - BASE:x + 6 - BASE] == test:
                calls.append(x)
    br = [x + 6 for x in calls if struct.unpack_from('<H', img, x + 6 - BASE)[0] & 0xfc00 == 0x1000]      # IF !CC JUMP (short)
    # ic_key has two such tests (entering, moving) and one if_far (changing: a skip over a JUMP.L), which stays
    br = [x for x in br if not (cc_branch(img, x) == x + 6 and img[x + 3 - BASE] in (0xe2, 0xe3))]
    assert len(br) == 2, ([hex(c) for c in calls], [hex(b) for b in br])

    head = bits(lambda a: (a.cmp('P4', '==', 1),))
    cells = []
    for lo, hi in ic.REGIONS:
        for x in range(lo, hi - 8, 2):
            # CC = P4 == 1; IF !CC JUMP +6; JUMP.L ic_lsel
            if img[x - BASE:x - BASE + 2] == head and struct.unpack_from('<H', img, x + 2 - BASE)[0] & 0xfc00 == 0x1000 and cc_branch(img, x + 2) == x + 8:
                cells.append(x)
    assert len(cells) == 1, [hex(c) for c in cells]; cell = cells[0]
    lsel = call_target(img, cell + 4)
    # just before it: CC = R6 == 0; IF !CC JUMP +6; JUMP.L ic_plain
    assert img[cell - 8 - BASE:cell - 6 - BASE] == bits(lambda a: a.cmp('R6', '==', 0)) and cc_branch(img, cell - 6) == cell
    plain = call_target(img, cell - 4)

    # ic_plain: ... CALL ic_val; ...; CC = P4 == 1; IF !CC JUMP ic_pf
    pre = bits(lambda a: (a.mov('R0', 'R7'), a.mov('R1', 'FP'), a.add7('R1', -0x30)))
    assert img[plain - BASE:plain - BASE + len(pre)] == pre; val = call_target(img, plain + len(pre))
    q = find(img, plain, plain + 40, head, 'ic_pf test'); pf = cc_branch(img, q + 2)

    start = word(img, SLOT_START)                                              # fx_start
    mw = bits(lambda a: (a.mov('P1', 'R0'), a.ld32('R1', 'P1', 0x84))); assert len(mw) == 6 and at(start, 6) == mw, at(start, 6).hex()

    a = code(img, cell + 8, lsel, plain, val, pf, start); new = a.assemble(); n = a.verify(); L = a.labels
    assert REG[0] + len(new) <= REG[1], len(new)
    for p in m['patches']:
        if p['file'] == 'BF547':
            x = int(p['addr'], 16); assert x + len(p['new']) // 2 <= REG[0] or x >= REG[1]

    def add(addr, old, b, note):
        assert len(old) == len(b) and img[addr - BASE:addr - BASE + len(old)] == old, (hex(addr), note)
        m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': b.hex(), 'note': '第 47 步：' + note})

    def inside(addr, old, b, note):
        assert len(old) == len(b), (hex(addr), len(old), len(b)); put(m, addr, old, b, '第 47 步：' + note)

    add(REG[0], at(REG[0], len(new)), new, f'新代码（{len(new)} 字节，没人调用的原厂代码 {REG[0]:#x}–{REG[1]:#x}）')
    # ---- which file a picture is shown from: JPG before DNG
    for x, old, b in ((PICK + 0x18, '0960', '1160'), (PICK + 0x20, '1818', '3218'), (PICK + 0x24, '1160', '0960'), (PICK + 0x2c, '2c18', '1218')):
        add(x, bytes.fromhex(old), bytes.fromhex(b), '回放选文件：先 JPG、再 DNG（原厂先 DNG）')
    assert cc_branch(bytes.fromhex('3218').rjust(PICK + 0x22 - BASE, b'\0'), PICK + 0x20) == 0x5abfc
    assert cc_branch(bytes.fromhex('1218').rjust(PICK + 0x2e - BASE, b'\0'), PICK + 0x2c) == 0x5abc8
    # ---- date and grain: lines of blocks
    c = Asm(start); c.jump_l(L['pj_mw']); c.nop(); b = c.assemble(); c.verify(); inside(start, mw, b, '日期印 / 颗粒：每行块数取一半（原来高度只数到一半，日期画不出来）')
    # ---- INFO cards
    for x in br:
        inside(x, at(x, 2), short(x, cc_branch(img, x)), 'INFO 卡片：不能改的也能选中')
    c = Asm(cell); c.jump_l(L['pj_cell']); c.nop(); c.nop(); b = c.assemble(); c.verify()
    inside(cell, at(cell, 8), b, 'INFO 卡片：不能改的选中后只高亮')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(n, 'instructions verified,', len(new), 'of', REG[1] - REG[0], 'bytes;', {k: hex(v) for k, v in L.items() if k.startswith('pj_')},
          'ic_edit', hex(ic_edit), 'branches', [hex(b) for b in br], 'cell', hex(cell), 'lsel', hex(lsel), 'plain', hex(plain), 'val', hex(val), 'pf', hex(pf))
    return L


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
