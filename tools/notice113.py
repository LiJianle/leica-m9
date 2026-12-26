#!/usr/bin/env python3
"""Step 113 (the owner, 2026-12-22, build 112 on the camera: C 档 works):
「弹出了 但是我想退出弹窗按 set 会再次存一次再次弹窗 然后这个名字可以具体一点 比如保存当前配置为 c 档」

1. 存为 C 档. While the notice was up, SET only closed it (stock). But the notice also went away by itself after 2 s, and a SET just
   after that saved again (reproduced in the emulator: SET 2.3 s and 3.0 s after saving -> second notice; a quick second SET
   can also wait in the queue while the card is written). Now the notice stays 3 s and SET on this row does nothing for 4 s
   after a save has ended. Every other key works as before; SET and MENU still close the notice.
2. Names: 「存为 C 档」 -> 「保存当前配置为 C 档」, notice 「当前配置已存为 C 档」.
3. The temporary line 「SW C  P0 FE  n12 e0」 at the bottom of the 固件 page (steps 96 / 111) is gone: C 档 is confirmed on the camera.
   Its popup draw hook goes back to step 95's word, its two pieces go back to stock code.

How: pieces of step 111 are taken from tools/cfix111.py with the labels of the real build (checked byte by byte). sw_poll and
sw_box get shorter and stay where they are; qn_save moves to a new place, qn_key2 only gets its new address.

    python3 tools/notice113.py mod-menu112.json OUT.json        test: tools/uitest.py (csave, cswitch)
"""
import json
import os
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import quick100 as q
import sw96
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 113 步：存为 C 档的提示关掉后不会误存第二次，名字改成「保存当前配置为 C 档」，去掉固件页的开关读数'
NOW = 0xc0064                                            # cyg_current_time: R0 = ticks (10 ms), low word
CLOSE, GUARD = 300, 400                                  # ticks: the notice closes by itself; SET on the row is ignored after a save
TEXTS = {c1.T_SAVE: ('保存当前配置为 C 档', '儲存目前設定為 C 檔'), c1.T_SAVED: ('当前配置已存为 C 档\n拨到 C 就用这套设置', '目前設定已存為 C 檔\n撥到 C 就用這套設定')}


def labels111(base110, m):
    """X and G of step 111 by building it again from its base; every piece must be in m as it is there"""
    import fix98
    got = {}; old, fonts = c1.makers, fix98.fonts
    def spy(X): got['X'] = X; return old(X)
    c1.makers = spy; fix98.fonts = lambda mod, d: [open(os.path.join(d, f + '-t98'), 'wb').close() for f in ('FONT1', 'FONT2')]    # not needed here
    try:
        with tempfile.TemporaryDirectory() as t:
            G = c1.build(base110, os.path.join(t, 'm.json')); again = json.load(open(os.path.join(t, 'm.json')))
    finally: c1.makers, fix98.fonts = old, fonts
    here = {(p.get('addr'), p.get('new')) for p in m['patches']}
    for p in again['patches']:
        if p.get('note', '').startswith('第 111 步：') and '字节，没人调用' in p['note']: assert (p['addr'], p['new']) in here, p['note']
    return got['X'], G


def pieces(X):
    def sw_poll(a, G):                                    # step 111's without the reading line
        a.label('sw_poll')
        a.push(6, 5); a.link(0xc)
        a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_far('p_r')
        a.call(G['sw_box']); a.cmp('R0', '==', 0); a.if_far('p_r', neg=True)
        a.call(X['sw_read']); a.call(G['sw_dec']); a.mov('R7', 'R0')
        a.cmp('R7', '==', -1); a.if_cc('p_r')
        a.li('P0', sw96.CS['cs_last']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R7'); a.if_cc('p_r')
        a.st32('P0', 0, 'R7'); a.mov('R0', 'R7'); a.call(sw96.CS['cs_apply'])
        a.label('p_r'); a.li('R0', 0); a.unlink(); a.pop(6, 5); a.rts()

    def sw_box(a, G):                                     # R0 != 0: a box or popup is on top of the page
        a.label('sw_box')
        a.li('P0', q.UIROOT); a.ld32('R0', 'P0', 0); a.mov('P0', 'R0'); a.ld32('R0', 'P0', c1.ON_TOP); a.rts()

    def qn_save(a, G):                                    # R0 list, SET on the row: nothing for GUARD ticks after a save, else qn_sav2
        a.label('qn_save')
        a.push(7); a.link(0x20); a.mov('R7', 'R0')
        a.li('P0', G['qs_t']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_far(G['qn_sav2'])       # never saved since switching on
        a.call(NOW); a.li('P0', G['qs_t']); a.ld32('R1', 'P0', 0); a.sub('R0', 'R0', 'R1')
        a.li('R1', GUARD); a.cmp('R0', '<u', 'R1'); a.if_far(G['qn_sav2'], neg=True)
        a.li('R0', 0); a.unlink(); a.pop(7); a.rts()
        a.align(4); a.label('qs_t'); a.data(bytes(4))

    def qn_sav2(a, G):                                    # in qn_save's frame, R7 list: save, then the notice (0.1 s later, by the message-box timer)
        a.label('qn_sav2')
        a.call(c1.CS_SAVE)
        a.mov('R0', 'R7'); a.call(G['qn_show'])
        a.call(NOW); a.li('P0', G['qs_t']); a.st32('P0', 0, 'R0')
        a.li('R7', c1.ID_BAD)
        a.li('P0', c1.CS_BUF); a.ld32('P0', 'P0', 0); a.cmp('P0', '==', 0); a.if_cc('v_n')
        a.ld32('R0', 'P0', 0); a.li('R1', X['magic']); a.cmp('R0', '==', 'R1'); a.if_cc('v_n', neg=True); a.li('R7', c1.ID_OK)
        a.label('v_n')
        a.li('P2', c1.MAINOBJ); a.ld32('R0', 'P2', 0); a.li('R1', c1.TIMER_OFF); a.add('R0', 'R0', 'R1')
        a.li('R1', 1); a.st32('SP', 0xc, 'R1'); a.li('R1', 0x14); a.st32('SP', 0x10, 'R1')
        a.st32('SP', 0x14, 'R7'); a.li('R1', 0); a.st32('SP', 0x18, 'R1')
        a.li('R1', 0x4e20); a.li('R2', 10); a.call(c1.TIMER_START)
        a.li('R0', 0); a.unlink(); a.pop(7); a.rts()
    return dict(sw_poll=sw_poll, sw_box=sw_box, qn_save=qn_save, qn_sav2=qn_sav2)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    X, G = labels111(os.path.join(os.path.dirname(os.path.abspath(base_mod)), 'mod-menu110.json'), m); P = pieces(X)
    for s, n in ((111, 'sw_poll'), (111, 'sw_box'), (111, 'qn_save')): assert c1.note_addr(m, s, n)[0] == G[n]
    # the draw hook of the popups: back to the word before step 96
    pop, _ = c1.note_addr(m, 96, 'sw_pop'); assert struct.unpack_from('<I', img, sw96.POP_SLOT - BASE)[0] == pop
    prev = [call_target(img, x) for x in range(pop, pop + 24, 2) if img[x + 1 - BASE] == 0xe3]; assert len(prev) == 1
    put(m, sw96.POP_SLOT, struct.pack('<I', pop), struct.pack('<I', prev[0]), '第 113 步：弹窗绘制不再经过 sw_pop')
    gone = [c1.note_addr(m, s, n)[1] for s, n in ((96, 'sw_pop'), (111, 'sw_line'), (111, 'qn_save'))]
    left96 = [p for p in m['patches'] if p.get('note', '').startswith('第 96 步：sw_line')]
    for p in gone + left96:
        lo = int(p['addr'], 16); assert '；' not in p['note'], p['note']; assert p['orig'] == at(stock, lo, len(p['new']) // 2).hex(); m['patches'].remove(p)

    def place(name, lo, size):                            # in place, the rest of the old piece back to stock
        a = Asm(lo); P[name](a, G); code = a.assemble(); a.verify(); assert len(code) <= size, name
        p = c1.note_addr(m, 111, name)[1]; assert len(p['new']) // 2 == size and p['orig'] == at(stock, lo, size).hex()
        p.update(new=code.hex(), orig=at(stock, lo, len(code)).hex(), note=f'第 113 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/freespace.py）')
    for n in ('sw_poll', 'sw_box'): place(n, G[n], len(c1.note_addr(m, 111, n)[1]['new']) // 2)
    # qn_save and qn_sav2: new places
    D = {**G, 'qs_t': 0x100000, 'qn_sav2': 0x100000}; at2 = {}
    with tempfile.TemporaryDirectory() as t:
        tm = os.path.join(t, 'm.json'); json.dump(m, open(tm, 'w')); room = sorted(free(tm, 8), key=lambda r: r[1] - r[0])
    for n in ('qn_sav2', 'qn_save'):                      # the larger one first
        a = Asm(0x100000); P[n](a, D); size = len(a.assemble()); i = next((i for i, r in enumerate(room) if r[1] - r[0] >= size), None)
        assert i is not None, f'{n}: {size} bytes, largest free {[r[1] - r[0] for r in room[-6:]]}'
        at2[n] = (room.pop(i)[0], size)
    a = Asm(at2['qn_save'][0]); P['qn_save'](a, D); a.assemble(); D = {**G, 'qs_t': a.addr('qs_t'), 'qn_sav2': at2['qn_sav2'][0]}
    for n, (lo, size) in at2.items():
        a = Asm(lo); P[n](a, D); code = a.assemble(); a.verify(); assert len(code) == size and lo % 4 == 0 and at(stock, lo, size) == at(built_image(m), lo, size)
        assert n != 'qn_save' or a.addr('qs_t') == D['qs_t']
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, size).hex(), 'new': code.hex(), 'note': f'第 113 步：{n}（{size} 字节，没人调用的原厂代码，tools/freespace.py）'})
    lo = at2['qn_save'][0]
    # qn_key2: the new address of qn_save
    key2 = dict(c1.makers(X))['qn_key2']; lo2 = G['qn_key2']
    a = Asm(lo2); key2(a, G); was = a.assemble(); a = Asm(lo2); key2(a, {**G, 'qn_save': lo}); new = a.assemble(); a.verify(); assert len(was) == len(new) and was != new
    put(m, lo2, was, new, '第 113 步：存为 C 档 → 新的 qn_save')
    # the notices close after 3 s
    d = G['qn_defs']
    for i in (0, 1): put(m, d + 44 * i + 16, struct.pack('<I', 200), struct.pack('<I', CLOSE), f'第 113 步：提示显示 {CLOSE // 100} 秒')
    for k, v in TEXTS.items():
        for code_, t in zip(('zh_s', 'zh'), v): assert k in m['text_add'][code_]; m['text_add'][code_][k] = t
    import fix98
    dst = os.path.dirname(os.path.abspath(out_mod)); m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    with tempfile.TemporaryDirectory() as t:
        fix98.fonts(out_mod, t)
        for f in ('FONT1', 'FONT2'): shutil.copy(os.path.join(t, f'{f}-t98'), os.path.join(dst, f'{f}-t113')); m['replace']['GUI/' + f] = f'{f}-t113'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(', '.join(f'{n}@{x:#x}/{k}' for n, (x, k) in at2.items()), f'popup draw {prev[0]:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
