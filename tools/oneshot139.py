#!/usr/bin/env python3
"""Step 139 (the owner, 2026-12-26): 「现在 C 档按住快门还是会连拍，这个能不能修复掉？除非关了连拍，否则不要按住就连拍」.

With the switch at C and the row C 档 set to a profile, one press takes one picture; the next one needs a new press. C 档 = 关闭 stays Leica's continuous shooting.

How the camera shoots continuously (controller program work/body/body.lst, read only; it is not changed): after every exposure the controller locks itself
(0x1dcc bit 0x200, 0xc7ab2) and refuses the next release (0xc7bb6) until the main program says that it is ready: command 13 00 (0xcaec1: lock off, wind if it is
still to be done, and at C with the release still pressed the next picture, 0xcae56; the end of the winding, 0xc9780, asks the same and is refused while the lock is
on). So the main program decides when the next picture may come, and it only has to say "ready" a little later:
- ho_state, in front of the CALL that sends the state (0x3d9fa, shooting task). For state 0 only, and only when C 档 is not 关闭 and bracketing is off (ho_row), ho_btn reads the
  controller's memory (command 32, as step 122): main switch at C (port P0 bit 2 low), release still pressed (0x1d95 bit 1; bit 2 with soft release, 0x1d99 bit 6)
  and the message "let go" still to come (0x1d96 bit 0). Then the state is not sent now, ho_wait = 1. A reading that fails counts as not pressed: the stock way.
- ho_go = handler of the shooting task's message 0x2775 (stock: does nothing). The controller's messages 90 00 (let go) and 90 01 (pressed again) both post it:
  if ho_wait, the state is sent now. So even a lost "let go" costs nothing: the next touch of the release frees the camera.
- any other state (shutting down, card full, next exposure) forgets ho_wait: it unlocks or blocks by itself.
Only commands which the stock program uses are sent, in the task that sends them anyway. Shutter, winding and sensor are not touched.

What the simulator cannot show is the real button; its controller follows the program above (emu/m9hle.c, live command h).

    python3 tools/oneshot139.py mods/m9-plus/mod-menu138.json mods/m9-plus/mod-menu139.json        test: tools/oneshot139test.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autoshot122 as au
import cfix111 as c1
import sw96
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put
from swprof118 import OFF
from xpanel117 import Asm

BASE = 0x20000
MARK = '第 139 步'
STEP_NAME = MARK + '：C 档用个人设定时，按一下只拍一张（C 档 = 关闭 仍是原厂连拍）'
SEND, SITE = 0x3eba4, 0x3d9fa                              # body_cmd13_set_state(R0 body, R1 state, R2 data, [SP + 0xc] length), its call for the shooting state
MSG, MSG_NOP = 0x101cfc, 0x35a88                           # the shooting task's message table: id 0x2775, handler (returns 0)
PRESSED, SOFT = 0x1d95, 0x1d99                             # controller memory: bit 1 release, bit 2 the step before it; + 1 bit 0 "let go" still to be told; bit 6 soft release


def ho_state(a, G):
    a.label('ho_state'); a.li('P1', G['ho_wait']); a.li('R3', 0); a.st32('P1', 0, 'R3'); a.cmp('R1', '==', 0); a.if_cc('s_out', neg=True)
    a.push(7); a.link(0x10); a.mov('R7', 'R0')
    a.call(G['ho_row']); a.cmp('R0', '==', 0); a.if_cc('s_go'); a.call(G['ho_btn']); a.cmp('R0', '==', 0); a.if_cc('s_go')
    a.li('P1', G['ho_wait']); a.li('R0', 1); a.st32('P1', 0, 'R0'); a.li('R0', 0); a.unlink(); a.pop(7); a.rts()
    a.label('s_go'); a.mov('R0', 'R7'); a.unlink(); a.pop(7); a.li('R1', 0); a.li('R2', 0)
    a.label('s_out'); a.jump_l(SEND)


def ho_row(a, G):                                          # -> R0 1: C 档 has a set of its own and bracketing is off
    a.label('ho_row'); a.link(0xc); a.li('R0', 0); a.call(G['cs_sel']); a.cmp('R0', '==', OFF); a.if_cc('w_no')
    a.li('P0', au.SETPTR); a.ld32('R2', 'P0', 0); a.cmp('R2', '==', 0); a.if_cc('w_no'); a.mov('P0', 'R2'); a.ld32('R0', 'P0', au.PROFILE); a.li('R1', au.PSIZE); a.mul('R0', 'R1'); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1')
    a.ld32('R1', 'P0', au.BRACKET); a.li('R0', 1); a.cmp('R1', '==', 0); a.if_cc('w_r')
    a.label('w_no'); a.li('R0', 0)
    a.label('w_r'); a.unlink(); a.rts()


def ho_btn(a, G):                                          # -> R0 1: main switch at C, release still pressed, its "let go" still to come. An error of au_rd (-1) means no
    a.label('ho_btn'); a.link(0xc); a.li('R0', au.SW); a.li('R1', 1); a.call(G['au_rd']); a.btst('R0', 2); a.if_cc('b_no')
    a.li('R0', PRESSED); a.li('R1', 2); a.call(G['au_rd']); a.cmp('R0', '<', 0); a.if_cc('b_no')
    a.btst('R0', 8); a.if_cc('b_no', neg=True); a.btst('R0', 1); a.if_cc('b_yes'); a.btst('R0', 2); a.if_cc('b_no', neg=True)
    a.li('R0', SOFT); a.li('R1', 1); a.call(G['au_rd']); a.cmp('R0', '<', 0); a.if_cc('b_no'); a.btst('R0', 6); a.if_cc('b_no', neg=True)
    a.label('b_yes'); a.li('R0', 1); a.jump_s('b_r')
    a.label('b_no'); a.li('R0', 0)
    a.label('b_r'); a.unlink(); a.rts()


def ho_go(a, G):
    a.label('ho_go'); a.link(0x10); a.li('P0', G['ho_wait']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('g_r')
    a.li('R1', 0); a.st32('P0', 0, 'R1'); a.li('R2', 0); a.st32('SP', 0xc, 'R1'); a.li('R0', sw96.BODY); a.call(SEND)
    a.label('g_r'); a.li('R0', 0); a.unlink(); a.rts()


def ho_wait(a, G): a.label('ho_wait'); a.data(bytes(4))


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert '第 138 步' in m['name'] and MARK not in m['name']; img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    assert at(img, SITE, 4) == at(stock, SITE, 4) and call_target(img, SITE) == SEND and at(img, SITE - 4, 4) == at(stock, SITE - 4, 4)
    assert at(img, MSG, 8) == at(stock, MSG, 8) == struct.pack('<2I', 0x2775, MSG_NOP)
    P = {f.__name__: f for f in (ho_state, ho_row, ho_btn, ho_go, ho_wait)}; G = dict.fromkeys(P, 0x100000); G['cs_sel'] = c1.note_addr(m, 118, 'cs_sel')[0]; G['au_rd'] = c1.note_addr(m, 122, 'au_rd')[0]
    room = [list(r) for r in free(base_mod, 8)]; code = lambda n, lo: (lambda a: (P[n](a, G), a)[1])(Asm(lo)); size = {n: len(code(n, 0x100000).assemble()) for n in P}
    for n in P: r = min((r for r in room if r[1] - r[0] - -r[0] % 4 >= size[n]), key=lambda r: r[1] - r[0]); G[n] = r[0] + -r[0] % 4; r[0] = G[n] + size[n] + -size[n] % 4
    for n in P:
        a = code(n, G[n]); b = a.assemble(); a.verify(); x = G[n]; assert len(b) == size[n] and at(img, x, size[n]) == at(stock, x, size[n])
        m['patches'].append(dict(file='BF547', addr=hex(x), orig=at(stock, x, size[n]).hex(), new=b.hex(), note=f'{MARK}：{n}（{size[n]} 字节，没人调用的原厂代码，tools/freespace.py）'))
    call = lambda t: (lambda a: (a.call(t), a.assemble())[1])(Asm(SITE))
    m['patches'].append(dict(file='BF547', addr=hex(SITE), orig=call(SEND).hex(), new=call(G['ho_state']).hex(), note=f'{MARK}：告诉快门控制器「可以拍下一张」之前先经过 ho_state（手指还按着就等松手）'))
    m['patches'].append(dict(file='BF547', addr=hex(MSG + 4), orig=struct.pack('<I', MSG_NOP).hex(), new=struct.pack('<I', G['ho_go']).hex(), note=f'{MARK}：拍照任务的消息 0x2775（松开 / 按下快门，原厂什么也不做）→ ho_go'))
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod, {n: (hex(G[n]), size[n]) for n in P})


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
