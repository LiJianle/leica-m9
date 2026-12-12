#!/usr/bin/env python3
"""Step 20: 坏点屏蔽 (pixel mapping) switch moved off the lens-code byte.

The bug (steps 13..19): with the switch on, the BF547 sent settings byte 0x16 = 0xa5 to the BF561 as the
"switch on" flag. Byte 0x16 is the lens code: SetStructParameter copies it to L2+0x9bc and
GetVignettingData_T (bf0 0xfeb12866) looks the lens up in LUTS/PROCESS/LENS with it. 0xa5 has no LENS
entry, so every photo got the Uncoded lens shading (no vignetting / colour-shading correction) while the
switch was on. Makernote 0x3901 also recorded 0xa5. Switch off was not affected.

The fix (applied to a built mod, e.g. mod-menu19.json):
- BF547: 0x370ec (byte 0x16) goes back to stock. The flag now rides on settings byte 0xd, which the stock
  BF561 never reads and the hot-pixel switch (step 7) already uses: byte 0xd = 2 + 4 * hot + pix
  (2 = stock). The CALL at 0x370c2 (byte 0xd, was hot_hook) goes to the old pix_hook place, rewritten:
  R0 = 2 + 4 * hot_on + (pix_on & 1), R1 = 0, CC and all other registers unchanged.
- BF561 SetStructParameter (4 copies, the step-7 patch): the Blinker word L2+0x1dc without a dark frame
  becomes (W[job + 0xc] >> 9) - 2 = (byte 0xd >> 1) - 2: 2 or 3 -> -1 (off, stock), 6 or 7 -> 1 (on).
  Same 24 bytes; with byte 0xd = 2 every L2 byte equals stock.
- BF561 pix_wrap (4 copies): the switch is bit 0 of byte 0xd of the current job (g_CurrentProcessingSetti
  0xfeb1e064, the copy the core-A task makes before StartInterpolation and core B reads), no longer
  L2+0x9bc.

    python3 tools/pixflag.py BASE.json OUT.json      build
    python3 tools/pixflag.py test                    simulator tests (SetStructParameter, pix_wrap, pix_hook)
"""
import json
import os
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import hotpatch
import pixfix

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW = os.path.join(ROOT, 'work', 'unpacked')
BASE = 0x20000
CUR_JOB = 0xfeb1e064
HOT_SITE, PIX_SITE = 0x370c2, 0x370ec
SSP_NEW2 = bytes.fromhex('89e50800' '390c' '8fa5' '4f4e' 'f767' '0960' '3906' '07e67700' '0b06' 'c1b3')
SSP_TXT2 = ['R1 = B[P1 + 0x8] (X);', 'CC = R1 == -0x1;', 'R7 = W[P1 + 0xc] (Z);', 'R7 >>= 0x9;',
            'R7 += -0x2;', 'R1 = 0x1 (X);', 'IF !CC R7 = R1;', '[P0 + 0x1dc] = R7;', 'IF !CC R1 = R3;',
            '[P0 + 0x3c] = R1;']
STEP_NAME = '第 20 步：坏点屏蔽开关改走设置字节 0xd（不再占用镜头编码字节 0x16，开着时镜头暗角 / 偏色校正照常）'


def call_target(site, new_hex):
    hi, lo = struct.unpack('<HH', bytes.fromhex(new_hex))
    assert hi & 0xff00 == 0xe300, new_hex
    off = ((hi & 0xff) << 16) | lo
    if off & 0x800000:
        off -= 1 << 24
    return site + 2 * off


def old_pix_hook(org, pix_on):
    """the step-13 pix_hook (tools/pixfix.py emit), to check the bytes before overwriting them"""
    a = Asm(org)
    a.push(7, 3)
    a.li('P3', pix_on); a.ld32('R7', 'P3', 0)
    a.ldb('R0', 'P4', 0x1c, signed=True)
    a.cmp('R7', '==', 0); a.if_cc('pix_set', neg=True)
    a.li('R7', pixfix.FLAG_ON - 0x100); a.cmp('R0', '==', 'R7'); a.if_cc('pix_done', neg=True)
    a.add7('R0', -1)
    a.jump_s('pix_done')
    a.label('pix_set')
    a.lo('R0', pixfix.FLAG_ON); a.hi('R0', 0)
    a.label('pix_done')
    a.pop(7, 3); a.rts()
    return a.assemble()


def new_pix_hook(org, hot_on, pix_on):
    """replaces "R0 = 0x2 (X); R1 = 0x0 (X)" at 0x370c2: R0 = 2 + 4 * hot_on + (pix_on & 1), R1 = 0"""
    a = Asm(org)
    a.push(7, 3)
    a.li('P3', hot_on); a.ld32('R0', 'P3', 0); a.shl('R0', 2); a.add7('R0', 2)
    a.li('P3', pix_on); a.ld32('R7', 'P3', 0); a.li('R1', 1); a.and_('R7', 'R7', 'R1'); a.add('R0', 'R0', 'R7')
    a.li('R1', 0)
    a.pop(7, 3); a.rts()
    code = a.assemble(); a.verify()
    return code


def hot_on_addr(code, org):
    """hot_hook (tools/hotpatch.py): PUSH P5; P5.L/P5.H = hot_on; R0 = [P5] ... -> hot_on"""
    a = Asm(org); a.push(None, 5); a.la('P5', 'x'); a.label('x')
    n = len(a.assemble())
    lo = struct.unpack_from('<H', code, 2 + 2)[0]; hi = struct.unpack_from('<H', code, 2 + 6)[0]
    return hi << 16 | lo


def region_of(patches, addr, n=1):
    for p in patches:
        if p['file'] == 'BF547':
            a = int(p['addr'], 16)
            if a <= addr and addr + n <= a + len(p['new']) // 2:
                return p
    raise SystemExit(f'{addr:#x}: in no BF547 patch')


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    P = m['patches']
    img = open(os.path.join(FW, 'BF547'), 'rb').read()
    pix = [p for p in P if p['file'] == 'BF547' and int(p['addr'], 16) == PIX_SITE]
    hot = [p for p in P if p['file'] == 'BF547' and int(p['addr'], 16) == HOT_SITE]
    assert len(pix) == 1 and len(hot) == 1, 'base mod has no step-13 / step-7 site patches'
    pix_hook = call_target(PIX_SITE, pix[0]['new'])
    hot_hook = call_target(HOT_SITE, hot[0]['new'])
    # pix_on: the address in the old pix_hook's P3.L / P3.H pair
    host = region_of(P, pix_hook, 2)
    hb = bytearray.fromhex(host['new']); h0 = int(host['addr'], 16)
    lo = struct.unpack_from('<H', hb, pix_hook - h0 + 4)[0]; hi = struct.unpack_from('<H', hb, pix_hook - h0 + 8)[0]
    pix_on = hi << 16 | lo
    old = old_pix_hook(pix_hook, pix_on)
    assert bytes(hb[pix_hook - h0:pix_hook - h0 + len(old)]) == old, 'pix_hook bytes differ from step 13'
    hh = region_of(P, hot_hook, 24)
    hhb = bytes.fromhex(hh['new'])[hot_hook - int(hh['addr'], 16):][:24]
    hot_on = hot_on_addr(hhb, hot_hook)
    # PUSH P5; P5 = hot_on; R0 = [P5 + 0x0] (32-bit form); POP P5; R0 <<= 1; R0 += 2; R1 = 0; RTS
    ref = (bytes.fromhex('c5040de1') + struct.pack('<H', hot_on & 0xffff) + bytes.fromhex('4de1')
           + struct.pack('<H', hot_on >> 16) + bytes.fromhex('28e40000' '8504' '084f' '1064' '0160' '1000'))
    assert hhb[:len(ref)] == ref, 'hot_hook bytes differ from step 7'
    new = new_pix_hook(pix_hook, hot_on, pix_on)
    assert len(new) <= len(old), (len(new), len(old))
    hb[pix_hook - h0:pix_hook - h0 + len(old)] = new + bytes(len(old) - len(new))
    host['new'] = hb.hex()
    host['note'] += f'（第 20 步：{pix_hook:#x} 的 pix_hook 改写为设置字节 0xd = 2 + 4×热点 + 坏点屏蔽）'
    # 0x370ec back to stock (drop the patch), 0x370c2 -> the new pix_hook
    P.remove(pix[0])
    hot[0]['new'] = pixfix._call_enc(HOT_SITE, pix_hook).hex()
    hot[0]['note'] = ('拍照参数字节 0xd（原厂恒为 2，BF561 原厂不读）：2 + 4×每张修复热点 + 坏点屏蔽'
                      '（都关 = 2 = 原厂；第 20 步起坏点屏蔽不再改镜头编码字节 0x16）')
    # BF561 SetStructParameter
    n_ssp = 0
    for p in P:
        if p['file'].startswith('BF561/') and p['new'] == hotpatch.SSP_NEW.hex():
            p['new'] = SSP_NEW2.hex(); n_ssp += 1
            p['note'] = p['note'].split('：')[0] + ('：热点搜索开关字 L2+0x1dc：有暗帧 = 1；没有暗帧 = (设置字节 0xd >> 1) − 2'
                                                    '（原厂 2 → −1；BF547 送 2/3 关、6/7 开，最低位是坏点屏蔽）')
    assert n_ssp == 4, n_ssp
    # BF561 pix_wrap
    sites = {(s['dsp'], s['var0']): s for s in pixfix.bf561_sites(FW)}
    n_wrap = 0
    for p in P:
        if p['file'].startswith('BF561/') and p['note'].startswith('Process_DualOutputCorrec 变体 0'):
            dsp = p['file'].split('/')[1]
            s = [v for (d, v0), v in sites.items() if d == dsp and v['off'](v0, 4) == int(p['offset'], 16)]
            assert len(s) == 1, p['note']
            s = s[0]
            code0, w0, _ = pixfix.wrapper(s['var0'], s['cb'])
            assert p['new'] == code0.hex(), 'pix_wrap differs from step 13'
            code, w, _ = pixfix.wrapper(s['var0'], s['cb'], job=CUR_JOB)
            assert w == w0 and len(code) < 1198
            p['new'] = code.hex()
            p['orig'] = s['bytes'][s['var0'] - s['lo']:s['var0'] - s['lo'] + len(code)].hex()
            p['note'] = p['note'].replace('像素映射包装函数 pix_wrap', '坏点屏蔽包装函数 pix_wrap（第 20 步：开关读当前任务设置字节 0xd 的最低位）')
            n_wrap += 1
    assert n_wrap == 4, n_wrap
    check_ssp_text()
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'pix_hook {pix_hook:#x} ({len(new)} of {len(old)} bytes), hot_on {hot_on:#x}, pix_on {pix_on:#x}; '
          f'4 SetStructParameter + 4 pix_wrap; wrote {out_mod} ({len(P)} patches)')


def check_ssp_text():
    got = hotpatch.objdump_lines(SSP_NEW2, 0xfeb16828)
    assert got == SSP_TXT2, got


# ---------------------------------------------------------------- simulator tests
def test_ssp(tmp):
    import hottest
    n = 0
    for core in ('bf0', 'bf1'):
        stock = hottest.l2_bytes(core, hottest.SSP_ADDR, hottest.SSP_SIZE)
        i = stock.find(hotpatch.SSP_OLD)
        assert i > 0 and stock.count(hotpatch.SSP_OLD) == 1
        patched = stock[:i] + SSP_NEW2 + stock[i + len(SSP_NEW2):]

        def body(a):
            a.li('R7', 0x5a5a1234)
            a.li('R0', hottest.SETT); a.li('R1', hottest.L2); a.call(hottest.FN)
            a.li('P0', hottest.CAP); a.st32('P0', 4, 'R7')
        base = hottest.harness(body)
        for fmt in (2, 3):
            for b8 in (0xff, 0, 1, 0x80):
                for b9 in (1, 4, 16):
                    for bd in (2, 3, 6, 7):
                        for bc in (0, 2, 4):
                            sett = bytearray(range(0x40, 0x65))
                            sett[4], sett[8], sett[9], sett[0xc], sett[0xd] = fmt, b8, b9, bc, bd
                            res = []
                            for fn in (stock, patched):
                                img = bytearray(base)
                                img[hottest.FN - hottest.LO:hottest.FN - hottest.LO + len(fn)] = fn
                                img[hottest.SETT - hottest.LO:hottest.SETT - hottest.LO + 37] = sett
                                img[hottest.L2 - hottest.LO:hottest.L2 - hottest.LO + hottest.L2SIZE] = b'\xa5' * hottest.L2SIZE
                                l2, cap = hottest.run(bytes(img), tmp, [(hottest.L2, hottest.L2SIZE), (hottest.CAP, 8)])
                                assert cap[:4] == struct.pack('<I', 0x600d), 'did not finish'
                                assert cap[4:8] == struct.pack('<I', 0x5a5a1234), 'R7 not restored'
                                res.append(l2)
                            s, p = res
                            en_p = struct.unpack_from('<i', p, 0x1dc)[0]
                            diff = [k for k in range(hottest.L2SIZE) if s[k] != p[k]]
                            if bd in (6, 7) and b8 == 0xff:
                                assert en_p == 1 and set(diff) <= set(range(0x1dc, 0x1e0)), (core, fmt, b8, bd, diff)
                            else:
                                assert not diff, (core, fmt, b8, b9, bd, bc, diff)
                            assert struct.unpack_from('<i', s, 0x1dc)[0] == (-1 if b8 == 0xff else 1)
                            n += 1
    print(f'SetStructParameter: {n} 组，原厂 / 改版对比 OK（bf0、bf1；字节 0xd = 2/3 和原厂每个字节相同，6/7 只有 L2+0x1dc = 1）')


def test_hook(tmp):
    import hottest
    org, hot_on, pix_on = 0x30000, 0x30100, 0x30104
    code = new_pix_hook(org, hot_on, pix_on)
    n = 0
    for hot in (0, 1):
        for pix in (0, 1, 3):
            for cc in (0, 1):
                def body(a, cc=cc):
                    a.li('P3', 0x33333333); a.li('P4', 0x44444444); a.li('P5', 0x12345678)
                    a.li('R7', 0x77777777); a.li('R1', 0x55); a.li('R2', 0x66)
                    a.li('R3', cc); a.cmp('R3', '==', 1)
                    a.call(org)
                    a.li('P0', hottest.CAP + 8); a.st32('P0', 0, 'R0'); a.st32('P0', 4, 'R1'); a.st32('P0', 8, 'R2')
                    a.mov('R3', 'P5'); a.st32('P0', 12, 'R3'); a.mov('R3', 'P3'); a.st32('P0', 20, 'R3')
                    a.mov('R3', 'P4'); a.st32('P0', 24, 'R3'); a.st32('P0', 28, 'R7')
                    a.li('R3', 0); a.if_cc('c1'); a.jump_s('c0')
                    a.label('c1'); a.li('R3', 1)
                    a.label('c0'); a.st32('P0', 16, 'R3')
                img = hottest.harness(body)
                img[org - hottest.LO:org - hottest.LO + len(code)] = code
                struct.pack_into('<II', img, hot_on - hottest.LO, hot, pix)
                cap, = hottest.run(bytes(img), tmp, [(hottest.CAP, 40)])
                done, _, r0, r1, r2, p5, ccout, p3, p4, r7 = struct.unpack('<10I', cap)
                want = 2 + 4 * hot + (pix & 1)
                assert done == 0x600d and (r0, r1, r2, p5, ccout, p3, p4, r7) == \
                    (want, 0, 0x66, 0x12345678, cc, 0x33333333, 0x44444444, 0x77777777), (hot, pix, cc, r0, r1, ccout)
                n += 1
    print(f'pix_hook: {n} 组 OK（R0 = 2 + 4×热点 + 坏点屏蔽，R1 = 0，CC 和其他寄存器不变）')


def test_wrap():
    """pixfix.test with the flag in a job copy at DATA + 0x80000 instead of L2+0x9bc"""
    arch = pixfix.DATA + 0x100000
    job = pixfix.DATA + 0x80000
    s0 = [s for s in pixfix.bf561_sites(FW) if s['dsp'] == 'bf0' and s['core'] == '核 A'][0]
    code, wrap, _ = pixfix.wrapper(s0['var0'], s0['cb'], arch=arch, job=job)
    stub = pixfix._stub(s0['cb'])
    pts = pixfix.points()
    gm = pixfix.gainmap(pts)
    B = pixfix.DATA
    desc = bytes(range(1, pixfix.DESC + 1))

    def archive(gmap):
        d = bytearray(0x40 + len(gmap))
        struct.pack_into('<4sII', d, 0, b'PWAD', 4, 12)
        struct.pack_into('<II8s', d, pixfix.DIR_GAINMAP, 0x40, len(gmap), b'GAINMAP\0')
        d[0x40:] = gmap
        return bytes(d)
    args = (B, 1450, 2633, 0xfffffa56, 0)
    fails = 0
    # byte 0xd: 2 / 6 off, 3 / 7 on; L2+0x9bc (old flag place) set to 0xa5 or 0 to show it is ignored
    for bd, old, want in ((2, 0, 1), (3, 0, 2), (6, 0, 1), (7, 0, 2), (2, 0xa5, 1), (3, 0xa5, 2)):
        jb = bytearray(68); jb[0xd] = bd; jb[0x16] = 0xd9
        secs = [(pixfix.HARN, pixfix._harness(wrap, args)), (s0['var0'], code), (s0['cb'], stub), (B, desc),
                (B + pixfix.FLAG_OFF_B, bytes([old])), (job, bytes(jb)), (arch, archive(gm)), (pixfix.STUB_LOG, bytes(4))]
        mem = pixfix.sim(secs)
        ok = struct.unpack_from('<I', mem, pixfix.CAP + 4)[0] == 0x600d
        regs = struct.unpack_from('<10I', mem, pixfix.CAP + 8)
        n = struct.unpack_from('<I', mem, pixfix.STUB_LOG)[0]
        errs = []
        if not ok: errs.append('没跑完')
        if regs[0] != 0x1234: errs.append(f'R0 {regs[0]:#x}')
        for (r, v), got in zip(pixfix.SENT.items(), regs[1:8]):
            if got != v: errs.append(f'{r} {got:#x}')
        if n != want: errs.append(f'调用 {n} 次（应 {want}）')
        print(f'  字节 0xd = {bd}，旧标志位 {old:#04x}：调用 {n} 次  ' + ('OK' if not errs else '失败: ' + '; '.join(errs)))
        fails += bool(errs)
    print(f'pix_wrap（读当前任务字节 0xd）：{fails} 组失败，{len(code)} 字节')
    return fails


if __name__ == '__main__':
    if sys.argv[1:2] == ['test']:
        check_ssp_text()
        with tempfile.TemporaryDirectory() as tmp:
            test_hook(tmp)
            f = test_wrap()
            test_ssp(tmp)
        sys.exit(1 if f else 0)
    build(sys.argv[1], sys.argv[2])
