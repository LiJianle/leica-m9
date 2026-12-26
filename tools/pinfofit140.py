#!/usr/bin/env python3
"""Step 140 (found 2026-12-26 while taking the pictures for the README): the information page of the playback (PLAY, then INFO) lost the last word of some texts since the
LG1052 letters of step 97 / 98: 「EV 0」 read 「EV」, 「DNG & JPG」 read 「DNG &」, 「用户: -」 read 「用户:」, the date had no time.

Why: pf_item (step 15, tools/pinfopatch.py) gives every label a box of text width + 5, but these labels are drawn with an indent of 5 pixels on both sides (flag 0x10 of the
text drawing, 0x891ca), so the text itself has 5 pixels less than it needs. A text is broken at a space when "position + next word" goes past the box (0x89368); that sum
leaves out the space, which was 5 pixels wide, so it fitted exactly. The space of the LG1052 letters is 4 pixels wide: one pixel too much, the last word goes to a second
line, which the box does not show.

Now (pi_right) the indent is switched off and the box begins 5 pixels further right, exactly where the text began, and is as wide as the text; it ends at the card's right
edge (316) at the latest. A text wider than the card starts so that it ends there. The little JPG symbol stands beside its box as before.

    python3 tools/pinfofit140.py mods/m9-plus/mod-menu139.json mods/m9-plus/mod-menu140.json        test: tools/pinfofit140test.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from freespace import free
from pixopts import ROOT, built_image, put
from xpanel117 import Asm

BASE, CARD_R, INDENT, FLAGS, ICON_W = 0x20000, 316, 5, 0xb4, 20                    # +0xb4 of a label: how its text is drawn (0x5742c)
MARK = '第 140 步'
STEP_NAME = MARK + '：回放信息页的文字不再缺最后一个词'


def enc(f):
    a = Asm(0x100000); f(a); return bytes(a.assemble())


def pi_right(a):                                       # R0 x of the label, P4 the label, R5 text width + 1 -> R1, R0 = left and right side of its box; R2, R3 are free here
    a.label('pi_right'); a.mov('R1', 'R0'); a.add7('R1', INDENT); a.add('R0', 'R0', 'R5'); a.add7('R0', INDENT - 1)
    a.li('R2', CARD_R); a.cmp('R0', '<=', 'R2'); a.if_cc('pr_ok'); a.mov('R0', 'R2')
    a.label('pr_ok'); a.ld32('R2', 'P4', FLAGS); a.li('R3', 0xffef); a.and_('R2', 'R2', 'R3'); a.st32('P4', FLAGS, 'R2'); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert '第 139 步' in m['name'] and MARK not in m['name']; img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    lo = 0xd3676 - BASE; page = img[lo:lo + 1910]
    old = enc(lambda a: (a.mov('R1', 'R0'), a.add('R0', 'R0', 'R5'), a.add7('R0', 4), a.st32('SP', 0xc, 'R0')))
    lim = lambda v: b'\x02\xe1' + v.to_bytes(2, 'little'); wide = lim(CARD_R); assert page.count(old) == 1 and len(old) == 10                # R2.L = 316
    b = enc(pi_right); r = min((r for r in free(base_mod, 8) if r[1] - r[0] - -r[0] % 4 >= len(b)), key=lambda r: r[1] - r[0]); x = r[0] + -r[0] % 4; s = slice(x - BASE, x - BASE + len(b)); assert img[s] == stock[s]
    m['patches'].append(dict(file='BF547', addr=hex(x), orig=stock[s].hex(), new=b.hex(), note=f'{MARK}：pi_right（{len(b)} 字节，没人调用的原厂代码，tools/freespace.py）'))
    at = lo + page.index(old) + BASE; a = Asm(at); a.call(x); a.st32('SP', 0xc, 'R0'); a.nop(); n = bytes(a.assemble()); assert len(n) == 10
    put(m, at, old, n, f'{MARK}：回放信息页每段文字的框正好等于文字（原来少 5 像素，空格后面的词会被挤到看不见的第二行）')
    at = lo + page.rindex(wide, 0, page.index(old)) + BASE; assert page.index(old) + BASE + lo - at < 60; put(m, at, wide, lim(CARD_R - INDENT + 1), f'{MARK}：比卡片还宽的文字，右边对齐卡片边')
    icon = lambda w: enc(lambda a: (a.ld32('R5', 'P4', 0x14), a.add7('R5', -w))); assert page.count(icon(ICON_W)) == 1
    at = lo + page.index(icon(ICON_W)) + BASE; put(m, at, icon(ICON_W), icon(ICON_W + INDENT), f'{MARK}：JPG 小图标的位置不变（框右移了 5 像素）')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod, 'pi_right', hex(x), len(b))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
