#!/usr/bin/env python3
"""Step 138 (the owner, 2026-12-26): 「顶上标题也加上 icon 吧 整体居中」. The title of the DELETE panel: the function's icon, then its name, together in the middle.

The icon is the one the sides use (tools/dotfont117.py) in a size of its own: 24 px, as high as the letters (the sides have 30; 「感觉 icon 大了 小 15%」, 「20% 吧」),
white like the name, 7 px before it; both on one middle line.  12 new glyphs in FONT1 (TICON). ISO has none here: its icon is
the word ISO itself. Names in other languages, which the panel's own letters cannot write, get the icon too (hd_fb, stock letters).

pd_head stays where it is (step 126, moved down in step 135) and gets two helpers in stock code that nobody calls (tools/freespace.py).

    python3 tools/panelicon138.py mods/m9-plus/mod-menu137.json mods/m9-plus/mod-menu138.json        test: tools/panel117test.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import dotfont117 as dot
import infocells as ic
import panel126 as p126
import panelfont126 as pf
import panelname135 as p135
from fix98 import holes
from freespace import free
from infocells import BASE, FONT1, FONT2, WHITE, call_target
from panel3_129 import inside
from pixopts import ROOT, built_image, put
from swprof118 import Asm
from xpanel117 import utf
from xpanel92 import helpers

MARK = '第 138 步'
STEP_NAME = MARK + '：DELETE 面板的标题前面加图标，图标和名字一起居中'
INK, GAP, ISO, TICON = 24, 7, 0, 0xea00
WIDE = INK + GAP
MIDY = p126.NAME_Y + p135.DOWN                                                       # middle line of the title


def glyphs(): return {TICON + k: dot.glyph(m, INK / 13, 0, 13) for k, m in dot.ICONS.items() if k != ISO}


def fonts(src):
    """FONT1 with the icons of the title in holes of the file, nothing else changed"""
    f = bytearray(src); cnt, tab = struct.unpack_from('<2I', f, len(f) - 12); H = holes(f)
    for c, (adv, dx, dy, al) in sorted(glyphs().items()):
        e = tab + 12 * c; assert c < cnt and f[e + 2] <= 1 and f[e + 3] <= 1 and not any(f[e + 5:e + 8]), hex(c); d = struct.pack('<bbBB', dx, dy, al.shape[1], al.shape[0]) + al.tobytes()
        i = min((i for i in range(len(H)) if H[i][1] - H[i][0] >= len(d)), key=lambda i: H[i][1] - H[i][0]); o, z = H[i]; f[o:o + len(d)] = d; H[i] = (o + len(d), z); f[e + 2] = f[e + 3] = 1; f[e + 4] = adv; f[e + 5:e + 8] = o.to_bytes(3, 'little')
    assert len(f) == len(src) and f[-20:] == src[-20:]; return bytes(f)


def pd_head(a, X, G):                                                                # pd_head(R0 item)
    a.label('pd_head'); a.push(4, None); a.link(p126.BUF + 0xc); a.mov('R7', 'R0')
    a.call(p126.PN_NAME); a.mov('R6', 'R0'); a.li('R5', -p126.BUF); a.mov('R1', 'FP'); a.add('R5', 'R5', 'R1')
    a.mov('R1', 'R5'); a.li('R2', G['pd_big']); a.call(G['pd_map']); a.cmp('R0', '==', 0); a.if_cc('hd_p')
    a.mov('R0', 'R5'); a.li('R1', FONT1); a.call(X['tw']); a.li('R1', p126.NAME_W); a.cmp('R0', '<=', 'R1'); a.if_cc('hd_p', neg=True)
    a.mov('R1', 'R0'); a.mov('R0', 'R7'); a.call(G['hd_ic']); a.mov('R1', 'R0'); a.mov('R0', 'R5'); a.li('R2', MIDY - pf.BMID); a.li('R3', FONT1); a.li('R4', WHITE); a.call(X['text']); a.jump_s('hd_r')
    a.label('hd_p'); a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(G['hd_fb'])
    a.label('hd_r'); a.unlink(); a.pop(4, None); a.rts()


def hd_ic(a, X, G):                                                                  # hd_ic(R0 item, R1 width of the name) -> R0 its left edge; draws the icon before it
    a.label('hd_ic'); a.push(4, None); a.link(0x10); a.mov('R6', 'R0'); a.li('R7', 160); a.cmp('R6', '==', ISO); a.if_cc('ic_n')
    a.add7('R1', WIDE); a.lsr('R1', 1); a.sub('R7', 'R7', 'R1')
    a.shl('R6', 16); a.li('R0', utf(TICON)); a.add('R0', 'R0', 'R6'); a.st32('FP', -4, 'R0')
    a.mov('R0', 'FP'); a.add7('R0', -4); a.mov('R1', 'R7'); a.li('R2', MIDY - dot.MID); a.li('R3', FONT1); a.li('R4', WHITE); a.call(X['text'])
    a.add7('R7', WIDE); a.jump_s('ic_r')
    a.label('ic_n'); a.lsr('R1', 1); a.sub('R7', 'R7', 'R1')
    a.label('ic_r'); a.mov('R0', 'R7'); a.unlink(); a.pop(4, None); a.rts()


def hd_fb(a, X, G):                                                                  # hd_fb(R0 item, R1 name): stock letters
    a.label('hd_fb'); a.push(4, None); a.link(0x10); a.mov('R7', 'R0'); a.mov('R6', 'R1')
    a.mov('R0', 'R6'); a.li('R1', FONT2); a.call(X['tw']); a.li('R5', p126.NAME_W); a.cmp('R0', '<=', 'R5'); a.if_cc('fb_w', neg=True); a.mov('R5', 'R0')
    a.label('fb_w'); a.mov('R0', 'R7'); a.mov('R1', 'R5'); a.call(G['hd_ic']); a.lsr('R5', 1); a.add('R1', 'R0', 'R5')
    a.mov('R0', 'R6'); a.li('R2', MIDY - 13); a.li('R3', FONT2); a.li('P0', p126.NAME_W); a.li('R4', WHITE); a.call(p126.PN_CT); a.unlink(); a.pop(4, None); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert '第 137 步' in m['name'] and MARK not in m['name']; img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    X = helpers(img, stock); X['text'] = ic.helpers(stock)[0]['text']; head, p = c1.note_addr(m, 126, 'pd_head'); size = len(p['new']) // 2; assert not inside(img, head, size)
    G = {n: c1.note_addr(m, 126, n)[0] for n in ('pd_map', 'pd_set')}; G['pd_big'] = G['pd_set']; assert TICON & 63 == 0 and set(range(14)) - set(dot.ICONS) == {6, 7}
    calls = [call_target(img, x) for x in range(head, head + size, 2) if img[x + 1 - BASE] == 0xe3]; assert calls[:3] == [p126.PN_NAME, G['pd_map'], X['tw']] and X['text'] in calls and p126.PN_CT in calls, [hex(x) for x in calls]
    room = [list(r) for r in free(base_mod, 32)]; D = {**G, 'hd_ic': 0x100000, 'hd_fb': 0x100000}
    code = lambda f, lo, G: (lambda a: (f(a, X, G), a)[1])(Asm(lo))
    for f in (hd_ic, hd_fb):
        k = len(code(f, 0x100000, D).assemble()); r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0]); G[f.__name__] = r[0]; r[0] += k + -k % 4
    for f in (hd_ic, hd_fb):
        lo = G[f.__name__]; a = code(f, lo, G); b = a.assemble(); a.verify(); s = slice(lo - BASE, lo - BASE + len(b)); assert img[s] == stock[s]
        m['patches'].append(dict(file='BF547', addr=hex(lo), orig=stock[s].hex(), new=b.hex(), note=f'{MARK}：{f.__name__}（{len(b)} 字节，没人调用的原厂代码，tools/freespace.py）'))
    a = code(pd_head, head, G); b = a.assemble(); a.verify(); assert len(b) <= size, (len(b), size); put(m, head, bytes(img[head - BASE:head - BASE + size]), b + bytes(size - len(b)), f'{MARK}：标题前面画图标（pd_head）')
    dot.meter(); d = lambda f: os.path.join(os.path.dirname(os.path.abspath(f)), 'FONT1-t138'); f = fonts(open(os.path.join(os.path.dirname(d(base_mod)), m['replace']['GUI/FONT1']), 'rb').read()); open(d(out_mod), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t138'
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod, {k: hex(v) for k, v in G.items()}, len(b), 'of', size)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
