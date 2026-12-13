#!/usr/bin/env python3
"""Step 39: the INFO page and the playback INFO page in English (Chinese only for a Chinese camera language).

Step 26 left these titles in Simplified Chinese whatever the camera language:
- INFO page (step 5 info_draw, the G2 version in tools/menupatch.py): 电池, 可拍, the unit 张, and the
  default bottom card titles SD卡 / 快门速度 / 镜头;
- the bottom cards of step 31 (ic_cell -> ic_zlabel: always the Chinese name of the item);
- playback INFO page (tools/pinfopatch.py, pi_erase): 直方图, 曝光 · 文件, 拍摄.

Fix, the way step 26 did the menus (English key in the program, Chinese in GUI/TRANS zh_s / zh):
- new code at 0x50ff8 (the free end of the dead region 0x50b64-0x51140, after step 36):
  * tt_text(R0 key, R1 x, R2 pen y, R3 font, R4 colour): translate R0 (stock UI_TR via the translator,
    R1-R3 kept), then JUMP.L text (step 5's text drawer 0x2744c);
  * tt_opt: the same, but draws nothing when there is no translation (the key comes back): the unit
    张 after the number of shots is shown in Chinese only;
  * the English keys: Battery, Shots left, pcs. (张), "Histogram  " (two spaces: "Histogram" and
    "Histogram " are stock keys for 色阶分布图), Exposure · File, Capture.
- each of those draw sites: `R0 = <Chinese string>` -> `R0 = <key>` and `CALL text` -> `CALL tt_text`
  (same lengths). The default bottom titles use the keys the step-31 settings page already uses
  (stock "SD card" -> SD卡, our "Shutter" -> 快门速度, stock "Lens" -> 镜头).
- ic_zlabel's first instruction (LINK 0x20) -> JUMP.L ic_label: the step-31 cards show the translated
  item name, the same text as on the settings page (Chinese unchanged: 白平衡, 曝光补偿, 压缩格式,
  分辨率, 镜头, 快门速度, SD卡, ISO).
Only the step-5 code at 0x2a4xx (the live G2 info_draw) is changed; the old step-0 copy at 0x276xx is
never called since step 5.

    python3 tools/infoen.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put, ROOT

BASE = 0x20000
REG = (0x50ff8, 0x51140)               # after step 36 (0x50f20 + 214)
UI_TR, TRANSLATOR = 0x40570, 0x2adf34
TEXT = 0x2744c                         # step 5 text(R0 str, R1 x, R2 pen y, R3 font), colour R4
IC_LABEL, IC_ZLABEL = 0xd4ce4, 0xd4d10
STR_SD, STR_LENS, KEY_SHUTTER = 0xf3fef, 0xf4e4c, 0xd51fe
STEP_NAME = '第 39 步：INFO 页和回放 INFO 页的标题支持英文'

# English key, 简体, 繁体 (None: an existing key, nothing to add)
KEYS = {'batt': ('Battery', '电池', '電池'),
        'shots': ('Shots left', '可拍', '可拍'),
        'pcs': ('pcs.', '张', '張'),
        'hist': ('Histogram  ', '直方图', '直方圖'),
        'expf': ('Exposure · File', '曝光 · 文件', '曝光 · 文件'),
        'capt': ('Capture', '拍摄', '拍攝')}

# (site of `R0 = old`, old string address, old Chinese text, new key (label or address), wrapper)
SITES = [(0x2a48a, 0x28286, '电池', 'batt', 'tt_text'),
         (0x2a4a4, 0x2828d, '可拍', 'shots', 'tt_text'),
         (0x2a7fe, 0x28296, '张', 'pcs', 'tt_opt'),
         (0x2a4c4, 0x2829a, 'SD卡', STR_SD, 'tt_text'),
         (0x2a4e4, 0x282a0, '快门速度', KEY_SHUTTER, 'tt_text'),
         (0x2a50a, 0x282ad, '镜头', STR_LENS, 'tt_text'),
         (0xd398c, 0xd3dc9, '直方图', 'hist', 'tt_text'),
         (0xd3a50, 0xd3dd3, '曝光 · 文件', 'expf', 'tt_text'),
         (0xd3a9a, 0xd3de4, '拍摄', 'capt', 'tt_text')]


def cstr(img, a):
    o = a - BASE
    return img[o:img.index(b'\0', o)]


def code():
    a = Asm(REG[0])
    for name, opt in (('tt_text', False), ('tt_opt', True)):
        a.label(name)
        a.link(0x1c)
        a.st32('FP', -4, 'R1'); a.st32('FP', -8, 'R2'); a.st32('FP', -0xc, 'R3'); a.st32('FP', -0x10, 'R0')
        a.li('P2', TRANSLATOR); a.ld32('R1', 'P2', 0); a.cmp('R1', '==', 0); a.if_cc(name + '_k')
        a.call(UI_TR)
        a.label(name + '_k')
        if opt:
            a.ld32('R1', 'FP', -0x10); a.cmp('R0', '==', 'R1'); a.if_cc(name + '_none')
        a.ld32('R1', 'FP', -4); a.ld32('R2', 'FP', -8); a.ld32('R3', 'FP', -0xc)
        a.unlink(); a.jump_l(TEXT)
        if opt:
            a.label(name + '_none')
            a.unlink(); a.rts()
    for k, (en, _, _) in KEYS.items():
        a.label('k_' + k); a.data(en.encode() + b'\0')
    a.align(4)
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
                         'new': new.hex(), 'note': f'第 39 步：tt_text / tt_opt（先翻译再画）+ 英文键（{len(new)} 字节，没人调用的原厂代码）'})
    assert cstr(img, STR_SD) == b'SD card' and cstr(img, STR_LENS) == b'Lens' and cstr(img, KEY_SHUTTER) == b'Shutter'
    for site, old, zh, key, wrap in SITES:
        assert cstr(img, old) == zh.encode(), (hex(old), cstr(img, old))
        k = a.labels['k_' + key] if isinstance(key, str) else key
        o = Asm(site); o.li('R0', old); ob = o.assemble()
        assert img[site - BASE:site - BASE + 8] == ob, f'R0 = {old:#x} at {site:#x}'
        calls = [x for x in range(site + 8, site + 40, 2)
                 if img[x - BASE:x - BASE + 4] == (lambda c: (c.call(TEXT), c.assemble())[1])(Asm(x))]
        assert calls, f'no CALL text after {site:#x}'
        cs = calls[0]
        n = Asm(site); n.li('R0', k); nb = n.assemble(); assert len(nb) == 8
        put(m, site, ob, nb, f'第 39 步：「{zh}」→ 英文键（中文在翻译表里）')
        oc = Asm(cs); oc.call(TEXT); nc = Asm(cs); nc.call(a.labels[wrap])
        put(m, cs, oc.assemble(), nc.assemble(), f'第 39 步：画「{zh}」先翻译（{wrap}）')
    # ic_zlabel -> ic_label
    lk = Asm(IC_ZLABEL); lk.link(0x20); lkb = lk.assemble()
    assert img[IC_ZLABEL - BASE:IC_ZLABEL - BASE + 4] == lkb, 'ic_zlabel starts with LINK 0x20'
    assert img[IC_LABEL - BASE:IC_LABEL - BASE + 12] == img[IC_ZLABEL - BASE:IC_ZLABEL - BASE + 12], 'ic_label prologue'
    j = Asm(IC_ZLABEL); j.jump_l(IC_LABEL)
    put(m, IC_ZLABEL, lkb, j.assemble(), '第 39 步：ic_zlabel → ic_label（INFO 页下面三格的标题跟着相机语言）')
    for code_, col in (('zh_s', 1), ('zh', 2)):
        t = m['text_add'][code_]
        for en, s, tt in KEYS.values():
            assert en not in t
            t[en] = (s, tt)[col - 1]
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'code {REG[0]:#x}+{len(new)}; tt_text {a.labels["tt_text"]:#x}, tt_opt {a.labels["tt_opt"]:#x}; '
          f'{len(SITES)} sites; wrote {out_mod}')


def check(fw_dir):
    from m9fw import font_has, parse_trans, lang_code
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    text = ''.join(s + t for _, s, t in KEYS.values())
    missing = sorted({ch for ch in text if ch != ' ' and not font_has(fonts[0], ord(ch))})
    assert not missing, f'no FONT1 glyph for {missing}'
    _, langs = parse_trans(open(os.path.join(fw_dir, 'GUI', 'TRANS'), 'rb').read())
    for raw, pairs in langs:
        have = {s for s, _ in pairs}
        clash = [en for en, _, _ in KEYS.values() if en in have]
        assert not clash, (lang_code(raw), clash)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    check(os.path.join(ROOT, 'work', 'unpacked'))
    build(sys.argv[1], sys.argv[2])
