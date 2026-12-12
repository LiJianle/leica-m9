#!/usr/bin/env python3
"""Step 10: the m9-plus MENU switches are remembered across power cycles, on top of step 9
(tools/nrmod.py). Switches: 自动白平衡细调 (awb_on), 暗部高光细节 (tone_on), 热像素 (hot_on),
白平衡偏移 (wbs_val a, g), 高感降噪 (nr_on).

Where the camera keeps its settings (BF547 1.216, read from the code):
- settings_serialize (0x750a8) writes every field of the descriptor table 0x103ee4 as a TLV record:
  header {u32 checksum, u32 length, u32 version 0x23000, u32 entry count}, then entries
  {u16 tag, u16 length, data padded to 4}, then a zero word. It ends with CALL 0x77478 (finalise:
  length, count, checksum) at 0x751bc. settings_store (0x751c4) hands the record (buffer 0xc00 bytes)
  to the writer; power_final_halt (0x73060) stores synchronously at every power-off, and the record
  goes into the top-plate controller's non-volatile memory (0x000-0x8ff). Stock record: 0x8ac bytes.
- settings_deserialize (0x74f40) validates the record (0x7741c) and then looks every descriptor's tag
  up by number (0x77300: scan the entries, -7 if absent). Entries it does not ask for are skipped.

So: one extra entry, tag TAG (high nibble 0xf; stock tags are key | profile << 12 with profile 0..5),
4 bytes: bit 0 awb, bit 1 tone, bit 2 hot, bit 3 nr, byte 1 = WB shift a (s8), byte 2 = g (s8),
byte 3 = MAGIC. Record grows by 8 bytes to 0x8b4 (+ the zero word), still inside 0x900.
- 0x751bc CALL 0x77478 -> CALL ser_hook: append the entry (a failure is ignored), then tail-jump to
  0x77478 as before.
- 0x75030 "P2.H = 0x29" (common exit of settings_deserialize) -> CALL des_hook: if the stock part
  loaded (R7 >= 0) look the entry up; if present with MAGIC, set the switches (a, g out of -9..9 -> 0).
  Then do the displaced P2.H = 0x29.
- No entry (first start after flashing, or a record written by stock firmware) -> power-up defaults.
  高感降噪 now defaults to off (owner, 2026-12-11).
- Back to stock firmware: it ignores the entry and drops it at its next store; every stock setting
  stays as it was.
No new write path: the switches are saved by the stock power-off store, like every stock setting
(the stock firmware also saves only at power-off).

    python3 tools/persist.py work/unpacked/BF547 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu10.json
"""
import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import hotpatch
import infopatch
import menupatch
import nrmod
import wbshift

TAG = 0xf901
MAGIC = 0xa5
SER_SITE, FINALISE = 0x751bc, 0x77478
DES_SITE = 0x75030
TLV_PUT, TLV_GET = 0x773bc, 0x77300
NAMES = ['awb', 'tone', 'hot', 'nr']      # bit order in the entry; later steps append (pixfix: 'pix', bit 4)
STEP_NAME = '开关记忆（白平衡细调、暗部高光、热像素、白平衡偏移、高感降噪关机后保持；高感降噪首次默认关闭）'

nrmod.NR_DEFAULT = 0


def items(a):
    return nrmod.items(a)


def chain(L):
    return nrmod.chain(L)


def emit(a, L0, L6):
    nrmod.emit(a, L0, L6)
    a.align(4)
    names = list(NAMES)
    addr = {'awb': L0['awb_on'], 'tone': L0['tone_on']}

    def la_flag(reg, n):
        if n in addr:
            a.li(reg, addr[n])
        else:
            a.la(reg, n + '_on')

    # ---- serialise: CALL at 0x751bc; R0 = R4 = TLV context
    a.label('ser_hook')
    a.push(7)
    a.link(0x14)                               # [SP+0xc] = 4th argument, [SP+0x10] = the value
    a.mov('R7', 'R0')
    a.li('R1', MAGIC << 24)
    for bit, n in enumerate(names):
        la_flag('P0', n)
        a.ld32('R2', 'P0', 0)
        a.cmp('R2', '==', 0); a.if_cc(f'sh_s{bit}')
        a.li('R3', 1 << bit); a.or_('R1', 'R1', 'R3')
        a.label(f'sh_s{bit}')
    a.la('P0', 'wbs_val')
    a.li('R3', 0xff)
    a.ld32('R2', 'P0', 0); a.and_('R2', 'R2', 'R3'); a.shl('R2', 8); a.or_('R1', 'R1', 'R2')
    a.ld32('R2', 'P0', 4); a.and_('R2', 'R2', 'R3'); a.shl('R2', 16); a.or_('R1', 'R1', 'R2')
    a.st32('SP', 0x10, 'R1')
    a.mov('R0', 'SP'); a.add7('R0', 0x10); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R7'); a.li('R1', TAG); a.li('R2', 4)
    a.call(TLV_PUT)                            # result ignored: no room -> the stock record is written as before
    a.mov('R0', 'R7')
    a.unlink()
    a.pop(7)
    a.jump_l(FINALISE)

    # ---- deserialise: CALL at 0x75030; R4 = TLV context, R7 = result of the stock part (returned)
    a.label('des_hook')
    a.cmp('R7', '<', 0); a.if_cc('dh_out')
    a.link(0x14)
    a.mov('R0', 'SP'); a.add7('R0', 0x10); a.st32('SP', 0xc, 'R0')
    a.mov('R0', 'R4'); a.li('R1', TAG); a.li('R2', 4)
    a.call(TLV_GET)
    a.cmp('R0', '==', 0); a.if_cc('dh_un', neg=True)
    a.ld32('R1', 'SP', 0x10)
    a.mov('R0', 'R1'); a.lsr('R0', 24); a.li('R2', MAGIC); a.cmp('R0', '==', 'R2'); a.if_cc('dh_un', neg=True)
    for bit, n in enumerate(names):
        a.mov('R0', 'R1')
        if bit:
            a.lsr('R0', bit)
        a.li('R2', 1); a.and_('R0', 'R0', 'R2')
        la_flag('P0', n)
        a.st32('P0', 0, 'R0')
    a.la('P0', 'wbs_val')
    for k, sh in ((0, 16), (4, 8)):            # a = s8 byte 1, g = s8 byte 2
        a.mov('R0', 'R1'); a.shl('R0', sh); a.asr('R0', 24)
        a.li('R2', -9); a.cmp('R0', '<', 'R2'); a.if_cc(f'dh_z{k}')
        a.li('R2', 9); a.cmp('R2', '<', 'R0'); a.if_cc(f'dh_z{k}')
        a.jump_s(f'dh_st{k}')
        a.label(f'dh_z{k}'); a.li('R0', 0)
        a.label(f'dh_st{k}'); a.st32('P0', k, 'R0')
    a.label('dh_un')
    a.unlink()
    a.label('dh_out')
    a.hi('P2', 0x29)                           # the displaced instruction
    a.rts()


def model_pack(awb, tone, hot, nr, wa, wg, pix=0):
    return (MAGIC << 24) | ((wg & 0xff) << 16) | ((wa & 0xff) << 8) | awb | tone << 1 | hot << 2 | nr << 3 | pix << 4


def finish(img, L, out):
    out = nrmod.finish(img, L, out)
    out.append(infopatch.site_patch(img, SER_SITE, lambda c: c.call(FINALISE), lambda c: c.call(L['ser_hook']),
                                    '设置存储（settings_serialize 结尾）：先追加 m9-plus 开关记录（标签 0xf901，4 字节），再照原样收尾'))
    out.append(infopatch.site_patch(img, DES_SITE, lambda c: c.hi('P2', 0x29), lambda c: c.call(L['des_hook']),
                                    '设置读取（settings_deserialize 出口）：原厂部分读成功后，读回 m9-plus 开关记录（没有就用开机默认值）'))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('bf547')
    ap.add_argument('--mod')
    ap.add_argument('--out')
    args = ap.parse_args()
    fw_dir = os.path.dirname(os.path.abspath(args.bf547))
    img = open(args.bf547, 'rb').read()
    hotpatch.check_glyphs(fw_dir); wbshift.check_glyphs(fw_dir); nrmod.check_glyphs(fw_dir)
    a, org, out, n = hotpatch.patches(img, fw_dir, sys.modules[__name__])
    end = org + len(a.code)
    print(f'{n} BF547 instructions verified with objdump; step 7-10 code {org:#x}..{end:#x} ({len(a.code)} bytes), '
          f'{infopatch.GAP_END - end} bytes of the gap left')
    for k in ('ser_hook', 'des_hook', 'nr_on', 'hot_on', 'wbs_val'):
        print(f'  {k:9s} {a.labels[k]:#x}')
    if args.mod:
        m = json.load(open(args.mod))
        assert [(p['addr'], p['new']) for p in m['patches']] == [(p['addr'], p['new']) for p in infopatch.patches(img)[1]], \
            'mod.json patches differ from what infopatch builds now'
        m['name'] = (m['name'] + '；' + menupatch.STEP_NAME[6] + '；' + hotpatch.STEP_NAME + '；' + wbshift.STEP_NAME
                     + '；' + nrmod.STEP_NAME + '；' + STEP_NAME)
        m['patches'] = out
        m['replace'] = {'LUTS/PROCESS/LUTS': nrmod.LUTS_FILE}
        json.dump(m, open(args.out, 'w'), ensure_ascii=False, indent=1)
        print('wrote', args.out)


if __name__ == '__main__':
    main()
