#!/usr/bin/env python3
"""Step 96 (the owner, 2026-12-21): the C profile follows the main switch at once, not after the first shot.
「原厂一拨到 c 档就知道要连拍了 我们也要实现这个」「半按快门是无奈的兜底 我想要的就是拨过去立马切换」
「黑屏不要问 黑屏靠半按快门的时候问」.

WRONG, corrected in step 111 (tools/cfix111.py): bit 0 low = self-timer and bit 2 low = C, not the other way round (helper
0xca46a returns 1 S, 2 self-timer, 3 C for bits 1, 0, 2). Builds 96-110 therefore used the C profile at the self-timer
position and never at C.

What the top-cover controller (BODY, M16C) does (work/body/body.lst + Ghidra on the read-only copy, 2026-12-21):
- The main switch S / C / self-timer is three lines of the controller's port P0 (SFR 0x3e0): bit 1 low = S, bit 0 low = C,
  bit 2 low = self-timer (helper 0xca46a: 1 / 2 / 3, 4 = none). Continuous shooting is the controller's own business
  (0xc79c9 / 0xc7bf3 re-fire while bit 0 is low); the controller sends nothing when the switch moves, and the camera never
  learns S vs C: status message 91 byte 0x13 = 0xca484() | 0xca46a() << 4 and the camera's 0x3e784 maps the high nibble
  1 and 2 to the same 1 (+0x4540). The LOW nibble, which step 89 used (+0x453c, "3 = C"), is the shutter speed dial's
  kind (0x3d2e from the dial table 0xc0176: A / speed / B): steps 89-95 switched to the C profile when a shot was taken
  with the dial at B. That hook is removed here.
- Command 32 (handler 0xca2c6) = read controller memory: [32, addr lo16, addr hi16, n] -> [32, 0, n bytes]; no side
  effects (unlike command 33, whose handler also clears the controller's idle counter 0x1dce). The camera reads port P0:
  [32 e0 03 00 00 01] -> [32 00 P0].

What the camera does now:
- sw_read (main thread): body_transact 0x3e194 on the body object 0x250a00 (the stock path; the SPI device locks the bus,
  0x6dca0), decodes P0 like 0xca46a: 1 S, 2 self-timer, 3 C, -1 unknown (any error, wrong length or status).
- sw_poll: not while the camera is busy (B[uiroot + 0x3270d]); value known and different from the last one -> step 89's
  cs_last = value, cs_apply(value) (cs_want: 3 = C). So 89's C profile logic is unchanged, only its input.
- When: screen dark (UI mode 0) -> only at a half press (key 'e' pressed, main thread message 0x4e24, before the stock
  handler). Screen lit (mode 1 MENU, 2 SET, 5 INFO, 6 ISO grid, 7; not 3 playback) -> every 0.5 s: after every key
  message, if lit and our one-shot timer is not running, start it (50 ticks, message 0x4e20 event SW_EVT); when it fires:
  if still lit, read and start it again; dark -> it stops.
- 固件 page (MENU 固件, popup id 0x10f2): bottom line "SW C  P0 FE  n12 e0" = last reading, raw port byte, good reads,
  failed reads, for the camera check of the S / C / self-timer lines; repainted when the byte changes. To be removed after
  the camera check.
Hooks (each goes on to the previous one): 0x3f5a6 back to the stock CALL 0x3e7bc; main thread message 0x4e24 word
0x101fbc (0x40804) -> sw_key; 0x4e20 word 0x101f7c (step 92's pn_evt) -> sw_evt; popup draw slot 0xfd050 -> sw_pop.
New code and data in free dead code (tools/freespace.py).

    python3 tools/sw96.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from infocells import call_target
from infopatch import rgb
from menupatch import UIROOT
from pixopts import ROOT, built_image, put
from freespace import free

BASE = 0x20000
STEP_NAME = '第 96 步：C 档跟着主开关马上切换（亮屏每 0.5 秒、黑屏半按时向快门控制器读开关）'
DEC_SITE, DECODE = 0x3f5a6, 0x3e7bc
KEY_WORD, KEY_STOCK = 0x101fbc, 0x40804
EVT_WORD, EVT_MSG = 0x101f7c, 0x4e20
POP_SLOT, ID_AB = 0xfd050, 0x10f2
BODY, TRANSACT = 0x250a00, 0x3e194
TIMER_INIT, TIMER_START, TIMER_STOP = 0x81808, 0x81a6c, 0x81a9c
ISO_TIMER, BUSY = 0x32618, 0x3270d               # uiroot + : the ISO key's timer (its thread +0x3c); busy byte
SW_EVT, TICKS = 0x7c45, 50                       # 89 uses 0x7c43, 92 0x7c44; 50 ticks = 0.5 s
CANVAS, DRAW_TEXT, SPRINTF = 0x25676c, 0x8928c, 0xc5a60
CS = {'cs_last': 0x38e04, 'cs_apply': 0xa46ac}  # step 89 (checked in build())


def chunks(G, X):
    def data(a):
        for v in ('sw_tini', 'sw_armf', 'sw_n', 'sw_e', 'sw_pobj'):
            a.label(v); a.data(struct.pack('<I', 0))
        a.label('sw_raw'); a.data(struct.pack('<i', -1))
        a.label('sw_names'); a.data(b'?\0?\0S\0T\0C\0')
        a.label('sw_fmt'); a.data(b'SW %s  P0 %02X  n%d e%d\0')
        a.align(4); a.label('sw_rect'); a.data(struct.pack('<4i', 16, 217, 304, 240))
        a.align(4); a.label('sw_tobj'); a.data(bytes(0x50))

    def read(a):                                 # -> R0 = port P0 byte, or -1
        a.push(7, 5); a.link(0x120)
        a.li('R0', 0x0003e032); a.st32('FP', -8, 'R0'); a.li('R0', 0x0100); a.st32('FP', -4, 'R0')   # 32 e0 03 00 | 00 01
        a.li('R0', 0); a.st32('FP', -0xc, 'R0')
        a.mov('R0', 'FP'); a.li('R1', -0x10c); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0'); a.st32('SP', 0xc, 'R0')
        a.mov('R0', 'FP'); a.add7('R0', -0xc); a.st32('SP', 0x10, 'R0')
        a.mov('R1', 'FP'); a.add7('R1', -8); a.li('R2', 6); a.li('R0', BODY); a.call(TRANSACT)
        a.li('R7', -1)
        a.cmp('R0', '<', 0); a.if_cc('r_bad')
        a.ld32('R0', 'FP', -0xc); a.cmp('R0', '==', 3); a.if_cc('r_bad', neg=True)
        a.ldb('R0', 'P5', 0); a.li('R1', 0x32); a.cmp('R0', '==', 'R1'); a.if_cc('r_bad', neg=True)
        a.ldb('R0', 'P5', 1); a.cmp('R0', '==', 0); a.if_cc('r_bad', neg=True)
        a.ldb('R7', 'P5', 2)
        a.li('P0', G['sw_raw']); a.st32('P0', 0, 'R7')
        a.li('P0', G['sw_n']); a.jump_s('r_cnt')
        a.label('r_bad'); a.li('P0', G['sw_e'])
        a.label('r_cnt'); a.ld32('R1', 'P0', 0); a.add7('R1', 1); a.st32('P0', 0, 'R1')
        a.mov('R0', 'R7'); a.unlink(); a.pop(7, 5); a.rts()

    def dec(a):                                  # R0 port P0 byte or -1 -> R0 1 S / 2 self-timer / 3 C / -1 (as 0xca46a)
        a.cmp('R0', '<', 0); a.if_cc('d_no')
        a.mov('R1', 'R0')
        a.li('R0', 1); a.btst('R1', 1); a.if_cc('d_r', neg=True)           # bit 1 low: S
        a.li('R0', 2); a.btst('R1', 2); a.if_cc('d_r', neg=True)           # bit 2 low: self-timer
        a.li('R0', 3); a.btst('R1', 0); a.if_cc('d_r', neg=True)           # bit 0 low: C
        a.label('d_no'); a.li('R0', -1)
        a.label('d_r'); a.rts()

    def mode(a):                                 # -> R0 1 = screen lit (mode not 0 / 3), R1 uiroot
        a.li('P0', UIROOT); a.ld32('R1', 'P0', 0); a.li('R0', 0); a.cmp('R1', '==', 0); a.if_cc('mo_r')
        a.mov('P0', 'R1'); a.ld32('R2', 'P0', 0x14)
        a.cmp('R2', '==', 0); a.if_cc('mo_r')
        a.cmp('R2', '==', 3); a.if_cc('mo_r')
        a.li('R0', 1)
        a.label('mo_r'); a.rts()

    def poll(a):                                 # main thread: read the switch, switch the profile when it moved
        a.push(6, 5); a.link(0xc)
        a.li('P0', UIROOT); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_far('p_r')
        a.li('R1', BUSY); a.add('R0', 'R0', 'R1'); a.mov('P0', 'R0'); a.ldb('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_far('p_r', neg=True)
        a.li('P5', G['sw_raw']); a.ld32('R6', 'P5', 0)
        a.call(G['sw_read']); a.call(G['sw_dec']); a.mov('R7', 'R0')
        a.ld32('R0', 'P5', 0); a.cmp('R0', '==', 'R6'); a.if_cc('p_same')
        a.call(G['sw_mode']); a.cmp('R0', '==', 0); a.if_cc('p_same')
        a.li('P0', G['sw_pobj']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('p_same')     # 固件 page drawn once
        a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x34); a.li('R1', 1); a.call_p('P2')   # invalidate it
        a.li('P2', UIROOT); a.ld32('R0', 'P2', 0); a.mov('P2', 'R0'); a.ld32('P2', 'P2', 0); a.ld32('P2', 'P2', 0x18); a.call_p('P2')  # repaint
        a.label('p_same')
        a.cmp('R7', '==', -1); a.if_cc('p_r')
        a.li('P0', CS['cs_last']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 'R7'); a.if_cc('p_r')
        a.st32('P0', 0, 'R7'); a.mov('R0', 'R7'); a.call(CS['cs_apply'])
        a.label('p_r'); a.li('R0', 0); a.unlink(); a.pop(6, 5); a.rts()

    def arm(a):                                  # main thread: start the 0.5 s one-shot timer unless it runs
        a.link(0x1c)
        a.li('P0', G['sw_armf']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_far('am_r', neg=True)
        a.li('R0', 1); a.st32('P0', 0, 'R0')
        a.li('P0', G['sw_tini']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('am_go', neg=True)
        a.li('R0', 1); a.st32('P0', 0, 'R0')
        a.li('P2', UIROOT); a.ld32('R1', 'P2', 0); a.li('R2', ISO_TIMER + 0x3c); a.add('R1', 'R1', 'R2'); a.mov('P2', 'R1')
        a.ld32('R1', 'P2', 0); a.li('R0', G['sw_tobj']); a.call(TIMER_INIT)
        a.label('am_go')
        a.li('R0', 1); a.st32('SP', 0xc, 'R0')
        a.li('R0', SW_EVT); a.st32('SP', 0x10, 'R0')
        a.li('R0', 0); a.st32('SP', 0x14, 'R0'); a.st32('SP', 0x18, 'R0')
        a.li('R0', G['sw_tobj']); a.li('R1', EVT_MSG); a.li('R2', TICKS); a.call(TIMER_START)
        a.label('am_r'); a.unlink(); a.rts()

    def key(a):                                  # main thread message 0x4e24: R0 object, R1 message
        a.push(6); a.link(0xc); a.mov('R7', 'R0'); a.mov('R6', 'R1')
        a.mov('P0', 'R1'); a.ldb('R0', 'P0', 8); a.li('R1', ord('e')); a.cmp('R0', '==', 'R1'); a.if_cc('k_go', neg=True)
        a.ld32('R0', 'P0', 0xc); a.cmp('R0', '==', 0); a.if_cc('k_go')
        a.call(G['sw_poll'])                                               # half press: also with the screen dark
        a.label('k_go')
        a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.call(X['prev_key']); a.mov('R7', 'R0')
        a.call(G['sw_mode']); a.cmp('R0', '==', 0); a.if_cc('k_r')
        a.call(G['sw_arm'])
        a.label('k_r'); a.mov('R0', 'R7'); a.unlink(); a.pop(6); a.rts()

    def evt(a):                                  # main thread message 0x4e20: our timer -> read again while lit
        a.mov('P0', 'R1'); a.ld32('R2', 'P0', 8); a.li('R3', SW_EVT); a.cmp('R2', '==', 'R3'); a.if_far(X['prev_evt'], neg=True)
        a.link(0xc)
        a.li('P0', G['sw_armf']); a.li('R0', 0); a.st32('P0', 0, 'R0')
        a.call(G['sw_mode']); a.cmp('R0', '==', 0); a.if_cc('e_r')
        a.call(G['sw_poll']); a.call(G['sw_arm'])
        a.label('e_r'); a.li('R0', 0); a.unlink(); a.rts()

    def pop(a):                                  # popup draw: the stock / earlier one, then on the 固件 page the reading line
        a.push(7, 5); a.link(0xc); a.mov('P5', 'R0')
        a.call(X['prev_pop']); a.mov('R7', 'R0')
        a.ld32('R1', 'P5', 0x58); a.li('R2', ID_AB); a.cmp('R1', '==', 'R2'); a.if_cc('o_r', neg=True)
        a.li('P0', G['sw_pobj']); a.st32('P0', 0, 'P5')
        a.call(G['sw_line'])
        a.label('o_r'); a.mov('R0', 'R7'); a.unlink(); a.pop(7, 5); a.rts()

    def line(a):                                 # "SW C  P0 FE  n12 e0", bottom of the 固件 page
        a.link(0x70)
        a.li('P0', G['sw_raw']); a.ld32('R0', 'P0', 0); a.li('R1', 0xff); a.and_('R0', 'R0', 'R1'); a.st32('SP', 0xc, 'R0')
        a.li('P0', G['sw_n']); a.ld32('R0', 'P0', 0); a.st32('SP', 0x10, 'R0')
        a.li('P0', G['sw_e']); a.ld32('R0', 'P0', 0); a.st32('SP', 0x14, 'R0')
        a.li('P0', CS['cs_last']); a.ld32('R0', 'P0', 0); a.add7('R0', 1); a.cmp('R0', '<=u', 4); a.if_cc('l_ok')
        a.li('R0', 0)
        a.label('l_ok'); a.shl('R0', 1); a.li('R2', G['sw_names']); a.add('R2', 'R2', 'R0')
        a.mov('R0', 'FP'); a.add7('R0', -0x40); a.li('R1', G['sw_fmt']); a.call(SPRINTF)
        a.li('R0', 2); a.st32('SP', 0xc, 'R0'); a.li('R0', rgb('#9b9b9b')); a.st32('SP', 0x10, 'R0')
        a.li('R0', 5); a.st32('SP', 0x14, 'R0')
        a.li('P0', CANVAS); a.ld32('R0', 'P0', 0); a.mov('R1', 'FP'); a.add7('R1', -0x40)
        a.li('R2', G['sw_rect']); a.call(DRAW_TEXT)
        a.unlink(); a.rts()

    return [('sw_data', data), ('sw_read', read), ('sw_dec', dec), ('sw_mode', mode), ('sw_poll', poll), ('sw_arm', arm), ('sw_key', key),
            ('sw_evt', evt), ('sw_pop', pop), ('sw_line', line)]


DATA_LABELS = ('sw_tini', 'sw_armf', 'sw_n', 'sw_e', 'sw_pobj', 'sw_raw', 'sw_names', 'sw_fmt', 'sw_rect', 'sw_tobj')


def place(X, regions):
    G = {k: 0x100000 for k in DATA_LABELS + ('sw_data', 'sw_read', 'sw_dec', 'sw_mode', 'sw_poll', 'sw_arm', 'sw_key', 'sw_evt', 'sw_pop', 'sw_line')}
    out = []
    for _ in range(2):
        free_ = [list(r) for r in regions]; out = []; newG = {}
        sized = []
        for name, emit in chunks(G, X):
            probe = Asm(0x100000); emit(probe); sized.append((len(probe.assemble()), name, emit))
        for n, name, emit in sorted(sized, key=lambda t: -t[0]):          # biggest first, into the tightest fit
            for r in sorted(free_, key=lambda r: r[1] - r[0]):
                lo = r[0] + (-r[0]) % 4
                if lo + n <= r[1]:
                    a = Asm(lo); emit(a); code = a.assemble(); a.verify(); assert len(code) == n, name
                    out.append((lo, code, name)); r[0] = lo + n; newG[name] = lo
                    if name == 'sw_data':
                        newG.update({k: a.addr(k) for k in DATA_LABELS})
                    break
            else:
                raise SystemExit(f'no room for {name} ({n} bytes)')
        G = newG
    return out, G


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    notes = {int(p['addr'], 16): p.get('note', '') for p in m['patches'] if p['file'] == 'BF547'}
    assert 'cs_apply' in notes[CS['cs_apply']] and 'data' in notes[CS['cs_last']]
    assert at(img, CS['cs_last'], 4) == b'\xff\xff\xff\xff'
    assert call_target(img, DEC_SITE) != DECODE and call_target(stock, DEC_SITE) == DECODE
    assert word(KEY_WORD) == KEY_STOCK
    X = {'prev_key': word(KEY_WORD), 'prev_evt': word(EVT_WORD), 'prev_pop': word(POP_SLOT)}
    print('chain:', {k: hex(v) for k, v in X.items()})
    out, G = place(X, free(base_mod, 32))
    total = 0
    for lo, code, name in out:
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 96 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/freespace.py）'})
        total += len(code)
    print('placed', total, 'bytes:', ', '.join(f'{n}@{lo:#x}' for lo, _, n in out))
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']

    def change(addr, nb, note):
        old = at(img, addr, len(nb))
        if any(p <= addr < q for p, q in spans):
            put(m, addr, old, nb, '第 96 步：' + note)
        else:
            assert old == at(stock, addr, len(nb)), hex(addr)
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 96 步：' + note})

    change(DEC_SITE, at(stock, DEC_SITE, 4), '91 号状态恢复原厂解码（那个值是速度盘档位，不是开关）')
    for addr, new, note in ((KEY_WORD, G['sw_key'], '主线程消息 0x4e24（按键）先经过 sw_key：半按读开关，亮屏起 0.5 秒计时'),
                            (EVT_WORD, G['sw_evt'], '主线程消息 0x4e20 先经过 sw_evt（0.5 秒到：亮屏时再读开关）'),
                            (POP_SLOT, G['sw_pop'], '弹窗绘制先经过 sw_pop（固件页底行显示开关读数，上机核对用）')):
        change(addr, struct.pack('<I', new), note)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    G = build(sys.argv[1], sys.argv[2])
    print({k: hex(v) for k, v in G.items()})
