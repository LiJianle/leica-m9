#!/usr/bin/env python3
"""Step 82: run tt_cap / tt_get with the new kd (tools/tone82.py) in the GDB Blackfin simulator, with the real
tone_table_get and LUTS-t82, for 关闭 / 标准 / 增强, and compare with tone75.model(): returned table, contrast byte written
for the image chip, callee-saved registers, SP. Grids around the dark (12 / 36) and bright (3 / 12) edges, flat, random.

    python3 tools/tone82test.py [N]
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
import tone71test
import tone75
import tone82

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def expect(c, luts, cap):
    base = 5 * c['a'] + (10 if c['flag'] == 1 else 0)
    if not c['loaded']:
        return 0, c['mark']
    tone, b = c['tone'], c['b']
    if tone == 0 or b != 2:
        return t.TBL + 2048 * (base + b), c['mark']
    if c['entry'] != cap:                                     # tt_get: playback
        return t.TBL + 2048 * (base + (1 if tone == 1 else tone75.C_ENH)), c['mark']
    h1 = struct.unpack_from('<I', luts, 4)[0]; T = luts[h1 + 2048 * (base + 2):h1 + 2048 * (base + 3)]
    C = tone82.model(c['G'], c['black'], tone, T)[0]
    return t.TBL + 2048 * (base + C), (C if c['mark'] >= 20 else c['mark'])


def main():
    n = int(sys.argv[1]) if len(sys.argv) > 1 else 60
    m = json.load(open(os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu82.json')))
    pick = lambda a, k: bytes.fromhex([p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) <= a < int(p['addr'], 16) + len(p['new']) // 2][0]['new'])
    code = pick(at.REG[0], 0)
    c_mid = at.C_MID; at.C_MID = tone75.C_ENH
    try:
        a = at.code(kd=tone75.KD, both=True); c = a.assemble()
    finally:
        at.C_MID = c_mid
    assert code[:len(c)] == c
    p = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) <= tone75.KD < int(p['addr'], 16) + len(p['new']) // 2][0]
    o = tone75.KD - int(p['addr'], 16); kd = bytes.fromhex(p['new'])[o:o + 100]
    k = tone82.kd_code().assemble(); assert kd[:len(k)] == k
    cap, get = a.labels['tt_cap'], a.labels['tt_get']
    luts = open(os.path.join(ROOT, 'mods', 'm9-plus', tone82.LUTS_OUT), 'rb').read()
    fw = open(t.BF547, 'rb').read()
    rng = random.Random(82)
    h1 = struct.unpack_from('<I', luts, 4)[0]; T = luts[h1 + 2048 * 2:h1 + 2048 * 3]
    inv = {}
    for g in range(100, 20000):
        inv.setdefault(T[min(2047, ((g - 100) * at.SCALE) >> 10)], g)
    near = lambda v: inv[min(inv, key=lambda x: abs(x - v))]
    def grid(dark, bright=None):
        if bright is None:
            bright = rng.randint(0, 40)
        G = [near(8)] * dark + [near(rng.choice((195, 230)))] * bright + [near(rng.choice((150, 180, 191)))] * 100
        G += [near(rng.choice((20, 90)))] * (600 - len(G)); rng.shuffle(G); return G
    cases = []
    for e in (cap, get):
        for tone in (0, 1, 2):
            for b in (0, 2, 3):
                cases.append(dict(entry=e, tone=tone, b=b, a=rng.randint(0, 1), flag=rng.choice([0, 1, 7]), loaded=1,
                                  G=grid(rng.randint(0, 80)), black=100, tv=1500, iso=7, mark=tone75.C_STD if tone == 1 else tone75.C_ENH))
    for tone in (1, 2):
        mk = tone75.C_STD if tone == 1 else tone75.C_ENH
        for d in (0, 11, 12, 13, 18, 21, 24, 30, 35, 36, 37, 60, 200):
            for br in (0, 2, 3, 4, 7, 8, 11, 12, 13, 100):
                cases.append(dict(entry=cap, tone=tone, b=2, a=0, flag=0, loaded=1, G=grid(d, br), black=100, tv=1500, iso=4, mark=mk))
        cases.append(dict(entry=cap, tone=tone, b=2, a=0, flag=0, loaded=1, G=[0] * 600, black=100, tv=1500, iso=7, mark=mk))
        cases.append(dict(entry=cap, tone=tone, b=2, a=0, flag=0, loaded=1, G=[65535] * 600, black=0, tv=3000, iso=4, mark=mk))
        cases.append(dict(entry=cap, tone=tone, b=2, a=1, flag=1, loaded=1, G=grid(40), black=100, tv=1500, iso=7, mark=2))
        cases.append(dict(entry=cap, tone=tone, b=2, a=0, flag=0, loaded=0, G=grid(40), black=100, tv=1500, iso=7, mark=mk))
    for _ in range(n):
        tone = rng.choice((1, 2))
        cases.append(dict(entry=cap, tone=tone, b=2, a=rng.randint(0, 1), flag=rng.choice([0, 1]), loaded=1,
                          G=grid(rng.randint(0, 120), rng.randint(0, 30)) if rng.random() < .7 else [rng.randint(0, 30000) for _ in range(600)],
                          black=100, tv=rng.randint(-2500, 3200), iso=rng.choice([1, 4, 7, 13]), mark=tone75.C_STD if tone == 1 else tone75.C_ENH))
    bad, seen = 0, {1: set(), 2: set()}
    with tempfile.TemporaryDirectory() as tmp:
        for i, c in enumerate(cases):
            got = tone71test._run(c, code, kd, luts, fw, tmp); want = expect(c, luts, cap)
            if c['entry'] == cap and c['tone'] and c['b'] == 2 and c['loaded']:
                seen[c['tone']].add((got[0] - t.TBL) // 2048 - 5 * c['a'] - (10 if c['flag'] == 1 else 0))
            if got != want:
                bad += 1; print('MISMATCH', i, {k: v for k, v in c.items() if k != 'G'}, [hex(x) for x in got], [hex(x) for x in want])
    print(f'{len(cases)} cases, {bad} mismatches; 标准 codes {sorted(seen[1])}, 增强 codes {sorted(seen[2])}')


if __name__ == '__main__':
    main()
