#!/usr/bin/env python3
"""Step 32 check in the GDB Blackfin simulator, on the real built step-32 image (mod-menu32.json):
- pf_tone (contrast byte for the BF561): every 暗部高光细节 value 0/1/2 x contrast byte -2..4 ->
  contrast unless (value != 0 and contrast == 2 标准): 1 for 开启, 0 for 2x; R6/R7/P3/P5 and SP kept;
- pf_pack / pf_unpack: random switch sets (awb, tone 0..2, nr, JPEG q, WB shift a/g -9..9) -> pack ->
  globals cleared -> unpack gives the same set; the packed word equals model_pack(); a word without
  the magic changes nothing;
- pf_tdisp: option value 0..5 -> 暗部高光细节 = value (0..2) else 1, R0 = 0.

    python3 tools/profilestest.py
"""
import json, os, random, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image
import profiles as P
from awbtest import SIM, OBJCOPY, FIS, PROM, LO, HI

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HARN = 0x30000                       # stock code the test never runs
OBJ, CAP, CASES, STACK = 0xe0000, 0xe0300, 0xe8000, 0xfe000
FL = [a for a, _ in P.FLAGS]


def model_pack(awb, tone, nr, jq, wa, wg):
    w = P.MAGIC << 24 | (wg & 0xff) << 16 | (wa & 0xff) << 8
    w |= awb | (tone != 0) << 1 | nr << 3 | jq << 5 | (tone == 2) << P.TONE2_BIT
    return w


def main():
    m = json.load(open(os.path.join(ROOT, 'mods/m9-plus/mod-menu31.json')))
    L = P.assemble(built_image(m))[-1]
    m32 = json.load(open(os.path.join(ROOT, 'mods/m9-plus/mod-menu32.json')))
    img = bytearray(built_image(m32)[:HI - LO])
    rng = random.Random(3)
    tone_cases = [(t, c) for t in (0, 1, 2) for c in range(-2, 5)]
    sets = [(rng.randint(0, 1), rng.randint(0, 2), rng.randint(0, 1), rng.randint(0, 1), rng.randint(-9, 9), rng.randint(-9, 9))
            for _ in range(300)] + [(1, 2, 1, 1, 9, -9), (0, 0, 0, 0, 0, 0), (1, 1, 1, 1, -9, 9)]
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.add7('SP', -0x20)
    # 1) pf_tone
    a.li('R5', len(tone_cases)); a.li('P4', CASES)
    a.label('t_loop')
    a.ld32('R0', 'P4', 0); a.li('P0', P.TONE); a.st32('P0', 0, 'R0')
    a.ld32('R0', 'P4', 4); a.li('P0', OBJ); a.stb('P0', 0x440, 'R0')
    a.li('R6', 0x5a5a0006); a.li('R7', 0x5a5a0007); a.li('P3', 0x5a5a0003); a.li('P5', OBJ)
    a.mov('R1', 'SP'); a.li('P0', CAP); a.st32('P0', 0, 'R1')
    a.call(L['pf_tone'])
    a.st32('P4', 8, 'R0')
    a.li('P0', CAP); a.ld32('R1', 'P0', 0); a.mov('R2', 'SP'); a.sub('R1', 'R1', 'R2'); a.st32('P4', 12, 'R1')
    a.st32('P4', 16, 'R6'); a.st32('P4', 20, 'R7'); a.mov('R0', 'P3'); a.st32('P4', 24, 'R0'); a.mov('R0', 'P5'); a.st32('P4', 28, 'R0')
    a.add7('P4', 32); a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('t_loop', neg=True)
    # 2) pack / unpack: case = 6 words in, results pack word, 6 words out, nomagic-ok
    a.li('R5', len(sets)); a.li('P4', CASES + 0x1000)
    a.label('p_loop')
    for i, ad in enumerate(FL):
        a.ld32('R0', 'P4', 4 * i); a.li('P0', ad); a.st32('P0', 0, 'R0')
    a.li('P0', P.WBS); a.ld32('R0', 'P4', 16); a.st32('P0', 0, 'R0'); a.ld32('R0', 'P4', 20); a.st32('P0', 4, 'R0')
    a.call(L['pf_pack'])
    a.st32('P4', 24, 'R0'); a.mov('R4', 'R0')
    for ad in FL:
        a.li('P0', ad); a.li('R0', 7); a.st32('P0', 0, 'R0')
    a.li('P0', P.WBS); a.li('R0', 7); a.st32('P0', 0, 'R0'); a.st32('P0', 4, 'R0')
    a.mov('R0', 'R4'); a.li('R1', 0xffffff); a.and_('R0', 'R0', 'R1')   # no magic: nothing may change
    a.call(L['pf_unpack'])
    a.li('P0', FL[0]); a.ld32('R0', 'P0', 0); a.st32('P4', 52, 'R0')
    a.mov('R0', 'R4'); a.call(L['pf_unpack'])
    for i, ad in enumerate(FL):
        a.li('P0', ad); a.ld32('R0', 'P0', 0); a.st32('P4', 28 + 4 * i, 'R0')
    a.li('P0', P.WBS); a.ld32('R0', 'P0', 0); a.st32('P4', 44, 'R0'); a.ld32('R0', 'P0', 4); a.st32('P4', 48, 'R0')
    a.add7('P4', 0x3c); a.add7('P4', 4); a.add7('R5', -1); a.cmp('R5', '==', 0); a.if_cc('p_loop', neg=True)
    # 3) pf_tdisp
    for v in range(6):
        a.li('R2', v); a.li('R0', 99); a.call(L['pf_tdisp'])
        a.li('P0', CAP); a.st32('P0', 0x20 + 8 * v, 'R0')
        a.li('P1', P.TONE); a.ld32('R0', 'P1', 0); a.st32('P0', 0x24 + 8 * v, 'R0')
    a.li('P0', CAP); a.li('R0', 0x600d); a.st32('P0', 0x80, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    img[HARN - LO:HARN - LO + len(code)] = code
    for i, (t, c) in enumerate(tone_cases):
        struct.pack_into('<ii', img, CASES - LO + 32 * i, t, c)
    for i, s in enumerate(sets):
        awb, tone, nr, jq, wa, wg = s
        struct.pack_into('<6i', img, CASES + 0x1000 - LO + 0x40 * i, awb, tone, nr, jq, wa, wg)
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='20000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
        subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=300, env=env)
        d = open(dump, 'rb').read()
    assert struct.unpack_from('<I', d, CAP + 0x80)[0] == 0x600d, 'harness did not finish'
    bad = 0
    for i, (t, c) in enumerate(tone_cases):
        r0, dsp, r6, r7, p3, p5 = struct.unpack_from('<iiIIII', d, CASES + 32 * i + 8)
        want = (1 if t == 1 else 0) if (t and c == 2) else c
        if (r0, dsp, r6, r7, p3, p5) != (want, 0, 0x5a5a0006, 0x5a5a0007, 0x5a5a0003, OBJ):
            bad += 1; print('TONE', t, c, r0, want, dsp, hex(r6), hex(r7), hex(p3), hex(p5))
    for i, s in enumerate(sets):
        base = CASES + 0x1000 + 0x40 * i
        w = struct.unpack_from('<I', d, base + 24)[0]
        out = struct.unpack_from('<6i', d, base + 28)
        nm = struct.unpack_from('<i', d, base + 52)[0]
        if w != model_pack(*s) or out != s or nm != 7:
            bad += 1
            if bad < 8:
                print('PACK', s, hex(w), hex(model_pack(*s)), out, nm)
    td = [struct.unpack_from('<ii', d, CAP + 0x20 + 8 * v) for v in range(6)]
    if td != [(0, 0), (0, 1), (0, 2), (0, 1), (0, 1), (0, 1)]:
        bad += 1; print('TDISP', td)
    print(f'{len(tone_cases)} tone cases, {len(sets)} pack cases, 6 option values: {bad} mismatches')
    return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
