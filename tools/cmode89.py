#!/usr/bin/env python3
"""Step 89: main switch at C = the C profile (the owner, 2026-12-20: 「专门新增一个个人配置叫 c mode 本质就是把这个个人配置文件
映射到 c 档」). On top of step 88 (the INFO page shows the switch value).

Use:
- MENU, bottom row 「C 档」: 关闭 / 开启 / 保存当前设置. 保存当前设置 stores the current settings (the stock profile data of
  the active slot + the m9-plus settings word of pf_pack) as the C profile and turns it on. 关闭 keeps the saved profile but
  does not use it. With no saved profile the row stays 关闭.
- Main switch to C (status message 91 reports 3): the settings from before are kept aside, the C profile becomes the active
  settings. Back to S or the self-timer: the settings from before come back. Continuous shooting itself is unchanged (the
  top-cover controller does it). From 速写个人设定 (slot 1) nothing is switched.
- The C profile is not in the camera: the controller's settings store (0x000-0x8ff) has only 32 bytes left (step 32), so it
  is a file on the card, \\CMODE.BIN (184 bytes: magic 'CM89', on flag, m9-plus word, the 172-byte stock profile slot),
  read at every card mount, written when the row changes. No card / no file = no C profile.

How (BF547 1.216):
- Status message 91: 0x3f5a6 `CALL 0x3e7bc` (decodes the switch into body object 0x250a00 + 0x453c) -> cs_dec: the stock call,
  then if the value is known (not -1) and differs from the last one seen, UI event EVT (a = value) to the main thread
  (ui_post_event 0x5326c, as stock threads do). Runs in the controller receive thread; nothing else is done there.
- Main thread message table: the 0x4e20 (UI event) handler word 0x101f7c, stock 0x4096c -> cs_evt: EVT -> cs_apply(value),
  any other event -> the stock handler with the same registers.
- cs_apply (main thread), under the settings mutex 0x2970f0 (the stock recursive protocol, +0x14 owner, +0x18 count):
  enter: remember the active slot and pf_pack(); copy slot 0 aside; copy the C slot into slot 0; leave: copy slot 0 back.
  Then active = 0xff and settings_select_profile(obj, 0 / the remembered slot): the stock function re-applies every
  per-profile setting (its callbacks) because the slot changed, and stores the settings; then pf_unpack(C word / the
  remembered word) for the m9-plus settings; then UI event (6, 2, 0) like the MENU does after selecting a profile.
- Power off (message 0x190, table word 0x101fdc, stock 0x4058c) -> cs_off: if the C profile is active, leave it first, so
  the settings stored at shutdown are the S ones; then the stock handler.
- Card mount: 0x38a76 CALL (step 14's chain, ends in usb_notify_card_change) -> cs_mount: the chain, then read \\CMODE.BIN;
  when valid and the switch position is already known, the same UI event again (the switch may have been reported before
  the card was ready).
- MENU row 34 (item ID, options 关闭 / 开启 / 保存当前设置) with get / disp in front of the existing chains (0x42530 / 0x42854).
- Buffer: one malloc of 0x170 bytes (file image + slot 0 copy), on first use.

Free space: tools/deadcode.py runs that no step uses (listed in REGIONS).

    python3 tools/cmode89.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
REGIONS = [(0x38e04, 0x38eb8), (0xa46ac, 0xa475c), (0x9a33a, 0x9a3e8), (0x8a2ea, 0x8a398), (0x995dc, 0x99688),
           (0xa9452, 0xa94fc), (0xa939c, 0xa9444), (0x3ab3c, 0x3abe4), (0xd40d4, 0xd4178), (0xa8340, 0xa83e4)]
DEC_SITE, DECODE = 0x3f5a6, 0x3e7bc
EVT_WORD, EVT_STOCK = 0x101f7c, 0x4096c
OFF_WORD, OFF_STOCK = 0x101fdc, 0x4058c
MOUNT_SITE = 0x38a76
GET_SITE, DISP_SITE = 0x42530, 0x42854
SETPTR, ACTIVE, SLOT = 0xe2fc8, 0x488, 0xac
SELECT, MEMCPY, MALLOC, POST = 0x75280, 0xbf61c, 0xc5540, 0x5326c
SELF, LOCK, UNLOCK, MUTEX = 0xbf75c, 0xbfa3c, 0xbfa24, 0x2970f0
FOPEN, FREAD, FWRITE, FCLOSE = 0xa7c8c, 0xa81cc, 0xa96c8, 0xa7a0c
PF_PACK, PF_UNPACK = 0xcaf64, 0xcaffe
STR_OFF, STR_ON = 0xf45cc, 0xf38c8
TABLE, ROW = 0x2aec8, 34
ID, EVT, MAGIC = 0x10fd, 0x7c43, 0x39384d43
FILE, BUF, SNAP = 12 + SLOT, 0x170, 0xc0
LABEL, SAVE = 'C mode', 'Save current'
TEXTS = {'zh_s': {LABEL: 'C 档', SAVE: '保存当前设置'}, 'zh': {LABEL: 'C 檔', SAVE: '儲存目前設定'}}
STEP_NAME = '第 89 步：主开关拨到 C 用 C 档个人设定（MENU「C 档」，设定存在卡上 \\CMODE.BIN）'


def chunks(G):
    """(name, emitter) in placement order; G = absolute addresses of every chunk (two passes)"""
    def data(a):
        a.label('cs_last'); a.data(struct.pack('<I', 0xffffffff))
        for v in ('cs_buf', 'cs_in', 'cs_prev', 'cs_spf'):
            a.label(v); a.data(struct.pack('<I', 0))
        a.label('opts')
        a.data(struct.pack('<5I', STR_OFF, 0, 0, 0x100, 0) + struct.pack('<5I', STR_ON, 1, 0, 0x100, 0)
               + struct.pack('<5I', G['s_save'], 2, 0, 0x100, 0) + bytes(20))
        a.label('s_save'); a.data(SAVE.encode() + b'\0')
        a.label('s_label'); a.data(LABEL.encode() + b'\0')
        a.label('s_path'); a.data(b'\\CMODE.BIN\0')
        a.label('s_rb'); a.data(b'rb\0')
        a.label('s_wb'); a.data(b'wb\0')
        a.align(4)

    def dec(a):                                  # controller thread: R0 body object, R1 nibble
        a.push(7, 5); a.link(0xc)
        a.mov('P5', 'R0'); a.call(DECODE)
        a.ld32('R7', 'P5', 0x453c); a.cmp('R7', '==', -1); a.if_cc('d_r')
        a.li('P0', G['cs_last']); a.ld32('R1', 'P0', 0); a.cmp('R7', '==', 'R1'); a.if_cc('d_r')
        a.st32('P0', 0, 'R7')
        a.li('R0', EVT); a.mov('R1', 'R7'); a.li('R2', 0); a.call(POST)
        a.label('d_r'); a.li('R0', 0); a.unlink(); a.pop(7, 5); a.rts()

    def evt(a):                                  # main thread, message 0x4e20: R0 object, R1 message
        a.mov('P0', 'R1'); a.ld32('R2', 'P0', 8); a.li('R3', EVT); a.cmp('R2', '==', 'R3'); a.if_cc('e_us')
        a.jump_l(EVT_STOCK)
        a.label('e_us'); a.ld32('R0', 'P0', 0xc); a.jump_l(G['cs_apply'])

    def off(a):                                  # main thread, message 0x190 (power off)
        a.push(6); a.link(0xc); a.mov('R7', 'R0'); a.mov('R6', 'R1')
        a.li('P0', G['cs_in']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('o_go')
        a.li('R0', 0); a.call(G['cs_apply'])
        a.label('o_go'); a.mov('R0', 'R7'); a.mov('R1', 'R6'); a.unlink(); a.pop(6); a.jump_l(OFF_STOCK)

    def lock(a):                                 # settings mutex, recursive like the stock functions
        a.push(7, 5); a.link(0xc)
        a.call(SELF); a.mov('R7', 'R0'); a.li('P5', MUTEX)
        a.ld32('R0', 'P5', 0x18); a.cmp('R0', '==', 0); a.if_cc('l_take')
        a.ld32('R0', 'P5', 0x14); a.cmp('R0', '==', 'R7'); a.if_cc('l_inc')
        a.label('l_take'); a.mov('R0', 'P5'); a.call(LOCK); a.st32('P5', 0x14, 'R7')
        a.label('l_inc'); a.ld32('R0', 'P5', 0x18); a.add7('R0', 1); a.st32('P5', 0x18, 'R0')
        a.unlink(); a.pop(7, 5); a.rts()

    def unlock(a):
        a.push(7, 5); a.link(0xc)
        a.li('P5', MUTEX); a.ld32('R0', 'P5', 0x18); a.add7('R0', -1); a.st32('P5', 0x18, 'R0')
        a.cmp('R0', '==', 0); a.if_cc('u_r', neg=True)
        a.st32('P5', 0x14, 'R0'); a.mov('R0', 'P5'); a.call(UNLOCK)
        a.label('u_r'); a.unlink(); a.pop(7, 5); a.rts()

    def apply_(a):                               # R0 = switch value (main thread)
        a.push(6, 3); a.link(0x10)
        a.call(G['cs_want']); a.mov('R6', 'R0'); a.mov('P5', 'R1')
        a.li('P4', G['cs_in']); a.ld32('R0', 'P4', 0); a.cmp('R0', '==', 'R6'); a.if_far('a_ret')
        a.cmp('P5', '==', 0); a.if_far('a_ret')
        a.call(G['cs_lock'])
        a.li('P0', SETPTR); a.ld32('P3', 'P0', 0)
        a.cmp('R6', '==', 0); a.if_cc('a_lv')
        a.call(G['cs_enter']); a.jump_s('a_got')
        a.label('a_lv'); a.call(G['cs_leave'])
        a.label('a_got'); a.cmp('R1', '==', -1); a.if_cc('a_unl')                      # 速写: no switching
        a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.st32('P4', 0, 'R6')
        a.li('R0', 0xff); a.st32('P3', ACTIVE, 'R0')                                   # slot "changed": re-apply all
        a.mov('R0', 'P3'); a.ld32('R1', 'FP', -8); a.call(SELECT)
        a.ld32('R0', 'FP', -4); a.call(PF_UNPACK)
        a.call(G['cs_unlock'])
        a.li('R0', 6); a.li('R1', 2); a.li('R2', 0); a.call(POST)
        a.jump_s('a_ret')
        a.label('a_unl'); a.call(G['cs_unlock'])
        a.label('a_ret'); a.li('R0', 0); a.unlink(); a.pop(6, 3); a.rts()

    def want(a):                                 # R0 switch value -> R0 1 = use the C profile, R1 = buffer (or 0)
        a.li('P0', G['cs_buf']); a.ld32('R1', 'P0', 0); a.mov('R2', 'R0'); a.li('R0', 0)
        a.cmp('R1', '==', 0); a.if_cc('h_r')
        a.mov('P1', 'R1'); a.ld32('R3', 'P1', 0); a.li('P0', MAGIC); a.mov('R0', 'P0'); a.cmp('R3', '==', 'R0'); a.li('R0', 0); a.if_cc('h_r', neg=True)
        a.ld32('R3', 'P1', 4); a.cmp('R3', '==', 0); a.if_cc('h_r')
        a.cmp('R2', '==', 3); a.if_cc('h_r', neg=True)
        a.li('R0', 1)
        a.label('h_r'); a.rts()

    def enter(a):                                # P5 buffer, P3 settings -> R0 m9-plus word, R1 slot (-1: don't)
        a.link(0xc)
        a.ld32('R0', 'P3', ACTIVE); a.li('R1', -1); a.cmp('R0', '==', 1); a.if_cc('n_r')
        a.li('P0', G['cs_prev']); a.st32('P0', 0, 'R0')
        a.call(PF_PACK); a.li('P0', G['cs_spf']); a.st32('P0', 0, 'R0')
        a.mov('R0', 'P5'); a.li('R1', SNAP); a.add('R0', 'R0', 'R1'); a.mov('R1', 'P3'); a.li('R2', SLOT); a.call(MEMCPY)
        a.mov('R0', 'P3'); a.mov('R1', 'P5'); a.add7('R1', 12); a.li('R2', SLOT); a.call(MEMCPY)
        a.ld32('R0', 'P5', 8); a.li('R1', 0)
        a.label('n_r'); a.unlink(); a.rts()

    def leave(a):                                # P5 buffer, P3 settings -> R0 word, R1 slot from before
        a.link(0xc)
        a.mov('R0', 'P3'); a.mov('R1', 'P5'); a.li('R2', SNAP); a.add('R1', 'R1', 'R2'); a.li('R2', SLOT); a.call(MEMCPY)
        a.li('P0', G['cs_spf']); a.ld32('R0', 'P0', 0)
        a.li('P0', G['cs_prev']); a.ld32('R1', 'P0', 0)
        a.unlink(); a.rts()

    def getbuf(a):                               # -> R0 buffer or 0
        a.li('P0', G['cs_buf']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('g_new'); a.rts()
        a.label('g_new'); a.link(0xc)
        a.li('R0', BUF); a.call(MALLOC); a.cmp('R0', '==', 0); a.if_cc('g_r')
        a.mov('P1', 'R0'); a.li('R1', 0); a.st32('P1', 0, 'R1'); a.st32('P1', 4, 'R1')
        a.li('P0', G['cs_buf']); a.st32('P0', 0, 'R0')
        a.label('g_r'); a.unlink(); a.rts()

    def write(a):                                # R0 buffer -> R0 1 written / 0
        a.push(7, 5); a.link(0x10); a.mov('P5', 'R0')
        a.li('R0', G['s_path']); a.li('R1', G['s_wb']); a.call(FOPEN); a.cmp('R0', '==', 0); a.if_cc('w_r')
        a.mov('R7', 'R0'); a.mov('R1', 'P5'); a.li('R2', FILE); a.call(FWRITE); a.st32('FP', -4, 'R0')
        a.mov('R0', 'R7'); a.call(FCLOSE)
        a.ld32('R1', 'FP', -4); a.li('R2', FILE); a.cmp('R1', '==', 'R2'); a.li('R0', 0); a.if_cc('w_r', neg=True); a.li('R0', 1)
        a.label('w_r'); a.unlink(); a.pop(7, 5); a.rts()

    def save(a):                                 # MENU 保存当前设置
        a.push(7, 3); a.link(0xc)
        a.call(G['cs_getbuf']); a.mov('P5', 'R0'); a.cmp('P5', '==', 0); a.if_far('s_r')
        a.call(G['cs_lock'])
        a.li('P0', SETPTR); a.ld32('P3', 'P0', 0)
        a.ld32('R0', 'P3', ACTIVE); a.li('R1', SLOT); a.mul('R0', 'R1'); a.mov('R1', 'P3'); a.add('R1', 'R1', 'R0')
        a.mov('R0', 'P5'); a.add7('R0', 12); a.li('R2', SLOT); a.call(MEMCPY)
        a.call(G['cs_unlock'])
        a.call(PF_PACK); a.st32('P5', 8, 'R0')
        a.li('R0', MAGIC); a.st32('P5', 0, 'R0'); a.li('R0', 1); a.st32('P5', 4, 'R0')
        a.mov('R0', 'P5'); a.call(G['cs_write']); a.cmp('R0', '==', 0); a.if_cc('s_ok', neg=True)
        a.st32('P5', 0, 'R0')                    # not on the card: no C profile
        a.label('s_ok'); a.li('P0', G['cs_last']); a.ld32('R0', 'P0', 0); a.call(G['cs_apply'])
        a.label('s_r'); a.li('R0', 0); a.unlink(); a.pop(7, 3); a.rts()

    def disp(a):                                 # R0 obj, R1 id, R2 value
        a.li('R3', ID); a.cmp('R1', '==', 'R3'); a.if_cc('p_us'); a.jump_l(G['prev_disp'])
        a.label('p_us'); a.cmp('R2', '==', 2); a.if_cc('p_onoff', neg=True); a.jump_l(G['cs_save'])
        a.label('p_onoff'); a.push(7, 5); a.link(0xc); a.mov('R7', 'R2')
        a.li('P0', G['cs_buf']); a.ld32('P5', 'P0', 0); a.cmp('P5', '==', 0); a.if_cc('p_r')
        a.ld32('R0', 'P5', 0); a.li('R1', MAGIC); a.cmp('R0', '==', 'R1'); a.if_cc('p_r', neg=True)
        a.st32('P5', 4, 'R7'); a.mov('R0', 'P5'); a.call(G['cs_write'])
        a.li('P0', G['cs_last']); a.ld32('R0', 'P0', 0); a.call(G['cs_apply'])
        a.label('p_r'); a.li('R0', 0); a.unlink(); a.pop(7, 5); a.rts()

    def get(a):                                  # R0 obj, R1 id, R2 -> u32 out
        a.li('R3', ID); a.cmp('R1', '==', 'R3'); a.if_cc('t_us'); a.jump_l(G['prev_get'])
        a.label('t_us'); a.li('R3', 0); a.li('P0', G['cs_buf']); a.ld32('P1', 'P0', 0); a.cmp('P1', '==', 0); a.if_cc('t_st')
        a.ld32('R0', 'P1', 0); a.li('R1', MAGIC); a.cmp('R0', '==', 'R1'); a.if_cc('t_st', neg=True)
        a.ld32('R3', 'P1', 4)
        a.label('t_st'); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3'); a.li('R0', 0); a.rts()

    def mount(a):                                # card mount (card thread)
        a.push(7, 5); a.link(0x10)
        a.call(G['prev_mount']); a.st32('FP', -4, 'R0')
        a.call(G['cs_getbuf']); a.mov('P5', 'R0'); a.cmp('P5', '==', 0); a.if_far('m_r')
        a.li('R0', G['s_path']); a.li('R1', G['s_rb']); a.call(FOPEN); a.cmp('R0', '==', 0); a.if_cc('m_bad')
        a.mov('R7', 'R0'); a.mov('R1', 'P5'); a.li('R2', FILE); a.call(FREAD); a.st32('FP', -8, 'R0')
        a.mov('R0', 'R7'); a.call(FCLOSE)
        a.ld32('R0', 'FP', -8); a.li('R1', FILE); a.cmp('R0', '==', 'R1'); a.if_cc('m_bad', neg=True)
        a.ld32('R0', 'P5', 0); a.li('R1', MAGIC); a.cmp('R0', '==', 'R1'); a.if_cc('m_bad', neg=True)
        a.li('P0', G['cs_last']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', -1); a.if_cc('m_r')
        a.li('R0', EVT); a.li('R2', 0); a.call(POST)
        a.jump_s('m_r')
        a.label('m_bad'); a.li('R0', 0); a.st32('P5', 0, 'R0')
        a.label('m_r'); a.ld32('R0', 'FP', -4); a.unlink(); a.pop(7, 5); a.rts()

    return [('data', data), ('cs_apply', apply_), ('cs_enter', enter), ('cs_leave', leave), ('cs_want', want), ('cs_dec', dec), ('cs_evt', evt), ('cs_off', off), ('cs_lock', lock),
            ('cs_unlock', unlock), ('cs_getbuf', getbuf), ('cs_write', write), ('cs_save', save), ('cs_disp', disp),
            ('cs_get', get), ('cs_mount', mount)]


def place(G0):
    """assemble every chunk into REGIONS (first fit, in order); returns [(lo, code, asm)], labels"""
    G = dict(G0); out = []
    for _ in range(2):
        free = [list(r) for r in REGIONS]; out = []; newG = dict(G0)
        for name, emit in chunks(G):
            probe = Asm(0x100000); emit(probe); n = len(probe.assemble())
            for r in free:
                lo = r[0] + (-r[0]) % 4
                if lo + n <= r[1]:
                    a = Asm(lo); emit(a); code = a.assemble(); a.verify(); assert len(code) == n, name
                    out.append((lo, code, a, name)); r[0] = lo + n
                    newG[name] = lo
                    for k, v in a.labels.items():
                        if name == 'data':
                            newG[k] = a.addr(k) if hasattr(a, 'addr') else v
                    break
            else:
                raise SystemExit(f'no room for {name} ({n} bytes)')
        G = newG
    return out, G


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    for lo, hi in REGIONS:
        assert at(img, lo, hi - lo) == at(stock, lo, hi - lo), hex(lo)
        assert all(q <= lo or p >= hi for p, q in spans), hex(lo)
    jumps = [(x, call_target(img, x)) for x in range(BASE, 0xe3000, 2) if img[x + 1 - BASE] in (0xe2, 0xe3)]
    assert not any(lo <= t < hi for x, t in jumps for lo, hi in REGIONS if not lo <= x < hi)
    assert call_target(img, DEC_SITE) == DECODE and word(EVT_WORD) == EVT_STOCK and word(OFF_WORD) == OFF_STOCK
    assert struct.unpack_from('<8I', img, TABLE + 32 * ROW - BASE) == (0, 0, 1, 0, 0, 0, 0, 0)
    assert struct.unpack_from('<8I', img, TABLE + 32 * (ROW + 1) - BASE) == (0, 0, 1, 0, 0, 0, 0, 0)
    G0 = {'prev_get': call_target(img, GET_SITE), 'prev_disp': call_target(img, DISP_SITE), 'prev_mount': call_target(img, MOUNT_SITE)}
    dummy = {k: 0x100000 for k in ('cs_last', 'cs_buf', 'cs_in', 'cs_prev', 'cs_spf', 'opts', 's_save', 's_label', 's_path', 's_rb', 's_wb',
                                   'cs_apply', 'cs_enter', 'cs_leave', 'cs_want', 'cs_dec', 'cs_evt', 'cs_off', 'cs_lock', 'cs_unlock', 'cs_getbuf', 'cs_write', 'cs_save',
                                   'cs_disp', 'cs_get', 'cs_mount')}
    out, G = place({**dummy, **G0})
    total = 0
    for lo, code, a, name in out:
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 89 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
        total += len(code)
    print('placed', total, 'bytes in', len(out), 'chunks:', ', '.join(f'{n}@{lo:#x}' for lo, _, _, n in out))

    def change(addr, nb, note):
        old = at(img, addr, len(nb))
        if any(p <= addr < q for p, q in spans):
            put(m, addr, old, nb, '第 89 步：' + note)
        else:
            assert old == at(stock, addr, len(nb)), hex(addr)
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 89 步：' + note})

    def site(addr, emit, note):
        c = Asm(addr); emit(c); nb = c.assemble(); c.verify(); change(addr, nb, note)

    def slot(addr, new, note):
        change(addr, struct.pack('<I', new), note)

    site(DEC_SITE, lambda c: c.call(G['cs_dec']), '91 号状态解出开关位置后，变了就通知界面线程')
    slot(EVT_WORD, G['cs_evt'], '主线程消息 0x4e20（界面事件）先经过 cs_evt')
    slot(OFF_WORD, G['cs_off'], '主线程消息 0x190（关机）先离开 C 档')
    site(MOUNT_SITE, lambda c: c.call(G['cs_mount']), '插卡时读 \\CMODE.BIN')
    site(GET_SITE, lambda c: c.jump_l(G['cs_get']), 'MENU 取值先经过 cs_get（C 档）')
    site(DISP_SITE, lambda c: c.jump_l(G['cs_disp']), 'MENU 设值先经过 cs_disp（C 档）')
    row = struct.pack('<8I', G['s_label'], ID, 0, 6, 0, G['opts'], 0, 0)
    change(TABLE + 32 * ROW, row, 'MENU 第 34 行「C 档」')
    for lang, t in TEXTS.items():
        m['text_add'].setdefault(lang, {}).update(t)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    G = build(sys.argv[1], sys.argv[2])
    print({k: hex(v) for k, v in G.items() if k.startswith(('cs_', 's_', 'opts'))})
