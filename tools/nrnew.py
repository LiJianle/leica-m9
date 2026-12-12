#!/usr/bin/env python3
"""New in-camera JPEG noise reduction ("高感降噪" v2): integer reference model.

Replaces the stock Process_Noise (docs/jpeg-noise.md) when the switch is on and ISO >= 400.
Works on the same two int16 planes the stock stage gets, after GreenInterpolationWithCo:
  G  full-resolution green (14-bit, black level included)   -> luma noise
  X  colour difference at the R sites (even, even) and B sites (odd, odd)  -> colour noise
     (green sites of X are untouched, like the stock stage)

Algorithm: undecimated ("a trous") wavelet soft-thresholding, integer only.
  smooth(a, d) = separable [1 2 1]/4 with taps d apart, each pass (x + 2y + z + 2) >> 2
  luma:   L0 = G, L(k+1) = smooth(Lk, d_k) with d = 1, 2, 4                 reach 7 px
  chroma: per lattice (taps 2 px apart in the plane), d = 1, 2, 2 lattice steps   reach 10 px
  out = L3 + sum_k soft(Lk - L(k+1), T_k),   soft(D, T) = D - clamp(D, -T, T)
  T_k = sig[G >> 6] * m_k >> 12             sig: per-ISO noise table (Q4), m_k: per-level gain (Q8)
The noise table is sqrt(a + b * (v - black)) for the ISO, calibrated on the owner's ISO 400..800 DNGs
through the firmware green interpolation (scratch analysis, 2026-12-11). Colour planes scale it by
sqrt(c0 + c1 * gain^2) of the white-balance gain of the colour they carry (B on the R sites, R on
the B sites; see docs/jpeg-noise.md section 2).

Reach 10 px in total; the camera's block overlap is 16 = 4 (entry border) + 10 + 2 (sharpening).
"""
import numpy as np

# noise model of the G plane: sigma^2 = a + b * (G - black), per ISO index (ISO >= 800 use 800's)
NOISE = {4: (14, .025), 5: (16, .027), 6: (22, .030), 7: (28, .035)}
C0, C1 = 3.0, 1.6                      # colour plane: ratio^2 = C0 + C1 * gain^2 (fit on flat crops)
LUMA_LEVEL = (1.0, 1.4, 1.0)           # relative noise of luma levels 1..3 (measured)
CHROMA_LEVEL = (1.0, 0.85, 0.75)       # relative noise of colour levels 1..3 (measured, last one extrapolated)
LUMA_D = (1, 2, 4)
CHROMA_D = (1, 2, 2)

# strength presets: (luma lambda, chroma lambda)
PRESETS = {'弱': (1.0, 2.0), '中': (1.5, 3.0), '强': (2.0, 4.0)}


def sig_table(iso_idx, blk):
    """u16[256] Q4: noise sigma of G for G in [64 i, 64 i + 64)"""
    a, b = NOISE[min(max(iso_idx, 4), 7)]
    v = np.maximum(np.arange(256) * 64 + 32 - blk, 0)
    return np.rint(16 * np.sqrt(a + b * v)).astype(np.int64)


def level_gains(lam, rel, extra=1.0):
    """m_k Q8 (so T = sig_q4 * m >> 12 is sigma * lam * rel * extra)"""
    return [int(round(256 * lam * r * extra)) for r in rel]


def colour_factor(gain_q14):
    g = gain_q14 / 16384
    return float(np.sqrt(C0 + C1 * g * g))


def smooth(a, d):
    """separable [1 2 1]/4, taps d apart, edge-replicated (the camera only keeps the block interior)"""
    a = np.asarray(a, np.int64)
    p = np.pad(a, ((d, d), (0, 0)), mode='edge')
    a = (p[:-2 * d] + 2 * p[d:-d] + p[2 * d:] + 2) >> 2
    p = np.pad(a, ((0, 0), (d, d)), mode='edge')
    return (p[:, :-2 * d] + 2 * p[:, d:-d] + p[:, 2 * d:] + 2) >> 2


def soft(D, T):
    return D - np.clip(D, -T, T)


def wavelet(S, idx, sig, m, dil):
    """S int plane, idx = G >> 6 at the same positions (clamped 0..255)"""
    L = S.astype(np.int64)
    s = sig[idx]
    out = np.zeros_like(L)
    for k, d in enumerate(dil):
        N = smooth(L, d)
        out += soft(L - N, (s * m[k]) >> 12)
        L = N
    return out + L


def apply(G, X, iso_idx, blk, gains, lam_luma, lam_chroma):
    """-> (G', X') ; gains = (R, G, B) Q14 white-balance gains of the job"""
    G = np.minimum(np.asarray(G, np.int64), 16383)
    X = np.asarray(X, np.int64).copy()
    sig = sig_table(iso_idx, blk)
    idx = np.clip(G >> 6, 0, 255)
    G2 = G
    if lam_luma:
        G2 = np.clip(wavelet(G, idx, sig, level_gains(lam_luma, LUMA_LEVEL), LUMA_D), 0, 16383)
    if lam_chroma:
        # R sites (even, even) carry B - G; B sites (odd, odd) carry R - G
        for (py, px), gain in (((0, 0), gains[2]), ((1, 1), gains[0])):
            m = level_gains(lam_chroma, CHROMA_LEVEL, colour_factor(gain))
            X[py::2, px::2] = wavelet(X[py::2, px::2], idx[py::2, px::2], sig, m, CHROMA_D)
    return G2, X


# ---------------------------------------------------------------- preview on the owner's photos
def _preview_one(path):
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import nrsim, nrprev
    from PIL import Image
    z = np.load(path)
    name, kind = os.path.basename(path)[:-4].rsplit('_', 1)
    iso, ii, blk = int(z['iso']), int(z['iso_idx']), int(z['blk'])
    G, X = z['G'].astype(np.int64), z['X'].astype(np.int64)
    gains = tuple(int(v) for v in z['gains'])
    k = z['k'].item() if z['k'].ndim == 0 else tuple(z['k'])
    oy, ox, C = int(z['oy']), int(z['ox']), nrprev.CROP
    step9 = {'A': 1, 'B': 5} if iso >= 800 else {'B': 4}
    planes = [nrsim.apply(G, X, nrprev.params(ii, gains, {})), nrsim.apply(G, X, nrprev.params(ii, gains, step9))]
    planes += [apply(G, X, ii, blk, gains, *PRESETS[n]) for n in PRESETS]
    out_dir = os.path.join(nrprev.OUT, 'v2')
    files = [f'v2/{name}_{kind}_jpg.png']
    Image.fromarray(z['jpg']).save(os.path.join(nrprev.OUT, files[0]))
    stats = {'jpg': [round(v, 2) for v in nrprev.noise(z['jpg'].astype(np.int32))]}
    for i, (Gn, Xn) in enumerate(planes):
        img = nrprev.render(Gn.astype(np.int64), Xn.astype(np.int64), blk, k)[oy:oy + C, ox:ox + C]
        fn = f'v2/{name}_{kind}_v{i}.png'
        Image.fromarray(img).save(os.path.join(nrprev.OUT, fn))
        files.append(fn)
        stats[f'v{i}'] = [round(v, 2) for v in nrprev.noise(img.astype(np.int32))]
    return {'name': name, 'iso': iso, 'kind': kind, 'files': files, 'stats': stats}


NOTE = """每行是同一块画面（100% 裁切，放大 2 倍显示）。第 1 格是相机拍的真 JPG，第 2 格是按相机流程模拟的原厂效果（应该和真 JPG 很像），
第 3 格是上一版（第 9 步：只调原厂降噪的档位），后 3 格是<b>新做的降噪算法</b>（弱 / 中 / 强）。
新算法同时压亮度噪点（颗粒）和色彩噪点（彩色斑块），并按每档 ISO、每种亮度下的实际噪点大小自动定门限：只抹掉比噪点小的起伏，比噪点大的边缘和纹理保留。
每张照片两块：<b>平</b>=平坦暗部（看噪点），<b>细</b>=细节区（看细节有没有被抹掉）。
<br>点图片放大，放大后用 ← → 键切换方案。图下数字是剩余噪点：亮度 / 色彩，越小越干净。"""


def preview():
    import glob, json, os, sys
    from multiprocessing import Pool
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import nrprev
    os.makedirs(os.path.join(nrprev.OUT, 'v2'), exist_ok=True)
    paths = sorted(glob.glob(os.path.join(nrprev.OUT, 'planes', '*.npz')))
    with Pool(6) as pool:
        R = pool.map(_preview_one, paths)
    labels = ['真 JPG', '原厂（模拟）', '上一版（第 9 步）'] + [f'新算法 {n}' for n in PRESETS]
    key = lambda i: 'jpg' if i == 0 else f'v{i - 1}'
    body = []
    for title, sel in (('ISO 800', lambda r: r['iso'] >= 800), ('ISO 400–640', lambda r: r['iso'] < 800)):
        rs = sorted([r for r in R if sel(r)], key=lambda r: (r['name'], r['kind'] != 'flat'))
        if not rs:
            continue
        body.append(f'<h2>{title}（{len(rs) // 2} 张）</h2>')
        avg = np.mean([[r['stats'][key(i)] for i in range(len(labels))] for r in rs if r['kind'] == 'flat'], 0)
        body.append('<p class="note">平坦区平均剩余噪点（亮度 / 色彩）：' +
                    '；'.join(f'{l} {a[0]:.2f} / {a[1]:.2f}' for l, a in zip(labels, avg)) + '</p>')
        for r in rs:
            files = json.dumps(r['files'])
            cells = ''.join(f'<div class="cell"><div class="cap">{labels[i]}</div><img loading="lazy" src="{f}" onclick=\'op({files},{i})\'>'
                            f'<div class="num">{r["stats"][key(i)][0]:.2f} / {r["stats"][key(i)][1]:.2f}</div></div>'
                            for i, f in enumerate(r['files']))
            body.append(f'<div class="cap">{r["name"]} · ISO {r["iso"]} · {"平" if r["kind"] == "flat" else "细"}</div><div class="row">{cells}</div>')
    html = nrprev.PAGE.replace('机内 JPEG 降噪对比（100% 裁切，放大 2 倍显示）', '新降噪算法对比')
    import re
    html = re.sub(r'<p class="note">每行是同一块画面.*?</p>', '<p class="note">' + NOTE + '</p>', html, flags=re.S)
    html = html.replace('__BODY__', '\n'.join(body)).replace('__V__', json.dumps(labels, ensure_ascii=False))
    open(os.path.join(nrprev.OUT, 'v2.html'), 'w').write(html)
    print('wrote', os.path.join(nrprev.OUT, 'v2.html'), len(R), 'crops')


if __name__ == '__main__':
    import sys
    if sys.argv[1:] == ['preview']:
        preview()
