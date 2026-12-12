#!/usr/bin/env python3
"""How close can the camera's OWN pipeline get to "neutral DNG + LUT" (tools/lutdng.py)?

The BF561 colour stage per pixel (docs/bf561-map.md 3.3): c = white-balanced camera RGB (0..1 of clip),
pick matrix M0 if G <= R else M1 (Q13), v = clamp(M c, 0..1) in 11 bits, out = T[v] (one u8[2048] for all
three channels). If a LUT look can be approximated by choosing M0, M1 and T, the camera needs no new
kernel at all, only different data -> no speed cost.

Fit per LUT (alternating): T = monotone fit of target vs v over all channels; M0 / M1 = least squares of
T^-1(target) on c, per region. Target = lutdng develop (neutral base) + LUT, sampled on the 29 photos.

  python3 tools/lutfit.py NAME [NAME ...]   (names from work/refset/lut/luts.json)
  -> work/refset/lut/<NAME>~fit/ previews + fit.json (M0, M1 Q13, T u8[2048]), errors printed
"""
import json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import lutdng
from lutsim import read_cube, cam_table, apply_cam

REF, OUT = lutdng.REF, lutdng.OUT
NAMES = [p['name'] for p in json.load(open(os.path.join(REF, 'set.json')))['pairs']]


def camera_input(name):
    """white-balanced camera RGB (clipped at 1) and the matrix/gain the neutral develop uses"""
    import m9tiff
    path = os.path.join(REF, 'pairs', name + '.DNG')
    b = open(path, 'rb').read()
    d = dict(m9tiff.ifds(b)[0]); t0, raw = d['IFD0'], d['SUB0']
    W, H = raw[0x100], raw[0x101]
    so = raw[0x111]; so = so if isinstance(so, list) else [so]
    sc = raw[0x117]; sc = sc if isinstance(sc, list) else [sc]
    a = np.frombuffer(b''.join(b[o:o + c] for o, c in zip(so, sc)), np.uint8)[:W * H].reshape(H, W)
    ox, oy = raw.get(0xc61f, [0, 0]); cw, ch = raw.get(0xc620, [W, H])
    ox, oy, cw, ch = int(ox) & ~1, int(oy) & ~1, int(cw) & ~1, int(ch) & ~1
    a = a[oy:oy + ch, ox:ox + cw]
    lin = (np.array(raw[0xc618], np.float32) - raw[0xc61a]) / (raw[0xc61d] - raw[0xc61a])
    v = lin[a]
    cam = np.stack([v[0::2, 0::2], (v[0::2, 1::2] + v[1::2, 0::2]) / 2, v[1::2, 1::2]], -1)
    neutral = np.array(t0[0xc628], float); nn = neutral / neutral.max()
    wb = np.minimum(cam / nn.astype(np.float32), 1.0)
    m = lutdng.cam_to_srgb(np.array(t0[0xc621], float).reshape(3, 3), np.array(t0[0xc622], float).reshape(3, 3), neutral)
    m = m @ np.diag(nn) * 2.0 ** float(t0.get(0xc62a, 0.0))
    return wb, m


def neutral_base(wb, m):
    rgb = np.einsum('hwc,kc->hwk', wb, m.astype(np.float32))
    return lutdng.TONE[np.clip(np.rint(rgb * 65535), 0, 65535).astype(np.uint16)]


def sample(args):
    name, step = args
    wb, m = camera_input(name)
    return wb[::step, ::step].reshape(-1, 3), neutral_base(wb[::step, ::step], m).reshape(-1, 3)


def camera_apply(wb, M0, M1, T):
    """the camera's colour stage with our data (float matrix, 11-bit index, u8 table)"""
    sel = (wb[..., 1] > wb[..., 0])[..., None]
    v = np.where(sel, wb @ M1.T, wb @ M0.T)
    idx = np.clip(np.rint(v * 2047), 0, 2047).astype(np.int32)
    return T[idx]


def fit(c, y, iters=12):
    """c: N x 3 white-balanced camera RGB, y: N x 3 target 0..255 -> M0, M1 (float), T (u8[2048])"""
    sel = c[:, 1] > c[:, 0]
    # start: matrices from a plain fit to sRGB-ish linear target, T = sRGB-like curve
    T = np.clip(np.rint(255 * (np.arange(2048) / 2047) ** (1 / 2.2)), 0, 255)
    M = [np.eye(3), np.eye(3)]
    for it in range(iters):
        # invert T (monotone) -> wanted linear value per channel
        Tm = np.maximum.accumulate(T + np.arange(2048) * 1e-6)
        x_want = np.interp(y, Tm, np.arange(2048) / 2047)
        for k, msk in ((0, ~sel), (1, sel)):
            if msk.sum() > 50:
                M[k] = np.linalg.lstsq(c[msk], x_want[msk], rcond=None)[0].T
        v = np.where(sel[:, None], c @ M[1].T, c @ M[0].T)
        idx = np.clip(np.rint(v * 2047), 0, 2047).astype(int).ravel()
        yy = y.ravel()
        s = np.bincount(idx, yy, 2048); n = np.bincount(idx, None, 2048)
        have = n > 0
        T = np.interp(np.arange(2048), np.nonzero(have)[0], s[have] / n[have])
        T = np.maximum.accumulate(T)                 # monotone
        T[0] = min(T[0], y.min())
    return M[0], M[1], np.clip(np.rint(T), 0, 255).astype(np.uint8)


def q13(M):
    return np.clip(np.rint(M * 8192), -32768, 32767).astype(int)


def render(args):
    name, lname, cube, M0, M1, T = args
    wb, m = camera_input(name)
    base = neutral_base(wb, m)
    exact = apply_cam(base, cam_table(read_cube(cube)))
    approx = camera_apply(wb, q13(M0) / 8192, q13(M1) / 8192, T)
    d = np.abs(exact.astype(int) - approx.astype(int))
    h = round(approx.shape[0] * lutdng.PREV_W / approx.shape[1])
    Image.fromarray(approx).resize((lutdng.PREV_W, h), Image.LANCZOS).save(
        os.path.join(OUT, lname + '~fit', 'prev', name + '.jpg'), quality=88)
    return name, float(d.mean()), float(np.percentile(d, 99))


def main(names):
    luts = lutdng.registry()
    with Pool(6) as pool:
        S = pool.map(sample, [(n, 8) for n in NAMES])
    c = np.concatenate([s[0] for s in S]); base = np.concatenate([s[1] for s in S])
    for lname in names:
        cube = luts[lname]
        y = apply_cam(base.reshape(-1, 1, 3), cam_table(read_cube(cube))).reshape(-1, 3).astype(float)
        M0, M1, T = fit(c, y)
        os.makedirs(os.path.join(OUT, lname + '~fit', 'prev'), exist_ok=True)
        json.dump({'lut': cube, 'M0_q13': q13(M0).tolist(), 'M1_q13': q13(M1).tolist(), 'T': T.tolist()},
                  open(os.path.join(OUT, lname + '~fit', 'fit.json'), 'w'))
        with Pool(6) as pool:
            R = pool.map(render, [(n, lname, cube, M0, M1, T) for n in NAMES])
        mean = np.mean([r[1] for r in R]); p99 = np.mean([r[2] for r in R])
        worst = max(R, key=lambda r: r[1])
        print(f'{lname}: approx vs exact LUT  mean |diff| {mean:.2f} levels, 99th pct {p99:.1f}; worst photo {worst[0]} {worst[1]:.2f}')


if __name__ == '__main__':
    main(sys.argv[1:])
