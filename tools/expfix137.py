#!/usr/bin/env python3
"""Step 137 (the owner, 2026-12-26): 「delete 和 info 里的分辨率要不去掉 换成一个其他什么的」 -> 「换成「二次测光」」, and its new name: 「曝光矫正」.

1. 二次测光 is called 曝光矫正 (曝光矯正) in the menu 画质设置; English "Exposure fix" (was "Re-metering"). What it does stays the same.
2. Item 4 of the INFO cards and of the DELETE panel was 分辨率; now it is the switch 曝光矫正 (English title "Exp. fix": the cards and the sides of the panel
   are narrow). A card or a panel that had 分辨率 shows 曝光矫正 from now on. 分辨率 stays in the SET page.
   Both read the same table (step 69, 16 bytes per item: title, setting, options, kind), so only that row changes; reading and setting go through the
   functions the menu uses. 开启 stands above 关闭, as at AWB 矫正 (step 131 lists item 4 among those with a larger value above).
3. Icon 4: a light meter in place of the frame. All characters of the name were in the panel's letters already (曝光补偿, AWB 矫正).

    python3 tools/expfix137.py mods/m9-plus/mod-menu136.json mods/m9-plus/mod-menu137.json        test: tools/expfix137test.py, panel117test.py, pick132test.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dotfont117 as dot
import panelfont126 as pf
import panelfont129 as pn
import quick100 as q
import remeter91 as R
import updown131 as ud
from fix98 import holes
from freespace import free
from infocells import BASE
from pixopts import ROOT, built_image, put

MARK = '第 137 步'
STEP_NAME = MARK + '：「二次测光」改叫「曝光矫正」；INFO 卡片和 DELETE 面板里换掉「分辨率」'
OLD, LABEL, TITLE = 'Re-metering', 'Exposure fix', 'Exp. fix'
TEXT = {'zh_s': '曝光矫正', 'zh': '曝光矯正'}
ITEM = 4


def fonts(src):
    """FONT1 with the new icon in place of the old one"""
    f = bytearray(src); tab, = struct.unpack_from('<I', f, len(f) - 8); e = tab + 12 * (dot.ICON + ITEM); o = int.from_bytes(f[e + 5:e + 8], 'little')
    g = lambda: dot.glyph(dot.ICONS[ITEM], pf.P_ICON, 40 / pf.P_ICON - 13, 13); adv, dx, dy, al = g(); assert f[e + 4] == adv == 40 and f[o:o + 4 + al.size] == struct.pack('<bbBB', dx, dy, al.shape[1], al.shape[0]) + al.tobytes(), 'icon 4 is not step 126 as built'
    f[e + 5:e + 8] = bytes(3); dot.meter(); adv, dx, dy, al = g(); assert adv == 40; d = struct.pack('<bbBB', dx, dy, al.shape[1], al.shape[0]) + al.tobytes()
    k = min((x for x in holes(f) if x[1] - x[0] >= len(d)), key=lambda x: x[1] - x[0]); f[k[0]:k[0] + len(d)] = d; f[e + 5:e + 8] = k[0].to_bytes(3, 'little'); assert len(f) == len(src) and f[-20:] == src[-20:]; return bytes(f)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert '第 136 步' in m['name'] and MARK not in m['name']; img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    w = lambda a: struct.unpack_from('<I', img, a - BASE)[0]; word = lambda v: struct.pack('<I', v); text = lambda a: img[a - BASE:img.index(b'\0', a - BASE)].decode('latin1')
    # the menu row of the switch: its label is the only pointer to the old name
    k = img.find(OLD.encode() + b'\0'); assert k > 0 and img.count(OLD.encode()) == 1; old = k + BASE; rows = [i + BASE for i in range(0, len(img) - 32, 4) if w(i + BASE) == old]; assert len(rows) == 1
    row, = rows; assert w(row + 4) == R.ID and w(row + 20) == q.OFFON
    s = LABEL.encode() + b'\0'; lo, hi = min((r for r in free(base_mod, 16) if r[1] - r[0] >= len(s)), key=lambda r: r[1] - r[0]); c = slice(lo - BASE, lo - BASE + len(s)); assert img[c] == stock[c]
    m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': stock[c].hex(), 'new': s.hex(), 'note': f'{MARK}：菜单里的英文名 {LABEL}（{len(s)} 字节，没人调用的原厂代码，tools/freespace.py）'})
    put(m, row, word(old), word(lo), f'{MARK}：「二次测光」改叫「曝光矫正」'); put(m, old, OLD.encode() + b'\0', TITLE.encode().ljust(len(OLD) + 1, b'\0'), f'{MARK}：卡片和面板上的英文名 {TITLE}')
    # item 4 of the INFO cards and the panel
    it = q.ITEMS + 16 * ITEM; assert text(w(it)) == 'Size' and [w(it + 4 * i) for i in (1, 2, 3)] == [0x4008, 0xe7cc4, 0] and ITEM in ud.VALUE and [w(q.ITEMS + 16 * 12 + 4 * i) for i in (2, 3)] == [q.OFFON, 0]
    put(m, it, img[it - BASE:it - BASE + 16], struct.pack('<4I', old, R.ID, q.OFFON, 0), f'{MARK}：INFO 卡片 / DELETE 面板的第 {ITEM} 项：分辨率 → 曝光矫正')
    for lang, t in TEXT.items():
        D = m['text_add'][lang]; assert '测光' in D[OLD] or '測光' in D[OLD]; del D[OLD]; D[LABEL] = D[TITLE] = t; assert D.pop('Size') == '分辨率'
    d = os.path.dirname(os.path.abspath(base_mod)); f = fonts(open(os.path.join(d, m['replace']['GUI/FONT1']), 'rb').read()); open(os.path.join(os.path.dirname(os.path.abspath(out_mod)), 'FONT1-t137'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t137'
    pf.new_name(); pf.smaller(); G = pf.build(); pn.check(m, [TITLE], 76)
    for t in (TITLE, *TEXT.values()): assert pf.convert(t, pf.BIG) and sum(G[ord(c)][0] for c in pf.convert(t, pf.BIG)) < 190, t
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod, hex(lo), hex(row), hex(it))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
