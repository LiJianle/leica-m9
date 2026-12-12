#!/usr/bin/env python3
"""Step 14 unit test: run poke / ut_queue_hook of tools/pixdetect.py in the simulator on a memory dump of a
booted step-14 camera (M9_DUMP, list loaded from the card), with the BF561 link replaced by a recorder.

    python3 tools/pixdettest.py RAM.BIN PIXMAP.BIN [SIMULATOR]
"""
import os, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pixdetect as p
from bfasm import Asm
from persisttest import OBJCOPY, FIS, PROM, SIM

BASE, END = 0x20000, 0xa00000
HARN, REC, REC2, LOG, RES, OBJ = 0x2800000, 0x2801000, 0x2801800, 0x2900000, 0x2802000, 0x2810000


def run(ram, ready, failchip, sim):
    asms, _ = p.build_regions(open(os.path.join(p.ROOT, 'work', 'unpacked', 'BF547'), 'rb').read())
    B, C = asms['B'].labels, asms['C'].labels
    img = bytearray(ram[:0x2a00000])
    put = lambda adr, asm: img.__setitem__(slice(adr, adr + len(asm)), asm)
    rec = Asm(REC)                          # bfif_cmd02_mem(R0 obj, R1 chip, R2 addr, [SP+c] 4, [SP+10] 0, [SP+14] &value)
    rec.mov('P1', 'SP'); rec.ld32('R3', 'P1', 0x14); rec.mov('P2', 'R3'); rec.ld32('R3', 'P2', 0)
    rec.li('P0', LOG); rec.ld32('P0', 'P0', 0)
    rec.st32('P0', 0, 'R0'); rec.st32('P0', 4, 'R1'); rec.st32('P0', 8, 'R2'); rec.st32('P0', 0x14, 'R3')
    rec.ld32('R3', 'P1', 0xc); rec.st32('P0', 0xc, 'R3'); rec.ld32('R3', 'P1', 0x10); rec.st32('P0', 0x10, 'R3')
    rec.add7('P0', 0x18); rec.mov('R3', 'P0'); rec.li('P0', LOG); rec.st32('P0', 0, 'R3')
    rec.li('R0', 0); rec.li('R3', failchip); rec.cmp('R1', '==', 'R3'); rec.if_cc('ok', neg=True); rec.li('R0', -1)
    rec.label('ok'); rec.li('R1', 0x1111); rec.li('R2', 0x2222); rec.li('P1', 0x3333); rec.rts()
    put(REC, rec.assemble())
    r2 = Asm(REC2)                          # bfif_queue_archive: save the registers and the stack argument
    r2.li('P0', RES + 0x20); r2.st32('P0', 0, 'R0'); r2.st32('P0', 4, 'R1'); r2.st32('P0', 8, 'R2')
    r2.mov('P1', 'SP'); r2.ld32('R0', 'P1', 0xc); r2.st32('P0', 0xc, 'R0'); r2.li('R0', 0x77); r2.rts()
    put(REC2, r2.assemble())
    for adr, t in ((p.BFIF_CMD02, REC), (p.QUEUE_ARCHIVE, REC2)):
        j = Asm(adr); j.li('P2', t); j.jump_p('P2') if hasattr(j, 'jump_p') else None
        if not hasattr(j, 'jump_p'):
            j._emit(2, lambda pc: [0x0050 | 2], 'JUMP (P2);')
        put(adr, j.assemble())
    struct.pack_into('<I', img, p.BFIF_PTR, OBJ); struct.pack_into('<I', img, OBJ + p.BFIF_FLAG, 3 if ready else 1)
    struct.pack_into('<I', img, LOG, LOG + 0x10)
    # spoil the list in the archive: the queue hook must put it back
    off = struct.unpack_from('<I', img, p.PROC_RAM + p.DIR_GAIN)[0]
    img[p.PROC_RAM + off:p.PROC_RAM + off + 8] = bytes(8)
    a = Asm(HARN)
    a.li('P0', 0x2880000); a.mov('SP', 'P0'); a.link(0x20)
    a.li('R4', 0x4444); a.li('R5', 0x5555); a.li('R6', 0x6666); a.li('R7', 0x7777)
    a.li('P5', 0x5050); a.li('P4', 0x4040); a.li('P3', 0x3030)
    a.li('R0', 0x12345); a.mov('P0', 'SP'); a.st32('P0', 0xc, 'R0')
    a.li('R0', 0xa0); a.li('R1', 0xa1); a.li('R2', 0xa2)
    a.li('P2', B['ut_queue_hook']); a.call_p('P2')
    a.li('P0', RES); a.st32('P0', 4, 'R0')
    # poke needs the archive
    a.li('P2', B['poke']); a.call_p('P2')
    a.li('P0', RES); a.st32('P0', 8, 'R4'); a.st32('P0', 0xc, 'R5'); a.st32('P0', 0x10, 'R6'); a.st32('P0', 0x14, 'R7')
    a.mov('R0', 'P5'); a.st32('P0', 0x18, 'R0'); a.mov('R0', 'P3'); a.st32('P0', 0x1c, 'R0')
    a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt')
    put(HARN, a.assemble()); a.verify()
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('i.bin', 'i.elf', 'd.bin'))
        open(raw, 'wb').write(img[BASE:])
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={BASE:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM, M9_BODY=os.path.join(tmp, 'b'),
                   M9_NVRAM=os.path.join(tmp, 'n'), M9_RTC=os.path.join(tmp, 'r'))
        r = subprocess.run([sim, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                           capture_output=True, timeout=600, env=env)
        d = open(dump, 'rb').read()
    assert struct.unpack_from('<I', d, RES)[0] == 0x600d, r.stderr[-1500:]
    n = (struct.unpack_from('<I', d, LOG)[0] - LOG - 0x10) // 0x18
    return d, off, [struct.unpack_from('<6I', d, LOG + 0x10 + 0x18 * i) for i in range(n)]


def main():
    ram = open(sys.argv[1], 'rb').read(); f = open(sys.argv[2], 'rb').read()
    sim = sys.argv[3] if len(sys.argv) > 3 else SIM
    bad = 0
    for ready, fail in ((1, 9), (1, 1), (0, 9)):
        d, off, log = run(ram, ready, fail, sim)
        at = p.BF561_PROC + off; n = (len(f) - 8) // 4
        seq = [(at + 4, 0)] + [(at + 8 + 4 * i, struct.unpack_from('<I', f, 8 + 4 * i)[0]) for i in range(n)] + [(at, p.MAGIC), (at + 4, n)]
        want = []
        if ready:
            for chip in (1, 0):
                s = seq[:1] if chip == fail else seq
                want += [(OBJ, chip, a, 4, 0, v) for a, v in s]
        res = struct.unpack_from('<12I', d, RES)
        checks = {'BF561 writes': log == want,
                  'archive list restored by queue hook': d[p.PROC_RAM + off:p.PROC_RAM + off + len(f)] == f,
                  'queue hook keeps R0-R2 and the stack argument': res[8:12] == (0xa0, 0xa1, 0xa2, 0x12345),
                  'queue hook returns the stock result': res[1] == 0x77,
                  'registers preserved': res[2:8] == (0x4444, 0x5555, 0x6666, 0x7777, 0x5050, 0x3030)}
        for k, v in checks.items():
            bad += not v
            print(f'ready {ready} fail-chip {fail}: {"ok " if v else "BAD"} {k}' + (f' ({len(log)} writes)' if k.startswith('BF561') else ''))
    print('FAILED' if bad else 'all ok'); sys.exit(bool(bad))


if __name__ == '__main__':
    main()
