#!/usr/bin/env python3
"""Step 24: 坏点屏蔽 options = 关闭 | 开启 | 检测坏点 (owner, 2026-12-12).

- 「清除坏点表」 is gone (option table entry 3 -> terminator).
- 「开启」 is only offered when there is a defect table: the step-14 set_labels (runs after every card
  mount / detection, the list is final then) gets a pre-hook that rewrites entries 1/2 of the option table:
  table n > 0 -> [关闭, 开启 N点, 检测坏点]; n = 0 -> [关闭, 检测坏点] and the switch pix_on = 0 (so the row
  never shows a value that is not in the list).
- A new detection REPLACES the old table (before: union with it). ut_detect 0xd1542: the "old list +
  sentinel" setup -> R6 = 0 (old count) and list A = the vote list itself; merge(VOTE, VOTE) = VOTE.
  (Not "sentinel at old point 0": a failed file write would then have left a broken list in RAM.)
- Result box (tools/pixguide.py): 「完成: 新增 X 点, 共 N 点」 -> 「完成: 共 N 点」 (first number dropped,
  r_done1 / r_done2 texts shortened in place).

Everything works on the already built mod (in-place byte patches with old-byte checks), like pixflag.py.

    python3 tools/pixopts.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import pixdetect
import pixguide

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = 0x20000
CODE = 0x50d30                         # after step 23 (0x50d10 + 30) in the dead region 0x50b64-0x51140
REGION_END = 0x51140
STEP_NAME = '第 24 步：坏点屏蔽选项改为 关闭/开启/检测坏点（没有坏点表时不显示开启），新检测覆盖旧表'

DET_OLD = ('1ee40100 0630 104f 0032 185a 00e1ffff 40e1ff7f 00e60200 4332 406c').replace(' ', '')
NUM1_SITE, NUM1_OLD = 0xd2fb2, '3752ffe38df1'          # R0 = R7 - R6; CALL itoa
R1_SITE, R1_OLD, R1_NEW = 0xd323e, '完成: 新增 ', '完成: 共 '
R2_SITE, R2_OLD = 0xd324e, ' 点, 共 '


def stock_path(m):
    """Leica's main program of the M9"""
    return os.path.join(ROOT, 'work', 'unpacked', 'BF547')


def built_image(m):
    img = bytearray(open(stock_path(m), 'rb').read())
    for p in m['patches']:
        if p['file'] == 'BF547':
            a = int(p['addr'], 16) - BASE; b = bytes.fromhex(p['new']); img[a:a + len(b)] = b
    return bytes(img)


def put(m, addr, old, new, note):
    """replace bytes inside an existing patch of m (old bytes checked), else add a patch"""
    assert len(old) == len(new)
    for p in m['patches']:
        if p['file'] != 'BF547':
            continue
        pa = int(p['addr'], 16); b = bytearray.fromhex(p['new'])
        if pa <= addr and addr + len(old) <= pa + len(b):
            assert b[addr - pa:addr - pa + len(old)] == old, f'unexpected bytes at {addr:#x}'
            b[addr - pa:addr - pa + len(old)] = new
            p['new'] = b.hex(); p['note'] += '；' + note
            return
    raise SystemExit(f'{addr:#x} is not inside a patch')


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    asms, _ = pixdetect.build_regions(stock)
    B, C = asms['B'].labels, asms['C'].labels
    img = built_image(m)
    pix_on = pixguide.find_pix_on(img, B['ut_action'])
    for p in m['patches']:
        if p['file'] == 'BF547':
            a = int(p['addr'], 16); n = len(p['new']) // 2
            assert a >= REGION_END or a + n <= CODE, f'space at {CODE:#x} used by {p["addr"]}'

    # 1) overwrite instead of union (ut_detect)
    det = 0xd1542
    c = Asm(det)
    c.li('R6', 0)
    c.mov('P0', 'P5'); c.li('P2', pixdetect.VOTE); c.add('P0', 'P0', 'P2')
    new = c.assemble(); c.verify()
    old = bytes.fromhex(DET_OLD)
    new += bytes.fromhex('0000') * ((len(old) - len(new)) // 2)
    put(m, det, old, new, '第 24 步：新检测覆盖旧表（R6 = 0，A 表 = 投票表）')

    # 2) option table: entry 3 (清除坏点表) -> terminator
    opts = C['pix_opts']
    e3 = struct.pack('<5I', C['lab_clr'], 3, 0, 0x100, 0)
    put(m, opts + 60, e3, bytes(20), '第 24 步：去掉「清除坏点表」')

    # 3) set_labels pre-hook
    sl = B['set_labels']
    a = Asm(CODE)
    a.label('po_labels')
    a.li('P1', C['ut_ptr']); a.ld32('P1', 'P1', 0); a.li('R0', 0)
    a.cmp('P1', '==', 0); a.if_cc('po_n')
    a.ld32('R0', 'P1', 4)
    a.label('po_n')
    a.li('P0', opts + 20)
    a.cmp('R0', '==', 0); a.if_cc('po_have', neg=True)
    a.li('R1', C['lab_det']); a.st32('P0', 0, 'R1'); a.li('R1', 2); a.st32('P0', 4, 'R1')
    a.li('R1', 0)
    for k in range(5):
        a.st32('P0', 20 + 4 * k, 'R1')
    a.li('P1', pix_on); a.st32('P1', 0, 'R1')
    a.jump_s('po_tail')
    a.label('po_have')
    a.li('R1', C['lab_on']); a.st32('P0', 0, 'R1'); a.li('R1', 1); a.st32('P0', 4, 'R1')
    a.li('R1', C['lab_det']); a.st32('P0', 20, 'R1'); a.li('R1', 2); a.st32('P0', 24, 'R1')
    a.li('R1', 0); a.st32('P0', 28, 'R1'); a.st32('P0', 36, 'R1'); a.li('R1', 0x100); a.st32('P0', 32, 'R1')
    a.label('po_tail')
    a.push(4, 3); a.link(0x10)                                   # the replaced set_labels prologue
    a.jump_l(sl + 6)
    code = a.assemble(); a.verify()
    assert CODE + len(code) <= REGION_END
    assert img[sl - BASE:sl - BASE + 6].hex() == 'e30500e80400', 'set_labels prologue'
    h = Asm(sl); h.jump_l(CODE); h.nop(); hook = h.assemble(); h.verify()
    put(m, sl, bytes.fromhex('e30500e80400'), hook, '第 24 步：set_labels 先按有没有坏点表改选项')
    m['patches'].append({'file': 'BF547', 'addr': hex(CODE), 'orig': stock[CODE - BASE:CODE - BASE + len(code)].hex(),
                         'new': code.hex(),
                         'note': f'po_labels：有坏点表 → 关闭/开启 N点/检测坏点；没有 → 关闭/检测坏点并关掉开关（{len(code)} 字节）'})

    # 4) result text 「完成: 共 N 点」
    put(m, NUM1_SITE, bytes.fromhex(NUM1_OLD), bytes.fromhex('0000') * 3, '第 24 步：结果页去掉「新增 X 点」')
    o1, n1 = (R1_OLD.encode() + b'\0'), (R1_NEW.encode() + b'\0')
    put(m, R1_SITE, o1, n1.ljust(len(o1), b'\0'), '第 24 步：「完成: 共 」')
    o2 = R2_OLD.encode() + b'\0'
    put(m, R2_SITE, o2, bytes(len(o2)), '第 24 步：第二段文字清空')

    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'po_labels {CODE:#x} ({len(code)} B), set_labels {sl:#x}, pix_opts {opts:#x}, pix_on {pix_on:#x}; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
