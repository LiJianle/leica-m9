#!/usr/bin/env python3
"""Step 114 (the owner, 2026-12-23: 「检查 c 档切换回 s 档的各种设置有没有正常」): the camera's memory always holds the S settings.

While the C profile is on (step 89) the active settings are the C ones and the S ones wait in RAM. Switching the camera off
puts the S ones back first (cs_off). But the stock program also stores the active settings while it is running: 10 minutes
after a change (the thread "settingstoflash", 0x77a3c, measured in the simulator with the wait shortened) and from the
capture side (0x362c0). With the switch at C these were the C settings; taking the battery out before switching off then
lost the S settings. Test: tools/ckeeptest.py (fails on build 113). Not the cause of the owner's "review is 1 s again at S":
S and C keep separate settings by design, and 1 s is the factory value of S.

1. settings_store 0x751c4 builds the record with CALL 0x750a8 at 0x75208 (settings mutex held) -> ck_ser: while the C profile
   is on, slot 0 and the active slot number are exchanged with the ones kept aside, the m9-plus word likewise, then the stock
   function, then everything back. The scheduler is locked meanwhile, so no other thread sees the exchanged settings; the
   mutex is ours already, so nothing in there waits.
2. MENU 重设 (0x417ca CALL settings_reset_defaults, then store and load) -> ck_rst: the C profile is off first and the switch
   position forgotten, so S and all profiles go back to the factory values and the next look at the switch turns the saved
   C profile on again. Until step 113 the S settings came back unchanged after a reset at C.
3. 「保存当前配置为 C 档」 (step 113) is 172 px wide, a menu row's name has 160: it broke into two lines. Now
   「当前配置存为 C 档」 (the same words as the notice). All its characters are in the fonts of step 113.

    python3 tools/ckeep114.py mods/m9-plus/mod-menu113.json mods/m9-plus/mod-menu114.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import cmode89 as c0
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image

BASE = 0x20000
SER_SITE, SERIALIZE = 0x75208, 0x750a8
RST_SITE, RESET = 0x417ca, 0x75584
SCHED_LOCK, SCHED_UNLOCK = 0xbff48, 0xc0118
NAME = {'zh_s': '当前配置存为 C 档', 'zh': '目前設定存為 C 檔'}
STEP_NAME = '第 114 步：C 档生效时，存进相机的始终是 S 档设置；在 C 档重设，S 档也恢复出厂；存为 C 档的名称放进一行'


def pieces(V):
    def ck_ser(a, G):                                     # R0 settings, R1 buffer, R2 size (settings mutex held)
        a.label('ck_ser')
        a.li('P0', V['cs_in']); a.ld32('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_cc('s_c', neg=True); a.jump_l(SERIALIZE)
        a.label('s_c')
        a.push(4, 5); a.link(0xc)
        a.mov('P5', 'R0'); a.mov('R6', 'R1'); a.mov('R5', 'R2')
        a.call(SCHED_LOCK)
        a.call(c0.PF_PACK); a.mov('R7', 'R0')
        a.li('P0', V['cs_spf']); a.ld32('R0', 'P0', 0); a.call(c0.PF_UNPACK)
        a.call(G['ck_swap'])
        a.mov('R0', 'P5'); a.mov('R1', 'R6'); a.mov('R2', 'R5'); a.call(SERIALIZE); a.mov('R4', 'R0')
        a.call(G['ck_swap'])
        a.mov('R0', 'R7'); a.call(c0.PF_UNPACK)
        a.call(SCHED_UNLOCK)
        a.mov('R0', 'R4'); a.unlink(); a.pop(4, 5); a.rts()

    def ck_swap(a, G):                                    # P5 settings: slot 0 and the active slot <-> the S ones kept aside (R0-R3, P0-P2)
        a.label('ck_swap')
        a.li('P0', V['cs_buf']); a.ld32('R0', 'P0', 0); a.li('R1', c0.SNAP); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0')
        a.mov('P1', 'P5'); a.li('R2', c0.SLOT // 4)
        a.label('w_l')
        a.ld32('R0', 'P0', 0); a.ld32('R1', 'P1', 0); a.st32('P0', 0, 'R1'); a.st32('P1', 0, 'R0')
        a.add7('P0', 4); a.add7('P1', 4); a.add7('R2', -1); a.cmp('R2', '==', 0); a.if_cc('w_l', neg=True)
        a.li('P0', V['cs_prev']); a.ld32('R0', 'P0', 0); a.ld32('R1', 'P5', c0.ACTIVE); a.st32('P0', 0, 'R1'); a.st32('P5', c0.ACTIVE, 'R0')
        a.rts()

    def ck_rst(a, G):                                     # R0 settings; main thread
        a.label('ck_rst')
        a.li('P0', V['cs_in']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('r_s')
        a.li('R1', 0); a.st32('P0', 0, 'R1'); a.li('P0', V['cs_last']); a.li('R1', -1); a.st32('P0', 0, 'R1')
        a.label('r_s'); a.jump_l(RESET)
    return dict(ck_ser=ck_ser, ck_swap=ck_swap, ck_rst=ck_rst)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    d = c1.note_addr(m, 89, 'data')[0]; V = {k: d + 4 * i for i, k in enumerate(('cs_last', 'cs_buf', 'cs_in', 'cs_prev', 'cs_spf'))}
    assert V['cs_buf'] == c1.CS_BUF and V['cs_in'] == c1.CS_IN and call_target(img, SER_SITE) == SERIALIZE and call_target(img, RST_SITE) == RESET
    P = pieces(V); room = sorted(free(base_mod, 8), key=lambda r: r[1] - r[0]); G = {n: 0x100000 for n in P}; size = {}
    for n, f in P.items():
        a = Asm(0x100000); f(a, G); size[n] = len(a.assemble())
    for n in sorted(P, key=lambda n: -size[n]):
        i = next((i for i, r in enumerate(room) if r[1] - (r[0] + -r[0] % 4) >= size[n]), None); assert i is not None, f'{n}: {size[n]} bytes, largest free {room[-1]}'
        lo, _ = room.pop(i); G[n] = lo + -lo % 4
    for n, f in P.items():
        a = Asm(G[n]); f(a, G); code = a.assemble(); a.verify(); lo = G[n]; assert len(code) == size[n] and at(stock, lo, size[n]) == at(img, lo, size[n])
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, size[n]).hex(), 'new': code.hex(), 'note': f'第 114 步：{n}（{size[n]} 字节，没人调用的原厂代码，tools/freespace.py）'})
    for site, n, note in ((SER_SITE, 'ck_ser', '存设置时先经过 ck_ser'), (RST_SITE, 'ck_rst', 'MENU 重设先经过 ck_rst')):
        a = Asm(site); a.call(G[n]); new = a.assemble(); a.verify(); old = at(img, site, 4); assert old == at(stock, site, 4)
        m['patches'].append({'file': 'BF547', 'addr': hex(site), 'orig': old.hex(), 'new': new.hex(), 'note': '第 114 步：' + note})
    for k, t in NAME.items():
        old = m['text_add'][k][c1.T_SAVE]; assert set(t) <= set(old) | set(m['text_add'][k][c1.T_SAVED]); m['text_add'][k][c1.T_SAVE] = t
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(', '.join(f'{n}@{G[n]:#x}/{size[n]}' for n in P))


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
