#!/usr/bin/env python3
"""Run ser_hook / des_hook (tools/persist.py) in the GDB Blackfin simulator on the patched BF547 image,
with the firmware's own TLV writer/reader (0x77284, 0x77298, 0x773bc, 0x77478, 0x7741c, 0x77300).

    python3 tools/persisttest.py [mods/m9-plus/mod-menu10.json]      builds 10-12; PIXFIX=1 for 13, PIXDETECT=1 for 14

History: the addresses come from the scripts of these steps, so later builds, whose code is somewhere else, cannot be tested.
From build 32 on the settings go through the profiles; tools/ckeeptest.py tests them on the build itself.
"""
import json, os, random, re, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from awbtest import SIM, OBJCOPY, BF547, FIS, PROM
import persist

BASE, TOP = 0x20000, 0x200000
HARN, CTX, BUF, RES, STACK = 0x180000, 0x18f000, 0x190000, 0x18e000, 0x1a0000
CASES = 0x1b0000


def image(mod):
    img = bytearray(TOP - BASE)
    fw = open(BF547, 'rb').read()
    img[:len(fw)] = fw
    for p in json.load(open(mod))['patches']:
        if p.get('file') == 'BF547':
            a = int(p['addr'], 16); new = bytes.fromhex(p['new'])
            img[a - BASE:a - BASE + len(new)] = new
    return img


def main():
    mod = sys.argv[1] if len(sys.argv) > 1 else 'mods/m9-plus/mod-menu10.json'
    n = int((re.findall(r'mod-menu(\d+)', mod) or ['0'])[0]); need = {13: 'PIXFIX', 14: 'PIXDETECT'}.get(n)
    if n and not 10 <= n <= 14: raise SystemExit(f'{mod}: only builds 10-14; use tools/ckeeptest.py')
    if need and os.environ.get(need) != '1': raise SystemExit(f'{mod}: needs {need}=1')
    img = image(mod)
    # labels from the build
    import hotpatch
    pixmode = os.environ.get('PIXFIX') == '1'      # step 13: tools/pixfix.py adds bit 4 (像素映射)
    mod_obj = persist
    if pixmode:
        import pixfix
        mod_obj = pixfix
    if os.environ.get('PIXDETECT') == '1':          # step 14: tools/pixdetect.py (same bit 4, other menu code)
        import pixdetect
        asms, rout = pixdetect.build_regions(open(BF547, 'rb').read())
        pixdetect._REG.update(asms); pixdetect._REG['out'] = rout
        pixmode, mod_obj = True, pixdetect
    a0, org, out, n = hotpatch.patches(open(BF547, 'rb').read(), os.path.dirname(BF547), mod_obj)
    L = a0.labels
    import infopatch
    b0 = infopatch.build(open(BF547, 'rb').read()); b0.assemble(); L0 = b0.labels
    flags = [L0['awb_on'], L0['tone_on'], L['hot_on'], L['nr_on']]
    rng = random.Random(3)
    cases = [(1, 0, 1, 1, 2, -1), (0, 0, 0, 0, 0, 0), (1, 1, 1, 1, 9, -9), (0, 1, 0, 0, -9, 9)]
    cases += [tuple(rng.randint(0, 1) for _ in range(4)) + (rng.randint(-9, 9), rng.randint(-9, 9)) for _ in range(20)]
    pixes = [(i * 7 + 3) % 2 for i in range(len(cases))] if pixmode else [0] * len(cases)
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.add7('SP', -0x20)
    a.li('P4', CASES); a.li('R5', len(cases))
    a.label('loop')
    # fresh record: init, begin, one stock-like entry (tag 0x0101 = 0x11223344)
    a.li('R0', CTX); a.li('R1', BUF); a.li('R2', 0xc00); a.call(0x77284)
    a.li('R0', CTX); a.call(0x77298)
    a.li('R0', 0x11223344); a.st32('SP', 0x18, 'R0'); a.mov('R0', 'SP'); a.add7('R0', 0x18); a.st32('SP', 0xc, 'R0')
    a.li('R0', CTX); a.li('R1', 0x0101); a.li('R2', 4); a.call(0x773bc)
    # switches from the case
    for k, adr in enumerate(flags):
        a.ld32('R0', 'P4', 4 * k); a.li('P0', adr); a.st32('P0', 0, 'R0')
    a.ld32('R0', 'P4', 16); a.li('P0', L['wbs_val']); a.st32('P0', 0, 'R0')
    a.ld32('R0', 'P4', 20); a.st32('P0', 4, 'R0')
    if pixmode:
        a.ld32('R0', 'P4', 0x18); a.li('P0', L['pix_on']); a.st32('P0', 0, 'R0')
    a.li('R4', CTX); a.mov('R0', 'R4'); a.li('R7', 0x77777777)
    a.call(L['ser_hook'])
    a.st32('P4', 0x20, 'R0'); a.st32('P4', 0x24, 'R7'); a.mov('R0', 'R4'); a.st32('P4', 0x28, 'R0')
    # wipe the switches, validate the record, run des_hook
    a.li('R0', 0x55)
    for adr in flags:
        a.li('P0', adr); a.st32('P0', 0, 'R0')
    a.li('P0', L['wbs_val']); a.st32('P0', 0, 'R0'); a.st32('P0', 4, 'R0')
    if pixmode:
        a.li('P0', L['pix_on']); a.st32('P0', 0, 'R0')
    a.li('R0', CTX); a.call(0x7741c); a.st32('P4', 0x2c, 'R0')
    a.li('R4', CTX); a.li('R7', 0)
    a.call(L['des_hook'])
    a.mov('R0', 'P2'); a.st32('P4', 0x30, 'R0'); a.st32('P4', 0x34, 'R7')
    for k, adr in enumerate(flags):
        a.li('P0', adr); a.ld32('R0', 'P0', 0); a.st32('P4', 0x40 + 4 * k, 'R0')
    a.li('P0', L['wbs_val']); a.ld32('R0', 'P0', 0); a.st32('P4', 0x50, 'R0'); a.ld32('R0', 'P0', 4); a.st32('P4', 0x54, 'R0')
    if pixmode:
        a.li('P0', L['pix_on']); a.ld32('R0', 'P0', 0); a.st32('P4', 0x6c, 'R0')
    # copy the record head + tail for inspection
    a.li('P0', BUF); a.ld32('R0', 'P0', 4); a.st32('P4', 0x58, 'R0'); a.ld32('R0', 'P0', 0xc); a.st32('P4', 0x5c, 'R0')
    a.ld32('R0', 'P0', 0x18); a.st32('P4', 0x60, 'R0'); a.ld32('R0', 'P0', 0x1c); a.st32('P4', 0x64, 'R0'); a.ld32('R0', 'P0', 0x20); a.st32('P4', 0x68, 'R0')
    a.add7('P4', 0x3c); a.add7('P4', 0x3c); a.add7('P4', 0x8)
    a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('loop', neg=True)
    a.li('P0', RES); a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    img[HARN - BASE:HARN - BASE + len(code)] = code
    for i, c in enumerate(cases):
        struct.pack_into('<4I2i', img, CASES - BASE + 0x80 * i, *c)
        struct.pack_into('<I', img, CASES - BASE + 0x80 * i + 0x18, pixes[i])
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={BASE:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='50000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                           capture_output=True, timeout=600, env=env)
        d = open(dump, 'rb').read()
    assert struct.unpack_from('<I', d, RES)[0] == 0x600d, 'harness did not finish'
    bad = 0
    for i, c in enumerate(cases):
        b = CASES + 0x80 * i
        r0, r7, r4, val, p2, r7d = struct.unpack_from('<6I', d, b + 0x20)
        got = struct.unpack_from('<4I2i', d, b + 0x40)
        ln, cnt, e_tag, e_val, term = struct.unpack_from('<5I', d, b + 0x58)
        want_val = persist.model_pack(*c, pix=pixes[i])
        pix_got = struct.unpack_from('<I', d, b + 0x6c)[0] if pixmode else 0
        ok = (got == c and pix_got == pixes[i] and val == 0 and r7 == 0x77777777 and r4 == CTX and p2 >> 16 == 0x29 and r7d == 0
              and cnt == 2 and e_tag == (0xf901 | 4 << 16) and e_val == want_val and term == 0)
        if not ok:
            bad += 1
            if bad < 6:
                print('MISMATCH', c, 'got', got, f'r0 {r0:#x} r7 {r7:#x} r4 {r4:#x} validate {val:#x} p2 {p2:#x} len {ln:#x} cnt {cnt} entry {e_tag:#x} {e_val:#x} want {want_val:#x} term {term:#x}')
    print(f'{len(cases)} cases, {bad} mismatches' + (f' (with 像素映射 bit 4: {sum(pixes)} on)' if pixmode else ''))
    return bad



def make_record(nv_in, nv_out, sw, mod='mods/m9-plus/mod-menu10.json'):
    """Append the m9-plus entry for switches sw = (awb, tone, hot, nr, a, g) to a stock settings record
    with the firmware's own writer + ser_hook (run in the simulator) -> a controller-memory image.
    For emulator tests: the emulator powers off before the camera has written every changed block."""
    img = image(mod)
    import hotpatch, infopatch
    a0, org, out, n = hotpatch.patches(open(BF547, 'rb').read(), os.path.dirname(BF547), persist)
    L = a0.labels
    b0 = infopatch.build(open(BF547, 'rb').read()); b0.assemble(); L0 = b0.labels
    flags = [L0['awb_on'], L0['tone_on'], L['hot_on'], L['nr_on']]
    nv = bytearray(open(nv_in, 'rb').read())
    ln, cnt = struct.unpack_from('<I', nv, 4)[0], struct.unpack_from('<I', nv, 12)[0]
    img[BUF - BASE:BUF - BASE + 0xc00] = bytes(nv[:0xc00]).ljust(0xc00, b'\0')
    struct.pack_into('<5I', img, CTX - BASE, BUF, 0xc00, BUF + ln, 0xc00 - 4 - ln, cnt)
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.add7('SP', -0x20)
    for adr, v in zip(flags, sw[:4]):
        a.li('R0', v); a.li('P0', adr); a.st32('P0', 0, 'R0')
    a.li('R0', sw[4]); a.li('P0', L['wbs_val']); a.st32('P0', 0, 'R0'); a.li('R0', sw[5]); a.st32('P0', 4, 'R0')
    a.li('R4', CTX); a.mov('R0', 'R4'); a.call(L['ser_hook'])
    a.li('P0', RES); a.st32('P0', 4, 'R0'); a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    img[HARN - BASE:HARN - BASE + len(code)] = code
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={BASE:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='5000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
        subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=600, env=env)
        d = open(dump, 'rb').read()
    assert struct.unpack_from('<I', d, RES)[0] == 0x600d
    rec = d[BUF:BUF + 0xc00]
    n2 = struct.unpack_from('<I', rec, 4)[0]
    nv[:n2 + 4] = rec[:n2 + 4]
    open(nv_out, 'wb').write(nv)
    return n2


if __name__ == '__main__':
    if sys.argv[1:2] == ['record']:
        sw = tuple(int(x) for x in sys.argv[4].split(','))
        print('record length', hex(make_record(sys.argv[2], sys.argv[3], sw)))
    else:
        sys.exit(1 if main() else 0)
