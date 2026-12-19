#!/usr/bin/env python3
"""Step 70 (the owner, 2026-12-18, on the 传感器清洁 question box: 「感觉下面有点空，间距不统一 优化一下所有这种页面的 ui」).

The question boxes (step 4) and the notice / titled / progress boxes (step 41) used the stock widths:
left margin 2, right margin 7, 9 px between header and card, 10 px between card and buttons, 20 px empty
at the bottom (question box). Now the same grid as the MENU rows: 2 px from every screen edge, 4 px
between parts, cards 316 px wide.

Question box (320 x 240):            before                after
  header card                         2..312 x 2..30        2..317 x 2..30
  message card                        2..312 x 40..159      2..317 x 35..183
  buttons (否 / 是)                   2..153, 161..312      2..157, 162..317
                                      x 170..219            x 188..237
  message text (centred)              12..300 x 44..155     12..305 x 39..178
Notice / titled / progress boxes: header and card 5 px wider, card from 35 (below a header) down to 2 px
above the box's bottom (was 8), text area to match.
Headers: step 4's hb_draw computes the card width through hb_w (new, in dead code 0x475d8): 316 px when the
header belongs to a message box, else 311 as before (option lists, ISO grid, date / time pages: their rows
end at 312 and leave room for the scroll bar).

Only numbers inside the drawing code of steps 4 and 41 change (each instruction found by its exact
neighbourhood and replaced with one of the same length); keys, logic and the firmware update boxes
(stock look) are untouched.

    python3 tools/boxgrid.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from menupatch import rgb, CARD, ROW
from pixopts import ROOT, built_image, put

BASE = 0x20000
MSG41 = (0xbc84c, 0xbcbc0)             # step 41's code (tools/msgstyle.py REG)
VT_MB = 0xfc638                        # question / message box (tools/menupatch.py)
HEAD, BTN, BTN_SEL = rgb('#121214'), rgb('#26262a'), rgb('#3a3a40')   # header / button / selected button
HB_W, HB_W_END = 0x475d8, 0x476c8      # free: dead code (tools/deadcode.py), for hb_w
STEP_NAME = '第 70 步：确认框、提示框和标题栏按 MENU 的网格对齐（四边 2 像素、间隔 4 像素，底下不再空）'


def seq(f):
    a = Asm(0); f(a); b = a.assemble(); a.verify(); return b


# (what, old sequence, new sequence, expected count)
EDITS = [
    ('标题栏颜色 → 更暗（#121214）',
     lambda a: (a.li('R4', CARD), a.mov('R0', 'R5'), a.add7('R0', 2), a.mov('R1', 'R6'), a.add7('R1', 2)),
     lambda a: (a.li('R4', HEAD), a.mov('R0', 'R5'), a.add7('R0', 2), a.mov('R1', 'R6'), a.add7('R1', 2)), 2, None),
    ('标题栏上的图标 / 右侧文字底色 → 跟着标题栏',
     lambda a: (a.li('R0', CARD), a.li('P2', 0x48), a.add('P2', 'P2', 'P5')),
     lambda a: (a.li('R0', HEAD), a.li('P2', 0x48), a.add('P2', 'P2', 'P5')), 1, None),
    ('确认框卡片：顶 40 → 35，宽 −9 → −4，高 120 → 149',
     lambda a: (a.ld32('R1', 'P5', 4), a.add7('R1', 40), a.ld32('R2', 'P5', 8), a.ld32('R3', 'P5', 0), a.sub('R2', 'R2', 'R3'), a.add7('R2', -9), a.li('R3', 120)),
     lambda a: (a.ld32('R1', 'P5', 4), a.add7('R1', 35), a.ld32('R2', 'P5', 8), a.ld32('R3', 'P5', 0), a.sub('R2', 'R2', 'R3'), a.add7('R2', -4), a.li('R3', 149)), 1, None),
    ('「注意」框标题卡片宽 −9 → −4（第 41 步）',
     lambda a: (a.sub('R2', 'R7', 'R5'), a.add7('R2', -9), a.ld32('R3', 'FP', -0x14), a.sub('R3', 'R3', 'R6'), a.add7('R3', -2)),
     lambda a: (a.sub('R2', 'R7', 'R5'), a.add7('R2', -4), a.ld32('R3', 'FP', -0x14), a.sub('R3', 'R3', 'R6'), a.add7('R3', -2)), 1, MSG41),
    ('提示框卡片宽 −9 → −4',
     lambda a: (a.ld32('R2', 'P4', 0x1c), a.ld32('R4', 'P4', 0x14), a.sub('R2', 'R2', 'R4'), a.add7('R2', -9)),
     lambda a: (a.ld32('R2', 'P4', 0x1c), a.ld32('R4', 'P4', 0x14), a.sub('R2', 'R2', 'R4'), a.add7('R2', -4)), 1, None),
    ('提示框卡片底边距 8 → 2',
     lambda a: (a.ld32('R3', 'P4', 0x20), a.sub('R3', 'R3', 'R1'), a.add7('R3', -8)),
     lambda a: (a.ld32('R3', 'P4', 0x20), a.sub('R3', 'R3', 'R1'), a.add7('R3', -2)), 1, None),
    ('提示框文字区底 −12 → −6',
     lambda a: (a.ld32('R0', 'P4', 0x20), a.add7('R0', -12), a.st32('FP', -0x14, 'R0')),
     lambda a: (a.ld32('R0', 'P4', 0x20), a.add7('R0', -6), a.st32('FP', -0x14, 'R0')), 1, None),
    ('标题下面的卡片顶 40 → 35（第 41 步 m41_top）',
     lambda a: (a.li('R0', 40), a.add('R0', 'R0', 'R1')),
     lambda a: (a.li('R0', 35), a.add('R0', 'R0', 'R1')), 1, None),
    ('文字区右边 −19 → −14（确认框、提示框）',
     lambda a: (a.ld32('R0', 'P4', 0x1c), a.add7('R0', -19), a.st32('FP', -0x18, 'R0')),
     lambda a: (a.ld32('R0', 'P4', 0x1c), a.add7('R0', -14), a.st32('FP', -0x18, 'R0')), 2, None),
    ('确认框文字区顶 44 → 39',
     lambda a: (a.ld32('R0', 'P4', 0x18), a.add7('R0', 44), a.st32('FP', -0x1c, 'R0')),
     lambda a: (a.ld32('R0', 'P4', 0x18), a.add7('R0', 39), a.st32('FP', -0x1c, 'R0')), 1, None),
    ('确认框文字区底 156 → 179',
     lambda a: (a.ld32('R0', 'P4', 0x18), a.li('R1', 156), a.add('R0', 'R0', 'R1')),
     lambda a: (a.ld32('R0', 'P4', 0x18), a.li('R1', 179), a.add('R0', 'R0', 'R1')), 1, None),
    ('「是」按钮 x +159 → +160',
     lambda a: (a.li('R1', 159), a.add('R0', 'R0', 'R1'), a.st32('FP', -4, 'R0')),
     lambda a: (a.li('R1', 160), a.add('R0', 'R0', 'R1'), a.st32('FP', -4, 'R0')), 1, None),
    ('按钮 y +170 → +188',
     lambda a: (a.ld32('R0', 'P4', 0x18), a.li('R1', 170), a.add('R0', 'R0', 'R1')),
     lambda a: (a.ld32('R0', 'P4', 0x18), a.li('R1', 188), a.add('R0', 'R0', 'R1')), 1, None),
    ('按钮宽 152 → 156',
     lambda a: (a.li('R0', 152), a.st32('FP', -0xc, 'R0')),
     lambda a: (a.li('R0', 156), a.st32('FP', -0xc, 'R0')), 1, None),
    ('按钮底色宽 152 → 156',
     lambda a: (a.li('R2', 152), a.li('R3', 50)),
     lambda a: (a.li('R2', 156), a.li('R3', 50)), 1, None),
    ('按钮文字居中宽 152 → 156',
     lambda a: (a.li('P0', 152), a.add('P2', 'P2', 'P0')),
     lambda a: (a.li('P0', 156), a.add('P2', 'P2', 'P0')), 1, None),
]


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); stock_at = lambda x, n: stock[x - BASE:x - BASE + n]
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    ours = lambda x, n: any(p <= x and x + n <= q for p, q in spans)
    total = 0
    for what, old, new, want, reg in EDITS:
        o, n = seq(old), seq(new)
        assert len(o) == len(n), what
        hits, i = [], -1
        while True:
            i = img.find(o, i + 1)
            if i < 0:
                break
            if i % 2 == 0 and ours(i + BASE, len(o)) and (reg is None or reg[0] <= i + BASE < reg[1]):   # only inside our own code
                hits.append(i + BASE)
        assert len(hits) == want, (what, [hex(h) for h in hits])
        for h in hits:
            put(m, h, o, n, '第 70 步：' + what)
        total += len(hits)
    # buttons: plain #26262a (was the card colour), selected #3a3a40 inside the red edge (was #2e2e33);
    # only inside fl_button (from the 「是」 x instruction on)
    yes = seq(lambda a: (a.li('R1', 159), a.add('R0', 'R0', 'R1'), a.st32('FP', -4, 'R0')))     # as in the base image
    y0 = [i + BASE for i in range(0, len(img), 2) if img[i:i + len(yes)] == yes and ours(i + BASE, len(yes))]
    assert len(y0) == 1, y0
    for what, col0, col1, d in (('按钮底色 → #26262a', CARD, BTN, 0), ('选中按钮底色 → #3a3a40', ROW, BTN_SEL, 1)):
        f = lambda col: seq(lambda a: (a.li('R4', col), a.ld32('R0', 'FP', -4), a.add7('R0', d) if d else None, a.ld32('R1', 'FP', -8)))
        o, n = f(col0), f(col1)
        hits = [x for x in range(y0[0], y0[0] + 0x120, 2) if bytes(img[x - BASE:x - BASE + len(o)]) == o]
        assert len(hits) == 1, (what, hits)
        put(m, hits[0], o, n, '第 70 步：' + what); total += 1
    # step 4's hb_draw (headers of question boxes, titled boxes, option lists, grids, date / time pages):
    # its card width R2 = w - 9 becomes CALL hb_w: w - 4 when the header belongs to a message box, else w - 9
    # (the list pages keep 2..312, their rows leave room for the scroll bar)
    o = seq(lambda a: (a.sub('R2', 'R7', 'R5'), a.add7('R2', -9), a.ld32('R3', 'FP', -0x14), a.sub('R3', 'R3', 'R6'), a.add7('R3', -2)))
    hits = [i + BASE for i in range(0, len(img) - len(o), 2) if img[i:i + len(o)] == o and ours(i + BASE, len(o)) and not MSG41[0] <= i + BASE < MSG41[1]]
    assert len(hits) == 1, hits
    h = Asm(HB_W)
    h.sub('R2', 'R7', 'R5'); h.add7('R2', -9)
    # R3 and P0 are loaded again right after the call; R7 is saved around the compare
    h.ld32('P0', 'P5', 0x3c); h.cmp('P0', '==', 0); h.if_cc('hw_x')
    h.ld32('R3', 'P0', 0); h.push(7); h.li('R7', VT_MB); h.cmp('R3', '==', 'R7'); h.pop(7); h.if_cc('hw_x', neg=True)
    h.add7('R2', 5)
    h.label('hw_x'); h.rts()
    hc = h.assemble(); h.verify(); assert HB_W + len(hc) <= HB_W_END
    spans_ok = all(q <= HB_W or p >= HB_W_END for p, q in spans)
    assert spans_ok and img[HB_W - BASE:HB_W - BASE + len(hc)] == stock_at(HB_W, len(hc))
    m['patches'].append({'file': 'BF547', 'addr': hex(HB_W), 'orig': stock_at(HB_W, len(hc)).hex(), 'new': hc.hex(),
                         'note': f'第 70 步：hb_w，标题卡片宽度（消息框 w − 4，其他 w − 9；{len(hc)} 字节，没人调用的原厂代码 {HB_W:#x}–{HB_W_END:#x}）'})
    c = Asm(hits[0]); c.call(HB_W); nb = c.assemble(); c.verify(); assert len(nb) == 4
    put(m, hits[0], o[:4], nb, '第 70 步：标题卡片宽度 → hb_w')
    total += 1
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod, total, 'places')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
