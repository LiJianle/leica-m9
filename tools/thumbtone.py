#!/usr/bin/env python3
"""Step 43: the small preview picture gets the same 暗部高光细节 curve as the JPEG (owner, 2026-12-15:
「拍完后进回放看 暗部死黑 过了好几秒暗部变亮了 ... 每次打开回放都是这样」).

Cause: every shot also gets a 320x216 picture, rendered by the BF547 from the FPGA preview
(thumbproc_compute_awb 0xb0004 -> thumb_line_to_rgb 0xafa24). It is the review picture after the shot,
the EXIF thumbnail inside the JPEG and the preview inside the DNG. Playback shows it first and swaps in
the full picture a few seconds later. Its tone table comes from tone_table_get 0x73640(obj, a, b, flag)
= LUTS table 5a + b (+10), b = the contrast setting. Since step 3 only the BF561 (the JPEG) is told
contrast 1 / 0 for 标准 + 开启 / 开启 2x (pf_tone), so the small picture kept the stock 标准 table:
with 开启 2x its shadows are up to ~20 levels darker than the JPEG.

Fix: the same rule for the two BF547 calls that pick the tone table of a shot:
  0xb003e  thumbproc_compute_awb   (review picture, JPEG thumbnail, DNG preview)
  0x57c96  render_load_tone_curve   (DNG playback, the full picture after the preview; contrast b is
                                    the one recorded in the file; traced in the emulator: R1 0, R2 2)
  0xb06f2  pbraw table load         (the other playback render that takes b from the file's settings)
  CALL 0x73640 -> CALL tt_get: switch on and b == 2 (标准) -> b = 1 (开启) or 0 (开启 2x); then the stock
  function (JUMP.L, same stack, so its stack argument is unchanged).
Switch off or any other contrast: stock. The playback of a JPEG file decodes the JPEG itself (unchanged).

    python3 tools/thumbtone.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = 0x20000
GET = 0x73640                      # tone_table_get(obj, a, b, [FP+0x14] flag) -> table pointer
SITES = (0xb003e, 0x57c96, 0xb06f2)
TONE = 0x27e00                     # 暗部高光细节: 0 off, 1 开启, 2 开启 2x (tools/profiles.py)
REG = (0x71160, 0x712f0)           # ccdcal_dump (tools/deadcode.py: never called, no pointers)
STEP_NAME = '第 43 步：拍完的小预览图（回看、JPEG 缩略图、DNG 预览）和 DNG 回放也用暗部高光细节的色调表'


def built_image(m):
    img = bytearray(open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read())
    for p in m['patches']:
        if p['file'] == 'BF547':
            a = int(p['addr'], 16) - BASE; b = bytes.fromhex(p['new']); img[a:a + len(b)] = b
    return bytes(img)


def call_bytes(site, target):
    c = Asm(site); c.call(target); b = c.assemble(); c.verify(); return b


def code():
    a = Asm(REG[0])
    a.label('tt_get')                  # R0 obj, R1 a, R2 b (contrast); P0, R3 are scratch here
    a.li('P0', TONE); a.ld32('R3', 'P0', 0)
    a.cmp('R3', '==', 0); a.if_cc('tt_go')
    a.cmp('R2', '==', 2); a.if_cc('tt_go', neg=True)
    a.li('R2', 1)
    a.cmp('R3', '==', 2); a.if_cc('tt_go', neg=True)
    a.li('R2', 0)
    a.label('tt_go')
    a.jump_l(GET)
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= REG[0] or a0 >= REG[1], f'{p["addr"]} overlaps the code region'
            for s in SITES:
                assert a1 <= s or a0 >= s + 4, f'{p["addr"]} already patches {s:#x}'
    # the pf_tone rule this copies (tools/profiles.py): TONE word read as 0 / 1 / 2
    assert struct.pack('<HH', 0xe108, TONE & 0xffff) in img[0x20000 - BASE:], 'TONE word not referenced'
    for s in SITES:
        assert img[s - BASE:s - BASE + 4] == call_bytes(s, GET), hex(s)
    a = code(); c = a.assemble(); a.verify()
    assert len(c) <= REG[1] - REG[0]
    m['patches'].append({'file': 'BF547', 'addr': f'{REG[0]:#x}', 'orig': stock[REG[0] - BASE:REG[0] - BASE + len(c)].hex(),
                         'new': c.hex(), 'note': f'第 43 步：tt_get（{len(c)} 字节，原 ccdcal_dump）'})
    for s in SITES:
        m['patches'].append({'file': 'BF547', 'addr': f'{s:#x}', 'orig': img[s - BASE:s - BASE + 4].hex(),
                             'new': call_bytes(s, a.labels['tt_get']).hex(),
                             'note': f'第 43 步：{s:#x} 取色调表改调 tt_get'})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    for line in a.listing:
        print(line)
    print(f'tt_get at {REG[0]:#x} ({len(c)} bytes), sites {", ".join(hex(s) for s in SITES)}; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
