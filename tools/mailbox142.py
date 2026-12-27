#!/usr/bin/env python3
"""Step 142 (reports of 2026-12-27): the camera stopped while 个人设定 was changed in the DELETE panel or on the INFO page; the screen stayed on, switching off did
nothing, only taking the battery out helped.

Cause. Every thread has a mailbox of 64 messages, all of them share 512 message blocks (0x2aa8e4). Choosing a profile sends the camera thread 17 messages (0x271a, one
per setting, each passed on to the controller). The panel and the card choose one at every step of the wheel, faster than they are handled. Stock msg_post 0x80c38
throws a message away when the mailbox is full and never gives its block back. With the blocks gone, new messages are lost at random; the one that
lost message 0x190 (power off) leaves the camera on for good. The stock firmware has the same fault, but its SET list changes a profile once per several key presses.

- mq_post replaces msg_post: the same, but a message that finds the mailbox full gives its block back (only blocks of the pool)
- the messages of the timers (0x81914) were put in by a copy of the same code, with the same fault: they go through mq_post now (they come from an alarm, with the
  scheduler locked already; msg_alloc nests the same lock there)
- mq_apply before ic_apply (INFO cards and DELETE panel): no new value while the camera thread still has WAIT messages or more; the picture shows the value in use
- mq_cs before cs_apply (C 档 / 自拍档): the same, the switch is looked at again by the next question. Never refused when the camera switches off (value 0)

    python3 tools/mailbox142.py mods/m9-plus/mod-menu141.json mods/m9-plus/mod-menu142.json        test: tools/mailbox142test.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
from freespace import free
from pixopts import ROOT, built_image, put
from swprof118 import Asm

BASE = 0x20000
MARK = '第 142 步'
STEP_NAME = MARK + '：快速切换个人设定不再死机（消息信箱满时归还消息块，相机忙不过来时先不切）'
POST, LOCK, UNLOCK, FREE, SIGNAL = 0x80c38, 0xbff48, 0xc0118, 0x82574, 0xbfad8
POOL, BLOCKS, NBLOCK, BLOCK = 0x2aa8e4, 0x2aa8e4 + 0x808, 0x1ff, 20
CAMERA, BOX, RD, WR, FLAG = 0xe2fd4, 0xb4, 0x100, 0x104, 0x1e0          # [CAMERA] = camera thread; mailbox in a thread object, its two counters, its event flag
APPLY = 0xcf41c                                             # ic_apply (R0 option, R1 value)
TIMER, TIMER_END = 0x8194e, 0x81996                          # in timer_msg_on_expire: P5 timer ([+0x3c] thread), P4 message, frame LINK 0xc, (P5:4) saved
WAIT = 24                                                   # 24 + 17 of a profile leave 22 of 63 for keys, shots and the power switch


def mq_post(a, G):                                          # R0 thread, R1 message
    a.label('mq_post')
    a.push(6); a.link(0xc); a.mov('R7', 'R0'); a.mov('R6', 'R1'); a.call(LOCK)
    a.li('R0', BOX); a.add('R0', 'R7', 'R0'); a.mov('P0', 'R0'); a.ld32('R0', 'P0', WR); a.ld32('R1', 'P0', RD); a.mov('P1', 'R0'); a.add7('R0', 1); a.li('R2', 0x3f); a.and_('R0', 'R0', 'R2')
    a.cmp('R0', '==', 'R1'); a.if_cc('p_full')
    a.st32('P0', WR, 'R0'); a.mov('R0', 'P1'); a.shl('R0', 2); a.mov('P1', 'R0'); a.add('P0', 'P0', 'P1'); a.st32('P0', 0, 'R6')
    a.label('p_sig'); a.li('R0', FLAG); a.add('R0', 'R7', 'R0'); a.li('R1', 1); a.call(SIGNAL); a.unlink(); a.pop(6); a.jump_l(UNLOCK)
    a.label('p_full'); a.li('R0', BLOCKS); a.sub('R0', 'R6', 'R0'); a.li('R1', NBLOCK * BLOCK); a.cmp('R0', '<u', 'R1'); a.if_cc('p_sig', neg=True)
    a.li('R0', POOL); a.mov('R1', 'R6'); a.call(FREE); a.jump_s('p_sig')


def mq_busy(a, G):                                          # -> CC: the camera thread has WAIT messages or more. Leaf; keeps R0, R1
    a.label('mq_busy')
    a.li('P0', CAMERA); a.ld32('R2', 'P0', 0); a.li('R3', BOX); a.add('R2', 'R2', 'R3'); a.mov('P0', 'R2'); a.ld32('R2', 'P0', WR); a.ld32('R3', 'P0', RD); a.sub('R2', 'R2', 'R3')
    a.li('R3', 0x3f); a.and_('R2', 'R2', 'R3'); a.li('R3', WAIT); a.cmp('R3', '<=u', 'R2'); a.rts()


def mq_apply(a, G):
    a.label('mq_apply')
    a.link(0x10); a.call(G['mq_busy']); a.if_cc('y_no'); a.jump_l(APPLY + 4)
    a.label('y_no'); a.li('R0', 0); a.unlink(); a.rts()


def mq_cs(a, G):                                            # R0 switch value
    a.label('mq_cs')
    a.cmp('R0', '==', 0); a.if_cc('c_go'); a.link(0xc); a.call(G['mq_busy']); a.unlink(); a.if_cc('c_no')
    a.label('c_go'); a.push(6, 3); a.link(0x10); a.jump_l(G['cs_apply'] + 6)
    a.label('c_no'); a.li('R0', -1); a.li('P0', G['cs_last']); a.st32('P0', 0, 'R0'); a.li('R0', 0); a.rts()


NEW = (mq_post, mq_cs, mq_busy, mq_apply)


def enc(f, x=BASE): a = Asm(x); f(a); return bytes(a.assemble())


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert '第 141 步' in m['name'] and MARK not in m['name']; img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    G = dict(cs_apply=c1.note_addr(m, 118, 'cs_apply')[0], cs_last=c1.sw96.CS['cs_last'], mq_busy=0x100000)
    room = [[r[0] + -r[0] % 4, r[1]] for r in free(base_mod, 8)]

    def asm(lo, f): a = Asm(lo); f(a, G); b = bytes(a.assemble()); a.verify(); return b + bytes(max(24 - len(b), -len(b) % 4))
    place = {}
    for f in NEW:
        n = f.__name__; k = len(asm(0x100000, f)); r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0], default=None); assert r, (n, k)
        G[n] = r[0]; place[n] = (r[0], k); r[0] += k
    for f in NEW:
        n = f.__name__; lo, k = place[n]; c = asm(lo, f); assert len(c) == k and at(stock, lo, k) == at(img, lo, k); print(f'{n}@{lo:#x}+{k}')
        m['patches'].append(dict(file='BF547', addr=hex(lo), orig=at(stock, lo, k).hex(), new=c.hex(), note=f'{MARK}：{n}（{k} 字节，没人调用的原厂代码，tools/freespace.py）'))
    for x, head, to, note in ((POST, lambda a: (a.push(6), a.link(0xc)), 'mq_post', '发消息 → mq_post'), (APPLY, lambda a: a.link(0x10), 'mq_apply', 'INFO 卡片和 DELETE 面板改数值 → mq_apply'),
                              (G['cs_apply'], lambda a: (a.push(6, 3), a.link(0x10)), 'mq_cs', 'C 档 / 自拍档换设置 → mq_cs')):
        o = enc(head, x); assert at(img, x, len(o)) == o, (note, at(img, x, 8).hex(), o.hex())
        c = enc(lambda a: a.jump_l(G[to]), x) + o[4:]
        if at(stock, x, len(o)) == o and x == POST: m['patches'].append(dict(file='BF547', addr=hex(x), orig=o.hex(), new=c.hex(), note=f'{MARK}：{note}'))
        else: put(m, x, o, c, f'{MARK}：{note}')
    n = TIMER_END - TIMER; o = at(img, TIMER, n); assert o == at(stock, TIMER, n)
    c = enc(lambda a: (a.ld32('R0', 'P5', 0x3c), a.mov('R1', 'P4'), a.unlink(), a.pop(None, 4), a.jump_l(G['mq_post'])), TIMER)
    m['patches'].append(dict(file='BF547', addr=hex(TIMER), orig=o[:len(c)].hex(), new=c.hex(), note=f'{MARK}：定时消息也走 mq_post'))
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
