#!/usr/bin/env python3
"""Step 141 (the owner, 2026-12-27): 「delete 页左右选了后重新打开没有记住上次的位置」.

The DELETE panel opens with the function it was left on. Since step 129 every opening put it back to the first one.
- opening (dark screen and INFO page) no longer sets the position (q_keys)
- it is kept over power-off, the camera's own after two minutes too: bits 13 - 15 of the panel's settings word (0xf904), which is written at every power-off
  anyway, so there is no further write. ps_add puts it in when the settings are written, ps_load takes it out when they are read. Older builds leave these bits out;
  their records have 0 there = the first function
- other functions chosen on the page: the panel stays on its function if that is still in, else it goes to the first one (ps_bld)

    python3 tools/recall141.py mods/m9-plus/mod-menu140.json mods/m9-plus/mod-menu141.json        test: tools/recall141test.py
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import panelpick132 as pk
import quick100 as q
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put
from swprof118 import Asm

BASE = 0x20000
MARK = '第 141 步'
STEP_NAME = MARK + '：DELETE 面板重新打开时停在上次的功能，关机再开也记得'
SHIFT, BITS = 13, 7                                         # the position in the settings word


def ps_bld(a, G):                                           # round pk_bld (step 132, which goes to the first one): the present function stays the present one, if it is still in
    a.label('ps_bld')
    a.link(0x10); a.li('P0', q.PN_POS); a.ld32('R0', 'P0', 0); a.li('P2', q.PN_RING); a.mov('P1', 'R0'); a.add('P1', 'P1', 'P2'); a.ldb('R0', 'P1', 0); a.st32('FP', -4, 'R0')
    a.call(G['pk_bld']); a.ld32('R3', 'FP', -4); a.unlink(); a.li('P0', G['qk_n']); a.ld32('R2', 'P0', 0); a.li('P2', q.PN_RING); a.li('R1', 0)
    a.label('w_l'); a.ldb('R0', 'P2', 0); a.cmp('R0', '==', 'R3'); a.if_cc('w_y'); a.add7('P2', 1); a.add7('R1', 1); a.cmp('R1', '<u', 'R2'); a.if_cc('w_l'); a.rts()
    a.label('w_y'); a.li('P0', q.PN_POS); a.st32('P0', 0, 'R1'); a.rts()


def ps_load(a, G):                                          # end of pk_load (P1 the stored word, a build from 129 on, or an older one: 0 there): the ring, then the position
    a.label('ps_load')
    a.link(0x10); a.st32('FP', -4, 'P1'); a.call(G['qk_build']); a.ld32('R0', 'FP', -4); a.unlink()
    a.lsr('R0', SHIFT); a.li('R1', BITS); a.and_('R0', 'R0', 'R1'); a.li('P0', G['qk_n']); a.ld32('R1', 'P0', 0); a.cmp('R0', '<u', 'R1'); a.if_cc('l_r', neg=True)
    a.li('P0', q.PN_POS); a.st32('P0', 0, 'R0')
    a.label('l_r'); a.rts()


def ps_add(a, G):                                           # in qk_ser: R1 the settings word -> its lower three bytes with the position (leaf; R0, R2, P0)
    a.label('ps_add')
    a.li('R2', 0xffffff & ~(BITS << SHIFT)); a.and_('R1', 'R1', 'R2'); a.li('P0', q.PN_POS); a.ld32('R0', 'P0', 0); a.shl('R0', SHIFT); a.or_('R1', 'R1', 'R0'); a.rts()


NEW = (ps_bld, ps_load, ps_add)


def enc(f): a = Asm(BASE); f(a); return bytes(a.assemble())


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); assert '第 140 步' in m['name'] and MARK not in m['name']; img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k]); N = lambda s, n: c1.note_addr(m, s, n); size = lambda p: len(p['new']) // 2
    qd = N(100, 'q_data')[0]; G = dict(qk_cfg=qd, qk_n=qd + 4, qk_ord=qd + 12, qk_build=qd + 24); old = N(132, 'pk_bld')[0]; load, lp = N(132, 'pk_load'); ser, sp = N(100, 'q_rec'); keys, kp = N(100, 'q_keys')
    assert struct.unpack_from('<I', img, qd - BASE)[0] == pk.DEF and at(img, qd + 12, 12) == bytes(q.ORDER) and call_target(img, G['qk_build']) == old
    users = [x for x in range(BASE, BASE + len(img) - 4, 2) if img[x + 1 - BASE] in (0xe2, 0xe3) and call_target(img, x) == old]; assert users == [G['qk_build']] and img.find(struct.pack('<I', old)) < 0, users
    G['pk_bld'] = old; now = img; room = [[r[0] + -r[0] % 4, r[1]] for r in free(base_mod, 8)]

    def asm(lo, f): a = Asm(lo); f(a, G); b = bytes(a.assemble()); a.verify(); return b + bytes(max(24 - len(b), -len(b) % 4))
    for f in NEW:                                           # the longest one first
        n = f.__name__; k = len(asm(0x100000, f)); r = min((r for r in room if r[1] - r[0] >= k), key=lambda r: r[1] - r[0], default=None); assert r, (n, k, sorted(r[1] - r[0] for r in room)[-6:])
        lo = r[0]; r[0] += k; c = asm(lo, f); assert len(c) == k and at(stock, lo, k) == at(now, lo, k); G[n] = lo; print(f'{n}@{lo:#x}+{k}')
        m['patches'].append(dict(file='BF547', addr=hex(lo), orig=at(stock, lo, k).hex(), new=c.hex(), note=f'{MARK}：{n}（{k} 字节，没人调用的原厂代码，tools/freespace.py）'))

    def one(lo, p, old, new, note):                         # the only place of these instructions inside a piece
        o, k = enc(old), size(p); b = at(now, lo, k); assert b.count(o) == 1, (note, b.count(o)); x = lo + b.index(o); a = Asm(x); new(a); c = bytes(a.assemble()); put(m, x, o, c + bytes(len(o) - len(c)), f'{MARK}：{note}')
    a = Asm(G['qk_build']); a.jump_l(G['ps_bld']); put(m, G['qk_build'], at(now, G['qk_build'], 4), bytes(a.assemble()), MARK + '：→ ps_bld（再到 pk_bld）')
    x = next(x for x in range(load, load + size(lp), 2) if now[x + 1 - BASE] == 0xe2 and call_target(now, x) == G['qk_build']); a = Asm(x); a.jump_l(G['ps_load']); put(m, x, at(now, x, 4), bytes(a.assemble()), MARK + '：读设置时也取回面板上次的位置')
    one(ser, sp, lambda a: (a.li('R2', 0xffffff), a.and_('R1', 'R1', 'R2')), lambda a: a.call(G['ps_add']), '关机存设置时带上面板的位置（同一个字的第 13–15 位）')
    for r, w in (('R0', '黑屏上'), ('R2', 'INFO 页上')): one(keys, kp, lambda a: (a.li('P0', q.PN_POS), a.li(r, 0), a.st32('P0', 0, r)), lambda a: a.nop(), f'{w}打开面板时不再回到第一个功能')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print(out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
