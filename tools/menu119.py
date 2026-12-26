#!/usr/bin/env python3
"""Step 119 (the owner, 2026-12-24, after the review of all our menus: 「2 3 4（或者直接左右键也可以）5 6 都做一下」,
「有发现的 bug 都修了」).

Menus:
2  the DELETE page's first row says how the panel is opened: 「快调面板」 -> 「按住 DELETE 打开」.
3  the pixel detection guide: buttons 「知道了 / 拍好了」 -> 「先去拍 / 已拍好」, and a line that says to come back here.
4  rows with only 关闭 / 开启 (AWB 矫正, 高 ISO 降噪, 高质量 JPG, 二次测光) switch at once with SET or right, as on the DELETE
   page, instead of opening a list (mt_key in front of qn_key2 -> step 111's qn_tog). Left stays "back" on every page.
5  names: 「当前配置存 C 档」 like 「当前配置存自拍档」, 「AWB 矫正」 also on the cards, the page 「INFO 页布局」 is titled as its
   row; the note 「只影响 JPG, DNG 不变」 in the grey of the other hints (contrast 2.4 -> 6.4).
6  「二次测光」 is the sixth row of 「画质设置」, no longer alone at the end of MENU.

Faults:
- a turn of the wheel was dropped when the camera was busy for more than 0.5 s, e.g. right after another 个人设定 was chosen
  in the DELETE panel. Leica drops every key press that waited longer than that; step 85 lets up / down wait 2 s, now the
  wheel too (codes 'w' and 'c').
- traditional Chinese showed the simplified 关闭 as the value of 白平衡偏移 (written byte by byte in step 8), Japanese, Russian
  and the others the English Off: now the camera's own word, translated like every other one.
- DELETE panel: beside another function the name of a profile lost its number (「个人设定」 for all of them, 76 px): now
  「设定5」, in Japanese and Russian the number alone.
- names too wide for an INFO card broke into two lines, over the value: 鏡頭 in German and Russian, 日期浮水印.

    python3 tools/menu119.py mods/m9-plus/mod-menu118.json mods/m9-plus/mod-menu119.json
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aafont
import cfix111 as c1
import dotfont117
import fix98
import keyage85
import pixguide
import quick100 as q
from awbname116 import glyph
from filmfx import FAsm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image
from remeter91 import ID as ID_REMETER
from swprof118 import Asm, put

BASE = 0x20000
STEP_NAME = '第 119 步：只有开关的项目按一下就切换，二次测光移进画质设置，几处名字和提示改清楚；拨轮不丢，繁体「關閉」'
PICT, ROWS = 0x42344, 5                                    # 画质设置 (tools/filmmenu.py tb_pict): 5 rows + end row, then the unused fm_items
ITEMS_END = 0x424b4
MENU_ROW = q.TABLE + 32 * 34                               # 二次测光, the last row
NOTE_COL, DIM, SUB = 0x60d70, 0x504a4a00, 0x948e8e00
TITLE = 0xca86e                                            # title of the INFO cells page
WB_OFF, WB_END, WB_EN, TR = 0x2b3d8, 0x2b51c, 0x50e72, 0x50dcc             # tools/wbshift.py: 关闭 byte by byte .. the end of the text; the translator (step 26)
WHEEL = 'wc'
HELD, GUIDE_EN = 'Hold DELETE', 'Lens cap on, ISO 400, 1/30 s\nShoot 3 DNG\nThen pick Done here'
IN_PLACE = {'Quick panel': HELD, 'Lens cap on, ISO 400, 1/30 s\nShoot 3 DNG': GUIDE_EN, 'Got it': 'Go shoot', 'Ready': 'Done'}      # program text -> new
TEXTS = {HELD: ('按住 DELETE 打开', '按住 DELETE 打開'),
         GUIDE_EN: ('盖上镜头盖, ISO 400\n快门 1/30, 拍 3 张 DNG\n拍完回到这里, 选已拍好', '蓋上鏡頭蓋, ISO 400\n快門 1/30, 拍 3 張 DNG\n拍完回到這裡, 選已拍好'),
         'Go shoot': ('先去拍', '先去拍'), 'Done': ('已拍好', '已拍好')}
RENAMED = {'Save as C mode': ('当前配置存 C 档', '目前設定存 C 檔'), 'AWB+': ('AWB 矫正', 'AWB 矯正'), 'Date print': ('日期水印', '日期水印')}
STOCK_TEXT = {'de': 'Objektiv', 'ru': 'Объектив'}          # Leica's word for "Lens": Objektivtyp / Тип объектива broke into two lines on the INFO card
SLOT = {'Quick panel': 12, 'Got it': 10, 'Ready': 10}      # bytes of these strings; the guide's is measured


def fonts(m, base_mod, out_mod, texts=(TEXTS, RENAMED), tag='t119'):
    """as in step 118: the characters of the new texts that were still Leica's 1 bit glyphs; everything else as before"""
    src, dst = (os.path.dirname(os.path.abspath(x)) for x in (base_mod, out_mod)); use = aafont.chars(out_mod)
    new = {c for d in texts for v in d.values() for t in v for c in t if c > ' '}
    with tempfile.TemporaryDirectory() as t:
        fix98.fonts(out_mod, t)
        for n in ('FONT1', 'FONT2'):
            a, b = open(os.path.join(src, m['replace']['GUI/' + n]), 'rb').read(), open(os.path.join(t, n + '-t98'), 'rb').read()
            if n == 'FONT1':
                b = dotfont117.add(b)
                if '第 126 步' in m['name']: import panelfont126; b = panelfont126.add(b)
                if '第 129 步' in m['name']: import panelfont129; b = panelfont129.add(b)
            cnt = struct.unpack_from('<I', a, len(a) - 12)[0]; diff = {chr(c) for c in range(cnt) if glyph(a, c) != glyph(b, c)}
            gone = {c for c in diff if not glyph(b, ord(c))}; assert not gone & use, gone       # a character no text uses any more may go back
            assert diff - gone <= new, (n, diff - gone - new)
            left = {c for c in use if ord(c) < cnt and glyph(a, ord(c)) and not glyph(b, ord(c))}; assert not left, left
            miss = {c for c in new if not glyph(b, ord(c))}; assert not miss, f'no smooth glyph for {miss}'
            open(os.path.join(dst, f'{n}-{tag}'), 'wb').write(b); m['replace']['GUI/' + n] = f'{n}-{tag}'
            print(n, len(a), '->', len(b), 'new:', ''.join(sorted(diff - gone)), 'no longer used:', ''.join(sorted(gone)))


def mt_key(a, G):                                          # list key (R0 list, R1 key, P2 row), a row of MENU or of a page selected, no list open
    a.label('mt_key')
    a.li('R2', q.OFFON); a.ld32('R3', 'P2', 0x14); a.cmp('R3', '==', 'R2'); a.if_far(G['qn_key2'], neg=True)      # only 关闭 / 开启 ?
    a.li('R2', 0xff); a.and_('R3', 'R1', 'R2')
    a.li('R2', ord('s')); a.cmp('R3', '==', 'R2'); a.if_far(G['qn_tog']); a.li('R2', ord('r')); a.cmp('R3', '==', 'R2'); a.if_far(G['qn_tog'])
    a.jump_l(G['qn_key2'])


def ka(a, wheel=WHEEL):
    """step 85's rule (tools/keyage85.py) for more keys: how long a press may have waited"""
    a.label('ka')
    a.li('R0', 49); a.cmp('R1', '<=u', 'R0'); a.if_far(keyage85.FRESH)
    a.ldb('R0', 'P4', 0)
    for k in 'ud' + wheel: a.li('R3', ord(k)); a.cmp('R0', '==', 'R3'); a.if_cc('ka_ud')
    a.jump_l(keyage85.STALE)
    a.label('ka_ud')
    a.li('R0', keyage85.LIMIT); a.cmp('R1', '<=u', 'R0'); a.if_far(keyage85.FRESH)
    a.jump_l(keyage85.STALE)


def wb_off(a, off):                                        # leaf until now: P0 end of the text so far (kept by the translator), both shifts 0
    a.link(0xc); a.li('R0', off); a.call(TR); a.unlink(); a.mov('P2', 'R0')
    a.label('w_l'); a.ldb('R3', 'P2', 0); a.cmp('R3', '==', 0); a.if_far(WB_END); a.stb('P0', 0, 'R3'); a.add7('P0', 1); a.add7('P2', 1); a.jump_s('w_l')


def pd_short(a, ic_val):                                   # as ic_val(R0 item, R1 buffer) -> R0 text, inside step 117's pd_side (R6 item)
    a.label('pd_short')
    a.link(0xc); a.call(ic_val); a.unlink()
    a.li('R1', q.PROFILE); a.cmp('R6', '==', 'R1'); a.if_cc('ps_r', neg=True)
    a.mov('P0', 'R0'); a.li('R2', 0)
    a.label('ps_l'); a.ldb('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_cc('ps_e'); a.mov('R2', 'R3'); a.add7('P0', 1); a.jump_s('ps_l')
    a.label('ps_e')                                        # P0 the end, R2 the last character: a number?
    a.li('R1', ord('1')); a.cmp('R2', '<', 'R1'); a.if_cc('ps_r'); a.li('R1', ord('9')); a.cmp('R2', '<=', 'R1'); a.if_cc('ps_r', neg=True)
    a.mov('P1', 'R0'); a.ldb('R3', 'P1', 0); a.li('R1', 0x80); a.cmp('R3', '<', 'R1'); a.if_cc('ps_r')       # Profile 1: narrow enough
    a.li('R1', 0xe4); a.cmp('R3', '<', 'R1'); a.if_cc('ps_n')
    a.add7('R0', 6); a.rts()                               # Chinese: without its first two characters
    a.label('ps_n'); a.mov('R0', 'P0'); a.add7('R0', -1)
    a.label('ps_r'); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    text = lambda x: at(img, x, 80).split(b'\0')[0].decode()
    asm = lambda lo, f, A=Asm: (lambda a: (f(a), a.assemble(), a.verify())[1])(A(lo))
    G = {n: c1.note_addr(m, s, n)[0] for s, n in ((118, 'qn_key2'), (111, 'qn_tog'))}; key = c1.note_addr(m, 111, 'qn_key')

    def where(t):                                          # the one place of a program text
        z = t.encode() + b'\0'; f = [i + BASE for i in range(len(img)) if img[i] == z[0] and img.startswith(z, i)]
        if len(f) > 1: f = [x for x in f if pixguide.REGION[0] <= x < pixguide.REGION[1]]      # 'Ready' is a word of Leica's too
        assert len(f) == 1, (t, f); return f[0]
    # ------------------------------------------------ 6: 二次测光 from MENU into 画质设置
    row, end = at(img, MENU_ROW, 32), at(img, MENU_ROW + 32, 32)
    assert struct.unpack_from('<I', row, 4)[0] == ID_REMETER and word(MENU_ROW + 0x14) == q.OFFON and end == struct.pack('<8I', 0, 0, 1, 0, 0, 0, 0, 0)
    pe = PICT + 32 * ROWS; assert at(img, pe, 32) == end and word(PICT - 4) == PICT and all(word(PICT + 32 * k + 4) & 0xfff0 == 0x10f0 for k in range(ROWS))
    for i in range(0, len(img) - 6, 2):                    # nothing points at the old item table behind the page's rows
        h0, v0, h1, v1 = struct.unpack_from('<4H', img, i) if i + 8 <= len(img) else (0, 0, 0, 0)
        assert not (h0 & 0xffe0 == 0xe100 and h1 & 0xffe0 == 0xe140 and h0 & 31 == h1 & 31 and pe + 32 <= (v1 << 16 | v0) < ITEMS_END), hex(i + BASE)
        assert i % 4 or not pe + 32 <= struct.unpack_from('<I', img, i)[0] < ITEMS_END, hex(i + BASE)
    put(m, pe, at(img, pe, 64), row + end, '第 119 步：「二次测光」是画质设置的第 6 行'); put(m, MENU_ROW, row, end, '第 119 步：MENU 里不再单独有「二次测光」')
    # ------------------------------------------------ 4: on / off rows switch at once
    room = [list(r) for r in free(base_mod, 8)]

    def place(name, f, A=Asm):                             # into the tightest free place
        n = len(asm(0x100000, f, A)); r = min((r for r in room if r[1] - r[0] >= n), key=lambda r: r[1] - r[0]); lo = r[0]; r[0] += n + -n % 4; assert lo % 4 == 0
        c = asm(lo, f, A); assert len(c) == n and at(stock, lo, n) == at(img, lo, n); print(name, hex(lo), n, 'bytes')
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, n).hex(), 'new': c.hex(), 'note': f'第 119 步：{name}（{n} 字节，没人调用的原厂代码，tools/freespace.py）'}); return lo
    lo = place('mt_key', lambda a: mt_key(a, G))
    calls = [x for x in range(BASE, BASE + len(img) - 4, 2) if img[x + 1 - BASE] in (0xe2, 0xe3) and call_target(img, x) == G['qn_key2']]
    assert len(calls) == 1 and key[0] <= calls[0] < key[0] + len(key[1]['new']) // 2, calls
    put(m, calls[0], at(img, calls[0], 4), asm(calls[0], lambda a: a.jump_l(lo)), '第 119 步：qn_key → mt_key')
    # ------------------------------------------------ 2, 3, 5: texts
    for old, new in IN_PLACE.items():
        x = where(old); k = len(old) + 1
        while at(img, x + k, 1) == b'\0' and k < SLOT.get(old, 99): k += 1
        assert len(new) < k, (old, k); put(m, x, at(img, x, k), new.encode() + bytes(k - len(new)), f'第 119 步：{old!r} → {new!r}')
        for lang in ('zh_s', 'zh'): del m['text_add'][lang][old]
    layout = word(c1.note_addr(m, 118, 'q_hdr')[0]); assert text(layout) == 'INFO layout'
    old = where('INFO bottom cells'); ref = lambda v: asm(TITLE, lambda a: a.li('R0', v)); assert at(img, TITLE, 8) == ref(old)
    put(m, TITLE, ref(old), ref(layout), '第 119 步：INFO 页布局的标题和菜单行同名')
    for lang in ('zh_s', 'zh'): del m['text_add'][lang]['INFO bottom cells']
    for d in (TEXTS, RENAMED):
        for k, v in d.items():
            for lang, t in zip(('zh_s', 'zh'), v): assert (k in m['text_add'][lang]) == (d is RENAMED), k; m['text_add'][lang][k] = t
    col = lambda v: asm(NOTE_COL, lambda a: a.li('R4', v)); assert at(img, NOTE_COL, 8) == col(DIM)
    put(m, NOTE_COL, col(DIM), col(SUB), '第 119 步：「只影响 JPG, DNG 不变」用提示文字的灰色')
    # ------------------------------------------------ faults
    k0 = asm(keyage85.REG[0], lambda a: ka(a, ''), FAsm); lo = keyage85.REG[0]; p = next(p for p in m['patches'] if p.get('addr') == hex(lo)); assert p['new'] == k0.hex(); m['patches'].remove(p)
    new = place('ka', ka, FAsm); jump = lambda t: asm(keyage85.SITE, lambda a: a.jump_l(t)); assert call_target(img, keyage85.SITE) == lo
    put(m, keyage85.SITE, jump(lo), jump(new), '第 119 步：拨轮也等 2 秒（新的 ka）')
    side, p = c1.note_addr(m, 117, 'pd_side'); calls = [x for x in range(side, side + len(p['new']) // 2, 2) if img[x + 1 - BASE] == 0xe3]
    assert len(calls) == 4 and call_target(img, calls[3]) == fix98.PN['pn_ct'], calls; ic_val = call_target(img, calls[2])
    short = place('pd_short', lambda a: pd_short(a, ic_val)); put(m, calls[2], at(img, calls[2], 4), asm(calls[2], lambda a: a.call(short)), '第 119 步：快调面板两边的个人设定留住数字')
    off = word(q.OFFON); assert text(off) == 'Off'
    was = b''.join(struct.pack('<4HHH', 0xe103, v, 0xe143, 0, 0xe683, i) for i, v in enumerate('关闭'.encode())) + bytes.fromhex('306c7d20'); assert at(img, WB_OFF, len(was)) == was      # R3 = byte; B[P0 + i] = R3; ... P0 += 6; JUMP.S WB_END
    w = asm(WB_OFF, lambda a: wb_off(a, off)); assert len(w) <= len(was); put(m, WB_OFF, was, w + was[len(w):], '第 119 步：白平衡偏移的「关闭」用相机自己的词，繁体是「關閉」')
    en = b''.join(struct.pack('<4HHH', 0xe103, v, 0xe143, 0, 0xe683, i) for i, v in enumerate(b'Off')); assert at(img, WB_EN, len(en)) == en      # the same in the other languages (step 26): P0 / P1 as above
    put(m, WB_EN, en[:4], asm(WB_EN, lambda a: a.jump_l(WB_OFF)), '第 119 步：其他语言的 Off 也走翻译')
    for lang, t in STOCK_TEXT.items(): assert 'Lens' not in m.setdefault('text', {}).setdefault(lang, {}); m['text'][lang]['Lens'] = t
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); fonts(m, base_mod, out_mod); json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('off text', len(was), '->', len(w))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
