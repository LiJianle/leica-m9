#!/usr/bin/env python3
"""Step 134 (the owner, 2026-12-26): 「压缩格式 应该改为 保存格式 有这个字的地方都改一下」.

「压缩格式」 is Leica's own Chinese name of the row Compression (DNG, JPG fine, ...). Changed in Simplified and Traditional Chinese (儲存格式) wherever it is
shown: SET page, INFO card and INFO 页布局, DELETE panel and its page, title of the selection page. 「压缩 / 无压缩」 of the DNG setting stay: that is
about compression. The other languages stay as they are.

The panel's large and small letters (tools/panelfont126.py, panelfont129.py) had no 保 存 儲: they take the slots of 压 缩 壓, which no name uses any more.

    python3 tools/saveformat134.py mods/m9-plus/mod-menu133.json mods/m9-plus/mod-menu134.json        test: tools/pick132test.py (names), panel117test.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import panelfont126 as pf
import panelfont129 as pn
from fix98 import holes
from pixopts import ROOT, built_image, put
from infocells import BASE

MARK = '第 134 步'
STEP_NAME = MARK + '：「压缩格式」改叫「保存格式」'
OLD, NEW, STEPS = '压缩壓', '保存儲', (126, 129)
TEXT = {'zh_s': '保存格式', 'zh': '儲存格式'}


def fonts(src):
    """FONT1 with the pictures of OLD replaced by those of NEW, in the same codes"""
    f = bytearray(src); cnt, tab = struct.unpack_from('<2I', f, len(f) - 12); G = {}
    for S, px, cap, mid in ((pf.BIG, 26, 18, pf.BMID), (pn.NAME, 15, 10, pf.SMID)):
        for a, b in zip(OLD, NEW): k = pf.codes(a, S); G.update(zip(k, pf.cut(pf.one(b, px, cap, mid), len(k))))
    for c in G: e = tab + 12 * c; assert f[e + 2] == f[e + 3] == 1; f[e + 5:e + 8] = bytes(3)
    H = holes(f); total = 0
    for c, (adv, dx, dy, al) in sorted(G.items(), key=lambda t: -(t[1][3].size if t[1][3] is not None else 0)):
        e = tab + 12 * c; f[e + 4] = adv
        if al is None: continue
        h, w = al.shape; assert -128 <= dx < 128 and 0 <= dy < 128; d = struct.pack('<bbBB', dx, dy, w, h) + al.tobytes(); k = min((x for x in H if x[1] - x[0] >= len(d)), key=lambda x: x[1] - x[0], default=None); assert k, len(d)
        o = k[0]; k[0] += len(d); f[o:o + len(d)] = d; total += len(d); f[e + 5:e + 8] = o.to_bytes(3, 'little')
    assert len(f) == len(src) and f[-20:] == src[-20:]; print(f'FONT1: {len(G)} strips, {total} bytes'); return bytes(f)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); d = os.path.dirname(os.path.abspath(base_mod)); src = open(os.path.join(d, m['replace']['GUI/FONT1']), 'rb').read()
    han = pf.HAN.encode('utf-16le'); assert img.count(han) == 1; at = img.find(han) + BASE
    for a, b in zip(OLD, NEW): assert pf.HAN.count(a) == 1 and b not in pf.HAN; put(m, at + 2 * pf.HAN.index(a), a.encode('utf-16le'), b.encode('utf-16le'), f'{MARK}：面板的大字 / 小字表 {a} → {b}')
    f = fonts(src); out = os.path.join(os.path.dirname(os.path.abspath(out_mod)), 'FONT1-t134'); open(out, 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t134'
    for lang, t in TEXT.items(): assert m['text_add'][lang]['Format'] in ('压缩格式', '壓縮格式'); m['text_add'][lang]['Format'] = t; m['text'].setdefault(lang, {})['Compression'] = t
    left = [(l, k, v) for x in ('text', 'text_add') for l, D in m[x].items() for k, v in D.items() if '压缩' in v or '壓縮' in v]; assert not left, left
    pf.new_name(); pn.check(m, ['Format'], 76)
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
