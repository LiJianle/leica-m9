#!/usr/bin/env python3
"""Step 32: the m9-plus picture settings follow the camera's user profiles (owner, 2026-12-13:
「我们的这些设置能不能保存在个人用户设置里 比如我不同的个人用户设置 可以对应不同的白平衡偏移」).

How the stock firmware keeps profiles (BF547 1.216, read from the code):
- The settings object has 6 profile slots of 0xac bytes; [obj + 0x488] is the active slot. Every
  per-profile setting is read and written in the active slot, so a change made while profile N is
  active changes profile N. Slot 1 = Snapshot profile, slots 2..5 = user profiles 1..4 (MENU
  "Save user profile" options "Save as 1..4" = 2..5, SET "Set user profile" Snapshot = 1, p1..p4 = 2..5).
- settings_select_profile 0x75280 (R0 obj, R1 slot) makes another slot active (callers: MENU / SET
  dispatch 0x42a2a, select_profile6 0x7539e, debug shell 0x7ad40, PTP 0x7f6f2).
- settings_save_user_profile 0x755f8 (R0 obj, R1 slot) copies the active slot into slot R1 and makes
  R1 active (caller: main_msg_dispatch 0x4291c).

The m9-plus switches are single words (persist record 0xf901, step 10). Per profile now:
自动白平衡细调 (0x27dfc), 暗部高光细节 (0x27e00), 高感降噪 (0x2bd80), JPEG 高画质 (0x2c070) and
白平衡偏移 a / g (0x2bc84 / 0x2bc88). Not per profile (camera-wide): 坏点屏蔽 (sensor defects) and the
INFO page cells (layout).

- Like the stock profiles, a profile only changes when it is saved: changing a setting afterwards does
  not change the saved profile (the stock firmware moves to slot 0 = unsaved; ours just stay live).
- Each slot gets a 4-byte copy (pf_s[6], same packing as 0xf901 with magic 0x5a; no magic = never
  saved). The switches themselves stay the live values.
- 0x755f8 entry -> JUMP.L pf_save: run the stock function; when the target became the active slot (the
  stock copies the active slot to the target, then makes it active; its return value is the store's),
  pf_s[target] = the switches.
- 0x75280 entry -> JUMP.L pf_sel: remember the active slot, run the stock function, and if the active
  slot changed and the new slot has a saved copy: the switches = that copy (otherwise they carry over,
  as before this step).
- Remembered across power-off: settings record entry 0xf903 (28 bytes = pf_s + the 暗部高光细节 value,
  because 0xf901 has only one bit for it), appended / read by hooks chained in front of step 31's
  (ic_ser / ic_des). The other switches are still in 0xf901.
- Back from 速写个人设定 (slot 1): nothing is loaded, the values from before stay (the stock firmware
  likewise comes back to its unsaved slot 0).
- 0x75584 settings_reset_defaults (every start before the record is read, a bad record, MENU reset)
  -> JUMP.L pf_reset: the stock resets all six slots, so the copies are cleared and the switches that
  follow profiles go back to their power-up values. 坏点屏蔽 and the INFO cells are not touched.
- Everything else as before: no entry (first start, older record) -> no copies yet, the switches carry
  over into whatever profile is chosen.

    python3 tools/profiles.py mods/m9-plus/mod-menu31.json mods/m9-plus/mod-menu32.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put

BASE = 0x20000
REG_A = (0xcaf64, 0xcb14c)                 # dead code (tools/deadcode.py), not used by step 31
REG_B = (0xcb890, 0xcba40)
REG_C = (0xd65d0, 0xd68f0)                  # cyg_stdiostream ctors (tools/deadcode.py): settings reset hook
RESET, RESET_BODY = 0x75584, 0x7558a        # settings_reset_defaults; after its two displaced instructions
SEL, SEL_BODY = 0x75280, 0x75286            # settings_select_profile; after the two displaced instructions
SAVE, SAVE_BODY = 0x755f8, 0x755fe          # settings_save_user_profile
SER_SITE, DES_SITE = 0x751bc, 0x75030
TLV_PUT, TLV_GET = 0x773bc, 0x77300
ACTIVE = 0x488
NSLOT = 6
TAG, MAGIC = 0xf903, 0x5a
FLAGS = [(0x27dfc, 0), (0x27e00, 1), (0x2bd80, 3), (0x2c070, 5)]   # bit numbers as in record 0xf901
TONE, TONE2_BIT = 0x27e00, 6                 # 暗部高光细节: 0 off, 1 on, 2 = 2x (bit 1 + bit 6)
TONE_SITE = 0x370a6                          # CALL tone_hook (step 3): contrast byte for the BF561
DH_TONE = 0x273de                            # disp_hook: "P0 = tone_on" before the 0/1 store
TONE_ROWS = (0x28220, 0x2b2a8)               # the 暗部高光细节 rows of the two main MENU tables
OPTS_ONOFF = 0x27e04
LIVE_MAGIC = 0x7c
TONE_SLOTS = (0, 5, 10, 15)                  # tone tables of contrast 「低」 -> the 2x curve
LUTS_IN, LUTS_OUT = 'LUTS-hl200-nrc', 'LUTS-hl200-nrc-x2'
WBS = 0x2bc84                                # a at +0, g at +4 (-9..9)
STEP_NAME = '个人设定（白平衡细调、暗部高光、白平衡偏移、高感降噪、JPEG 高画质跟着用户个人设定保存和切换）；暗部高光细节加「开启 2x」'


def call_target(img, site):
    h, l = struct.unpack_from('<HH', img, site - BASE)
    v = (h & 0xff) << 16 | l
    if v & 0x800000:
        v -= 1 << 24
    return site + 2 * v


def emit_a(a, X):
    # pf_pack -> R0 the switches as one word (clobbers R1-R3, P0)
    a.label('pf_pack')
    a.li('R0', MAGIC << 24)
    for addr, bit in FLAGS:
        a.li('P0', addr); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc(f'pk{bit}')
        a.li('R2', 1 << bit); a.or_('R0', 'R0', 'R2')
        a.label(f'pk{bit}')
    a.li('P0', TONE); a.ld32('R1', 'P0', 0); a.li('R2', 2); a.cmp('R1', '==', 'R2'); a.if_cc('pk_t', neg=True)
    a.li('R2', 1 << TONE2_BIT); a.or_('R0', 'R0', 'R2')
    a.label('pk_t')
    a.li('P0', WBS); a.li('R3', 0xff)
    a.ld32('R1', 'P0', 0); a.and_('R1', 'R1', 'R3'); a.shl('R1', 8); a.or_('R0', 'R0', 'R1')
    a.ld32('R1', 'P0', 4); a.and_('R1', 'R1', 'R3'); a.shl('R1', 16); a.or_('R0', 'R0', 'R1')
    a.rts()

    # pf_unpack(R0 word): the switches from a stored word (nothing if it has no magic)
    a.label('pf_unpack')
    a.mov('R1', 'R0'); a.lsr('R1', 24); a.li('R2', MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('up_r', neg=True)
    for addr, bit in FLAGS:
        a.mov('R1', 'R0')
        if bit:
            a.lsr('R1', bit)
        a.li('R2', 1); a.and_('R1', 'R1', 'R2'); a.li('P0', addr); a.st32('P0', 0, 'R1')
    a.mov('R1', 'R0'); a.lsr('R1', TONE2_BIT); a.li('R2', 1); a.and_('R1', 'R1', 'R2'); a.cmp('R1', '==', 0)
    a.if_cc('up_t')
    a.li('P0', TONE); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('up_t')
    a.li('R1', 2); a.st32('P0', 0, 'R1')
    a.label('up_t')
    a.li('P0', WBS)
    for k, sh in ((0, 16), (4, 8)):
        a.mov('R1', 'R0'); a.shl('R1', sh); a.asr('R1', 24)
        a.li('R2', -9); a.cmp('R1', '<', 'R2'); a.if_cc(f'up_z{k}')
        a.li('R2', 9); a.cmp('R2', '<', 'R1'); a.if_cc(f'up_z{k}')
        a.jump_s(f'up_s{k}')
        a.label(f'up_z{k}'); a.li('R1', 0)
        a.label(f'up_s{k}'); a.st32('P0', k, 'R1')
    a.label('up_r')
    a.rts()

    # ---- settings_select_profile entry (JUMP.L from 0x75280); R0 obj, R1 slot -> stock result
    a.label('pf_sel')
    a.push(6); a.link(0x10)                  # R7 obj, R6 old slot, result FP-4
    a.mov('R7', 'R0'); a.mov('P0', 'R0'); a.ld32('R6', 'P0', ACTIVE)
    a.call('pf_selbody')
    a.st32('FP', -4, 'R0')
    a.mov('P0', 'R7'); a.ld32('R0', 'P0', ACTIVE); a.cmp('R0', '==', 'R6'); a.if_far('ps_r')
    a.cmp('R6', '==', 1); a.if_cc('ps_r')    # back from 速写: keep the values from before (stock keeps its unsaved ones too)
    a.call(X['pf_slot']); a.cmp('R0', '==', 0); a.if_cc('ps_r')
    a.ld32('R0', 'P1', 0); a.call('pf_unpack')       # no copy (never saved) -> nothing changes
    a.label('ps_r')
    a.ld32('R0', 'FP', -4)
    a.unlink(); a.pop(6); a.rts()
    a.label('pf_selbody')                    # the two displaced instructions, then the stock function
    a.push(6, 3); a.hi('R6', 0x29); a.jump_l(SEL_BODY)

    # CALL at 0x370a6 (was tone_hook): contrast byte; 标准 + 开启 -> 1 (curve A), 标准 + 2x -> 0 (2x curve)
    a.label('pf_tone')
    a.push(6, 3)
    a.ldb('R0', 'P5', 0x440, signed=True)    # the displaced load
    a.li('P3', TONE); a.ld32('R7', 'P3', 0)
    a.cmp('R7', '==', 0); a.if_cc('pt_r')
    a.li('R6', 2); a.cmp('R0', '==', 'R6'); a.if_cc('pt_r', neg=True)
    a.li('R0', 1)
    a.cmp('R7', '==', 'R6'); a.if_cc('pt_r', neg=True)
    a.li('R0', 0)
    a.label('pt_r')
    a.pop(6, 3); a.rts()


def emit_c(a, X):
    # ---- settings_reset_defaults entry (JUMP.L from 0x75584): runs at every start before the record is
    # read, when the record is bad, and for the MENU reset. The stock resets all 6 profile slots, so the
    # profile copies go too, and the m9-plus settings that follow profiles go back to their power-up values.
    a.label('pf_reset')
    a.link(0xc)
    a.call('pf_resetbody')
    a.li('P0', X['pf_s']); a.li('R1', 0)
    for k in range(NSLOT + 1):                # + pf_live
        a.st32('P0', 4 * k, 'R1')
    for addr, v in X['defaults']:
        a.li('P0', addr); a.li('R1', v); a.st32('P0', 0, 'R1')
    a.li('R0', 0)                             # the stock result
    a.unlink(); a.rts()
    a.label('pf_resetbody')
    a.push(6, 4); a.link(0xc); a.jump_l(RESET_BODY)


def emit_b(a, X):
    # pf_slot(R0 slot) -> P1 = &pf_s[slot], R0 = 1 if slot is 0..5 else 0 (clobbers R1, P0)
    a.label('pf_slot')
    a.mov('R1', 'R0'); a.shl('R1', 2); a.la('P1', 'pf_s'); a.mov('P0', 'R1'); a.add('P1', 'P1', 'P0')
    a.li('R1', NSLOT); a.cmp('R0', '<u', 'R1'); a.li('R0', 0); a.if_cc('sl_r', neg=True); a.li('R0', 1)
    a.label('sl_r')
    a.rts()

    # ---- settings_save_user_profile entry (JUMP.L from 0x755f8); R0 obj, R1 target slot
    a.label('pf_save')
    a.push(6); a.link(0x10)                  # R7 target, R6 obj
    a.mov('R7', 'R1'); a.mov('R6', 'R0')
    a.call('pf_savebody')
    a.st32('FP', -4, 'R0')
    # copied when the target became active (the stock result is the store's, not the copy's)
    a.mov('P0', 'R6'); a.ld32('R0', 'P0', ACTIVE); a.cmp('R0', '==', 'R7'); a.if_cc('pv_r', neg=True)
    a.call('pf_slot'); a.cmp('R0', '==', 0); a.if_cc('pv_r')
    a.call(X['pf_pack']); a.st32('P1', 0, 'R0')
    a.label('pv_r')
    a.ld32('R0', 'FP', -4)
    a.unlink(); a.pop(6); a.rts()
    a.label('pf_savebody')
    a.push(5, 5); a.link(0xc); a.jump_l(SAVE_BODY)

    # ---- settings record entry 0xf903 = pf_s (24 bytes); in front of step 31's hooks
    a.label('pf_ser')                        # CALL at 0x751bc, R0 = TLV context
    a.push(7); a.link(0x14)
    a.mov('R7', 'R0')
    a.li('P0', TONE); a.ld32('R0', 'P0', 0); a.li('R1', LIVE_MAGIC << 24); a.or_('R0', 'R0', 'R1')
    a.la('P0', 'pf_live'); a.st32('P0', 0, 'R0')
    a.la('R0', 'pf_s'); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R7'); a.li('R1', TAG); a.li('R2', 4 * NSLOT + 4)
    a.call(TLV_PUT)                          # no room -> written without it
    a.mov('R0', 'R7')
    a.unlink(); a.pop(7)
    a.jump_l(X['old_ser'])

    a.label('pf_des')                        # CALL at 0x75030, R4 = TLV context, R7 = stock result
    a.cmp('R7', '<', 0); a.if_far(X['old_des'])
    a.link(0x14)
    a.la('R0', 'pf_s'); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R4'); a.li('R1', TAG); a.li('R2', 4 * NSLOT + 4)
    a.call(TLV_GET)                          # absent / other length -> nothing copied (pf_s stays empty)
    a.call(X['old_des'])                     # the older hooks (step 10 sets 暗部高光细节 to 0 / 1); keeps R7, P2
    a.la('P0', 'pf_live'); a.ld32('R0', 'P0', 0)
    a.mov('R1', 'R0'); a.lsr('R1', 24); a.li('R2', LIVE_MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('pd_r', neg=True)
    a.li('R2', 0xff); a.and_('R0', 'R0', 'R2'); a.li('R2', 2); a.cmp('R0', '==', 'R2'); a.if_cc('pd_r', neg=True)
    a.li('P0', TONE); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('pd_r')
    a.st32('P0', 0, 'R0')                    # saved as on and as 2x -> 2x
    a.label('pd_r')
    a.unlink(); a.rts()

    # ---- 暗部高光细节 2x
    a.label('pf_tdisp')                      # from disp_hook (dh_tone): R2 = chosen option value 0 / 1 / 2
    a.li('R3', 3); a.cmp('R2', '<u', 'R3'); a.if_cc('td_ok')
    a.li('R2', 1)
    a.label('td_ok')
    a.li('P0', TONE); a.st32('P0', 0, 'R2')
    a.li('R0', 0); a.rts()

    a.align(4)
    a.label('pf_s'); a.data(bytes(4 * NSLOT))
    a.label('pf_live'); a.data(bytes(4))      # record copy of 暗部高光细节 (0 / 1 / 2), magic LIVE_MAGIC
    a.label('opts_tone')                      # 关闭 / 开启 / 开启 2x (stock option layout)
    a.data(lambda: X['onoff'] + struct.pack('<5I', a.labels['s_on2x'], 2, 0, 0x100, 0) + bytes(20), 80)
    a.label('s_on2x'); a.data(b'On 2x\0')
    a.align(4)


def make_luts(src, dst):
    """contrast 「低」 tables (0, 5, 10, 15) = the 2x curve made from the stock standard tables: shadows
    ×2 (tools/tonemod.py --strength 2), highlights only the light shoulder from 215 (curve A: 200)"""
    import tonemod
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'LUTS', 'PROCESS', 'LUTS'), 'rb').read()
    d = bytearray(open(src, 'rb').read())
    for i in TONE_SLOTS:                           # untouched so far
        assert d[tonemod.BASE + 2048 * i:tonemod.BASE + 2048 * (i + 1)] == tonemod.table(stock, i)
    for s_, l in zip(tonemod.STD, TONE_SLOTS):
        t = tonemod.table(stock, s_); n = tonemod.make(t, 2.0, 215)
        d[tonemod.BASE + 2048 * l:tonemod.BASE + 2048 * (l + 1)] = n
        print(f'  LUTS table {s_} -> slot {l}: v=16,32,64,128 {[t[v] for v in (16, 32, 64, 128)]} -> '
              f'{[n[v] for v in (16, 32, 64, 128)]}; v=1900,2000 {[t[v] for v in (1900, 2000)]} -> {[n[v] for v in (1900, 2000)]}')
    open(dst, 'wb').write(d)


def assemble(img):
    """img = the built step-31 image -> (Asm A, Asm B, code A, code B, labels)"""
    X = {'old_ser': call_target(img, SER_SITE), 'old_des': call_target(img, DES_SITE),
         'pf_slot': REG_B[0], 'pf_pack': REG_A[0], 'pf_s': REG_B[0],
         'defaults': [(ad, struct.unpack_from('<i', img, ad - BASE)[0]) for ad in [f for f, _ in FLAGS] + [WBS, WBS + 4]],
         'onoff': img[OPTS_ONOFF - BASE:OPTS_ONOFF - BASE + 40]}
    assert struct.unpack('<10I', X['onoff'])[1::5] == (0, 1) and struct.unpack('<10I', X['onoff'])[3::5] == (0x100, 0x100)
    for row in TONE_ROWS:
        assert struct.unpack_from('<8I', img, row - BASE)[1::4] == (0x10f1, OPTS_ONOFF), hex(row)
    c = Asm(DH_TONE); c.li('P0', TONE); assert img[DH_TONE - BASE:DH_TONE - BASE + 8] == c.assemble()
    assert call_target(img, TONE_SITE) == 0x273f6                  # step 3 tone_hook
    for _ in range(2):                        # addresses across the two regions settle in the second pass
        A = Asm(REG_A[0]); emit_a(A, X); ca = A.assemble()
        B = Asm(REG_B[0]); emit_b(B, X); cb = B.assemble()
        C = Asm(REG_C[0]); emit_c(C, X); cc = C.assemble()
        X['pf_slot'] = B.labels['pf_slot']; X['pf_pack'] = A.labels['pf_pack']; X['pf_s'] = B.labels['pf_s']
    A.verify(); B.verify(); C.verify()
    assert sorted(v for _, v in X['defaults']) == [0, 0, 0, 0, 0, 1], X['defaults']   # all off, 暗部高光 on, no WB shift
    L = dict(A.labels); L.update(B.labels); L.update(C.labels)
    return A, B, C, ca, cb, cc, L


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    # the switches are where the persist record says (step 10 ser_hook packs the same words)
    for addr, bit in FLAGS:
        assert struct.pack('<HH', 0xe108, addr & 0xffff) in img[0x2bd94 - BASE:0x2be68 - BASE], hex(addr)
    # entries untouched so far
    for site in (SEL, SAVE, RESET):
        assert img[site - BASE:site - BASE + 6] == stock[site - BASE:site - BASE + 6], hex(site)
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            for lo, hi in (REG_A, REG_B, REG_C):
                assert a1 <= lo or a0 >= hi, f'{p["addr"]} overlaps {lo:#x}'
    A, B, C, ca, cb, cc, L = assemble(img)
    for (lo, hi), code in ((REG_A, ca), (REG_B, cb), (REG_C, cc)):
        assert lo + len(code) <= hi, f'{len(code)} bytes do not fit at {lo:#x}'
    # the displaced instructions are assembled exactly as the stock ones
    for body, site, (lo, _), code in (('pf_selbody', SEL, REG_A, ca), ('pf_savebody', SAVE, REG_B, cb),
                                      ('pf_resetbody', RESET, REG_C, cc)):
        o = L[body] - lo
        assert code[o:o + 6] == stock[site - BASE:site - BASE + 6], body
    for (lo, hi), code in ((REG_A, ca), (REG_B, cb), (REG_C, cc)):
        m['patches'].append({"file": "BF547", "addr": hex(lo), "orig": stock[lo - BASE:lo - BASE + len(code)].hex(),
                             "new": code.hex(),
                             "note": f"第 32 步：个人设定新代码（{len(code)} 字节，放在没人调用的原厂代码 {lo:#x}–{hi:#x}）"})
    for site, tgt, name in ((SEL, 'pf_sel', 'settings_select_profile'), (SAVE, 'pf_save', 'settings_save_user_profile'),
                            (RESET, 'pf_reset', 'settings_reset_defaults')):
        c = Asm(site); c.jump_l(L[tgt]); c.nop(); nb = c.assemble(); c.verify()
        assert len(nb) == 6
        m['patches'].append({"file": "BF547", "addr": hex(site), "orig": stock[site - BASE:site - BASE + 6].hex(),
                             "new": nb.hex(), "note": f"第 32 步：{name} 入口 → {tgt}（切换 / 保存个人设定时一起换 m9-plus 开关）"})

    def resite(site, emit_new, note):
        c = Asm(site); emit_new(c); nb = c.assemble(); c.verify()
        put(m, site, img[site - BASE:site - BASE + len(nb)], nb, note)

    resite(TONE_SITE, lambda c: c.call(L['pf_tone']), '第 32 步：反差字节改由 pf_tone 决定（开启 → 1 号表，2x → 0 号表）')
    c = Asm(DH_TONE); c.jump_l(L['pf_tdisp']); c.nop(); c.nop(); nb = c.assemble(); c.verify()
    put(m, DH_TONE, img[DH_TONE - BASE:DH_TONE - BASE + 8], nb, '第 32 步：暗部高光细节存 0 / 1 / 2（pf_tdisp）')
    for row in TONE_ROWS:
        put(m, row + 0x14, struct.pack('<I', OPTS_ONOFF), struct.pack('<I', L['opts_tone']),
            '第 32 步：暗部高光细节选项 → 关闭 / 开启 / 开启 2x')
    m.setdefault('text_add', {})
    for code, t in (('zh_s', '开启 2x'), ('zh', '開啓 2x')):
        assert 'On 2x' not in m['text_add'].get(code, {})
        m['text_add'].setdefault(code, {})['On 2x'] = t
    mdir = os.path.dirname(os.path.abspath(out_mod))
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    make_luts(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), os.path.join(mdir, LUTS_OUT))
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    resite(SER_SITE, lambda c: c.call(L['pf_ser']), '第 32 步：先追加个人设定记录（标签 0xf903）')
    resite(DES_SITE, lambda c: c.call(L['pf_des']), '第 32 步：先读回个人设定记录')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'{len(A.listing) + len(B.listing) + len(C.listing)} instructions verified; {REG_A[0]:#x}+{len(ca)}/{REG_A[1] - REG_A[0]}, '
          f'{REG_B[0]:#x}+{len(cb)}/{REG_B[1] - REG_B[0]}, {REG_C[0]:#x}+{len(cc)}/{REG_C[1] - REG_C[0]}')
    for k in ('pf_sel', 'pf_save', 'pf_reset', 'pf_ser', 'pf_des', 'pf_tone', 'pf_tdisp', 'opts_tone', 'pf_s'):
        print(f'  {k:8s} {L[k]:#x}')
    print('wrote', out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    build(sys.argv[1], sys.argv[2])
