#!/usr/bin/env python3
"""Step 30: 「JPEG 高画质」 switch at the bottom of MENU. On: JPEG fine is written at quality 99 instead of 97
(owner, 2026-12-13: 「我想要质量 99」). Off (the default) = stock. JPEG basic (94) and the EXIF thumbnail (95)
are never changed. The chroma stays 4:2:2 (4:4:4 needs more BF561 memory than there is, docs/jpeg-quality.md).

Where the quality goes in (BF547 1.216, ADI JPEG library, code at 0x20008.. copied into L1 0xffa00000 at boot):
- jpeg_write_dqt (0x23a3c) builds both quantisation tables from the instance quality ([inst+0xc0]):
  scale = (100 - q) / 50, entry = clamp(int(base * scale + 0.5), 1, 255). The tables it stores are the ones the
  encoder quantises with, and it writes the DQT marker from them. 0x23a48 `R1 = [P1 + 0xc0]` -> `CALL jq_dqt`:
  the same load, then 97 -> 99 when the switch is on.
- Nothing else is changed: the encoder's memory estimates (0x21990, they grow with the quality) still see 97,
  so every allocation is exactly the stock size. The output is streamed to the card as before.

Reuses what step 29 left unused (no new code region, no new record bit):
- MENU row 0x10f6 (the old 回放快速预览 row slot, a second terminator since step 29) comes back with the label
  slot 0x2c074 rewritten "Fast playback" -> "JPEG quality+" (GUI/TRANS: 「JPEG 高画质」 / 「JPEG 高畫質」).
- The switch word 0x2c070 (was fastoff_on, nothing reads it since step 29) is the new switch, 1 = 开启.
  get19 / disp19 lose their inversion. It is remembered as before (persist bit 5); no entry = 0 = 关闭.
  An old record stores bit 5 = 1 only if 回放快速预览 was switched off in build 19-28.
- jq_dqt sits in the m9-plus gap behind step 19's code (0x2c088.., up to infopatch.GAP_END).

    python3 tools/jpegq99.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
import infopatch

BASE = 0x20000
ROW = 0x2b328                      # MENU row slot of 0x10f6
ID = 0x10f6
LABEL, OLD_KEY, NEW_KEY = 0x2c074, 'Fast playback', 'JPEG quality+'
ZH_S, ZH_T = 'JPEG 高画质', 'JPEG 高畫質'
SWITCH = 0x2c070
OPTS_ONOFF = 0x27e04
GET_SUB, DISP_ON, DISP_OFF = 0x2c03a, 0x2c060, 0x2c064
HOOK = 0x2c088
L1_FILE, L1_RUN = 0x20008, 0xffa00000
SITE = 0x23a48                     # jpeg_write_dqt: R1 = [P1 + 0xc0]
Q_FINE, Q_NEW = 97, 99
STEP_NAME = '第 30 步：MENU 最下面加「JPEG 高画质」开关（开启时精细 JPEG 质量 97 → 99，默认关闭，关机后保持）'


def emit_hook(a):
    """R1 = [P1 + 0xc0]; switch on and R1 == 97 -> 99. Keeps everything else (R7 / P5 saved, CC is
    recomputed by the caller right after)."""
    a.label('jq_dqt')
    a.ld32('R1', 'P1', 0xc0)
    a.push(7, 5)
    a.li('P5', SWITCH); a.ld32('R7', 'P5', 0)
    a.cmp('R7', '==', 0); a.if_cc('jq_out')
    a.li('R7', Q_FINE); a.cmp('R1', '==', 'R7'); a.if_cc('jq_out', neg=True)
    a.add7('R1', Q_NEW - Q_FINE)
    a.label('jq_out')
    a.pop(7, 5)
    a.rts()


def call_from_l1(site_file, target):
    """CALL target from L1 code at file address site_file (runs at L1_RUN + site_file - L1_FILE)"""
    pc = L1_RUN + site_file - L1_FILE
    off = ((target - pc) & 0xffffffff)
    off = off - (1 << 32) if off & 0x80000000 else off
    assert off % 2 == 0 and -(1 << 24) <= off < (1 << 24), hex(off)
    o = (off >> 1) & 0xffffff
    return struct.pack('<HH', 0xe300 | o >> 16, o & 0xffff)


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'BF547'), 'rb').read()
    o = lambda a, n: img[a - BASE:a - BASE + n]

    # 1. MENU row back (the slot holds a copy of the terminator since step 29; the real terminator follows)
    term = struct.pack('<8I', 0, 0, 1, 0, 0, 0, 0, 0)
    assert o(ROW, 32) == term and o(ROW + 32, 32) == term
    assert struct.unpack_from('<8I', img, ROW - 32 - BASE)[1] == 0x10f5
    put(m, ROW, term, struct.pack('<8I', LABEL, ID, 0, 6, 0, OPTS_ONOFF, 0, 0), '第 30 步：MENU 行 0x10f6「JPEG 高画质」')

    # 2. label text (English key in place; Chinese via GUI/TRANS)
    old = OLD_KEY.encode() + b'\0'
    assert o(LABEL, len(old)) == old and len(NEW_KEY) <= len(OLD_KEY)
    put(m, LABEL, old, NEW_KEY.encode().ljust(len(old), b'\0'), f'第 30 步：英文 {NEW_KEY!r}')
    for code, zh in (('zh_s', ZH_S), ('zh', ZH_T)):
        t = m['text_add'][code]
        assert t.pop(OLD_KEY) and NEW_KEY not in t
        t[NEW_KEY] = zh

    # 3. get / disp without inversion: word 1 = 开启
    assert o(GET_SUB - 2, 4) == bytes.fromhex('0860d852')      # R0 = 1; R3 = R0 - R3
    put(m, GET_SUB, bytes.fromhex('d852'), b'\0\0', '第 30 步：取值不再取反')
    assert o(DISP_ON, 2) == bytes.fromhex('0b60') and o(DISP_OFF, 2) == bytes.fromhex('0360')
    put(m, DISP_ON, bytes.fromhex('0b60'), bytes.fromhex('0360'), '第 30 步：选关闭写 0')
    put(m, DISP_OFF, bytes.fromhex('0360'), bytes.fromhex('0b60'), '第 30 步：选开启写 1')

    # 4. the hook in the gap
    a = Asm(HOOK); emit_hook(a); code = a.assemble(); n = a.verify()
    end = HOOK + len(code)
    assert end <= infopatch.GAP_END, f'{end:#x} > gap end'
    assert o(HOOK, len(code)) == bytes(len(code)) == stock[HOOK - BASE:end - BASE]
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= HOOK or a0 >= end, f'overlap with {p["addr"]}'
    m['patches'].append({"file": "BF547", "addr": hex(HOOK), "orig": bytes(len(code)).hex(), "new": code.hex(),
                         "note": f"JPEG 高画质：jq_dqt（{len(code)} 字节，m9-plus 空隙）开关开着时把精细 JPEG 的质量 97 换成 99"})

    # 5. the site in L1 code
    ld = bytes.fromhex('09e43000')                         # R1 = [P1 + 0xc0]
    assert o(SITE, 4) == ld == stock[SITE - BASE:SITE - BASE + 4]
    site = call_from_l1(SITE, a.labels['jq_dqt'])
    m['patches'].append({"file": "BF547", "addr": hex(SITE), "orig": ld.hex(), "new": site.hex(),
                         "note": "jpeg_write_dqt（L1 代码，开机搬进 0xffa00000）读质量 → CALL jq_dqt（改回原字节即原厂）"})

    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'jq_dqt {HOOK:#x}..{end:#x} ({len(code)} bytes, {n} insns verified), {infopatch.GAP_END - end} bytes of the gap left; '
          f'site {SITE:#x} -> {site.hex()}; wrote {out_mod}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
