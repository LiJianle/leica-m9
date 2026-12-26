#!/usr/bin/env python3
"""Step 82: run tt_cap / tt_get with the new kd (tools/tone82.py) in the GDB Blackfin simulator, with the real
tone_table_get and LUTS-t82, for 关闭 / 标准 / 增强, and compare with tone75.model(): returned table, contrast byte written
for the image chip, callee-saved registers, SP. Grids around the dark and bright edges of the rule, flat, random.
The rule comes from the build: step 82's, or step 103's (tools/tone103.py). Counter-example: `--expect 103` on build 102
must report mismatches.
From step 120 on (tools/contrast120.py) every contrast that is not ours (关闭, or 反差 other than 标准) must give the factory's
curve, byte for byte; `--stock` asks an older build for that too (it fails for 低 and 中低).

    python3 tools/tone82test.py [MOD.json] [N] [--expect 103] [--stock]
"""
import json
import multiprocessing
import os
import random
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import autotonetest as t
import contrast120
import local104
import tone71test
import tone75
import tone82
import tone103

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def expect(c, luts, cap, rule, std=1):
    base = 5 * c['a'] + (10 if c['flag'] == 1 else 0)
    if not c['loaded']:
        return 0, c['mark']
    tone, b = c['tone'], c['b']
    if tone == 0 or b != 2:
        return t.TBL + 2048 * (base + b), c['mark']
    if c['entry'] != cap:                                     # tt_get: playback
        return t.TBL + 2048 * (base + (std if tone == 1 else tone75.C_ENH)), c['mark']
    h1 = struct.unpack_from('<I', luts, 4)[0]; T = luts[h1 + 2048 * (base + 2):h1 + 2048 * (base + 3)]
    C = tone82.model(c['G'], c['black'], tone, T, rule)[0]
    return t.TBL + 2048 * (base + C), (C if c['mark'] >= 20 else c['mark'])


def one(c):
    with tempfile.TemporaryDirectory() as tmp:
        return tone71test._run(c, *SHARED, tmp)


def main():
    global SHARED
    n = next((int(x) for x in sys.argv[1:] if x.isdigit() and sys.argv[sys.argv.index(x) - 1] != '--expect'), 60)
    m = json.load(open(next((x for x in sys.argv[1:] if x.endswith('.json')), os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu103.json'))))
    built = tone103.rule_of(m['name']); rule = tone103.RULE if '--expect' in sys.argv else built
    pick = lambda a, k: bytes.fromhex([p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) <= a < int(p['addr'], 16) + len(p['new']) // 2][0]['new'])
    code = pick(at.REG[0], 0)
    c_mid = at.C_MID; at.C_MID = tone75.C_ENH
    try:
        a = at.code(kd=tone75.KD, both=True); c = a.assemble()
    finally:
        at.C_MID = c_mid
    o = local104.KD_SITE - at.REG[0]
    if '第 104 步' in m['name']: assert code[o:o + 4] != c[o:o + 4]; code = code[:o] + c[o:o + 4] + code[o + 4:]      # its hook around kd: tools/local104test.py
    new = '第 120 步' in m['name']
    if new: x = contrast120.Asm(at.REG[0]); contrast120.get(x); x = x.assemble(); c = x + c[len(x):]
    assert code[:len(c)] == c
    p = [p for p in m['patches'] if p['file'] == 'BF547' and int(p['addr'], 16) <= tone75.KD < int(p['addr'], 16) + len(p['new']) // 2][0]
    o = tone75.KD - int(p['addr'], 16); kd = bytes.fromhex(p['new'])[o:o + 100]
    k = tone82.kd_code(built).assemble(); assert kd[:len(k)] == k
    cap, get = a.labels['tt_cap'], a.labels['tt_get']
    luts = open(os.path.join(ROOT, 'mods', 'm9-plus', m['replace']['LUTS/PROCESS/LUTS']), 'rb').read()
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
            for b in range(5):
                cases.append(dict(entry=e, tone=tone, b=b, a=rng.randint(0, 1), flag=rng.choice([0, 1, 7]), loaded=1,
                                  G=grid(rng.randint(0, 80)), black=100, tv=1500, iso=7, mark=tone75.C_STD if tone == 1 else tone75.C_ENH))
    for tone in (1, 2):
        mk = tone75.C_STD if tone == 1 else tone75.C_ENH
        d0, ds, b0, b1 = rule[:4]
        for d in sorted({0, d0 - 1, d0, d0 + 1, d0 + ds // 4, d0 + ds // 2, d0 + 3 * ds // 4, d0 + ds - 1, d0 + ds, d0 + ds + 1, 200}):
            for br in (0, b0 - 1, b0, b0 + 1, 7, 8, b1 - 1, b1, b1 + 1, 100):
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
    st = contrast120.stock_luts(); h0 = struct.unpack_from('<I', st, 4)[0]; nst = 0
    bad, seen = 0, {1: set(), 2: set()}; SHARED = (code, kd, luts, fw)
    with multiprocessing.get_context('fork').Pool(4) as pool:
        res = pool.map(one, cases, chunksize=4)
    for i, (c, got) in enumerate(zip(cases, res)):
        want = expect(c, luts, cap, rule, contrast120.STD if new else 1)
        if c['entry'] == cap and c['tone'] and c['b'] == 2 and c['loaded']:
            seen[c['tone']].add((got[0] - t.TBL) // 2048 - 5 * c['a'] - (10 if c['flag'] == 1 else 0))
        if (new or '--stock' in sys.argv) and c['loaded'] and (c['tone'] == 0 or c['b'] != 2):
            o, k = got[0] - t.TBL, 5 * c['a'] + (10 if c['flag'] == 1 else 0) + c['b']; same = luts[h1 + o:h1 + o + 2048] == st[h0 + 2048 * k:h0 + 2048 * (k + 1)]; nst += 1
            if not same: bad += 1; print('NOT THE FACTORY CURVE: 动态范围优化', c['tone'], 'contrast', c['b'], 'family', c['a'], c['flag'], 'capture' if c['entry'] == cap else 'playback')
        if got != want:
            bad += 1
            if bad < 5:
                print('MISMATCH', i, {k: v for k, v in c.items() if k != 'G'}, [hex(x) for x in got], [hex(x) for x in want])
    print(f'{len(cases)} cases, {nst} compared with the factory curve, {bad} mismatches; 标准 codes {sorted(seen[1])}, 增强 codes {sorted(seen[2])}')
    sys.exit(int(bool(bad)))


if __name__ == '__main__':
    main()
