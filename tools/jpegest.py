#!/usr/bin/env python3
"""Step 40: with 「JPEG 高画质」 on, the camera's card-space estimate for a JPEG fine grows with the file.

The stock camera never measures a file before it is written; it budgets every shot from two tables
(bytes per JPEG by resolution, fine / basic):
- est_max 0x60054: table 0xe9294 (18MP fine 10.5 MB), est_typ 0x6007c: table 0xe926c (18MP fine 8.8 MB);
  both `R1 = 94; CC = R2 == R1; R2 = CC; P1 = (R2 * 5 + R0) * 4; P2 = table; ...; R0 = [P2 + P1]; RTS`
  (R0 resolution 0-4, R2 quality: 94 = basic, else fine).
- callers (0x376b4 / 0x385a0) add them up per shot; the sums are used for the remaining-shots number
  (0x387e2, free space / est_max), for "is there room for the next shot" before a capture (0x34fba),
  and for the shots still in the buffer (0x37c28). Nothing allocates memory from them
  (docs/jpeg-quality.md).
Quality 99 makes a JPEG fine about 1.57x the stock size (tools/jpegq.py, docs/jpeg-quality.md), so the
stock margin (10.5 MB budget vs ~5 MB average, 12 MB largest) shrinks and a very detailed q99 shot
(15-19 MB) can be larger than its budget on a nearly full card.

Fix: both functions' last two instructions `R0 = [P2]; RTS` -> `JUMP.L je_scale` (same 4 bytes):
je_scale: R0 = [P2]; if R2 == 0 (fine) and the switch word 0x2c070 != 0: R0 = R0 * 13 / 8; RTS.
So JPEG fine is budgeted at 1.625x (18MP: 17.1 MB / 14.3 MB) while the switch is on; JPEG basic, DNG and
the switch off are exactly stock. Only registers the stock functions already clobber are used (R0-R2, P2).

Shots left right after toggling the switch: the stock camera recomputes it when the capture task gets
message 0x2713 (handler 0x35954 -> 0x38708, message map 0x101d9c). Stock code sends it in three places
(0x48a00, 0x59c72, 0x5a638) the same way: R7 = [0xe2fd4] (the task's mailbox); P2 = msg_alloc(0x2aa8e4)
(0x825d0); [P2] = 0x2713; [P2 + 4] = 0; msg_post(R7, P2) (0x80c38). It is queued, nothing runs nested.
The switch's dispatch (step 19 / 30 code, 0x2c046: store the word, R0 = 0, RTS): its `R0 = 0; RTS`
(0x2c06a) -> `JUMP.L je_post`, which sends the same message (skipped while the mailbox is 0 or no
message is free) and returns 0.

    python3 tools/jpegest.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put, ROOT

BASE = 0x20000
REG = (0x510bc, 0x51140)               # after step 39 (0x50ff8 + 196)
MAILBOX, MSG_POOL, MSG_ALLOC, MSG_POST, MSG_SHOTS = 0xe2fd4, 0x2aa8e4, 0x825d0, 0x80c38, 0x2713
DISP_TAIL = 0x2c06a                    # step 19/30 dispatch of the switch: R0 = 0; RTS
SWITCH = 0x2c070                       # JPEG 高画质, != 0 = on (step 30)
SITES = (0x60078, 0x600a0)             # R0 = [P2]; RTS in est_max / est_typ
TABLES = {0x60078: 0xe9294, 0x600a0: 0xe926c}
NUM, SHIFT = 13, 3                     # x 1.625
STEP_NAME = '第 40 步：JPEG 高画质开着时，剩余张数和卡空间按精细 JPEG ×1.625 估算，切换后马上重算'


def code():
    a = Asm(REG[0])
    a.label('je_scale')
    a.ld32('R0', 'P2', 0)
    a.cmp('R2', '==', 0); a.if_cc('je_out', neg=True)            # basic: stock
    a.li('P2', SWITCH); a.ld32('R1', 'P2', 0)
    a.cmp('R1', '==', 0); a.if_cc('je_out')                       # switch off: stock
    a.li('R1', NUM); a.mul('R0', 'R1'); a.lsr('R0', SHIFT)
    a.label('je_out')
    a.rts()
    # je_post: queue "recompute shots left" for the capture task, then the dispatch's R0 = 0; RTS
    a.label('je_post')
    a.link(0x14)
    a.li('P2', MAILBOX); a.ld32('R0', 'P2', 0)
    a.cmp('R0', '==', 0); a.if_cc('jp_out')
    a.st32('FP', -4, 'R0')
    a.li('R0', MSG_POOL); a.call(MSG_ALLOC)
    a.cmp('R0', '==', 0); a.if_cc('jp_out')
    a.mov('P2', 'R0'); a.li('R1', MSG_SHOTS); a.st32('P2', 0, 'R1'); a.li('R1', 0); a.st32('P2', 4, 'R1')
    a.mov('R1', 'P2'); a.ld32('R0', 'FP', -4); a.call(MSG_POST)
    a.label('jp_out')
    a.unlink(); a.li('R0', 0); a.rts()
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    a = code(); new = a.assemble(); a.verify()
    assert REG[0] + len(new) <= REG[1], len(new)
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= REG[0] or a0 >= REG[0] + len(new), f'{p["addr"]} overlaps {REG[0]:#x}'
    m['patches'].append({'file': 'BF547', 'addr': hex(REG[0]), 'orig': stock[REG[0] - BASE:REG[0] - BASE + len(new)].hex(),
                         'new': new.hex(), 'note': f'第 40 步：je_scale（精细 JPEG 估算 ×{NUM}/{1 << SHIFT}，{len(new)} 字节，没人调用的原厂代码）'})
    tail = bytes.fromhex('10911000')                               # R0 = [P2]; RTS
    for site in SITES:
        t = TABLES[site]
        # the table load right before: P2.H = hi; P2.L = lo; LINK 0; UNLINK; P2 = P1 + P2
        h = Asm(site - 0x12); h.hi('P2', t >> 16); h.lo('P2', t & 0xffff); hb = h.assemble()
        assert img[site - 0x12 - BASE:site - 0x12 - BASE + 8] == hb, f'table {t:#x} load before {site:#x}'
        assert img[site - 0x24 - BASE:site - 0x24 - BASE + 4] == bytes.fromhex('21e15e00'), 'R1 = 94'
        assert img[site - BASE:site - BASE + 4] == tail == stock[site - BASE:site - BASE + 4]
        j = Asm(site); j.jump_l(a.labels['je_scale'])
        put_new(m, site, tail, j.assemble(), stock,
                f'第 40 步：估算表 {t:#x} 的读取 → je_scale（JPEG 高画质开着时精细 ×1.625）')
    # the switch's dispatch tail -> je_post
    old = bytes.fromhex('00601000')
    assert img[DISP_TAIL - 4 - BASE:DISP_TAIL + 4 - BASE] == bytes.fromhex('03e60000') + old, 'dispatch tail'
    j = Asm(DISP_TAIL); j.jump_l(a.labels['je_post'])
    put_new(m, DISP_TAIL, old, j.assemble(), stock, '第 40 步：切换 JPEG 高画质后发 0x2713（相机马上重算可拍张数）')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'je_scale {REG[0]:#x}, je_post {a.labels["je_post"]:#x}, {len(new)} bytes; sites {", ".join(hex(s) for s in SITES)}; wrote {out_mod}')


def put_new(m, addr, old, new, stock, note):
    """a patch of stock code: inside an existing patch -> put(), else a new entry"""
    for p in m['patches']:
        if p['file'] == 'BF547':
            pa = int(p['addr'], 16)
            if pa <= addr < pa + len(p['new']) // 2:
                return put(m, addr, old, new, note)
    m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': new.hex(), 'note': note})


def model(size, fine, on):
    """Python reference of the patched estimate"""
    return size * NUM >> SHIFT if fine and on else size


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
