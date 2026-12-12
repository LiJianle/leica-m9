#!/usr/bin/env python3
"""Preview stronger in-camera JPEG noise reduction on the owner's own high-ISO DNG+JPG pairs.

Per photo, two 100 % crops (a flat area and a detailed area) go through the camera's own steps:
  DNG -> camera white balance (nrsim.dng_bayer) -> the firmware green interpolation, run in the
  simulator (exact) -> Process_Noise with stock or modified LUTS parameters (nrsim, bit-exact)
  -> R/B interpolation (bilinear on the colour differences: approximate) -> matrix + tone (tonesim).
The camera's sharpening (after noise reduction) is stood in for by a small unsharp mask on luma
(SHARP, calibrated so the simulated stock has the real JPG's fine luma noise). Every option, the
stock one included, goes through the same simulation; the real JPG is shown next to them as the
reference. On L1000729 (ISO 800, flat crop) real JPG vs simulated stock: luma 1.87 / 1.92,
chroma 1.43 / 1.40 (noise() units); mean colour within about 1 level.

    python3 tools/nrprev.py check NAME      alignment and noise of the simulated stock vs the real JPG
    python3 tools/nrprev.py run             all cases -> work/refset/noise/index.html (private, local only)

Only per-ISO LUTS fields are varied (A, B, s264); the weight curve (LUTS 0x4f0) is shared by every
ISO, so it is left alone. Valid (A, B) pairs: A=0 with B 0..4, A=1 with B 0 or 5 (docs/jpeg-noise.md).
"""
import json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrsim, tonesim, refset

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'work', 'refset', 'noise')
CROP = 192
PAD = 32                          # extra raw pixels around a crop (interpolation + NR reach + alignment)

# (label, change to the stock parameters of the photo's own ISO)
VARIANTS = [
    ('原厂', {}),
    ('色彩降噪 中', {'B': 3}),
    ('色彩降噪 强', {'B': 4}),
    ('色彩最强 + 亮度降噪', {'A': 1, 'B': 5}),
]
# raising s264 (x2..x8) on top of A=1/B=5 changed almost nothing (luma 1.00 -> 0.98, chroma 0.64 -> 0.55)
SHARP = 0.45


def params(iso_idx, gains, change):
    p = dict(nrsim.noise_params(iso_idx, 2, wb=gains))
    if 's264x' in change:
        p['s264'] = p['s264'] * change['s264x']
        p.update(nrsim.calculate_noise_parameter(p['s264'], 0, gains, p['k'][0], p['k'][2]))
    for k in ('A', 'B'):
        if k in change:
            p[k] = change[k]
    return p


def rb_interp(G, X, blk):
    """X -> full-resolution RGB, black removed. Measured on firmware GI output (regression over real
    crops): at the R sites (even, even) X is about B_est - G (from the diagonal B neighbours), at the
    B sites (odd, odd) it is about R_est - G; the site's own raw value does not enter. So R - G lives
    on the B lattice and B - G on the R lattice; each is spread bilinearly. (The firmware's own R/B
    interpolation is not decoded: approximate.)"""
    H, W = G.shape
    k = np.array([1, 2, 1], np.float64)
    def spread(mask):
        d = np.where(mask, X, 0).astype(np.float64)
        m = mask.astype(np.float64)
        for a in (0, 1):
            d = np.apply_along_axis(lambda r: np.convolve(r, k, 'same'), a, d)
            m = np.apply_along_axis(lambda r: np.convolve(r, k, 'same'), a, m)
        return d / np.maximum(m, 1e-9)
    yy, xx = np.mgrid[0:H, 0:W]
    db = spread((yy % 2 == 0) & (xx % 2 == 0))
    dr = spread((yy % 2 == 1) & (xx % 2 == 1))
    g = G.astype(np.float64)
    rgb = np.stack([g + dr, g, g + db], -1) - blk
    return np.maximum(np.rint(rgb), 0).astype(np.int64)


def _box(x, n):
    from numpy.lib.stride_tricks import sliding_window_view as sw
    pad = ((n // 2, n // 2), (n // 2, n // 2)) + ((0, 0),) * (x.ndim - 2)
    return sw(np.pad(x, pad, mode='reflect'), (n, n), axis=(0, 1)).mean((-1, -2))


def render(G, X, blk, k):
    img = tonesim.table(2)[tonesim.matrix11(rb_interp(G, X, blk), k)].astype(np.float64)
    y = img @ [.299, .587, .114]
    return np.clip(np.rint(img + (SHARP * (y - _box(y, 3)))[..., None]), 0, 255).astype(np.uint8)


def raw_crop(bayer, x0, y0, size):
    """even-aligned raw window around JPG crop (x0, y0) with PAD on every side"""
    a, c = (y0 - PAD) & ~1, (x0 - PAD) & ~1
    return bayer[a:a + size + 2 * PAD, c:c + size + 2 * PAD], a, c


def sim_crop(bayer, gains, blk, iso_idx, k, x0, y0, size=CROP):
    win, a, c = raw_crop(bayer, x0, y0, size)
    G, X = nrsim.green_interp_frame(win, tile=win.shape, margin=0, progress=False)
    out = []
    for _, ch in VARIANTS:
        p = params(iso_idx, gains, ch)
        G2, X2 = nrsim.apply(G, X, p)
        out.append(render(G2.astype(np.int64), X2.astype(np.int64), blk, k))
    return out, a, c


def best_shift(sim, jpg_full, a, c, x0, y0, size=CROP):
    """(dy, dx) so that sim[PADy+dy.., PADx+dx..] lines up with the JPG crop at (x0, y0)"""
    j = jpg_full[y0:y0 + size, x0:x0 + size].astype(np.float64) @ [.299, .587, .114]
    s = sim.astype(np.float64) @ [.299, .587, .114]
    best = None
    for dy in range(-4, 5):
        for dx in range(-4, 5):
            oy, ox = y0 - a + dy, x0 - c + dx
            w = s[oy:oy + size, ox:ox + size]
            e = np.abs((w - w.mean()) - (j - j.mean())).mean()
            if best is None or e < best[0]:
                best = (e, oy, ox)
    return best


def noise(img):
    """(luma, chroma) noise of a crop in 8-bit levels: luma = std of the residual to a 5x5 box blur,
    chroma = std of Cb/Cr residual to a 15x15 box blur (the M9's colour noise is blotchy)"""
    x = img.astype(np.float64)
    y = x @ [.299, .587, .114]
    cb = x @ [-.1687, -.3313, .5]
    cr = x @ [.5, -.4187, -.0813]
    return (float((y - _box(y, 5)).std()),
            float(np.hypot((cb - _box(cb, 15)).std(), (cr - _box(cr, 15)).std())))


def detail_crop(jpg, flat):
    """a mid-tone, textured area away from the flat crop"""
    y = jpg.astype(np.float32) @ np.array([.299, .587, .114], np.float32)
    H, W = y.shape
    S, best = CROP, None
    for by in range(64, H - S - 64, 96):
        for bx in range(64, W - S - 64, 96):
            if abs(bx - flat[0]) < 2 * S and abs(by - flat[1]) < 2 * S:
                continue
            b = y[by:by + S, bx:bx + S]
            m = b.mean()
            if not 30 < m < 170:
                continue
            g = np.abs(np.diff(b, axis=1)).mean()
            if best is None or g > best[0]:
                best = (g, bx, by)
    return (best[1], best[2]) if best else (W // 2, H // 2)


def case(job):
    name, d, src, flat = job
    bayer, gains, blk, iso = nrsim.dng_bayer(os.path.join(src, d, name + '.DNG'))
    iso_idx = nrsim.ISOS.index(iso)
    jpg = np.asarray(Image.open(os.path.join(src, d, name + '.JPG')).convert('RGB'))
    meta = json.load(open(os.path.join(ROOT, 'work', 'refset', 'all.json')))['pairs']
    pm = [p for p in meta if p['name'] == name][0]
    k = tonesim.sat_pair(pm)
    if flat is None:
        y = jpg.astype(np.float32) @ np.array([.299, .587, .114], np.float32)
        H, W = y.shape
        best = None
        for by in range(64, H - 256 - 64, 128):
            for bx in range(64, W - 256 - 64, 128):
                b = y[by:by + 256, bx:bx + 256]
                if not 25 < b.mean() < 140:
                    continue
                s = b.reshape(16, 16, 16, 16).mean((1, 3)).std()
                if best is None or s < best[0]:
                    best = (s, bx, by)
        flat = [best[1], best[2]] if best else [W // 2 - 128, H // 2 - 128]
    fx, fy = flat[0] + 32, flat[1] + 32
    res = {'name': name, 'iso': iso, 'crops': []}
    for kind, (x0, y0) in (('flat', (fx, fy)), ('detail', detail_crop(jpg, (fx, fy)))):
        sims, a, c = sim_crop(bayer, gains, blk, iso_idx, k, x0, y0)
        e, oy, ox = best_shift(sims[0], jpg, a, c, x0, y0)
        J = jpg[y0:y0 + CROP, x0:x0 + CROP].astype(np.int32)
        S0 = sims[0][oy:oy + CROP, ox:ox + CROP].astype(np.int32)
        stats = {'align_err': round(float(e), 2), 'shift': [oy - (y0 - a), ox - (x0 - c)],
                 'jpg': [round(v, 2) for v in noise(J)], 'sim_stock': [round(v, 2) for v in noise(S0)]}
        files = []
        for i, s in enumerate(sims):
            Si = s[oy:oy + CROP, ox:ox + CROP].astype(np.int32)
            fn = f'img/{name}_{kind}_v{i}.png'
            Image.fromarray(Si.astype(np.uint8)).save(os.path.join(OUT, fn))
            files.append(fn)
            stats[f'v{i}'] = [round(v, 2) for v in noise(Si)]
        fn = f'img/{name}_{kind}_jpg.png'
        Image.fromarray(J.astype(np.uint8)).save(os.path.join(OUT, fn))
        files.insert(0, fn)
        res['crops'].append({'kind': kind, 'xy': [x0, y0], 'files': files, 'stats': stats})
    return res


def jobs():
    A = json.load(open(os.path.join(ROOT, 'work', 'refset', 'all.json')))
    N = json.load(open(os.path.join(OUT, 'noise.json')))
    flat = {p['name']: p['crop'][:2] for p in N['pairs']}
    excl = set(refset.EXCLUDE)
    out = []
    for p in A['pairs']:
        if p['iso'] >= 400 and p['name'] not in excl:
            out.append((p['name'], p['dir'], A['src'], flat.get(p['name'])))
    return out


PAGE = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>机内 JPEG 降噪对比</title>
<style>
body{background:#141416;color:#ddd;font:14px -apple-system,"PingFang SC",sans-serif;margin:20px}
h1{font-size:20px}h2{font-size:16px;margin:28px 0 6px}.note{color:#aaa;max-width:1100px;line-height:1.6}
.row{display:flex;gap:6px;margin:4px 0 10px}.cell{flex:1;min-width:0}.cell img{width:100%;image-rendering:pixelated;cursor:zoom-in;display:block}
.cap{font-size:12px;color:#bbb;margin:2px 0}.num{color:#888;font-size:11px}
#lb{position:fixed;inset:0;background:#000d;display:none;align-items:center;justify-content:center;flex-direction:column}
#lb img{height:82vh;image-rendering:pixelated}#lb .t{margin-top:8px;font-size:16px}
</style>
<h1>机内 JPEG 降噪对比（100% 裁切，放大 2 倍显示）</h1>
<p class="note">每行是同一块画面。第一格是相机拍出来的真 JPG，第二格是我用你的 DNG 按相机流程模拟的原厂效果（和真 JPG 应该很像，用来证明模拟可信），
后面几格是同样流程、只把降噪换成新档位。降噪那一步用的是相机自己的算法（已逐位还原），去马赛克和锐化是近似的。
每张照片两块：<b>平</b>=平坦暗部（看噪点），<b>细</b>=细节区（看细节有没有被抹掉）。
<br>点图片放大，放大后用 ← → 键在几个方案之间切换，最容易看出区别。下面的数字是剩余噪点：亮度 / 色彩，越小越干净。</p>
__BODY__
<div id="lb" onclick="this.style.display='none'"><img id="lbi"><div class="t" id="lbt"></div></div>
<script>
const V=__V__;let cur=null,ci=0;
function op(row,i){cur=row;ci=i;sh();document.getElementById('lb').style.display='flex'}
function sh(){document.getElementById('lbi').src=cur[ci];document.getElementById('lbt').textContent=V[ci]+'  ('+(ci+1)+'/'+V.length+')'}
document.addEventListener('keydown',e=>{if(!cur||document.getElementById('lb').style.display!='flex')return;
if(e.key=='ArrowRight'){ci=(ci+1)%cur.length;sh()}if(e.key=='ArrowLeft'){ci=(ci+cur.length-1)%cur.length;sh()}if(e.key=='Escape')document.getElementById('lb').style.display='none'});
</script></html>"""


def page(R):
    labels = ['真 JPG'] + [('原厂（模拟）' if i == 0 else v[0]) for i, v in enumerate(VARIANTS)]
    key = lambda i: 'jpg' if i == 0 else f'v{i - 1}'
    body = []
    for title, sel in (('ISO 800', lambda r: r['iso'] == 800), ('ISO 400–640（过渡区，同样几个方案）', lambda r: r['iso'] < 800)):
        rs = [r for r in R if sel(r)]
        if not rs:
            continue
        body.append(f'<h2>{title}（{len(rs)} 张）</h2>')
        avg = np.mean([[c['stats'][key(i)] for i in range(len(labels))] for r in rs for c in r['crops'] if c['kind'] == 'flat'], 0)
        body.append('<p class="note">平坦区平均剩余噪点（亮度 / 色彩）：' + '；'.join(f'{l} {a[0]:.1f} / {a[1]:.1f}' for l, a in zip(labels, avg)) + '</p>')
        for r in rs:
            for c in r['crops']:
                files = json.dumps(c['files'])
                cells = ''.join(f'<div class="cell"><div class="cap">{labels[i]}</div><img loading="lazy" src="{f}" onclick=\'op({files},{i})\'>'
                                f'<div class="num">{c["stats"][key(i)][0]:.1f} / {c["stats"][key(i)][1]:.1f}</div></div>'
                                for i, f in enumerate(c['files']))
                body.append(f'<div class="cap">{r["name"]} · ISO {r["iso"]} · {"平" if c["kind"] == "flat" else "细"}</div><div class="row">{cells}</div>')
    html = PAGE.replace('__BODY__', '\n'.join(body)).replace('__V__', json.dumps(labels, ensure_ascii=False))
    open(os.path.join(OUT, 'index.html'), 'w').write(html)


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'run'
    os.makedirs(os.path.join(OUT, 'img'), exist_ok=True)
    J = jobs()
    if cmd == 'check':
        r = case([j for j in J if j[0] == sys.argv[2]][0])
        print(json.dumps(r, ensure_ascii=False, indent=1))
        return
    with Pool(6) as pool:
        R = []
        for r in pool.imap_unordered(case, J):
            R.append(r)
            print(r['name'], r['iso'], [c['stats']['align_err'] for c in r['crops']], file=sys.stderr)
    R.sort(key=lambda r: (-r['iso'], r['name']))
    json.dump(R, open(os.path.join(OUT, 'nrprev.json'), 'w'), ensure_ascii=False, indent=1)
    page(R)
    print('wrote', os.path.join(OUT, 'index.html'), len(R), 'photos')


if __name__ == '__main__':
    main()
