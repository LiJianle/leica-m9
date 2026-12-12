#!/usr/bin/env python3
"""Run the step-7 hot-pixel code (tools/hotpatch.py) in the GDB Blackfin simulator.

1. BF561 SetStructParameter (whole function, 292 bytes, position independent): stock and patched copies
   run on the same settings blocks; the decoded L2 block must be identical in every byte, except
   L2+0x1dc when settings byte 0xd = 4 and there is no dark frame (then 1 instead of -1).
2. BF561 Set snippet (16 bytes at 0xfeb169ba): stock and patched, for L2+0x3c in 0..2 and L2+0x1dc
   values; R0 (the value stored to L2+0x1dc) must match the rule.
3. BF547 hot_hook: R0 = 2 / 4 for switch 0 / 1, R1 = 0, CC and the other registers unchanged.

    python3 tools/hottest.py
"""
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import bf561
import hotpatch
from awbtest import SIM, OBJCOPY, FIS, PROM

LO, HI = 0x20000, 0x100000
FN, SETT, L2, CAP, STACK = 0x30000, 0xe0000, 0xe1000, 0xe4000, 0xfe000
L2SIZE = 0xa00
SSP_ADDR, SSP_SIZE = 0xfeb167e0, 292
SET_ADDR = 0xfeb169ba


def l2_bytes(core, addr, n):
    for o, a, count, flags, data in bf561.blocks(core):
        if data is not None and a <= addr and addr + n <= a + count:
            return data[addr - a:addr - a + n]
    raise KeyError(hex(addr))


def run(img, tmp, dumps):
    raw, elf = os.path.join(tmp, 'img.bin'), os.path.join(tmp, 'img.elf')
    open(raw, 'wb').write(img)
    subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address',
                    f'.data={LO:#x}', '--rename-section', '.data=.text,alloc,load,code,contents',
                    '--set-start', f'{LO:#x}', raw, elf], check=True)
    dump = os.path.join(tmp, 'ddr.bin')
    if os.path.exists(dump):
        os.remove(dump)
    env = dict(os.environ, M9_MAX_INSNS='200000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
               M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'),
               M9_RTC=os.path.join(tmp, 'rtc.txt'))
    r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=120, env=env)
    if not os.path.exists(dump):
        raise SystemExit(f'no dump; rc {r.returncode}: {r.stderr[-600:]!r}')
    with open(dump, 'rb') as f:
        out = []
        for addr, n in dumps:
            f.seek(addr); out.append(f.read(n))
    return out


def harness(body):
    a = Asm(LO)
    a.li('P0', STACK); a.mov('SP', 'P0')
    body(a)
    a.li('P0', CAP); a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    img = bytearray(HI - LO)
    img[0:len(code)] = code
    return img


def test_ssp(tmp):
    n = 0
    for core in ('bf0', 'bf1'):
        stock = l2_bytes(core, SSP_ADDR, SSP_SIZE)
        i = stock.find(hotpatch.SSP_OLD)
        assert i > 0 and stock.count(hotpatch.SSP_OLD) == 1
        patched = stock[:i] + hotpatch.SSP_NEW + stock[i + len(hotpatch.SSP_NEW):]

        def body(a):
            a.li('R7', 0x5a5a1234)
            a.li('R0', SETT); a.li('R1', L2); a.call(FN)
            a.li('P0', CAP); a.st32('P0', 4, 'R7')
        base = harness(body)
        for fmt in (2, 3):
            for b8 in (0xff, 0, 1, 0x80):
                for b9 in (1, 4, 9, 16):
                    for bd in (2, 4, 0):
                        sett = bytearray(range(0x40, 0x65))          # 37 bytes of varied content
                        sett[4], sett[8], sett[9], sett[0xd] = fmt, b8, b9, bd
                        res = []
                        for fn in (stock, patched):
                            img = bytearray(base)
                            img[FN - LO:FN - LO + len(fn)] = fn
                            img[SETT - LO:SETT - LO + 37] = sett
                            img[L2 - LO:L2 - LO + L2SIZE] = b'\xa5' * L2SIZE
                            l2, cap = run(bytes(img), tmp, [(L2, L2SIZE), (CAP, 8)])
                            assert cap[:4] == struct.pack('<I', 0x600d), 'did not finish'
                            assert cap[4:8] == struct.pack('<I', 0x5a5a1234), 'R7 not restored'
                            res.append(l2)
                        s, p = res
                        en_s, en_p = struct.unpack_from('<i', s, 0x1dc)[0], struct.unpack_from('<i', p, 0x1dc)[0]
                        diff = [k for k in range(L2SIZE) if s[k] != p[k]]
                        if bd == 2:
                            assert not diff, (core, fmt, b8, b9, bd, diff)
                        elif b8 == 0xff:
                            assert en_s == -1 and en_p == bd - 3 and set(diff) <= set(range(0x1dc, 0x1e0)), (core, fmt, b8, bd, diff)
                        else:
                            assert not diff, (core, fmt, b8, bd, diff)
                        assert en_s == (-1 if b8 == 0xff else 1)
                        n += 1
    print(f'SetStructParameter: {n} cases, stock vs patched OK (bf0, bf1)')


def test_set(tmp):
    n = 0
    for code, is_new in ((hotpatch.SET_OLD, False), (hotpatch.SET_NEW, True)):
        for m3c in (0, 1, 2):
            for v1dc in (-1, 1, 0):
                def body(a, m3c=m3c, v1dc=v1dc):
                    a.li('P5', L2)
                    a.li('R0', m3c); a.st32('P5', 0x3c, 'R0')
                    a.li('R0', v1dc); a.st32('P5', 0x1dc, 'R0')
                    a.li('R1', 0x777); a.li('R0', 0x999)
                    a.jump_l(FN)
                img = harness(body)
                # after the 16-byte snippet: store R0 and jump back to the harness tail
                t = Asm(FN + 16)
                t.li('P0', CAP); t.st32('P0', 4, 'R0'); t.li('R0', 0x600d); t.st32('P0', 0, 'R0')
                t.label('h'); t.jump_s('h')
                tail = t.assemble(); t.verify()
                img[FN - LO:FN - LO + 16] = code
                img[FN + 16 - LO:FN + 16 - LO + len(tail)] = tail
                cap, = run(bytes(img), tmp, [(CAP, 8)])
                done, r0 = struct.unpack('<Ii', cap)
                assert done == 0x600d
                stock_rule = 0 if m3c in (0, 2) else -1
                want = (v1dc if m3c == 1 else 0) if is_new else stock_rule
                assert r0 == want, (is_new, m3c, v1dc, r0)
                if is_new and v1dc == -1:
                    assert r0 == stock_rule
                n += 1
    print(f'Set snippet: {n} cases OK (with the stock value -1 from SetStructParameter it equals stock)')


def test_hook(tmp):
    img0 = open(os.path.join(hotpatch.ROOT, 'work/unpacked/BF547'), 'rb').read()
    a7, org, out, n = hotpatch.patches(img0, os.path.join(hotpatch.ROOT, 'work/unpacked'))
    code = a7.assemble(); L = a7.labels
    for sw in (0, 1):
        for cc in (0, 1):
            def body(a, cc=cc):
                a.li('P5', 0x12345678); a.li('R1', 0x55); a.li('R2', 0x66)
                a.li('R3', cc); a.cmp('R3', '==', 1)
                a.call(L['hot_hook'])
                a.li('P0', CAP + 8); a.st32('P0', 0, 'R0'); a.st32('P0', 4, 'R1'); a.st32('P0', 8, 'R2')
                a.mov('R3', 'P5'); a.st32('P0', 12, 'R3')
                a.li('R3', 0); a.if_cc('c1'); a.jump_s('c0')
                a.label('c1'); a.li('R3', 1)
                a.label('c0'); a.st32('P0', 16, 'R3')
            img = harness(body)
            img[org - LO:org - LO + len(code)] = code
            struct.pack_into('<I', img, L['hot_on'] - LO, sw)
            cap, = run(bytes(img), tmp, [(CAP, 28)])
            done, _, r0, r1, r2, p5, ccout = struct.unpack('<7I', cap)
            assert done == 0x600d and (r0, r1, r2, p5, ccout) == (2 + 2 * sw, 0, 0x66, 0x12345678, cc), \
                (sw, cc, r0, r1, r2, hex(p5), ccout)
    print('hot_hook: R0 = 2 (off) / 4 (on), R1 = 0, R2, P5, CC unchanged: OK')


if __name__ == '__main__':
    with tempfile.TemporaryDirectory() as tmp:
        test_set(tmp)
        test_hook(tmp)
        test_ssp(tmp)
