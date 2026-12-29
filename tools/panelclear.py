#!/usr/bin/env python3
"""Clear the DELETE panel one row at a time inside pn_draw's existing patch."""
import json
import struct
import sys
from pathlib import Path

from bfasm import Asm
from pixopts import BASE, built_image, put, stock_path

START, END = 0xc2120, 0xc2176
DRAW, RECT = 0x4782c, 0x27418
CANVAS, TABLE = 0x25676c, 0xfc5d8
PIXEL, ROW, FILL = 0x3ff28, 0x3ff7c, 0xbf6b4


def code():
    # pn_draw already saves R4..R7 and reserves three outgoing arguments.
    a = Asm(START)

    def small(reg, value):
        # Rn = imm16 (X)
        a.data(struct.pack('<HH', 0xe120 + reg, value))

    a.li('R4', 0)
    a.li('P0', CANVAS)
    a.ld32('R5', 'P0')
    a.mov('P0', 'R5')
    a.ld32('R0', 'P0')
    a.li('R1', TABLE)
    a.cmp('R0', '==', 'R1')
    a.if_cc('rgb')
    a.li('R0', 0)
    a.li('R1', 0)
    small(2, 320)
    small(3, 240)
    a.call(RECT)
    a.jump_s('paint')
    a.label('rgb')
    a.li('R7', 0)
    small(6, 240)
    a.label('row')
    a.mov('R0', 'R5')
    a.li('R1', 0)
    a.mov('R2', 'R7')
    a.call(ROW)
    a.li('R1', 0)
    small(2, 960)
    a.call(FILL)
    a.add7('R7', 1)
    a.cmp('R7', '==', 'R6')
    a.if_cc('row', neg=True)
    a.label('paint')
    a.call(DRAW)
    result = a.assemble()
    if len(result) > END-START:
        raise ValueError(len(result))
    return result.ljust(END-START, b'\0'), a.labels['paint']


def build(src, dst):
    m = json.loads(Path(src).read_text())
    img = built_image(m)
    old = bytes.fromhex('0060016002e1400142e1000003e1f00043e100000460fbe37129fce3792b1c20')
    old = old.ljust(END-START, b'\0')
    if (img[START-BASE-6:END-BASE+8] != bytes.fromhex('600500e80300') + old + bytes.fromhex('01e8000020051000')
            or struct.unpack_from('<I', img, TABLE-BASE+8)[0] != PIXEL
            or struct.unpack_from('<I', img, TABLE-BASE+16)[0] != ROW):
        raise ValueError('Unexpected pn_draw or canvas methods')
    stock = Path(stock_path(m)).read_bytes()
    for start, end in ((PIXEL, 0x3ff50), (ROW, 0x3ff9a), (FILL, 0xbf750)):
        if img[start-BASE:end-BASE] != stock[start-BASE:end-BASE]:
            raise ValueError(f'Unexpected canvas helper at {start:#x}')
    new, _ = code()
    put(m, START, old, new, 'DELETE 快调：在原有绘制范围内逐行清黑')
    m['name'] += '；DELETE 快调逐行清屏'
    Path(dst).write_text(json.dumps(m, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    build(*sys.argv[1:])
