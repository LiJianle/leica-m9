#!/usr/bin/env python3
"""Run step 44's tt_cap / tt_get (tools/autotone.py) in the GDB Blackfin simulator, with the real
tone_table_get (0x73640) and the step-44 LUTS tables, and compare with autotone.model():
returned table, the contrast byte written for the BF561, callee-saved registers and SP.

    python3 tools/autotonetest.py [N]
"""
import json
import os
import random
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import autotone as at
from awbtest import SIM, OBJCOPY, BF547, FIS, PROM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LO, HI = 0x20000, 0x300000
OBJ, TP, REC, CAP, STACK = 0x100000, 0x110000, 0x120000, 0x130000, 0x1fe000
TBL, GRID, SLOT = 0x200000, 0x2c0000, 3
SAVED = ['R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5']
MARK = {r: 0x5a5a0000 + i for i, r in enumerate(SAVED)}
MARK['P3'] = TP                     # the thumbproc object, as at the real call site


def harness(entry, a_, b_, flag):
    a = Asm(0xf0000)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x20)
    for r in SAVED:
        a.li(r, MARK[r])
    a.li('R0', flag); a.st32('SP', 0xc, 'R0')
    a.li('P0', CAP); a.mov('R0', 'SP'); a.st32('P0', 4, 'R0')
    a.li('R0', OBJ); a.li('R1', a_); a.li('R2', b_)
    a.call(entry)
    a.li('P0', CAP); a.st32('P0', 0, 'R0'); a.mov('R0', 'SP'); a.st32('P0', 8, 'R0')
    for i, r in enumerate(SAVED):
        a.mov('R0', r); a.st32('P0', 0x10 + 4 * i, 'R0')
    a.ld32('R0', 'SP', 0xc); a.st32('P0', 0x30, 'R0')
    a.li('R0', 0x600d); a.st32('P0', 0x40, 'R0')
    a.label('halt'); a.jump_s('halt')
    c = a.assemble(); a.verify()
    return c


def run(case, code, luts, fw, tmp):
    img = bytearray(HI - LO)
    def put(addr, b):
        img[addr - LO:addr - LO + len(b)] = b
    put(at.REG[0], code)
    put(at.GET, fw[at.GET - 0x20000:at.GET - 0x20000 + 0x2c])
    put(at.TONE, struct.pack('<I', case['tone']))
    entry = at.REG[0] + (case['entry'] - at.REG[0])
    put(0xf0000, harness(entry, case['a'], case['b'], case['flag']))
    # LUTS in memory and the 20 pointers
    h1 = struct.unpack_from('<I', luts, 4)[0]
    put(TBL, luts[h1:])
    img[OBJ + 0x5d7d - LO] = case['loaded']
    put(OBJ + 0x5f2c, b''.join(struct.pack('<I', TBL + 2048 * i) for i in range(20)))
    # thumbproc object, record, grid
    put(TP + 0x4200, struct.pack('<I', REC))
    put(REC + 0x35c, struct.pack('<I', SLOT))
    put(REC + 0x4c, struct.pack('<H', case['black']))
    put(REC + 0x14f, struct.pack('<h', case['tv']))
    img[REC + 0x135 - LO] = case['iso']
    img[REC + 0x136 - LO] = case['mark'] & 0xff
    put(at.GRIDP, struct.pack('<I', (GRID - at.GRID_OFF - at.GRID_STEP * SLOT) & 0xffffffff))
    put(GRID, b''.join(struct.pack('<3H', 0x1111, g, 0x2222) for g in case['G']))
    raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
    open(raw, 'wb').write(img)
    if os.path.exists(dump):
        os.remove(dump)
    subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                    '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', '0xf0000', raw, elf], check=True)
    env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
               M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
    r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=120, env=env)
    d = open(dump, 'rb').read()
    ret, sp_b, sp_a = struct.unpack_from('<3I', d, CAP)
    regs = struct.unpack_from('<7I', d, CAP + 0x10)
    flag_after, done = struct.unpack_from('<I', d, CAP + 0x30)[0], struct.unpack_from('<I', d, CAP + 0x40)[0]
    assert done == 0x600d, f'harness did not finish rc {r.returncode} {r.stderr[-300:]!r}'
    assert regs == tuple(MARK[r] for r in SAVED), [hex(v) for v in regs]
    assert sp_a == sp_b and flag_after == case['flag'], (hex(sp_a), hex(sp_b), flag_after)
    assert d[GRID:GRID + 6 * 600] == bytes(img[GRID - LO:GRID - LO + 6 * 600]), 'grid changed'
    return ret, struct.unpack_from('<b', d, REC + 0x136)[0]


def expect(case, luts):
    """-> (returned pointer, contrast byte)"""
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'LUTS', 'PROCESS', 'LUTS'), 'rb').read()
    base = 5 * case['a'] + (10 if case['flag'] == 1 else 0)
    if not case['loaded']:
        return 0, case['mark']
    tone, b = case['tone'], case['b']
    if tone == 0 or b != 2:
        return TBL + 2048 * (base + b), case['mark']
    if tone == 1:
        return TBL + 2048 * (base + 1), case['mark']
    if case['entry'] == at.REG[0]:                 # tt_get: playback
        return TBL + 2048 * (base + at.C_MID), case['mark']
    h1 = struct.unpack_from('<I', luts, 4)[0]
    T = luts[h1 + 2048 * (base + 2):h1 + 2048 * (base + 3)]
    C = at.model(case['G'], case['black'], case['tv'], case['iso'], T)[0]
    return TBL + 2048 * (base + C), (C if case['mark'] >= 20 else case['mark'])


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 40
    m = json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu44.json')))
    p = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) == at.REG[0]][0]
    code = bytes.fromhex(p['new'])
    a = at.code(); assert a.assemble() == code
    cap, get = a.labels['tt_cap'], a.labels['tt_get']
    luts = open(os.path.join(ROOT, 'mods', 'm9-plus', at.LUTS_OUT), 'rb').read()
    fw = open(BF547, 'rb').read()
    rng = random.Random(44)
    grids = []
    cal = os.environ.get('AT_GRIDS')
    if cal and os.path.exists(cal):
        grids = [[int(x) for x in g] for g in json.load(open(cal)).values()]
    def rgrid():
        if grids and rng.random() < 0.6:
            return [min(65535, g + 100) for g in rng.choice(grids)]
        lo, hi = sorted((rng.randint(0, 20000), rng.randint(0, 65535)))
        return [rng.randint(lo, hi) for _ in range(600)]
    cases = []
    for e in (cap, get):
        for tone in (0, 1, 2):
            for b in (0, 2, 3):
                cases.append(dict(entry=e, tone=tone, b=b, a=rng.randint(0, 1), flag=rng.choice([0, 1, 7]), loaded=1,
                                  G=rgrid(), black=100, tv=1500, iso=7, mark=at.C_MID))
    cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=0, G=rgrid(), black=100, tv=1500, iso=7, mark=at.C_MID))
    cases.append(dict(entry=cap, tone=2, b=2, a=1, flag=1, loaded=1, G=rgrid(), black=100, tv=1500, iso=7, mark=2))
    cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=1, G=[0] * 600, black=100, tv=1500, iso=7, mark=at.C_MID))
    cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=1, G=[65535] * 600, black=0, tv=3000, iso=4, mark=at.C_MID))
    cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=1, G=[0] * 300 + [65535] * 300, black=0, tv=3000, iso=4, mark=at.C_MID))
    for _ in range(n):
        cases.append(dict(entry=cap, tone=2, b=2, a=rng.randint(0, 1), flag=rng.choice([0, 1]), loaded=1, G=rgrid(),
                          black=rng.randint(0, 700), tv=rng.randint(-2500, 3200), iso=rng.choice([1, 4, 5, 7, 10, 11, 13, 16]),
                          mark=at.C_MID))
    bad, ks = 0, []
    with tempfile.TemporaryDirectory() as tmp:
        for i, c in enumerate(cases):
            got = run(c, code, luts, fw, tmp)
            want = expect(c, luts)
            if c['entry'] == cap and c['tone'] == 2 and c['b'] == 2 and c['loaded']:
                ks.append((got[0] - TBL) // 2048 - 5 * c['a'] - (10 if c['flag'] == 1 else 0))
            if got != want:
                bad += 1
                print('MISMATCH', i, {k: v for k, v in c.items() if k != 'G'}, [hex(x) for x in got], [hex(x) for x in want])
    print(f'{len(cases)} cases, {bad} mismatches; codes seen {sorted(set(ks))}')
    return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
