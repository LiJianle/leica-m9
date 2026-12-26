#!/usr/bin/env python3
"""Step 131 (the owner, 2026-12-26): 「delete 快捷操作里的曝光补偿反了 现在上面是负的下面是正的不符合习惯和直觉 你复查一下其他项的 delete 菜单上下是否正常」.

DELETE panel and INFO cards: for everything that has a size or a strength the larger value now stands above and the up key goes there:
曝光补偿 (+ above), ISO, 分辨率, 胶片颗粒, 动态范围优化, and the switches AWB 矫正 / 高画质 JPG (开启 above 关闭). What is a plain list keeps the order it
has in the menus: 白平衡, 压缩格式, 胶片模拟, 日期印, 镜头, 个人设定. The wheel does what it did: clockwise = larger / next.

- ic_opt(item, -1 above / 0 / +1 below), used by both for the lines and the keys, goes through ic_vo, which turns the way for the items of VALUE;
- the wheel comes to it as before the step: from the panel as -2 / +2 (pn_k2 written anew), on the INFO page known by the key in R7;
- pd_one (one of the four lines round the value of the panel) counts the other way for them.

    python3 tools/updown131.py mods/m9-plus/mod-menu130.json mods/m9-plus/mod-menu131.json        test: tools/panel117test.py
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import quick100 as q
import xpanel117 as xp
from freespace import free
from infocells import call_target
from infopatch import FONT1
from panel3_129 import inside
from pixopts import ROOT, built_image, put
from swprof118 import Asm

BASE = 0x20000
MARK = '第 131 步'
STEP_NAME = MARK + '：DELETE 面板和 INFO 卡片：有大小的项目上面大、下面小（曝光补偿上面是正）'
VALUE = {0: 'ISO', 2: 'EV', 4: 'Size', 9: 'Grain', 11: 'DR', 12: 'AWB+', 14: 'HQ JPG'}      # item numbers of q.ITEMS
MASK = sum(1 << k for k in VALUE)
OPT = 0xcf778                                               # ic_opt: one jump
KEY = 0xcad28                                               # its call by the INFO keys: R7 = the key


def turn(a, lab):                                           # R1 = -R1 for an item (R0) of VALUE; R2 lost
    a.li('R2', MASK); a._emit(2, lambda pc: [0x4040 | 0 << 3 | 2], 'R2 >>= R0;'); a.btst('R2', 0); a.if_cc(lab, neg=True)
    a._emit(2, lambda pc: [0x4380 | 1 << 3 | 1], 'R1 = -R1;'); a.label(lab)


def ic_vo(a, X, G):
    a.label('vo_key')                                       # INFO key, R7 = its letter: the wheel (c, w) as before
    for ch in 'cw': a.li('R2', ord(ch)); a.cmp('R7', '==', 'R2'); a.if_cc('vo_old')
    a.jump_s('ic_vo')
    a.label('vo_pan')                                       # panel: -2 / +2 = the wheel
    for d in (-2, 2): a.li('R2', d); a.cmp('R1', '==', 'R2'); a.if_cc('vo_wh')
    a.label('ic_vo'); turn(a, 'vo_old'); a.jump_l(X['old'])
    a.label('vo_wh'); a.asr('R1', 1); a.jump_s('vo_old')


def vo_way(a, X, G): a.label('vo_way'); turn(a, 'vw_r'); a.rts()      # vo_way(R0 item, R1 k) -> R1, R0 kept


def pn_k2(a, X, G):                                         # R0 key -> 1 = used; wheel = two steps, see vo_pan
    a.label('pn_k2'); a.link(0xc); a.mov('R3', 'R0')
    for ch, d, t in (('u', -1, 'k_c'), ('d', 1, 'k_c'), ('c', -2, 'k_c'), ('w', 2, 'k_c'), ('l', -1, 'k_m'), ('r', 1, 'k_m')):
        a.li('R0', d); a.li('R1', ord(ch)); a.cmp('R3', '==', 'R1'); a.if_cc(t)
    a.li('R0', 0); a.unlink(); a.rts()
    a.label('k_c'); a.call(xp.PN_CHG); a.jump_s('k_1')
    a.label('k_m'); a.call(q.PN_MV)
    a.label('k_1'); a.li('R0', 1); a.unlink(); a.rts()


def pd_one(a, X, G):                                        # pd_one(R0 item, R1 k): the option shown k lines below (above: k < 0) the present one, when the keys can go that way
    a.label('pd_one')
    a.push(4, None); a.link(0xc); a.mov('R7', 'R0'); a.mov('R6', 'R1')
    a.li('R1', 1); a.cmp('R6', '<', 0); a.if_cc('on_d', neg=True); a.li('R1', -1)
    a.label('on_d'); a.call(OPT); a.cmp('R0', '==', 0); a.if_cc('on_r')
    a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(G['vo_way']); a.li('P0', X['pd_cur']); a.ld32('R2', 'P0', 4); a.add('R1', 'R1', 'R2'); a.cmp('R1', '<', 0); a.if_cc('on_r')
    a.call(X['pd_nth']); a.cmp('R0', '==', 0); a.if_cc('on_r')
    a.mov('R1', 'R7'); a.call(X['ic_otext'])
    a.add7('R6', 2); a.shl('R6', 3); a.li('P0', X['pd_tab']); a.mov('P1', 'R6'); a.add('P0', 'P0', 'P1'); a.ld32('R2', 'P0', 0); a.ld32('R4', 'P0', 4)
    a.li('R1', 160); a.li('R3', FONT1); a.li('P0', xp.OPT_W); a.call(xp.PN_CT)
    a.label('on_r'); a.unlink(); a.pop(4, None); a.rts()


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]; N = lambda s, n: c1.note_addr(m, s, n); size = lambda p: len(p['new']) // 2
    text = lambda x: at(img, x, 40).split(b'\0')[0].decode('latin-1')

    def asm(lo, f, *x): a = Asm(lo); f(a, *x); b = a.assemble(); a.verify(); return b, {k: a.addr(k) for k in a.labels if not k.startswith('__')}
    call = lambda lo, t: asm(lo, lambda a: a.call(t))[0]; jump = lambda lo, t: asm(lo, lambda a: a.jump_l(t))[0]
    for k, n in VALUE.items(): assert (text(word(q.ITEMS + 16 * k)) == n) or k == 14 and word(q.ITEMS + 16 * k + 4) == 0x10f6, (k, text(word(q.ITEMS + 16 * k)))
    for k in (2, 9, 11, 12, 14):                              # their tables rise from the first entry on
        t = word(q.ITEMS + 16 * k + 8); v = [];
        while word(t): v.append(word(t + 4)); t += 20
        assert v == list(range(len(v))) and len(v) > 1, (k, v)
    t = word(q.ITEMS + 16 * 4 + 8); assert [text(word(t + 20 * i)) for i in range(5)] == ['1MP', '2MP', '4.5MP', '10MP', '18MP'] and not word(t + 100)
    lo, p = N(117, 'pd_one'); c = [x for x in range(lo, lo + size(p), 2) if img[x + 1 - BASE] == 0xe3]; X = dict(old=call_target(img, OPT), pd_nth=call_target(img, c[1]), ic_otext=call_target(img, c[2]))
    assert at(img, OPT, 4) == jump(OPT, X['old']) and call_target(img, c[0]) == OPT and X['pd_nth'] == N(117, 'pd_nth')[0] and call_target(img, c[3]) == xp.PN_CT
    X['pd_cur'] = N(117, 'pd_data')[0]; X['pd_tab'] = X['pd_cur'] + 12; assert [word(X['pd_tab'] + 8 * k) for k in range(5)] == [61 - 14, 88 - 14, 0, 178 - 14, 203 - 14], [word(X['pd_tab'] + 8 * k) for k in range(5)]
    # every call of ic_opt: the three that step are the panel's change, the panel's lines and the INFO keys; the INFO reel asks for -1 / +1; the rest for 0
    calls = [x for x in range(BASE, BASE + 0xc3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3) and call_target(img, x) == OPT]; chg = N(92, 'pn_chg')[0] + 0x16
    arg = {x: struct.unpack_from('<h', img, x - 2 - BASE)[0] for x in calls}; li = lambda n: (n & 0x7f) << 3 | 0x6001
    assert sorted(calls) == sorted([chg, c[0], KEY] + [x for x in calls if arg[x] in (li(0), li(-1), li(1)) and x != c[0]]) and sum(arg[x] == li(-1) for x in calls) == 2, [(hex(x), hex(arg[x] & 0xffff)) for x in calls]
    with tempfile.TemporaryDirectory() as t: tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); room = [list(r) for r in free(tm, 8)]
    G, NEW = {}, [ic_vo, vo_way]
    if len(asm(lo, pd_one, X, {'vo_way': lo})[0]) > size(p): NEW.append(pd_one)
    for f in NEW:
        k = len(asm(0xa0000, f, X, {'vo_way': 0xa0000})[0]); r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0]); x = r[0]; r[0] += k + -k % 4
        b, l = asm(x, f, X, G); G.update(l); assert len(b) == k and x % 4 == 0 and at(stock, x, k) == at(img, x, k); print(f.__name__, hex(x), k)
        m['patches'].append(dict(file='BF547', addr=hex(x), orig=at(stock, x, k).hex(), new=b.hex(), note=f'{MARK}：{f.__name__}（{k} 字节，没人调用的原厂代码，tools/freespace.py）'))
    put(m, OPT, at(img, OPT, 4), jump(OPT, G['ic_vo']), MARK + '：ic_opt 先经过 ic_vo（有大小的项目上下反过来）')
    put(m, KEY, at(img, KEY, 4), call(KEY, G['vo_key']), MARK + '：INFO 按键：拨轮照旧'); put(m, chg, at(img, chg, 4), call(chg, G['vo_pan']), MARK + '：面板：拨轮照旧')
    k2, pk = N(92, 'pn_k2'); b, l = asm(k2, pn_k2, X, G); assert len(b) <= size(pk) and not inside(img, k2, size(pk)) - set(l.values()); put(m, k2, at(img, k2, size(pk)), b + bytes(size(pk) - len(b)), MARK + '：上下键 1 步，拨轮 2 步（vo_pan）'); print('pn_k2', size(pk), '->', len(b))
    if pd_one in NEW:
        four = N(117, 'pd_opts')[0]; s = [x for x in range(four, four + size(N(117, 'pd_opts')[1]), 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == lo]; assert len(s) == 4
        for x in s: put(m, x, at(img, x, 4), call(x, G['pd_one']), MARK + '：→ 新的 pd_one')
        m['patches'].remove(p)
    else: b, l = asm(lo, pd_one, X, G); put(m, lo, at(img, lo, size(p)), b + bytes(size(p) - len(b)), MARK + '：上下数值的顺序')
    after = built_image(m); left = [hex(x) for x in range(BASE, BASE + 0xc3000, 2) if after[x + 1 - BASE] in (0xe2, 0xe3) and pd_one in NEW and call_target(after, x) == lo]; assert not left, left
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
