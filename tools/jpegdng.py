#!/usr/bin/env python3
"""Shorten JPEG coefficient reads and the DNG matrix loop in place."""
import json
import sys
from pathlib import Path

from pixopts import BASE, built_image, stock_path


# Five exact spans. Leave the branches between the spans and the AC load guards alone.
def changes(img):
    # 0x26218 has just tested R5 < 64. On the common path P0 still
    # points at the buffer, so skip the second load at 0x2624c.
    yield 0x2621a, '81100000', '041c8020', 'JPEG DC：不足 64 时直接到 0x26222，否则到 0x2631c'
    yield 0x26224, '40a2000c0f1800000000', '41a24060010c121c0000', 'JPEG DC：R1 读结束标志，R0 提前放 8'
    # Width zero keeps the skip of 16. Otherwise branch to 0x262b6.
    # Only the short read branches back to 0x262b0 for R0 and R2.
    yield (0x262aa, '03148564b52f0000d0b900327d510e30e2b943a019093a10',
           '06148564b52f4030e2b94020d8b90e307d5143a01909f813',
           'JPEG AC：P0 直读缓冲指针，只有位数不够时才准备补充参数')
    yield 0x58018, 'c130080e', 'e1300c0e', 'DNG：R4 取像素数，0 或 1 仍跳过循环'
    # P2 = R5 + 6; P3 = R4 - 1; LSETUP ... LC1 = P3.
    # Keep the matrix arithmetic, clamp and stores. Drop the counter and branch.
    body = img[0x58020-BASE:0x58098-BASE]
    if body[:6].hex() != '15320c60326c' or body[-16:].hex() != '0c64c93006c40640210890b4326cc817':
        raise ValueError('Unexpected matrix loop')
    new = bytes.fromhex('1532326c1c32fb6fb2e03630') + body[6:-16] + body[-12:-8] + body[-6:-2] + bytes(2)
    yield 0x58020, body.hex(), new.hex(), 'DNG：从第二个像素起用硬件循环，处理顺序不变'


def build(src, dst):
    m = json.loads(Path(src).read_text())
    img = built_image(m)
    stock = Path(stock_path(m)).read_bytes()
    # Check the unchanged instructions on which the new branches depend.
    for pc, code in ((0x26218, 'a508'), (0x2621e, '00000000d8b9'),
                     (0x2624a, '4060d8b959ac'), (0x262a8, '060c'),
                     (0x262c2, '000000000000'), (0x26334, '00e35b00'),
                     (0x5801c, '02142226')):
        i = pc - BASE
        if img[i:i+len(code)//2] != bytes.fromhex(code):
            raise ValueError(f'Unexpected instruction at {pc:#x}')
    for addr, old, new, note in changes(img):
        i = addr - BASE
        j = i + len(bytes.fromhex(old))
        if len(old) != len(new) or not img[i:j] == stock[i:j] == bytes.fromhex(old):
            raise ValueError(f'Unexpected patch span at {addr:#x}')
        m['patches'].append(dict(file='BF547', addr=hex(addr), orig=old, new=new, note=note))
    m['name'] += '；JPEG 系数读取与 DNG 矩阵循环提速'
    Path(dst).write_text(json.dumps(m, ensure_ascii=False, indent=1))


if __name__ == '__main__':
    build(*sys.argv[1:])
