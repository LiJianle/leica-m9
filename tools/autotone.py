#!/usr/bin/env python3
"""Step 44: 暗部高光细节 "开启 2x" adapts to the scene (the owner, 2026-12-16: dark scenes must not turn grey,
high light ratio scenes such as dusk buildings or tree shade stay strong, and 2x is never weaker than 开启).

Rule (chosen by the owner from preview sheets work/refset/tone/adapt/E*, range 40-85 %):
    spread = p95 - p20 of the 600 metering cells as stock JPEG levels
    c      = clip((spread - 110) / 60, 0, 1)            light ratio
    e      = clip((EV - 1) / 4, 0, 1)                   EV = Tv - log2(ISO / 100): dark scenes -> 0
    s      = 0.40 + 0.45 c e                            strength of the extra lift over 开启
    curve  = tone42 curve with lift 7.2 + 12.8 s, darkening 2.4 + 7.6 s
             (s = 0 is exactly 开启, s = 1 exactly the old fixed 2x, so 2x is never weaker than 开启)
s is rounded to 10 levels k = round(9 c e): s = 0.40, 0.45 .. 0.85.

How the image chip gets the table without any BF561 change:
- LUTS: the tone tables move to the end of the file (hdr[1]). Tables 0..19 are copied unchanged, level k lives
  at contrast code C_k = 20 + 20 (k // 5) + k % 5, i.e. tables C_k + 10 family + 5 colour space (C_k + 0/5/10/15,
  at most 59: 60 tables).
- Size limit: the BF547 copies the whole PROCESS archive into a 4 MiB buffer (procload_thread_main 0x73b24,
  0x5abe80..0x9abe80) and does not load LUTS at all when it is bigger (no thumbnail table, no DNG playback
  render). Step 43's archive leaves 138700 bytes; the 40 new tables + the copied 20 take 122880. A first version
  with 75 tables was 14900 bytes too big (found in the emulator).
- The BF561 picks table hdr[1] + 2048 (10 family + 5 colour space + contrast byte), the contrast byte is read
  signed and used nowhere else, so codes 25..54 just select the new tables.
- BF547 pf_tone (step 32) sends C_MID = 40 (k = 5) for 开启 2x; tt_cap (at the start of thumbproc_compute_awb,
  where the thumbnail takes its tone table, all white balance modes, before the JPEG settings go out) computes k
  from this shot's metering grid, writes C_k into the settings and gives the thumbnail the same table.
- DNG playback (tt_get, 0x57c96 / 0xb06f2) does not know the shot: it uses C_MID.

Grid level of a cell: stock table[min(2047, (G - black) * 110 >> 10)] (G = green, scale fitted on the 42
reference DNG + JPEG pairs: p95 - p20 within 8 levels of the JPEG on average, 3 levels wider; the rule uses
113 instead of 110 for that).

    python3 tools/autotone.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
from msgstyle import call_bytes
import tone42
import tonemod

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BASE = 0x20000
GET = 0x73640                       # tone_table_get(obj R0, a R1, b R2, [SP+0xc] flag) -> table or 0
TONE = 0x27e00                      # 暗部高光细节: 0 off, 1 开启, 2 开启 2x
REG = (0x60ff8, 0x612d0)            # unnamed dead function (tools/deadcode.py, no caller, never run in the emulator)
OLD43 = 0x71160                     # step 43 tt_get (ccdcal_dump), back to stock bytes
CAP_SITE = 0xb003e                  # thumbproc_compute_awb: thumbnail tone table
PLAY_SITES = (0x57c96, 0xb06f2)     # DNG playback render, pbraw (step 43)
PF_TONE_2X = 0xcb12c                # pf_tone: "R0 = 0" for 开启 2x
GRIDP, GRID_OFF, GRID_STEP = 0xe30cc, 0x2be300, 0xe80
LUTS_IN, LUTS_OUT = 'LUTS-t42', 'LUTS-t44'
ROOM = 0x400000 - 4055604             # PROCESS archive buffer minus the step-43 archive
NLEV, C_MID_K = 10, 5
SCALE, SPREAD0, SPREAD_W = 110, 113, 60
STEP_NAME = '第 44 步：暗部高光细节「开启 2x」按场景自动调强度（按测光格的明暗差和曝光亮度：大光比场景强，暗场景弱，在开启的基础上额外加 40%–85%）'


def ck(k):
    return 20 + 20 * (k // 5) + k % 5


C_MID = ck(C_MID_K)


def strength(k):
    return 0.40 + 0.05 * k


# ------------------------------------------------------------------ LUTS
def make_luts(src):
    src = bytes(src)
    h1 = struct.unpack_from('<I', src, 4)[0]
    assert h1 == tonemod.BASE and struct.unpack_from('<I', src, 0x18)[0] == 20
    stock = open(tone42.STOCK, 'rb').read()
    n = ck(NLEV - 1) + 15 + 1
    tabs = [src[h1 + 2048 * i:h1 + 2048 * (i + 1)] for i in range(20)]
    tabs += [None] * (n - 20)
    for k in range(NLEV):
        s = strength(k)
        for base, std in ((0, 2), (5, 7), (10, 12), (15, 17)):
            i = ck(k) + base
            assert tabs[i] is None
            tabs[i] = tone42.curve(tonemod.table(stock, std), 7.2 + 12.8 * s, 2.4 + 7.6 * s)
    assert all(t is not None and len(t) == 2048 for t in tabs)
    new = (len(src) + 3) & ~3
    out = bytearray(src) + bytes(new - len(src)) + b''.join(tabs)
    struct.pack_into('<I', out, 4, new)
    assert new + 0xa000 <= len(out) and len(out) - len(src) <= ROOM, 'PROCESS archive would exceed the 4 MiB buffer'
    return bytes(out)


# ------------------------------------------------------------------ the rule in Python (bit exact with the code)
def sv256(iso_code):
    if iso_code == 1:
        return -82
    return 174 + ((max(iso_code - 4, 0) * 341) >> 2)


def model(G, black, tv256, iso_code, T):
    """G: 600 green cell values (u16), T: stock standard table (2048 bytes) -> (C, k, spread, ev256)"""
    hist = [0] * 64
    for g in G:
        v = max(g - black, 0)
        hist[T[min(2047, (v * SCALE) >> 10)] >> 2] += 1
    cum, b20, b = 0, -1, 0
    while True:
        cum += hist[b]
        if b20 < 0 and cum >= 120:
            b20 = b
        if cum >= 570:
            break
        b += 1
    spread = (b - b20) * 4
    cq = min(max(spread - SPREAD0, 0), SPREAD_W)
    ev = tv256 - sv256(iso_code)
    kq = min(max(ev - 256, 0), 1024)
    num, k = 9 * cq * kq + 30720, 0
    while num >= 61440:
        num -= 61440; k += 1
    return ck(k), k, spread, ev


# ------------------------------------------------------------------ BF547 code
def code(kd=None, both=False):
    """kd: step 71 puts the level / table code choice into a subroutine there (R3 = k in, C out);
    both: step 75, tt_cap also adapts 开启 / 标准 (TONE 1), not only 2x"""
    a = Asm(REG[0])
    # tt_get: playback sites (step 43 rule; 2x -> the middle level)
    a.label('tt_get')
    a.li('P0', TONE); a.ld32('R3', 'P0', 0)
    a.cmp('R3', '==', 0); a.if_cc('tt_go')
    a.cmp('R2', '==', 2); a.if_cc('tt_go', neg=True)
    a.cmp('R3', '==', 2); a.if_cc('tt_mid')
    a.li('R2', 1)
    a.label('tt_go'); a.jump_l(GET)
    a.label('tt_mid')
    a.li('R3', C_MID)
    # tt_add(R0 obj, R1 a, R3 code; caller [SP+0xc] flag) -> GET(a, b = 0) + 2048 code, or 0
    a.label('tt_add')
    a.push(7); a.link(0x10)
    a.mov('R7', 'R3')
    a.ld32('R3', 'FP', 0x18); a.st32('SP', 0xc, 'R3')
    a.li('R2', 0); a.call(GET)
    a.cmp('R0', '==', 0); a.if_cc('ta_r')
    a.mov('R1', 'R7'); a.shl('R1', 11); a.add('R0', 'R0', 'R1')
    a.label('ta_r')
    a.unlink(); a.pop(7); a.rts()

    # tt_cap: capture thumbnail at the start of thumbproc_compute_awb (P3 = thumbproc object)
    a.label('tt_cap')
    a.li('P0', TONE); a.ld32('R3', 'P0', 0)
    if both:
        a.cmp('R3', '==', 0); a.if_cc('tt_get')
    else:
        a.cmp('R3', '==', 2); a.if_cc('tt_get', neg=True)
    a.cmp('R2', '==', 2); a.if_cc('tt_get', neg=True)
    a.push(4, 3); a.link(0x98)                # caller's [SP+0xc] is now [FP+0x30]; hist at FP-0x80, our [SP+0xc] = FP-0x8c
    a.st32('FP', -0x84, 'R0'); a.st32('FP', -0x88, 'R1')
    a.ld32('R3', 'FP', 0x30); a.st32('SP', 0xc, 'R3')
    a.call(GET)                               # R2 = 2: the stock standard table
    a.li('R3', C_MID)
    a.cmp('R0', '==', 0); a.if_far('tc_get')  # no LUTS: GET gives 0 again
    a.mov('R6', 'R0')
    a.ld32('P4', 'P3', 0x4200)                # acquisition record; settings block = rec + 0x12c
    a.li('P0', GRIDP); a.ld32('R0', 'P0', 0)
    a.ld32('R1', 'P4', 0x35c); a.li('R2', GRID_STEP); a.mul('R1', 'R2'); a.add('R0', 'R0', 'R1')
    a.li('R1', GRID_OFF + 2); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0')     # green of cell 0
    a.ldw('R5', 'P4', 0x4c)                   # black level
    a.mov('P1', 'FP'); a.li('P2', -0x80); a.add('P1', 'P1', 'P2')            # hist
    a.li('R7', 0)
    a.mov('P0', 'P1'); a.li('R4', 32)
    a.label('tc_z')
    a.st32('P0', 0, 'R7'); a.add7('P0', 4); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('tc_z', neg=True)
    a.li('R4', 600); a.li('R3', 2047); a.li('R2', SCALE)
    a.label('tc_l')
    a.ldw('R0', 'P5', 0); a.add7('P5', 6)
    a.sub('R0', 'R0', 'R5'); a.cmp('R0', '<', 0); a.movcc('R0', 'R7')
    a.mul('R0', 'R2'); a.lsr('R0', 10)
    a.cmp('R0', '<=', 'R3'); a.movcc('R0', 'R3', neg=True)
    a.mov('P0', 'R0'); a.mov('P2', 'R6'); a.add('P0', 'P0', 'P2'); a.ldb('R0', 'P0', 0)
    a.lsr('R0', 2); a.shl('R0', 1)
    a.mov('P0', 'R0'); a.add('P0', 'P0', 'P1'); a.ldw('R1', 'P0', 0); a.add7('R1', 1); a.stw('P0', 0, 'R1')
    a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('tc_l', neg=True)
    # p20 / p95 bins
    a.li('R0', 0); a.li('R1', 0); a.li('R2', -1); a.li('R4', 120); a.li('R5', 570); a.mov('P0', 'P1')
    a.label('tc_p')
    a.ldw('R3', 'P0', 0); a.add7('P0', 2); a.add('R0', 'R0', 'R3')
    a.cmp('R2', '<', 0); a.if_cc('tc_p1', neg=True)
    a.cmp('R4', '<=', 'R0'); a.if_cc('tc_p1', neg=True)
    a.mov('R2', 'R1')
    a.label('tc_p1')
    a.cmp('R5', '<=', 'R0'); a.if_cc('tc_p2')
    a.add7('R1', 1); a.jump_s('tc_p')
    a.label('tc_p2')
    a.sub('R6', 'R1', 'R2'); a.shl('R6', 2)                                  # spread
    a.li('R1', SPREAD0); a.sub('R6', 'R6', 'R1'); a.cmp('R6', '<', 0); a.movcc('R6', 'R7')
    a.li('R1', SPREAD_W); a.cmp('R1', '<', 'R6'); a.movcc('R6', 'R1')        # cq
    # EV = Tv - Sv (1/256 EV); Tv s16 at rec+0x14f (odd address: bytes), ISO code rec+0x135
    a.ldb('R0', 'P4', 0x14f); a.ldb('R1', 'P4', 0x150, signed=True); a.shl('R1', 8); a.or_('R0', 'R0', 'R1')
    a.ldb('R2', 'P4', 0x135)
    a.mov('R1', 'R2'); a.add7('R1', -4); a.cmp('R1', '<', 0); a.movcc('R1', 'R7')
    a.li('R3', 341); a.mul('R1', 'R3'); a.asr('R1', 2); a.li('R3', 174); a.add('R1', 'R1', 'R3')
    a.li('R3', -82); a.cmp('R2', '==', 1); a.movcc('R1', 'R3')
    a.sub('R0', 'R0', 'R1')
    a.li('R1', 256); a.sub('R0', 'R0', 'R1'); a.cmp('R0', '<', 0); a.movcc('R0', 'R7')
    a.li('R1', 1024); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')            # kq
    a.mul('R0', 'R6'); a.li('R1', 9); a.mul('R0', 'R1'); a.li('R1', 30720); a.add('R0', 'R0', 'R1')
    a.li('R1', 61440); a.li('R3', 0)
    a.label('tc_k')
    a.cmp('R1', '<=', 'R0'); a.if_cc('tc_k1', neg=True)
    a.sub('R0', 'R0', 'R1'); a.add7('R3', 1); a.jump_s('tc_k')
    a.label('tc_k1')                          # R3 = k
    if kd is None:
        a.li('R1', 20); a.li('R0', 5); a.cmp('R0', '<=', 'R3'); a.if_cc('tc_c', neg=True)
        a.li('R1', 35)
        a.label('tc_c')
        a.add('R3', 'R3', 'R1')               # C_k
    else:
        a.call(kd)                            # step 71: R3 = C of the level from k and the dark cells (P1 = hist, R7 = 0)
    a.ldb('R0', 'P4', 0x136, signed=True); a.li('R1', 20); a.cmp('R1', '<=', 'R0'); a.if_cc('tc_get', neg=True)
    a.stb('P4', 0x136, 'R3')                  # contrast byte for the BF561 (pf_tone marked it 开启 2x)
    a.label('tc_get')
    a.ld32('R0', 'FP', -0x84); a.ld32('R1', 'FP', -0x88)
    a.unlink(); a.pop(4, 3)
    a.jump_s('tt_add')
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    old = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) == OLD43]
    assert len(old) == 1 and old[0]['note'].startswith('第 43 步：tt_get')
    m['patches'].remove(old[0])
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= REG[0] or a0 >= REG[1], f'{p["addr"]} overlaps the code region'
    assert img[CAP_SITE - BASE:CAP_SITE - BASE + 4] == call_bytes(CAP_SITE, OLD43)
    for s in PLAY_SITES:
        assert img[s - BASE:s - BASE + 4] == call_bytes(s, OLD43)
    assert img[PF_TONE_2X - 4 - BASE:PF_TONE_2X + 4 - BASE] == bytes.fromhex('370802100060b305'), 'pf_tone changed'
    a = code(); c = a.assemble(); a.verify()
    assert len(c) <= REG[1] - REG[0]
    m['patches'].append({'file': 'BF547', 'addr': f'{REG[0]:#x}', 'orig': stock[REG[0] - BASE:REG[0] - BASE + len(c)].hex(),
                         'new': c.hex(), 'note': f'第 44 步：tt_get / tt_cap（{len(c)} 字节，放在没用的函数 0x60ff8；第 43 步 0x71160 的 tt_get 改回原厂）：小预览图和 DNG 回放用暗部高光细节的色调表；拍照时按测光格算「开启 2x」的强度档'})
    for s in PLAY_SITES:
        put(m, s, call_bytes(s, OLD43), call_bytes(s, a.labels['tt_get']), '第 44 步：tt_get 搬到 0x60ff8')
    put(m, CAP_SITE, call_bytes(CAP_SITE, OLD43), call_bytes(CAP_SITE, a.labels['tt_cap']), '第 44 步：改调 tt_cap（先算本张的强度档）')
    ci = Asm(PF_TONE_2X); ci.li('R0', C_MID); nb = ci.assemble(); ci.verify()
    put(m, PF_TONE_2X, bytes.fromhex('0060'), nb, f'第 44 步：开启 2x 先送中间档 {C_MID}，tt_cap 再按场景改')
    mdir = os.path.dirname(os.path.abspath(out_mod))
    assert m['replace']['LUTS/PROCESS/LUTS'] == LUTS_IN
    src = open(os.path.join(os.path.dirname(os.path.abspath(base_mod)), LUTS_IN), 'rb').read()
    open(os.path.join(mdir, LUTS_OUT), 'wb').write(make_luts(src))
    m['replace']['LUTS/PROCESS/LUTS'] = LUTS_OUT
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    for line in a.listing:
        print(line)
    print(f'code {REG[0]:#x}+{len(c)}/{REG[1] - REG[0]}; tt_get {a.labels["tt_get"]:#x} tt_cap {a.labels["tt_cap"]:#x} '
          f'tt_add {a.labels["tt_add"]:#x}; C_MID {C_MID}; wrote {out_mod}, {LUTS_OUT}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
