#!/usr/bin/env python3
"""Run the firmware's own jpeg_write_dqt (L1 code, patched by tools/jpegq99.py) in the GDB Blackfin simulator:
switch off / on x quality 94, 95, 97, 99, 50. Checks the two quantisation tables it stores and the DQT bytes it
writes against the camera formula (tools/jpegq.py cam_table): on + 97 -> the q99 tables, everything else unchanged.

    python3 tools/jpegq99test.py [mods/m9-plus/mod-menu30.json]
"""
import json, os, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from awbtest import SIM, OBJCOPY, BF547, FIS, PROM
from pixopts import built_image
import jpegq99

BASE, TOP = 0x20000, 0x200000
HARN, RES, STACK, CASES = 0x180000, 0x18e000, 0x1a0000, 0x1b0000
DQT = 0x23a3c
LUMA_T, CHROMA_T, ZIGZAG = 0xf2950, 0xf29d0, 0xf1ef4
CS = 0x400                         # per case: inst 0x100, writer 0x20, tables 4 x 0x80, out buffer 0x100


def cam_table(base, q):
    import numpy as np
    s = (100 - q) / 50 if q > 49 else 50 / q
    return [max(1, min(255, int(np.float32(v) * np.float32(s) + np.float32(0.5)))) for v in base]


def main():
    mod = sys.argv[1] if len(sys.argv) > 1 else 'mods/m9-plus/mod-menu30.json'
    img = bytearray(TOP - BASE)
    b = built_image(json.load(open(mod)))
    img[:len(b)] = b
    l1 = bytes(b[0x20008 - BASE:0x2733c - BASE])
    run = lambda f: 0xffa00000 + f - 0x20008
    cases = [(sw, q) for sw in (0, 1) for q in (94, 95, 97, 99, 50)]
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.add7('SP', -0x20)
    for i, (sw, q) in enumerate(cases):
        c = CASES + CS * i
        inst, wr, tab, out = c, c + 0x100, c + 0x120, c + 0x320
        a.li('P0', jpegq99.SWITCH); a.li('R0', sw); a.st32('P0', 0, 'R0')
        a.li('P1', inst)
        for off, v in ((0xc0, q), (0xb4, 3), (0xbc, 2), (0xc4, 1), (0x10, wr),
                       (0x4c, tab), (0x5c, tab + 0x80), (0x6c, tab + 0x100), (0x7c, tab + 0x180)):
            a.li('R0', v); a.st32('P1', off, 'R0')
        a.li('P1', wr); a.li('R0', out); a.st32('P1', 8, 'R0')
        a.li('R0', inst); a.li('P2', run(DQT)); a.call_p('P2')
    a.li('P0', RES); a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    img[HARN - BASE:HARN - BASE + len(code)] = code
    with tempfile.TemporaryDirectory() as tmp:
        raw, l1f, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'l1.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img); open(l1f, 'wb').write(l1)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={BASE:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}',
                        '--add-section', f'.l1={l1f}', '--set-section-flags', '.l1=alloc,load,code,contents',
                        '--change-section-address', '.l1=0xffa00000', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='50000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'b.srec'), M9_NVRAM=os.path.join(tmp, 'nv.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
        subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=600, env=env)
        d = open(dump, 'rb').read()
    assert struct.unpack_from('<I', d, RES)[0] == 0x600d, 'harness did not finish'
    luma = struct.unpack_from('<64H', b, LUMA_T - BASE); chroma = struct.unpack_from('<64H', b, CHROMA_T - BASE)
    zz = struct.unpack_from('<64I', b, ZIGZAG - BASE)
    bad = 0
    for i, (sw, q) in enumerate(cases):
        c = CASES + CS * i
        want_q = 99 if (sw and q == 97) else q
        t0 = list(struct.unpack_from('<64H', d, c + 0x120)); t1 = list(struct.unpack_from('<64H', d, c + 0x1a0))
        e0, e1 = cam_table(luma, want_q), cam_table(chroma, want_q)
        # bitstream: words stored byte-swapped big-endian -> plain bytes
        n = struct.unpack_from('<I', d, c + 0x100 + 0xc)[0]
        bs = d[c + 0x320:c + 0x320 + n]
        want_bs = b''
        for k, e in enumerate((e0, e1)):
            want_bs += b'\xff\xdb\x00\x43' + bytes([k]) + bytes(e[zz[j]] for j in range(64))
        ok = t0 == e0 and t1 == e1 and bs == want_bs[:len(bs)] and len(bs) >= len(want_bs) - 4
        print(f'switch {sw} q {q:3d} -> tables q{want_q}: {"OK" if ok else "MISMATCH"}  (luma[0..3] {t0[:4]}, {len(bs)} DQT bytes flushed)')
        bad += not ok
    print(f'{len(cases)} cases, {bad} mismatches')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
