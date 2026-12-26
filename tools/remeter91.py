#!/usr/bin/env python3
"""Step 91 (the owner, 2026-12-20): 二次测光 part 1 = DNG only. Shutter, aperture, ISO and the RAW data do not change.

The owner: 「我们可以弄一个后期二次测光功能，不改变拍摄时的光圈快门iso，就是拍完后二次测光来调整曝光数值，影响dng的曝光参数以及
出来的jpg的曝光，可以测光范围稍微大一点」「打开这个功能就生效就行了」「最多可以调整 1.5 档」, picked algorithm A 拉齐平均
(docs/remeter-research.md). This step writes the correction into the DNG BaselineExposure tag only; the JPG comes in a later
step (image chip), after this one has been checked on the camera (the comparison also calibrates the grid scale).

- MENU bottom row 35 「二次测光」 关闭 / 开启 (item ID, the stock 关闭 / 开启 options of our other switches). Default 关闭.
  Saved at power-off (bit 20 of the live word of record 0xf903) and in user profiles / the C profile (bit 7 of the profile
  word, magic 0x5b): the pack / unpack entries 0xcaf64 / 0xcaffe jump to rm_pack / rm_unpack, which call the step-45
  functions first. Reset (0x75584) turns it off.
- After the white balance (end of thumbproc_compute_awb, 0xb023c CALL hl_end -> CALL rm_end): when on, rm_calc measures the
  shot's own 30 x 20 FPGA grid (tools/remeter91model.py, bit-exact) and adds c8 / 256 EV to the record's BaselineExposure:
  num [rec + 0x494] += (c8 * den [rec + 0x498]) >> 8. acqrec_fill_exposure_data (0x37600) fills that rational for every
  shot before readout (stock -500 / 1000); dng_write_ifd0_tags writes it from info + 0x134 = rec + 0x494 (info = rec + 0x360).
  The DNG header is built after this point: the stock AsShotNeutral (rec + 0x408.., written a few instructions earlier in
  the same function) reaches the DNG the same way. Then hl_end as before.
- Not changed: JPG, LCD preview and playback thumbnail, EXIF exposure values, the RAW data.

New code in free dead code (tools/freespace.py), each piece < 180 bytes.

    python3 tools/remeter91.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from infocells import call_target
from pixopts import ROOT, built_image, put
from freespace import free
import remeter91model as RM

BASE = 0x20000
STEP_NAME = '第 91 步：二次测光（第一部分，只改 DNG 的基准曝光；MENU 最下面「二次测光」开关，默认关闭）'
T8 = 2590                                    # median m8 of the owner's 459 aperture-priority shots (remeter91model)
ID = 0x10fe
TABLE, ROW = 0x2aec8, 35
OPTS_ONOFF = 0x27e04
GRIDP, GRID_OFF, GRID_STEP = 0xe30cc, 0x2be300, 0xe80
AWB_END = 0xb023c                            # CALL hl_end (step 51), R0 = rec, P3 = thumbproc object
PACK, UNPACK = 0xcaf64, 0xcaffe              # JUMP.L fm_pack / fm_unpack (step 45)
LIVE_CALL = 0xcb8f6                          # pf_ser: CALL fm_live
DES_SITE, RESET_SITE = 0x75030, 0x75584
GET_SITE, DISP_SITE = 0x42530, 0x42854
PF_LIVE, LIVE_MAGIC, PROF_MAGIC = 0xcb9e4, 0x7c, 0x5b
LIVE_BIT, PROF_BIT = 20, 7
LABEL = 'Re-metering'
TEXTS = {'zh_s': {LABEL: '二次测光'}, 'zh': {LABEL: '二次測光'}}


def chunks(G):
    def data(a):
        a.align(4)
        a.label('rm_on'); a.data(bytes(4))
        a.label('rm_last'); a.data(bytes(4))
        a.label('rm_lt'); a.data(bytes(RM.LT))
        a.label('s_label'); a.data(LABEL.encode() + b'\0')

    def log(a):                              # R0 = v -> R0 = L (1/16 EV); uses R1, R2, P0, P1
        a.label('rm_log')
        a.li('R1', 1); a.cmp('R0', '<', 'R1'); a.movcc('R0', 'R1')
        a.li('R1', 0x3fff); a.cmp('R1', '<', 'R0'); a.movcc('R0', 'R1')
        a.li('R1', 0); a.li('R2', 64)
        a.label('lg_l')
        a.cmp('R0', '<', 'R2'); a.if_cc('lg_d')
        a.lsr('R0', 1); a.add7('R1', 16); a.jump_s('lg_l')
        a.label('lg_d')
        a.mov('P0', 'R0'); a.li('P1', G['rm_lt']); a.add('P0', 'P0', 'P1'); a.ldb('R0', 'P0', 0)
        a.add('R0', 'R0', 'R1'); a.rts()

    def hist(a):                             # P5 = green of cell 0, R5 = black, P4 = 256 x u16 histogram
        a.label('rm_hist')
        a.link(0)
        a.mov('P0', 'P4'); a.li('R0', 0); a.li('R4', 128)
        a.label('hz_l')
        a.st32('P0', 0, 'R0'); a.add7('P0', 4); a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('hz_l', neg=True)
        a.li('R4', 600)
        a.label('h_l')
        a.ldw('R0', 'P5', 0); a.add7('P5', 6); a.sub('R0', 'R0', 'R5')
        a.call(G['rm_log'])
        a.shl('R0', 1); a.mov('P0', 'R0'); a.add('P0', 'P0', 'P4')
        a.ldw('R1', 'P0', 0); a.add7('R1', 1); a.stw('P0', 0, 'R1')
        a.add7('R4', -1); a.cmp('R4', '==', 0); a.if_cc('h_l', neg=True)
        a.unlink(); a.rts()

    HI = 'R6' if RM.NEW else 'R5'            # upper clamp of the mean (step 101: P98; R5 is the median then)

    def stat(a):                             # P4 = histogram -> R4 P10, R5 P90, R6 P98, R7 sum of clamped L
        a.label('rm_stat')
        a.li('R0', 0); a.li('R1', 0); a.mov('P0', 'P4'); a.li('R4', -1); a.li('R5', -1); a.li('R6', -1)
        a.label('s_l')
        a.ldw('R2', 'P0', 0); a.add7('P0', 2); a.add('R0', 'R0', 'R2')
        for reg, k, lab in (('R4', RM.K10, 's_1'), ('R5', RM.K90, 's_2')):
            a.li('R3', k); a.cmp('R3', '<', 'R0'); a.if_cc(lab, neg=True)
            a.cmp(reg, '<', 0); a.if_cc(lab, neg=True)
            a.mov(reg, 'R1')
            a.label(lab)
        a.li('R3', RM.K98); a.cmp('R3', '<', 'R0'); a.if_cc('s_d')
        a.add7('R1', 1); a.jump_s('s_l')
        a.label('s_d')
        a.mov('R6', 'R1')
        a.li('R7', 0); a.li('R1', 0); a.mov('P0', 'P4'); a.li('R3', 256)
        a.label('t_l')
        a.ldw('R2', 'P0', 0); a.add7('P0', 2)
        a.mov('R0', 'R1'); a.cmp('R0', '<', 'R4'); a.movcc('R0', 'R4'); a.cmp(HI, '<', 'R0'); a.movcc('R0', HI)
        a.mul('R0', 'R2'); a.add('R7', 'R7', 'R0')
        a.add7('R1', 1); a.cmp('R1', '<', 'R3'); a.if_cc('t_l')
        a.rts()

    def calc(a):                             # R0 = rec -> R0 = c8 (1/256 EV); keeps R4-R7, P3-P5
        a.label('rm_calc')
        a.push(4, 4); a.link(0x208)
        a.mov('P2', 'R0'); a.ldw('R5', 'P2', 0x4c); a.st32('FP', -0x204, 'R5')
        a.li('P0', GRIDP); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('c_z')
        a.ld32('R1', 'P2', 0x35c); a.li('R2', GRID_STEP); a.mul('R1', 'R2'); a.add('R0', 'R0', 'R1')
        a.li('R1', GRID_OFF + 2); a.add('R0', 'R0', 'R1'); a.mov('P5', 'R0')
        a.mov('P4', 'FP'); a.li('P1', -0x200); a.add('P4', 'P4', 'P1')
        a.call(G['rm_hist']); a.call(G['rm_stat'])
        a.mov('R0', 'R7'); a.li('R1', 1748); a.mul('R0', 'R1'); a.lsr('R0', 16)
        a.li('R1', T8); a.sub('R1', 'R1', 'R0')
        a.li('R2', RM.LIM8); a.cmp('R2', '<', 'R1'); a.movcc('R1', 'R2')
        a.li('R2', -RM.LIM8); a.cmp('R1', '<', 'R2'); a.movcc('R1', 'R2')
        a.cmp('R1', '<=', 0); a.if_cc('c_d')
        a.mov('R7', 'R1'); a.ld32('R0', 'FP', -0x204)
        a.call(G['rm_cap']); a.jump_s('c_d')
        a.label('c_z')
        a.li('R1', 0)
        a.label('c_d')
        a.mov('R0', 'R1')
        a.unlink(); a.pop(4, 4); a.rts()

    def cap(a):                              # R0 = black, R6 = P98, R7 = x8 > 0 -> R1 = min(x8, highlight room); keeps R4-R7
        a.label('rm_cap')
        a.link(0)
        a.li('R1', 15883); a.sub('R0', 'R1', 'R0'); a.li('R1', 9011); a.mul('R0', 'R1'); a.asr('R0', 14)
        a.call(G['rm_log'])
        a.sub('R0', 'R0', 'R6'); a.li('R1', 0); a.cmp('R0', '<', 'R1'); a.movcc('R0', 'R1'); a.shl('R0', 4)
        a.mov('R1', 'R7'); a.cmp('R0', '<', 'R1'); a.movcc('R1', 'R0')
        a.unlink(); a.rts()

    def end(a):                              # CALL at 0xb023c: R0 = rec, P3 = thumbproc object -> hl_end (step 51)
        a.label('rm_end')
        a.li('P0', G['rm_on']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('e_go')
        a.push(7, 5); a.link(0xc)
        a.mov('P5', 'R0')
        a.call(G['rm_calc'])
        a.li('P0', G['rm_last']); a.st32('P0', 0, 'R0')
        a.ld32('R1', 'P5', 0x498); a.mul('R1', 'R0'); a.asr('R1', 8)
        a.ld32('R2', 'P5', 0x494); a.add('R2', 'R2', 'R1'); a.st32('P5', 0x494, 'R2')
        a.mov('R0', 'P5')
        a.unlink(); a.pop(7, 5)
        a.label('e_go')
        a.jump_l(G['hl_end'])

    def ui(a):                               # MENU get (R0 obj, R1 id, R2 -> u32) / set (R2 value)
        a.label('rm_get')
        a.li('R3', ID); a.cmp('R1', '==', 'R3'); a.if_far(G['prev_get'], neg=True)
        a.li('P0', G['rm_on']); a.ld32('R3', 'P0', 0); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3')
        a.li('R0', 0); a.rts()
        a.label('rm_disp')
        a.li('R3', ID); a.cmp('R1', '==', 'R3'); a.if_far(G['prev_disp'], neg=True)
        a.li('R3', 0); a.cmp('R2', '==', 0); a.if_cc('ds_s'); a.li('R3', 1)
        a.label('ds_s')
        a.li('P0', G['rm_on']); a.st32('P0', 0, 'R3')
        a.li('R0', 0); a.rts()

    def prof(a):                             # profile word: bit 7 (magic 0x5b)
        a.label('rm_pack')
        a.link(0); a.call(G['fm_pack']); a.unlink()
        a.li('P0', G['rm_on']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('pk_r')
        a.li('R1', 1 << PROF_BIT); a.or_('R0', 'R0', 'R1')
        a.label('pk_r'); a.rts()
        a.label('rm_unpack')
        a.push(7); a.link(0); a.mov('R7', 'R0'); a.call(G['fm_unpack']); a.unlink()
        a.mov('R1', 'R7'); a.lsr('R1', 24); a.li('R2', PROF_MAGIC); a.cmp('R1', '==', 'R2'); a.if_cc('up_r', neg=True)
        a.mov('R1', 'R7'); a.lsr('R1', PROF_BIT); a.li('R2', 1); a.and_('R1', 'R1', 'R2')
        a.li('P0', G['rm_on']); a.st32('P0', 0, 'R1')
        a.label('up_r'); a.pop(7); a.rts()

    def live(a):                             # live word of record 0xf903: bit 20 (magic 0x7c); reset -> off
        a.label('rm_live')
        a.link(0); a.call(G['fm_live']); a.unlink()
        a.li('P0', G['rm_on']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('lv_r')
        a.li('R1', 1 << LIVE_BIT); a.or_('R0', 'R0', 'R1')
        a.label('lv_r'); a.rts()
        a.label('rm_des')                    # keeps P2, R4, R7 (the caller's)
        a.link(0xc); a.call(G['prev_des']); a.unlink()
        a.cmp('R7', '<', 0); a.if_cc('dz_r')
        a.li('P0', PF_LIVE); a.ld32('R1', 'P0', 0); a.mov('R0', 'R1'); a.lsr('R0', 24); a.li('R2', LIVE_MAGIC); a.cmp('R0', '==', 'R2'); a.if_cc('dz_r', neg=True)
        a.lsr('R1', LIVE_BIT); a.li('R2', 1); a.and_('R1', 'R1', 'R2')
        a.li('P0', G['rm_on']); a.st32('P0', 0, 'R1')
        a.label('dz_r'); a.rts()
        a.label('rm_reset')
        a.link(0); a.call(G['prev_reset']); a.unlink()
        a.li('P0', G['rm_on']); a.li('R0', 0); a.st32('P0', 0, 'R0'); a.rts()

    return [('rm_data', data), ('rm_log', log), ('rm_hist', hist), ('rm_stat', stat), ('rm_calc', calc), ('rm_cap', cap), ('rm_end', end),
            ('rm_ui', ui), ('rm_prof', prof), ('rm_live', live)]


LABELS = ('rm_on', 'rm_last', 'rm_lt', 's_label', 'rm_log', 'rm_hist', 'rm_stat', 'rm_calc', 'rm_cap', 'rm_end', 'rm_get', 'rm_disp',
          'rm_pack', 'rm_unpack', 'rm_live', 'rm_des', 'rm_reset')


def place(G0, regions):
    G = dict(G0, **{k: 0x100000 for k in LABELS})
    for _ in range(3):
        rs = [list(r) for r in regions]; out = []; newG = dict(G)
        for name, emit in chunks(G):
            probe = Asm(0x100000); emit(probe); n = len(probe.assemble())
            for r in sorted(rs, key=lambda r: r[1] - r[0]):
                lo = r[0] + (-r[0]) % 4
                if lo + n <= r[1]:
                    a = Asm(lo); emit(a); code = a.assemble(); a.verify(); assert len(code) == n, name
                    out.append((lo, code, a, name)); r[0] = lo + n
                    newG.update({k: v for k, v in a.labels.items() if k in LABELS})
                    break
            else:
                raise SystemExit(f'no room for {name} ({n} bytes)')
        if newG == G:
            return out, G
        G = newG
    raise SystemExit('placement did not settle')


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    word = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    assert struct.unpack_from('<8I', img, TABLE + 32 * ROW - BASE) == (0, 0, 1, 0, 0, 0, 0, 0)
    assert struct.unpack_from('<8I', img, TABLE + 32 * (ROW + 1) - BASE) == (0, 0, 1, 0, 0, 0, 0, 0)
    assert struct.unpack_from('<8I', img, 0x423a4 - BASE)[1] == 0x10f4 and word(0x423a4 + 20) == OPTS_ONOFF   # 高 ISO 降噪 row
    assert img[LIVE_CALL + 1 - BASE] == 0xe3 and img[AWB_END + 1 - BASE] == 0xe3 and img[DES_SITE + 1 - BASE] == 0xe3
    for x in (PACK, UNPACK, RESET_SITE, GET_SITE, DISP_SITE):
        assert img[x + 1 - BASE] == 0xe2, hex(x)
    G0 = {'hl_end': call_target(img, AWB_END), 'fm_pack': call_target(img, PACK), 'fm_unpack': call_target(img, UNPACK),
          'fm_live': call_target(img, LIVE_CALL), 'prev_des': call_target(img, DES_SITE), 'prev_reset': call_target(img, RESET_SITE),
          'prev_get': call_target(img, GET_SITE), 'prev_disp': call_target(img, DISP_SITE)}
    assert G0['hl_end'] == 0x473d4, hex(G0['hl_end'])
    # the live word: pf_ser ORs magic 0x7c into it and stores it at PF_LIVE
    assert at(img, LIVE_CALL + 4, 2) == bytes.fromhex('0420') and at(img, 0xcb906, 4) == bytes.fromhex('41e1007c')
    assert at(img, 0xcb90c, 8) == bytes.fromhex('08e1e4b948e10c00')
    out, G = place(G0, free(base_mod, 32))
    total = 0
    for lo, code, a, name in out:
        assert at(img, lo, len(code)) == at(stock, lo, len(code)), hex(lo)
        assert not any(p < lo + len(code) and lo < q for p, q in spans), hex(lo)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 91 步：{name}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
        total += len(code)
    print('placed', total, 'bytes:', ', '.join(f'{n}@{lo:#x}+{len(c)}' for lo, c, _, n in out))

    def change(addr, nb, note):
        old = at(img, addr, len(nb))
        if any(p <= addr < q for p, q in spans):
            put(m, addr, old, nb, '第 91 步：' + note)
        else:
            assert old == at(stock, addr, len(nb)), hex(addr)
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 91 步：' + note})

    def site(addr, emit, note):
        c = Asm(addr); emit(c); nb = c.assemble(); c.verify(); assert len(nb) == 4; change(addr, nb, note)

    site(AWB_END, lambda c: c.call(G['rm_end']), '白平衡算完后先经过 rm_end（二次测光，改记录里的基准曝光），再到 hl_end')
    site(PACK, lambda c: c.jump_l(G['rm_pack']), '个人设定打包：先 fm_pack，再加二次测光（位 7）')
    site(UNPACK, lambda c: c.jump_l(G['rm_unpack']), '个人设定解包：先 fm_unpack，再读二次测光（位 7）')
    site(LIVE_CALL, lambda c: c.call(G['rm_live']), '关机保存：记录 0xf903 的字加二次测光（位 20）')
    site(DES_SITE, lambda c: c.call(G['rm_des']), '开机读回：先原来的链，再读二次测光')
    site(RESET_SITE, lambda c: c.jump_l(G['rm_reset']), '恢复默认：二次测光关闭')
    site(GET_SITE, lambda c: c.jump_l(G['rm_get']), 'MENU 取值先经过 rm_get（二次测光）')
    site(DISP_SITE, lambda c: c.jump_l(G['rm_disp']), 'MENU 设值先经过 rm_disp（二次测光）')
    change(TABLE + 32 * ROW, struct.pack('<8I', G['s_label'], ID, 0, 6, 0, OPTS_ONOFF, 0, 0), 'MENU 第 35 行「二次测光」')
    for lang, t in TEXTS.items():
        m['text_add'].setdefault(lang, {}).update(t)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    return G


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    G = build(sys.argv[1], sys.argv[2])
    print({k: hex(v) for k, v in G.items()})
