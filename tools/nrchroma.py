#!/usr/bin/env python3
"""Colour-only noise reduction preview ("只降色彩噪点、不碰颗粒").

Same integer model as tools/nrnew.py, but the luma (G plane) is left exactly as the stock pipeline
makes it: only the colour-difference lattices of X are wavelet-thresholded. Luma grain and fine
detail stay; the blotchy red/green colour noise goes.

  python3 tools/nrchroma.py preview   -> work/refset/noise/v3.html (private, local only)
"""
import glob, json, os, re, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrnew

# chroma lambda (threshold = lambda x measured colour-noise sigma)
LEVELS = {'轻': 0.5, '中': 1.0, '强': 2.0}


def apply(G, X, iso_idx, blk, gains, lam):
    return nrnew.apply(G, X, iso_idx, blk, gains, 0, lam)


def _one(path):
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
    planes.append(nrsim.apply(G, X, nrprev.params(ii, gains, {'A': 0, 'B': 5})))   # previewed first; NOT usable (seams)
    planes.append(nrsim.apply(G, X, nrprev.params(ii, gains, {'A': 0, 'B': 4})))   # step 12: strongest valid colour-only
    planes += [apply(*nrsim.apply(G, X, nrprev.params(ii, gains, {})), ii, blk, gains, lam) for lam in LEVELS.values()]
    files = [f'v3/{name}_{kind}_jpg.png']
    Image.fromarray(z['jpg']).save(os.path.join(nrprev.OUT, files[0]))
    stats = {'jpg': [round(v, 2) for v in nrprev.noise(z['jpg'].astype(np.int32))]}
    for i, (Gn, Xn) in enumerate(planes):
        img = nrprev.render(np.asarray(Gn, np.int64), np.asarray(Xn, np.int64), blk, k)[oy:oy + C, ox:ox + C]
        fn = f'v3/{name}_{kind}_v{i}.png'
        Image.fromarray(img).save(os.path.join(nrprev.OUT, fn))
        files.append(fn)
        stats[f'v{i}'] = [round(v, 2) for v in nrprev.noise(img.astype(np.int32))]
    return {'name': name, 'iso': iso, 'kind': kind, 'files': files, 'stats': stats}


NOTE = """这一版<b>只去彩色斑点，亮度颗粒一点不动</b>：亮度那一层和原厂完全相同，只处理颜色那一层。
所以细节、锐度、颗粒感都和原厂一样，只是暗部那些红红绿绿的小色斑变干净。
每行是同一块画面（100% 裁切，放大 2 倍显示）。第 1 格是相机拍的真 JPG，第 2 格是按相机流程模拟的原厂效果，第 3 格是上一版（第 9 步），
第 4 格是<b>方案甲</b>初版（色彩开到 B=5）：核对固件后发现这一档只开色彩时边界算错，相机里每 32 行会出接缝，<b>不能用</b>；
第 5 格是<b>第 12 步实际用的甲</b>：只开色彩的最强安全档 B=4（不加新程序）；
后 3 格是<b>方案乙</b>：新写的只降色彩算法，轻 / 中 / 强（去色斑更彻底，但要在图像处理器里加新程序）。每张照片两块：<b>平</b>=平坦暗部（看色斑），<b>细</b>=细节区（看彩色小细节有没有变灰）。
<br>点图片放大，放大后用 ← → 键切换方案。图下数字是剩余噪点：亮度 / 色彩，越小越干净（新方案的亮度数字应该和原厂一样）。"""


def preview():
    from multiprocessing import Pool
    import nrprev
    os.makedirs(os.path.join(nrprev.OUT, 'v3'), exist_ok=True)
    paths = sorted(glob.glob(os.path.join(nrprev.OUT, 'planes', '*.npz')))
    with Pool(6) as pool:
        R = pool.map(_one, paths)
    labels = ['真 JPG', '原厂（模拟）', '上一版（第 9 步）', '甲（初版 B=5，相机里会出接缝，不用）', '甲（第 12 步实际用的 B=4）'] + [f'乙：新算法只降色彩 {n}' for n in LEVELS]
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
    html = nrprev.PAGE.replace('机内 JPEG 降噪对比（100% 裁切，放大 2 倍显示）', '只降色彩噪点对比')
    html = re.sub(r'<p class="note">每行是同一块画面.*?</p>', '<p class="note">' + NOTE + '</p>', html, flags=re.S)
    html = html.replace('__BODY__', '\n'.join(body)).replace('__V__', json.dumps(labels, ensure_ascii=False))
    tog = ('<p class="note"><label><input type="checkbox" onchange="document.body.classList.toggle(\'boost\',this.checked)"> '
           '提亮 + 加饱和看色斑（只是看图辅助，照片本身不会这样）</label></p>'
           '<style>body.boost img{filter:brightness(1.7) saturate(1.8)}</style>')
    html = html.replace('<h2>', tog + '<h2>', 1)
    open(os.path.join(nrprev.OUT, 'v3.html'), 'w').write(html)
    print('wrote', os.path.join(nrprev.OUT, 'v3.html'), len(R), 'crops')


if __name__ == '__main__':
    if sys.argv[1:] == ['preview']:
        preview()
