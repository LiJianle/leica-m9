#!/usr/bin/env python3
"""Step 98 (the owner, 2026-12-21, on build 97 in the camera):
- 「检查英文的字间距 现在 iso 的 iso 三个字间距有问题 i 和 s 距离很近」: step 97 drew LG1052 glyphs in the stock (Arial)
  advance widths. LG1052's own advances differ a lot (I: ink 2 px with 2 px on each side, advance 6; stock gives 4), so
  "ISO" had 1 px between I and S and 5 px between S and O. Now every character LG1052 draws gets LG1052's own advance
  minus 1 px at that size (FONT1 15 px, FONT2 19 px), never less than its ink: even spacing, and text about as wide as
  before (the full LG1052 advances made English labels such as Bracketing setup / Monitor brightness wrap: MENU labels
  wrap above 150 px; with -1 no text in any language newly passes 150 px).
- 「开机后按 delete」 showed the stock INFO page (labels, green bars, red boxes) over the DELETE panel: since step 95 pn_draw
  also draws when the INFO widget's +0x14 / +0x18 are not 0, but only step 5's INFO draw hides the stock child widgets
  (CHILD_VISIBLE bytes; the paint walk draws the children after the page's own draw). In that case pn_draw now hides them
  too: the two JUMP.L slots step 95 left at 0xc210a / 0xc2116 (taken only when +0x14 / +0x18 is not 0) go to pn_kids,
  which clears the bytes and goes on at 0xc211a.

    python3 tools/fix98.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aafont
import lgfont97
import seticons
from bfasm import Asm
from freespace import free
from infocells import call_target
from infopatch import CHILD_VISIBLE, FONT1
from menupatch import WHITE
from pixopts import ROOT, built_image, put
import numpy as np
from PIL import Image, ImageDraw, ImageFont

BASE = 0x20000
STEP_NAME = '第 98 步：英文用 LG1052 自己的字宽；开机后按 DELETE 不再透出原厂 INFO 页；十字面板大字用真正的大号字'
SLOTS, GO_ON = (0xc210a, 0xc2116), 0xc211a
SLOT_OLD = {0xc210a: bytes.fromhex('00e20200'), 0xc2116: bytes.fromhex('00e20200')}   # JUMP.L to the next instruction (step 95)
LG_PX = {'FONT1': 18, 'FONT2': 22}
BIG_PX, BIG_CPS = 30, list(range(0x20, 0x7f)) + [0xb0, 0xb1, 0xd7]    # LG1052 30 px: capital H 24 = 2 x FONT1's 12
PUA = 0xe000                                    # big glyph of character c = FONT1 entry U+E000 + c (unused, 1 x 1 placeholders)
BIG_BASE = 135                                  # screen baseline of the old 2 x text: FONT1 pen 100 (ic_fit top 95) + 17 -> 99 + 2 x 18
BIG_PEN = 100
PN = {'pn_big': 0x6dd20, 'pn_bign': 0x6eca4, 'pn_ct': 0xc2756, 'tw': 0x291d8}  # step 92 / text width (checked in build()); pn_ct is 0x16 into the chunk at 0xc2740 (pn_name comes first)
BIG_SITE = 0x6b916                              # pn_d2: CALL pn_big
CX, BIG_T, IN_W = 160, 95, 114                  # tools/xpanel92.py
TIGHT = 1                                       # LG1052's advance - 1: total widths as before (labels wrap above 150 px)


def lg_advances(name, src, size):
    """font file with LG1052's own advance for every character LG1052 draws (that step 58 draws as Latin)"""
    f = bytearray(src); asc, desc, cnt, tab, bm = struct.unpack_from('<5I', f, len(f) - 20)
    F = ImageFont.truetype(lgfont97.LG, size[LG_PX[name]]); hp = aafont.SIZES[name][1]; n = 0
    for o in range(0x20, 0x3000):
        c = chr(o); e = tab + 12 * o
        if o >= cnt or not any(f[e:e + 5]) or not aafont.has(lgfont97.LG, c): continue
        if not (aafont.has(aafont.LATIN, c) and f[e + 4] < hp): continue             # not drawn as Latin by step 58
        a = round(F.getlength(c)) - TIGHT
        im = Image.new('L', (64, 64)); ImageDraw.Draw(im).text((8, 40), c, font=F, fill=255, anchor='ls')
        ink = np.flatnonzero(np.asarray(im).max(0) > 40)
        if len(ink): a = max(a, int(ink.max()) - 8 + 1)                      # never into the glyph's own ink
        if not 0 < a < hp: print(f'   {name} {c!r}: LG1052 advance {a}, too wide: Liberation Sans'); WIDE.add(c); continue
        n += f[e + 4] != a; f[e + 4] = a
    print(f'{name}: {n} advances changed to LG1052\'s')
    return bytes(f)


WIDE = set()                                    # characters LG1052 draws too wide for a font table advance


def fonts(base_mod, d):
    lgfont97.install(); size = lgfont97.sizes(); lg_latin = aafont.latin

    def latin(c, px, asc, desc, adv):           # LG1052, except the too wide ones (Liberation Sans as before step 97)
        if c in WIDE:
            im = Image.new('L', (adv + 16, asc + desc + 8), 0)
            ImageDraw.Draw(im).text((8, asc), c, font=ImageFont.truetype(aafont.LATIN, px), fill=255, anchor='ls')
            return np.rint(np.asarray(im) / 255 * 16).astype(np.uint8)
        return lg_latin(c, px, asc, desc, adv)
    aafont.latin = latin
    use = aafont.chars(base_mod) | set(lgfont97.NAME)
    src = lambda n: lg_advances(n, open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', n), 'rb').read(), size)
    f, c0 = seticons.add(aafont.make_font('FONT1', src('FONT1'), use), use | aafont.gb1()); assert c0 == 0x502b, hex(c0)
    open(os.path.join(d, 'FONT1-t98'), 'wb').write(big_glyphs(f))
    open(os.path.join(d, 'FONT2-t98'), 'wb').write(aafont.make_font('FONT2', src('FONT2'), use))


def holes(f):
    """free byte ranges of a step 58 font file: not a 1 bit bitmap of a drawn entry, not a new glyph, not header / table"""
    asc, desc, cnt, tab, _ = struct.unpack_from('<5I', f, len(f) - 20); busy = np.zeros(tab + 1, np.uint8); busy[:16] = 1; busy[tab:] = 1
    for c in range(cnt):
        e = tab + 12 * c; w, h = f[e + 2], f[e + 3]
        if w and h:
            o = struct.unpack_from('<I', f, e + 8)[0]; busy[o:o + ((w + 7) // 8) * h] = 1
        o = int.from_bytes(f[e + 5:e + 8], 'little')
        if o:
            gw, gh = f[o + 2], f[o + 3]; busy[o:o + 4 + gw * gh] = 1
    edge = np.flatnonzero(np.diff(np.concatenate(([1], busy))))
    return [[int(a), int(b)] for a, b in zip(edge[::2], edge[1::2])]


def big_glyphs(src):
    """FONT1 + LG1052 at BIG_PX for BIG_CPS at U+E000 + c, placed so that drawn at pen BIG_PEN the baseline is BIG_BASE"""
    f = bytearray(src); asc, desc, cnt, tab, _ = struct.unpack_from('<5I', f, len(f) - 20); H = holes(f)
    F = ImageFont.truetype(lgfont97.LG, BIG_PX); L = ImageFont.truetype(aafont.LATIN, 36); total = 0
    for cp in BIG_CPS:
        c = chr(cp); e = tab + 12 * (PUA + cp)
        assert PUA + cp < cnt and f[e + 2] <= 1 and f[e + 3] <= 1 and not any(f[e + 5:e + 8]), hex(PUA + cp)
        if not f[e + 2]: f[e + 2] = f[e + 3] = 1
        font = F if aafont.has(lgfont97.LG, c) else L
        im = Image.new('L', (80, 64), 0); ImageDraw.Draw(im).text((8, 44), c, font=font, fill=255, anchor='ls')
        a = np.rint(np.asarray(im) / 255 * 16).astype(np.uint8); ys, xs = np.nonzero(a)
        adv = round(font.getlength(c)) - 2 * TIGHT
        if len(ys):
            y0, y1, x0, x1 = ys.min(), ys.max() + 1, xs.min(), xs.max() + 1; adv = max(adv, int(x1) - 8 + 1)
            d = struct.pack('<bbBB', int(x0) - 8, BIG_BASE - BIG_PEN - 44 + int(y0), int(x1 - x0), int(y1 - y0)) + a[y0:y1, x0:x1].tobytes()
            h = next(h for h in H if h[1] - h[0] >= len(d)); o = h[0]; h[0] += len(d); f[o:o + len(d)] = d; total += len(d)
            f[e + 5:e + 8] = o.to_bytes(3, 'little')
        else:
            assert c == ' '
        assert 0 < adv < 256; f[e + 4] = adv                     # w, h stay 1 x 1: the stock code skips a 0 x 0 entry
    print(f'FONT1: {len(BIG_CPS)} big glyphs at U+E000 + c, {total} bytes')
    assert len(f) == len(src) and f[-20:] == src[-20:]
    return bytes(f)


def big_code(org, G):
    a = Asm(org)
    # pn_cvt(R0 src, R1 dst) -> R0 1: every character has a big glyph, dst = them as U+E000 + c; 0: no (leaf)
    a.label('pn_cvt')
    a.mov('P0', 'R0'); a.mov('P1', 'R1'); a.li('R3', 15)
    a.label('cv_l')
    a.ldb('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('cv_end')
    a.cmp('R3', '==', 0); a.if_cc('cv_no')
    a.li('R1', 0x80); a.cmp('R0', '<u', 'R1'); a.if_far(G['pn_lat'], neg=True)
    a.li('R1', 0x20); a.cmp('R0', '<u', 'R1'); a.if_cc('cv_no')
    a.li('R1', 0x7f); a.cmp('R0', '==', 'R1'); a.if_cc('cv_no')
    a.add7('P0', 1)
    a.label('cv_put')                                            # u = PUA + c as UTF-8: E0 | u >> 12, 80 | u >> 6 & 3f, 80 | u & 3f
    a.li('R1', PUA); a.add('R0', 'R0', 'R1'); a.mov('R1', 'R0'); a.lsr('R1', 12); a.li('R2', 0xe0); a.or_('R1', 'R1', 'R2'); a.stb('P1', 0, 'R1')
    a.li('R2', 0x3f); a.mov('R1', 'R0'); a.lsr('R1', 6); a.and_('R1', 'R1', 'R2'); a.li('R2', 0x80); a.or_('R1', 'R1', 'R2'); a.stb('P1', 1, 'R1')
    a.li('R1', 0x3f); a.and_('R1', 'R0', 'R1'); a.or_('R1', 'R1', 'R2'); a.stb('P1', 2, 'R1')
    a.add7('P1', 3); a.add7('R3', -1); a.jump_s('cv_l')
    a.label('cv_end'); a.stb('P1', 0, 'R0'); a.li('R0', 1); a.rts()
    a.label('cv_no'); a.li('R0', 0); a.rts()
    return a


def lat_code(org, G):
    a = Asm(org)
    # pn_lat: part of pn_cvt (R0 lead byte, P0 at it): C2 / C3 xx -> R0 = Latin-1 code, P0 += 2, back to cv_put;
    # only degree, plus-minus and times have big glyphs, anything else -> cv_no
    a.label('pn_lat')
    a.li('R1', 0xc2); a.cmp('R0', '==', 'R1'); a.if_cc('la_2')
    a.li('R1', 0xc3); a.cmp('R0', '==', 'R1'); a.if_far(G['cv_no'], neg=True)
    a.label('la_2')
    a.li('R1', 3); a.and_('R0', 'R0', 'R1'); a.shl('R0', 6); a.ldb('R1', 'P0', 1); a.li('R2', 0x3f); a.and_('R1', 'R1', 'R2'); a.or_('R0', 'R0', 'R1')
    a.add7('P0', 2)
    for v in (0xb0, 0xb1, 0xd7):
        a.li('R1', v); a.cmp('R0', '==', 'R1'); a.if_far(G['cv_put'])
    a.jump_l(G['cv_no'])
    return a


def big2(org, X, cvt):
    a = Asm(org)
    # pn_big2(R0 str): the current value in big LG1052 when it has only those characters and fits, else as pn_bign
    a.label('pn_big2')
    a.push(4, None); a.link(0x50); a.st32('FP', -4, 'R0')        # buffer FP-0x38 .. FP-9 (15 x 3 + 1); SP + 0..0xb = callee args
    a.mov('R1', 'FP'); a.add7('R1', -0x38); a.call(cvt)
    a.cmp('R0', '==', 0); a.if_cc('b2_n')
    a.mov('R0', 'FP'); a.add7('R0', -0x38); a.li('R1', FONT1); a.call(PN['tw'])
    a.li('R1', IN_W); a.cmp('R0', '<=', 'R1'); a.if_cc('b2_n', neg=True)
    a.mov('R0', 'FP'); a.add7('R0', -0x38)
    a.li('R1', CX); a.li('R2', BIG_T); a.li('R3', FONT1); a.li('P0', IN_W); a.li('R4', WHITE)
    a.call(PN['pn_ct'])
    a.unlink(); a.pop(4, None); a.rts()
    a.label('b2_n')
    a.ld32('R0', 'FP', -4); a.call(PN['pn_bign']); a.unlink(); a.pop(4, None); a.rts()
    return a


def kids(org):
    a = Asm(org)
    a.label('pn_kids')                          # P1 = INFO widget (pn_draw); the panel covers the whole screen
    a.li('R1', 0)
    for off in CHILD_VISIBLE:
        a.stb('P1', off, 'R1')
    a.jump_l(GO_ON)
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    for s in SLOTS:
        assert at(img, s, 4) == SLOT_OLD[s] and at(img, s - 2, 2) == bytes.fromhex('0318'), hex(s)
    for k in ('pn_big', 'pn_bign'):
        assert any(p.get('addr') == hex(PN[k]) and f'：{k}（' in p.get('note', '') for p in m['patches']), k
    assert [call_target(img, x) for x in range(PN['pn_bign'], PN['pn_bign'] + 0x30, 2) if img[x - BASE + 1] in (0xe2, 0xe3)] == [PN['pn_ct']]   # pn_bign draws with pn_ct
    assert call_target(img, BIG_SITE) == PN['pn_big'] and call_target(img, PN['pn_big'] + 0xc) == PN['tw']
    callers = [x for x in range(0x20000, 0x20000 + len(img) - 4, 2) if img[x - BASE + 1] in (0xe2, 0xe3) and call_target(img, x) == PN['pn_big']]
    assert callers == [BIG_SITE], [hex(x) for x in callers]
    regions = sorted(free(base_mod, 32), key=lambda t: t[1] - t[0])
    dummy = {k: 0x100000 for k in ('pn_lat', 'cv_put', 'cv_no', 'pn_cvt')}
    makers = [('pn_kids', lambda o, G: kids(o)), ('pn_cvt', big_code), ('pn_lat', lat_code), ('pn_big2', lambda o, G: big2(o, {}, G['pn_cvt']))]
    G = {}
    for name, make in makers:                    # addresses first (every jump between blocks is a JUMP.L: sizes fixed)
        n = len(make(0x100000, dummy).assemble())
        i = next(i for i, (lo, hi) in enumerate(regions) if hi - lo >= n); lo = regions[i][0]
        regions[i] = (lo + n + (-(lo + n)) % 4, regions[i][1]); G[name] = lo
    t = big_code(G['pn_cvt'], dict(dummy, pn_lat=G['pn_lat'])); t.assemble(); G['cv_put'] = t.addr('cv_put'); G['cv_no'] = t.addr('cv_no')
    for name, make in makers:
        a = make(G[name], G); code = a.assemble(); a.verify(); lo = G[name]
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 98 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/freespace.py）'})
        print(name, 'at', hex(lo), len(code), 'bytes')
    for s in SLOTS:
        j = Asm(s); j.jump_l(G['pn_kids']); put(m, s, SLOT_OLD[s], j.assemble(), '第 98 步：INFO 页不在 (0,0) 时先藏起原厂子元素（pn_kids）')
    j = Asm(BIG_SITE); j.call(G['pn_big2']); put(m, BIG_SITE, at(img, BIG_SITE, 4), j.assemble(), '第 98 步：面板当前值改画大号 LG1052（pn_big2，不再 2 倍放大）')
    d = os.path.dirname(os.path.abspath(out_mod)); fonts(base_mod, d)
    m['replace']['GUI/FONT1'] = 'FONT1-t98'; m['replace']['GUI/FONT2'] = 'FONT2-t98'
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
