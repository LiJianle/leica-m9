#!/usr/bin/env python3
"""Evaluate auto white balance on the owner's own library (work/refset/all.json, stock firmware shots).

For every auto-WB pair it rebuilds, from the DNG:
  * the camera's 30x20 metering grid (cell means of R, (G1+G2)/2, B, black-subtracted, 14-bit),
    which is what the AWB code sees (docs/awb-path.md);
  * the stock AWB result (AsShotNeutral of the DNG -> Q14 gains);
  * two independent illuminant references computed from the full-resolution RAW:
      GP  = grey pixels (Yang et al. 2015): pixels whose log-RGB local contrast is equal in all
            three channels are grey whatever the light; average the greyest 0.1 %.
      SoG = shades of grey, p = 6.
    A shot gets a reference only when GP and SoG agree within REF_AGREE degrees.
Then it scores the stock AWB, the current m9-plus refinement (awbpatch.model) and candidates.

  python3 tools/awblib.py cache      # -> work/refset/awb/cache.npz  (slow, once)
  python3 tools/awblib.py eval       # scores
"""
import json, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'work', 'refset', 'awb')
REF_AGREE = 2.5


def load_raw(path):
    import m9tiff as tiff
    b = open(path, 'rb').read()
    d = dict(tiff.ifds(b)[0])
    t0, raw = d['IFD0'], d['SUB0']
    W, H = raw[0x100], raw[0x101]
    so = raw[0x111]; so = so if isinstance(so, list) else [so]
    sc = raw[0x117]; sc = sc if isinstance(sc, list) else [sc]
    a = np.frombuffer(b''.join(b[o:o + c] for o, c in zip(so, sc)), dtype=np.uint8)[:W * H].reshape(H, W)
    lin = np.array(raw[0xc618], dtype=np.float32)
    black, white = raw[0xc61a], raw[0xc61d]
    black = black[0] if isinstance(black, list) else black
    v = lin[a] - black
    return v, float(white - black), np.array(t0[0xc628], dtype=np.float64)


def grid(v):
    """30 x 20 cells of the RGGB frame -> 600 x (R, G, B) ints, row-major like the FPGA grid"""
    H, W = v.shape
    ch = [v[0::2, 0::2], (v[0::2, 1::2] + v[1::2, 0::2]) / 2, v[1::2, 1::2]]
    h, w = H // 2, W // 2
    ys = np.linspace(0, h, 21).astype(int)
    xs = np.linspace(0, w, 31).astype(int)
    out = []
    for j in range(20):
        for i in range(30):
            out.append([int(min(round(c[ys[j]:ys[j + 1], xs[i]:xs[i + 1]].mean()), 0x3fff)) for c in ch])
    return out


def _box(x, n):
    k = np.ones(n) / n
    x = np.apply_along_axis(lambda r: np.convolve(r, k, 'same'), 0, x)
    return np.apply_along_axis(lambda r: np.convolve(r, k, 'same'), 1, x)


def references(v, white):
    """-> (GP rgb, SoG rgb), unit vectors"""
    q = [v[0::2, 0::2], (v[0::2, 1::2] + v[1::2, 0::2]) / 2, v[1::2, 1::2]]
    q = [c[:c.shape[0] // 4 * 4, :c.shape[1] // 4 * 4].reshape(c.shape[0] // 4, 4, c.shape[1] // 4, 4).mean((1, 3)) for c in q]
    rgb = np.stack(q, -1)                                    # ~ 650 x 434
    ok = (rgb.max(-1) < 0.95 * white) & (rgb.min(-1) > 0.002 * white)
    # shades of grey
    p = 6
    s = np.array([(rgb[..., k][ok] ** p).mean() ** (1 / p) for k in range(3)])
    sog = s / np.linalg.norm(s)
    # grey pixels
    L = np.log(np.maximum(rgb, 1e-3))
    C = []
    for k in range(3):
        sm = _box(L[..., k], 3)
        lap = np.abs(sm - _box(sm, 5))
        C.append(lap)
    C = np.stack(C, -1)
    m = C.mean(-1)
    gi = C.std(-1) / np.maximum(m, 1e-6)
    good = ok & (m > np.percentile(m[ok], 30))
    gi = np.where(good, _box(gi, 5), np.inf)
    n = max(int(good.sum() * 0.001), 20)
    idx = np.argsort(gi, axis=None)[:n]
    sel = rgb.reshape(-1, 3)[idx]
    sel = sel / np.linalg.norm(sel, axis=1, keepdims=True)
    g = sel.mean(0)
    return g / np.linalg.norm(g), sog


def _one(p):
    path = os.path.join(p['src'], p['dir'], p['name'] + '.DNG')
    v, white, neutral = load_raw(path)
    gp, sog = references(v, white)
    return {'name': p['name'], 'iso': p['iso'], 'time': p['time'], 'neutral': neutral.tolist(),
            'grid': grid(v), 'gp': gp.tolist(), 'sog': sog.tolist(), 'warm': p['warm'], 'key': p['key']}


def cache():
    from multiprocessing import Pool
    a = json.load(open(os.path.join(ROOT, 'work', 'refset', 'all.json')))
    src = a['src']
    pairs = [dict(p, src=src) for p in a['pairs']
             if p['wb_mode'] == 0 and p['jpg_chroma'] >= 6 and p['jpg_mean'] >= 20]
    os.makedirs(OUT, exist_ok=True)
    with Pool(6) as pool:
        R = pool.map(_one, pairs)
    json.dump(R, open(os.path.join(OUT, 'cache.json'), 'w'))
    print('cached', len(R))


def angle(a, b):
    a = np.asarray(a, float); b = np.asarray(b, float)
    c = a @ b / np.linalg.norm(a) / np.linalg.norm(b)
    return float(np.degrees(np.arccos(min(1.0, c))))


def gains_to_illum(g):
    """Q14 gains -> illuminant rgb (the colour that the gains make grey)"""
    return np.array([1 / g[0], 1 / g[1], 1 / g[2]], float)


def stock_gains(neutral):
    g = 1 / np.asarray(neutral)
    g = g / g.min()
    return tuple(int(round(0x4000 * x)) for x in g)


def load():
    return json.load(open(os.path.join(OUT, 'cache.json')))


def evaluate(models, R=None, verbose=True):
    import nrsim
    R = R or load()
    rows = []
    for r in R:
        ref_ok = angle(r['gp'], r['sog']) <= REF_AGREE
        ref = (np.array(r['gp']) + np.array(r['sog'])) / 2
        sg = stock_gains(r['neutral'])
        ii = nrsim.ISOS.index(r['iso']) if r['iso'] in nrsim.ISOS else 0
        res = {}
        for name, m in models.items():
            g = m(sg, ii, [tuple(c) for c in r['grid']])
            res[name] = gains_to_illum(g)
        rows.append((r, ref_ok, ref, res))
    out = {}
    for name in models:
        e = [angle(res[name], ref) for r, ok, ref, res in rows if ok]
        out[name] = (np.median(e), np.mean(e), np.percentile(e, 90), max(e))
    n_ref = sum(ok for _, ok, _, _ in rows)
    # burst consistency: shots within 120 s of each other
    from datetime import datetime
    t = lambda r: datetime.strptime(r['time'], '%Y:%m:%d %H:%M:%S').timestamp()
    rows_t = sorted(rows, key=lambda x: t(x[0]))
    groups, cur = [], [rows_t[0]]
    for x in rows_t[1:]:
        if t(x[0]) - t(cur[-1][0]) <= 120:
            cur.append(x)
        else:
            groups.append(cur); cur = [x]
    groups.append(cur)
    groups = [g for g in groups if len(g) >= 2]
    cons = {}
    for name in models:
        d = []
        for g in groups:
            il = [res[name] / np.linalg.norm(res[name]) for _, _, _, res in g]
            mu = np.mean(il, 0)
            d += [angle(x, mu) for x in il]
        cons[name] = np.mean(d)
    if verbose:
        print(f'{len(rows)} auto-WB shots, {n_ref} with an agreeing reference, {len(groups)} bursts')
        print(f'{"":28s} {"median":>7s} {"mean":>6s} {"p90":>6s} {"max":>6s}  burst spread')
        for name in models:
            a = out[name]
            print(f'{name:28s} {a[0]:7.2f} {a[1]:6.2f} {a[2]:6.2f} {a[3]:6.2f}  {cons[name]:.2f}')
    return out, cons, rows


def stock_model(sg, ii, grid):
    return sg


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'eval'
    if cmd == 'cache':
        cache()
    else:
        import awbpatch
        evaluate({'原厂': stock_model, '现在的细调': awbpatch.model})
