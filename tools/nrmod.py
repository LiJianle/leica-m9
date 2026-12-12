#!/usr/bin/env python3
"""Step 9: MENU switch 「高感降噪」 (stronger in-camera JPEG noise reduction above ISO 320), on top of
step 8 (tools/wbshift.py: white-balance shift + tone tables).

Noise reduction (docs/jpeg-noise.md, tools/nrsim.py, preview tools/nrprev.py): the BF561 stage
`Process_Noise` takes A (luma pass on/off) and B (chroma kernel 1..5) from LUTS tables indexed
[sharpness 0..4][ISO 0..12]. Stock rows are identical for every sharpness. The owner chose
(2026-12-11, comparison page work/refset/noise/index.html):
    ISO 160-320  stock                     (A=0, B=1,1,1,2)
    ISO 400-640  "色彩降噪 强"               A=0, B=4
    ISO 800+     "色彩最强 + 亮度降噪"         A=1, B=5   (the stock ISO 2500 setting, so its
                                            border budget and timing are proven on the camera)
Step 12 (2026-12-11): the owner found the luma smoothing of A=1 too strong ("细节涂抹") and picked
colour-only NR (work/refset/noise/v3.html, 方案甲). A=0/B=5 is not usable (wrong border, seams), so
the strongest valid colour-only setting A=0, B=4 is used for every ISO from 400 (NEW_A/NEW_B, LUTS
file LUTS-hl-nrc). Luma is untouched at every ISO.

How (same pattern as the 「暗部高光细节」 switch, which uses the contrast slot 中低):
- LUTS (LUTS-hl -> LUTS-hl-nr): the sharpness slot 3 (中高) gets the new A/B row and the sharpening
  modes of slot 2 (标准). Every other byte stays as in LUTS-hl.
- BF547: acqrec_fill_proc_settings copies the sharpness setting into BF561 settings byte 0xc with
  "R0 = B[P5 + 0x444] (X)" at 0x370ba; that becomes CALL nr_hook (the function has done LINK). Switch
  on and sharpness 标准 (2) -> send 3. The camera's own setting, the menu and EXIF stay 标准.
- Switch off -> byte 0xc unchanged = stock processing for 标准. Cost: choosing sharpness 中高 itself now
  gives 标准 sharpening + this noise reduction (like contrast 中低 under the tone switch).
- MENU: item 0x10f4 at the bottom, after 白平衡偏移. RAM only; power-up state NR_DEFAULT (on).

    python3 tools/nrmod.py work/unpacked/BF547 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu9.json
    python3 tools/nrmod.py luts mods/m9-plus/LUTS-hl mods/m9-plus/LUTS-hl-nr
"""
import argparse
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hotpatch
import infopatch
import menupatch
import wbshift

ID_NR = 0x10f4
NR_DEFAULT = 1
NR_SITE = 0x370ba                     # acqrec_fill_proc_settings: R0 = B[P5 + 0x444] (X)  (sharpness -> byte 0xc)
SHARP_STD, SHARP_SLOT = 2, 3
MENU_LABEL = '高感降噪'
STEP_NAME = '高感降噪开关（ISO 400–640 色彩降噪强，ISO 800 起色彩最强 + 亮度降噪）'
STEP_NAME_12 = '第 12 步：高感降噪改为只降色彩（ISO 400 起色彩降噪强，亮度颗粒不动）'
LUTS_FILE = 'LUTS-hl-nrc'
OFF_A, OFF_B, OFF_SHARPMODE = 0x20c, 0x310, 0x5f8
NEW_A = [0] * 13                                  # step 9 had 1 from ISO 800 (luma smoothing)
NEW_B = [1, 1, 1, 2, 4, 4, 4, 4, 4, 4, 4, 4, 4]   # step 9 had 5 from ISO 800


# ---------------------------------------------------------------- LUTS
def make_luts(src):
    d = bytearray(src)
    u = lambda o: list(struct.unpack_from('<13I', d, o))
    for off in (OFF_A, OFF_B):                       # stock rows are identical for all 5 sharpness slots
        assert all(u(off + 52 * s) == u(off) for s in range(5)), hex(off)
    assert u(OFF_A)[:4] == NEW_A[:4] and u(OFF_B)[:4] == NEW_B[:4]   # ISO 160-320 stay stock
    for a, b in zip(NEW_A, NEW_B):                   # only the pairs the firmware handles (docs/jpeg-noise.md)
        assert (a == 0 and 0 <= b <= 4) or (a == 1 and b in (0, 5)), (a, b)
    struct.pack_into('<13I', d, OFF_A + 52 * SHARP_SLOT, *NEW_A)
    struct.pack_into('<13I', d, OFF_B + 52 * SHARP_SLOT, *NEW_B)
    struct.pack_into('<13I', d, OFF_SHARPMODE + 52 * SHARP_SLOT, *u(OFF_SHARPMODE + 52 * SHARP_STD))
    return bytes(d)


# ---------------------------------------------------------------- BF547 extra (wraps step 8)
def items(a):
    # evaluated at assembly time, after emit() has recorded the step-3 labels (opts_onoff = 关闭/开启)
    return wbshift.items(a) + [lambda: struct.pack('<8I', a.labels['nr_label'], ID_NR, 0, 6, 0,
                                                    _L0['opts_onoff'], 0, 0)]


def chain(L):
    return L['get9'], L['disp9']


_L0 = {}


def emit(a, L0, L6):
    _L0.update(L0)
    wbshift.emit(a, L0, L6)
    a.align(4)
    a.label('get9')                          # R0 obj, R1 id, R2 -> u32 out
    a.li('R3', ID_NR); a.cmp('R1', '==', 'R3'); a.if_far('get8', neg=True)
    a.la('P0', 'nr_on'); a.ld32('R3', 'P0', 0); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()
    a.label('disp9')                         # R0 obj, R1 id, R2 value
    a.li('R3', ID_NR); a.cmp('R1', '==', 'R3'); a.if_far('disp8', neg=True)
    a.la('P0', 'nr_on')
    a.cmp('R2', '==', 0); a.li('R3', 0); a.if_cc('d9_store')
    a.li('R3', 1)
    a.label('d9_store')
    a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()

    # CALL at 0x370ba. P5 = acquisition record; P2 is live in the caller, R0 is the result; CC is set
    # again before it is next read (0x3711c).
    a.label('nr_hook')
    a.push(7, 3)
    a.ldb('R0', 'P5', 0x444, signed=True)    # the displaced load
    a.la('P3', 'nr_on'); a.ld32('R7', 'P3', 0)
    a.cmp('R7', '==', 0); a.if_cc('nr_done')
    a.li('R7', SHARP_STD); a.cmp('R0', '==', 'R7'); a.if_cc('nr_done', neg=True)
    a.li('R0', SHARP_SLOT)
    a.label('nr_done')
    a.pop(7, 3); a.rts()

    a.align(4)
    a.label('nr_on'); a.data(struct.pack('<I', NR_DEFAULT))
    a.label('nr_label'); a.data(MENU_LABEL.encode() + b'\0')


def finish(img, L, out):
    out = wbshift.finish(img, L, out)
    out.append(infopatch.site_patch(img, NR_SITE, lambda c: c.ldb('R0', 'P5', 0x444, signed=True),
                                    lambda c: c.call(L['nr_hook']),
                                    '拍照参数字节 0xc（锐度）：高感降噪开着且锐度 = 标准时送 3（LUTS 里第 3 档 = 标准锐化 + 新降噪）'))
    return out


def check_glyphs(fw_dir):
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    missing = sorted({ch for ch in MENU_LABEL if not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'


def main():
    if len(sys.argv) > 1 and sys.argv[1] == 'luts':
        src, dst = sys.argv[2], sys.argv[3]
        new = make_luts(open(src, 'rb').read())
        open(dst, 'wb').write(new)
        old = open(src, 'rb').read()
        diff = [i for i in range(len(old)) if old[i] != new[i]]
        print(f'wrote {dst}: {len(diff)} bytes differ from {src}, in {diff[0]:#x}..{diff[-1]:#x}')
        return
    ap = argparse.ArgumentParser()
    ap.add_argument('bf547')
    ap.add_argument('--mod')
    ap.add_argument('--out')
    args = ap.parse_args()
    fw_dir = os.path.dirname(os.path.abspath(args.bf547))
    img = open(args.bf547, 'rb').read()
    hotpatch.check_glyphs(fw_dir); wbshift.check_glyphs(fw_dir); check_glyphs(fw_dir)
    a, org, out, n = hotpatch.patches(img, fw_dir, sys.modules[__name__])
    end = org + len(a.code)
    print(f'{n} BF547 instructions verified with objdump; step 7-9 code {org:#x}..{end:#x} ({len(a.code)} bytes), '
          f'{infopatch.GAP_END - end} bytes of the gap left')
    for k in ('get9', 'disp9', 'nr_hook', 'nr_on', 'menu7'):
        print(f'  {k:9s} {a.labels[k]:#x}')
    if args.mod:
        mod = json.load(open(args.mod))
        assert [(p['addr'], p['new']) for p in mod['patches']] == [(p['addr'], p['new']) for p in infopatch.patches(img)[1]], \
            'mod.json patches differ from what infopatch builds now'
        mod['name'] = (mod['name'] + '；' + menupatch.STEP_NAME[6] + '；' + hotpatch.STEP_NAME + '；' + wbshift.STEP_NAME
                       + '；' + STEP_NAME)
        mod['patches'] = out
        mod['replace'] = {'LUTS/PROCESS/LUTS': LUTS_FILE}
        json.dump(mod, open(args.out, 'w'), ensure_ascii=False, indent=1)
        print('wrote', args.out)


if __name__ == '__main__':
    main()
