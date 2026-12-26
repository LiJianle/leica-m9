#!/usr/bin/env python3
"""Step 71: run tt_cap / tt_get with kd (tools/tone71.py) in the GDB Blackfin simulator, with the real tone_table_get
and LUTS-t71, and compare with tone71.model(): returned table, contrast byte, callee-saved registers, SP.
Grids are random, flat, and built to sit around the 18 / 60 dark-cell edges.

    python3 tools/tone71test.py [N]
"""
import json
import os
import random
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import autotonetest as t
import tone71

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    m = json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu71.json')))
    pick = lambda a: bytes.fromhex([p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) == a][0]['new'])
    code, kd = pick(at.REG[0]), pick(tone71.KD)
    a = at.code(kd=tone71.KD); c = a.assemble(); assert code[:len(c)] == c and not any(code[len(c):])
    assert tone71.kd_code().assemble() == kd
    cap, get = a.labels['tt_cap'], a.labels['tt_get']
    luts = open(os.path.join(ROOT, 'mods', 'm9-plus', tone71.LUTS_OUT), 'rb').read()
    fw = open(t.BF547, 'rb').read()
    at.model = lambda G, black, tv, iso, T: tone71.model(G, black, tv, iso, T)          # expect() uses at.model()[0] = C
    rng = random.Random(71)
    h1 = struct.unpack_from('<I', luts, 4)[0]; T = luts[h1 + 2048 * 2:h1 + 2048 * 3]
    inv = {}                                                         # stock level -> a raw green value giving it (black 100)
    for g in range(100, 20000):
        inv.setdefault(T[min(2047, ((g - 100) * at.SCALE) >> 10)], g)
    def grid(dark, bright=True):
        hi = [inv.get(v) or inv[min(inv, key=lambda x: abs(x - v))] for v in (200, 230)] if bright else [inv[min(inv, key=lambda x: abs(x - 120))]] * 2
        lo = inv[min(inv, key=lambda x: abs(x - 8))]; mid = inv[min(inv, key=lambda x: abs(x - 90))]
        G = [lo] * dark + [rng.choice(hi) for _ in range(200)] + [mid] * (400 - dark)
        rng.shuffle(G); return G
    cases = []
    for e in (cap, get):
        for tone in (0, 1, 2):
            for b in (0, 2, 3):
                cases.append(dict(entry=e, tone=tone, b=b, a=rng.randint(0, 1), flag=rng.choice([0, 1, 7]), loaded=1,
                                  G=grid(rng.randint(0, 80)), black=100, tv=1500, iso=7, mark=at.C_MID))
    for d in (0, 17, 18, 19, 30, 59, 60, 61, 120):
        for tv in (1500, 3200):
            cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=1, G=grid(d), black=100, tv=tv, iso=4, mark=at.C_MID))
    cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=1, G=[0] * 600, black=100, tv=1500, iso=7, mark=at.C_MID))
    cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=1, G=[65535] * 600, black=0, tv=3000, iso=4, mark=at.C_MID))
    cases.append(dict(entry=cap, tone=2, b=2, a=1, flag=1, loaded=1, G=grid(40), black=100, tv=1500, iso=7, mark=2))
    cases.append(dict(entry=cap, tone=2, b=2, a=0, flag=0, loaded=0, G=grid(40), black=100, tv=1500, iso=7, mark=at.C_MID))
    for _ in range(n):
        cases.append(dict(entry=cap, tone=2, b=2, a=rng.randint(0, 1), flag=rng.choice([0, 1]), loaded=1,
                          G=grid(rng.randint(0, 100), rng.random() < .7) if rng.random() < .7 else [rng.randint(0, 30000) for _ in range(600)],
                          black=100, tv=rng.randint(-2500, 3200), iso=rng.choice([1, 4, 5, 7, 10, 13, 16]), mark=at.C_MID))
    bad, lv = 0, []
    with tempfile.TemporaryDirectory() as tmp:
        for i, c in enumerate(cases):
            got = run_with_kd(c, code, kd, luts, fw, tmp)
            want = t.expect(c, luts)
            if c['entry'] == cap and c['tone'] == 2 and c['b'] == 2 and c['loaded']:
                lv.append((got[0] - t.TBL) // 2048 - 5 * c['a'] - (10 if c['flag'] == 1 else 0))
            if got != want:
                bad += 1
                print('MISMATCH', i, {k: v for k, v in c.items() if k != 'G'}, [hex(x) for x in got], [hex(x) for x in want])
    print(f'{len(cases)} cases, {bad} mismatches; table codes seen {sorted(set(lv))}')
    return bad


def run_with_kd(case, code, kd, luts, fw, tmp):
    return _run(case, code, kd, luts, fw, tmp)


def _run(case, code, kd, luts, fw, tmp):
    import subprocess
    img = bytearray(t.HI - t.LO)
    def put(addr, b):
        img[addr - t.LO:addr - t.LO + len(b)] = b
    put(at.REG[0], code); put(tone71.KD, kd)
    put(at.GET, fw[at.GET - 0x20000:at.GET - 0x20000 + 0x2c])
    put(at.TONE, struct.pack('<I', case['tone']))
    put(0xf0000, t.harness(case['entry'], case['a'], case['b'], case['flag']))
    h1 = struct.unpack_from('<I', luts, 4)[0]
    put(t.TBL, luts[h1:])
    img[t.OBJ + 0x5d7d - t.LO] = case['loaded']
    put(t.OBJ + 0x5f2c, b''.join(struct.pack('<I', t.TBL + 2048 * i) for i in range(20)))
    put(t.TP + 0x4200, struct.pack('<I', t.REC))
    put(t.REC + 0x35c, struct.pack('<I', t.SLOT))
    put(t.REC + 0x4c, struct.pack('<H', case['black']))
    put(t.REC + 0x14f, struct.pack('<h', case['tv']))
    img[t.REC + 0x135 - t.LO] = case['iso']
    img[t.REC + 0x136 - t.LO] = case['mark'] & 0xff
    put(at.GRIDP, struct.pack('<I', (t.GRID - at.GRID_OFF - at.GRID_STEP * t.SLOT) & 0xffffffff))
    put(t.GRID, b''.join(struct.pack('<3H', 0x1111, g, 0x2222) for g in case['G']))
    raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
    open(raw, 'wb').write(img)
    if os.path.exists(dump):
        os.remove(dump)
    subprocess.run([t.OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={t.LO:#x}',
                    '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', '0xf0000', raw, elf], check=True)
    env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=t.FIS, M9_PROM=t.PROM,
               M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
    r = subprocess.run([t.SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=120, env=env)
    d = open(dump, 'rb').read()
    ret, sp_b, sp_a = struct.unpack_from('<3I', d, t.CAP)
    regs = struct.unpack_from('<7I', d, t.CAP + 0x10)
    flag_after, done = struct.unpack_from('<I', d, t.CAP + 0x30)[0], struct.unpack_from('<I', d, t.CAP + 0x40)[0]
    assert done == 0x600d, f'harness did not finish rc {r.returncode} {r.stderr[-300:]!r}'
    assert regs == tuple(t.MARK[r] for r in t.SAVED), [hex(v) for v in regs]
    assert sp_a == sp_b and flag_after == case['flag'], (hex(sp_a), hex(sp_b), flag_after)
    assert d[t.GRID:t.GRID + 6 * 600] == bytes(img[t.GRID - t.LO:t.GRID - t.LO + 6 * 600]), 'grid changed'
    return ret, struct.unpack_from('<b', d, t.REC + 0x136)[0]


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
