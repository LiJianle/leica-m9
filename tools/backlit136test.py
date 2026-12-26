#!/usr/bin/env python3
"""Step 136 check (tools/backlit136.py) in the GDB Blackfin simulator, on the whole built program, against its models.

choose  tt_cap with metering grids (the owner's 459 if present, else random; edges of every weight): the tone table it returns, the tone
        code left for the JPG and the strength of the regional lift = tone82.model + backlit136.choose. Both switches, all contrasts,
        with / without a JPG, exposure compensation, Bv from night to sun. Registers, stack and grid as before.
        On the way: a backlit shot (k > 0) never gets an exposure correction too (remeter91model).
small   a whole small picture through Leica's code: 标准 / 增强, backlit: the picture and its map as local104's models with the new
        strength; at night, not backlit, or 二次测光 off: every byte as build 135.
Counter-example: `--expect136` on build 135 must fail.

    python3 tools/backlit136test.py [mod.json] [choose | small ...] [N] [--expect136]
"""
import json
import os
import random
import struct
import sys
import tempfile
from concurrent.futures import ProcessPoolExecutor

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import autotone as at
import backlit136 as B
import local104 as LL
import local104test as L4
import look800 as l8
import look800test as lt8
import remeter91model as RM
import remeter91test as T
import tone103
import tone82
from infocells import call_target
from pixopts import ROOT, built_image

tt = lt8.tt
OBJ, TBL = 0x230000, 0x250000                                   # LUTS object and tables; T.TP, T.REC, T.GRID


def addresses(m, img):
    """rm_on, lv_v of this build, and where tt_cap is called"""
    x = [p for p in m['patches'] if p['file'] == 'BF547' and '按区域提亮 kd' in p.get('note', '')]; assert len(x) == 1
    return dict(B.names_on(img), lv_v=int(x[0]['addr'], 16), cap=call_target(img, at.CAP_SITE))


def grids(n, rng):
    """(cells without black, Bv in 1/256 EV)"""
    f = os.path.join(ROOT, 'work', 'refset', 'fpga459.npz'); out = []
    if os.path.exists(f):
        z = np.load(f); W, SB = z['W'][..., 1].reshape(-1, 600), z['SB']
        for i in rng.sample(range(len(W)), min(n, len(W))): out.append((np.maximum(W[i], 0) * 2 ** rng.uniform(-.6, .3), struct.unpack_from('<h', bytes(SB[i]), 0x21)[0]))
    while len(out) < n:
        b = rng.randint(0, 200); out.append((np.r_[[rng.uniform(3000, 15000) for _ in range(b)], [2 ** rng.uniform(3, 11.4) for _ in range(600 - b)]], rng.randint(-1024, 2600)))
    lev = lambda p, k: [15883 * p] * k
    for a, b, c, bv in ((32, 13, 568, 2000), (33, 13, 567, 2000), (64, 28, 536, 2000), (65, 29, 535, 2000), (64, 12, 536, 2000), (90, 60, 510, 768), (90, 60, 510, 769), (90, 60, 510, 1279), (90, 60, 510, 1280), (90, 60, 510, -300), (600, 600, 0, 2000), (0, 0, 600, 2000), (200, 100, 400, 2000)):
        out.append((np.array(lev(.5, b) + lev(.23, a - b) + lev(.012, c)), bv))
    return out + [(np.array(lev(.5, 100) + lev(d, 500)), 2000) for d in (.0375, .0365, .035, .033, .03, .025, .02, .01, .001, 0)]


def choose(mod, n, expect):
    m = json.load(open(mod)); img = bytes(built_image(m)); A = addresses(m, img); new = expect or '第 136 步' in m['name']; luts = open(os.path.join(ROOT, 'mods', 'm9-plus', m['replace']['LUTS/PROCESS/LUTS']), 'rb').read(); h1 = struct.unpack_from('<I', luts, 4)[0]
    tab = np.frombuffer(luts, np.uint8, 2048, h1 + 2 * 2048); rng = random.Random(135); bad = 0; lifted = []; twice = 0; t8 = RM.tune112(); seen = set()
    with tempfile.TemporaryDirectory() as d:
        sim = T.Sim(img, {}, d)
        for i, (g, bv) in enumerate(grids(n, rng)):
            edge = i >= n; blk = rng.choice([44, 85, 133, 205]); cells = np.minimum(np.asarray(g) + blk, 65535).astype(int).tolist(); tone = 1 if edge else rng.choice([1, 1, 2, 2, 0]); on = edge or rng.random() < .8; jpg = edge or rng.random() < .85
            con = 2 if edge else rng.choice([2] * 6 + [0, 4]); bias = 0 if edge else rng.choice([0, 0, 0, -512, -85, 256]); mark = {0: 2, 1: 20, 2: 40}[tone] if con == 2 else con
            mem = {**T.grid_mem(cells, blk), T.TP + 0x4200: struct.pack('<I', T.REC), T.REC + 0xc: struct.pack('<I', int(jpg)), T.REC + 0x136: struct.pack('<b', mark), T.REC + B.BVAT: struct.pack('<h', bv), T.REC + 0x135: b'\4', T.REC + B.BIAS: struct.pack('<i', bias),
                   at.TONE: struct.pack('<I', tone), A['rm_on']: struct.pack('<I', int(on)), A['lv_v']: bytes([0xa5] * 8) + bytes(16), OBJ + 0x5d7d: b'\1', OBJ + 0x5f2c: b''.join(struct.pack('<I', TBL + 2048 * k) for k in range(20)), TBL: luts[h1:h1 + 60 * 2048]}
            T.MARK['P3'] = T.TP; ret, D = sim.run(A['cap'], dict(R0=OBJ, R1=0, R2=con), mem); rec, k = struct.unpack_from('<2I', D, A['lv_v']); code, = struct.unpack_from('<b', D, T.REC + 0x136); assert D[T.GRID:T.GRID + 3600] == mem[T.GRID], 'grid changed'
            if tone == 0 or con != 2: want = (con, mark, 0xa5a5a5a5, 0xa5a5a5a5)
            else:
                C = tone82.model(cells, blk, tone, tab, tone103.RULE)[0]; h = np.bincount([int(tab[min(2047, (max(c - blk, 0) * at.SCALE) >> 10)]) >> 2 for c in cells], minlength=64); c, s = B.choose(C, h, on and new, jpg, mark, bv, bias)
                want = (c, c, T.REC if s is not None else 0, 0xa5a5a5a5 if s is None else s); s0 = B.strength(h, bv, bias)
                if on and new and jpg and s0: lifted.append(s0); twice += RM.model101(cells, blk, [0x4000] * 600, t8) > 0
                seen.add((tone, C, bool(s0 and on and jpg)))
            got = ((ret - TBL) // 2048, code, rec, k)
            if got != want: bad += 1; print('  WRONG', i, dict(tone=tone, on=on, jpg=jpg, con=con, bias=bias, bv=bv), [hex(v & 0xffffffff) for v in got], [hex(v & 0xffffffff) for v in want], flush=True) if bad < 6 else None
    if twice: bad += 1; print(f'  WRONG {twice} shots brightened twice')
    print(f'choose: {i + 1} grids, {len(lifted)} lifted (strength {min(lifted, default=0)} .. {max(lifted, default=0)}), {len(seen)} kinds, {bad} wrong'); return bad


def backlit(level):                                              # dark cells for the level, 13 bright ones more than the rule needs, a wide sky
    d = 44 + {0: 0, 1: 11, 2: 25, 3: 40, 4: 70}[level]; return [40] * d + [16000] * 12 + [5000] * 70 + [260] * (518 - d)


def small(a):
    mod, seed, level, tone, on, bv, g, name, lift, iso, cs = a; md = L4.load(mod); img = bytes(built_image(md)); A = addresses(md, img); l8.MAGIC, l8.MARK = LL.MAGIC, LL.MARK; raw = L4.scene(seed)
    def ex(img): A = addresses(*img); return L4.grid_bytes(g) + [(A['rm_on'], struct.pack('<I', on)), (0x438000 + 0x28, struct.pack('<i', bv << 8))]
    one = lambda md, k=None: lt8.thumb(md, raw, 0, 1, tone=tone, extra=ex((md, bytes(built_image(md)))), iso=iso, cs=cs)
    p, rest, *_ = one(md); tab = LL.tone(2 + 5 * cs + 10 * (iso == 1)); C = tone82.model(g, 0, tone, tab, tone103.RULE)[0]; h = np.bincount([int(tab[min(2047, c * at.SCALE >> 10)]) >> 2 for c in g], minlength=64); s = B.choose(C, h, on, 1, 20, bv)[1]
    assert (B.strength(h, bv) > 0 and on) == lift, (B.strength(h, bv), name); assert RM.model101(g, 0, [0x4000] * 600, RM.tune112()) <= 0 or not on or not lift
    if lift:
        p0, *_ = one(L4.without(L4.load(mod), l8.END_SITE)); mp = LL.model_map(p0, s); want = LL.model_small(p0, mp); got = np.frombuffer(rest[:-4], '<i2').reshape(LL.CH + 1, LL.CW + 1, 2)
        ok = rest[-4:] == struct.pack('<I', LL.MAGIC) and np.array_equal(got, mp) and np.array_equal(p, want); return ok, f'small picture, {name}: strength {s}, {"as the model" if ok else "DIFFERS"}; mean {p0.mean():.1f} -> {p.mean():.1f}'
    q, r2, *_ = one(L4.load('135')); ok = np.array_equal(p, q) and rest == r2; return ok, f'small picture, {name}: {"as build 135" if ok else "DIFFERS from build 135"}'


def main():
    av = sys.argv[1:]; mod = next((os.path.abspath(x) for x in av if x.endswith('.json')), os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu136.json')); n = next((int(x) for x in av if x.isdigit()), 160); parts = [x for x in av if x in ('choose', 'small')] or ['choose', 'small']; bad = 0
    if 'choose' in parts: bad += choose(mod, n, '--expect136' in av)
    if 'small' in parts:
        day, night = 8 * 256, 256; C = [(mod, 41, 4, 1, 1, day, backlit(4), '标准 level 4 backlit', True, 4, 0), (mod, 42, 2, 1, 1, day, backlit(2), '标准 level 2 backlit', True, 7, 1), (mod, 43, 4, 2, 1, day, backlit(4), '增强 level 4 backlit', True, 4, 1),
                                        (mod, 41, 4, 1, 1, night, backlit(4), '标准 at night', False, 4, 0), (mod, 41, 4, 1, 0, day, backlit(4), '标准 backlit, 二次测光 off', False, 4, 0), (mod, 43, 4, 2, 0, day, backlit(4), '增强 backlit, 二次测光 off', False, 4, 0),
                                        (mod, 44, 4, 1, 1, day, [min(65535, 3 * v) for v in backlit(4)], '标准 at PULL 80, backlit', True, 1, 0)]
        with ProcessPoolExecutor(int(os.environ.get('JOBS', 2))) as ex:
            for ok, t in ex.map(small, C): print('   ' if ok else 'BAD', t, flush=True); bad += not ok
    print('all OK' if not bad else f'{bad} BAD'); return bool(bad)


if __name__ == '__main__': sys.exit(main())
