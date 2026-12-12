#!/usr/bin/env python3
"""User pixel mapping, step 1: find sensor defects that the factory table does not cover.

Every DNG the camera writes is already corrected with the factory BLEMISH table (BF561
CorrectionBlemishes), so a pixel that is still an outlier at the same place in many photos is a
defect the factory table misses: a hot / stuck pixel (too bright) or a dead / dark one.

  python3 tools/pixmap.py scan [DNG ...]   # default: every DNG of the library (work/refset/all.json)
                                            # -> work/pixmap/counts.npz
  python3 tools/pixmap.py report            # -> list of defects, work/pixmap/defects.json
  python3 tools/pixmap.py page              # -> work/pixmap/index.html (private, magnified crops)

Per photo and per Bayer plane, a pixel is flagged when it differs from ALL 8 nearest same-colour
neighbours by more than T = 24 + v/4 (14-bit units, v = the neighbour max or min) - the same
"all neighbours" rule as the camera's own Blinker search, with a margin above the noise.
A pixel counts as a defect when it is flagged in >= 20 % of the photos where its neighbourhood was
usable (not clipped) and in at least 8 photos.
"""
import glob, json, os, sys
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'work', 'pixmap')
MIN_FRAC, MIN_HITS = 0.20, 8


def load(path):
    import awblib
    v, white, _ = awblib.load_raw(path)
    import m9tiff as tiff
    b = open(path, 'rb').read()
    d = dict(tiff.ifds(b)[0])
    ex = d.get('EXIF', {})
    t = ex.get(0x829a)
    t = t[0] / t[1] if isinstance(t, (list, tuple)) and len(t) == 2 and t[1] else 0.0
    return v.astype(np.float32), white, t


def flags(v, white):
    """-> (hot bool, dark bool, usable bool) per pixel"""
    H, W = v.shape
    hot = np.zeros((H, W), bool); dark = np.zeros((H, W), bool); use = np.zeros((H, W), bool)
    for py in (0, 1):
        for px in (0, 1):
            p = v[py::2, px::2]
            P = np.pad(p, 1, mode='edge')
            h, w = p.shape
            nb = [P[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy in (-1, 0, 1) for dx in (-1, 0, 1) if dy or dx]
            mx = np.max(nb, 0); mn = np.min(nb, 0)
            del nb
            ok = (mx < 0.9 * white)
            hot[py::2, px::2] = ok & (p > mx + 24 + mx / 4)
            dark[py::2, px::2] = ok & (mn > 200) & (p < mn - 24 - mn / 4)
            use[py::2, px::2] = ok
    return hot, dark, use


def _one(job):
    path, t = job
    v, white, _ = load(path)
    h, d, u = flags(v, white)
    return path, t, np.flatnonzero(h).astype(np.int32), np.flatnonzero(d).astype(np.int32), \
        np.packbits(u), v.shape


def scan(paths):
    from multiprocessing import Pool
    os.makedirs(OUT, exist_ok=True)
    cnt_hot = cnt_dark = cnt_use = cnt_hot_long = None
    n_long = 0
    names = []
    with Pool(6) as pool:
        for i, (path, t, h, d, u, shape) in enumerate(pool.imap_unordered(_one, paths, chunksize=2)):
            if cnt_hot is None:
                N = shape[0] * shape[1]
                cnt_hot = np.zeros(N, np.uint16); cnt_dark = np.zeros(N, np.uint16)
                cnt_use = np.zeros(N, np.uint16); cnt_hot_long = np.zeros(N, np.uint16)
            cnt_hot[h] += 1; cnt_dark[d] += 1
            cnt_use += np.unpackbits(u)[:cnt_use.size].astype(np.uint16)
            if t >= 0.25:
                cnt_hot_long[h] += 1; n_long += 1
            names.append(os.path.basename(path))
            if i % 50 == 0:
                print(i, len(paths), flush=True)
    np.savez_compressed(os.path.join(OUT, 'counts.npz'), hot=cnt_hot, dark=cnt_dark, use=cnt_use,
                        hot_long=cnt_hot_long, n_long=n_long, shape=np.array(shape), names=np.array(names))
    print('scanned', len(names), 'photos;', n_long, 'with exposure >= 1/4 s')


def defects(z=None):
    z = z or np.load(os.path.join(OUT, 'counts.npz'))
    H, W = z['shape']
    use = np.maximum(z['use'].astype(np.int32), 1)
    out = []
    for kind in ('hot', 'dark'):
        c = z[kind].astype(np.int32)
        sel = np.flatnonzero((c >= MIN_HITS) & (c >= MIN_FRAC * use))
        for i in sel:
            out.append({'x': int(i % W), 'y': int(i // W), 'kind': kind, 'hits': int(c[i]), 'usable': int(use[i]),
                        'long': int(z['hot_long'][i]) if kind == 'hot' else 0})
    return out


def report():
    z = np.load(os.path.join(OUT, 'counts.npz'))
    D = defects(z)
    print(f'{len(z["names"])} photos ({int(z["n_long"])} with >= 1/4 s); defects: {len(D)}')
    for d in sorted(D, key=lambda d: -d['hits'] / d['usable'])[:60]:
        print(f'  {d["kind"]:4s} x {d["x"]:4d} y {d["y"]:4d}  in {d["hits"]:3d} of {d["usable"]:3d} photos'
              + (f'  ({d["long"]} long exposures)' if d['kind'] == 'hot' else ''))
    # how often are single pixels flagged at all (noise floor)
    c = z['hot'].astype(np.int32)
    print('pixels flagged hot in >= 1 / 3 / 8 photos:', int((c >= 1).sum()), int((c >= 3).sum()), int((c >= 8).sum()))
    json.dump(D, open(os.path.join(OUT, 'defects.json'), 'w'), indent=0)


def page():
    """work/pixmap/index.html: each defect in 3 photos, raw neighbourhood 16x16, magnified (private)"""
    import awblib
    from PIL import Image
    D = json.load(open(os.path.join(OUT, 'defects.json')))
    a = json.load(open(os.path.join(ROOT, 'work', 'refset', 'all.json')))
    pairs = [p for p in a['pairs'] if 90 < p['jpg_mean'] < 140 and p['clip'] < 0.01 and p['dr'] < 7]
    pairs = sorted(pairs, key=lambda p: p['name'])[::max(len(pairs) // 3, 1)][:3]
    os.makedirs(os.path.join(OUT, 'img'), exist_ok=True)
    rows = []
    raws = []
    for p in pairs:
        v, white, neu = awblib.load_raw(os.path.join(a['src'], p['dir'], p['name'] + '.DNG'))
        raws.append((p['name'], v, white, 1 / np.asarray(neu)))
    for k, d in enumerate(sorted(D, key=lambda d: (d['kind'], -d['hits']))):
        cells = []
        for j, (name, v, white, g) in enumerate(raws):
            # the defect's own colour plane (same-colour sites only), 13 x 13 sites around it
            pl = v[d['y'] & 1::2, d['x'] & 1::2]
            cy, cx = d['y'] >> 1, d['x'] >> 1
            y0, x0 = min(max(cy - 6, 0), pl.shape[0] - 13), min(max(cx - 6, 0), pl.shape[1] - 13)
            c = pl[y0:y0 + 13, x0:x0 + 13].astype(np.float64)
            lo, hi = np.percentile(c, 2), np.percentile(c, 98)
            img = np.clip((c - lo) / max(hi - lo, 1) * 200 + 28, 0, 255).astype(np.uint8)
            im = Image.fromarray(img).resize((130, 130), Image.NEAREST).convert('RGB')
            px, py = (cx - x0) * 10, (cy - y0) * 10
            arr = np.asarray(im).copy()
            col = (226, 6, 19)
            arr[max(py - 3, 0):max(py - 1, 0), px:px + 10] = col; arr[py + 11:py + 13, px:px + 10] = col
            fn = f'img/d{k}_{j}.png'
            Image.fromarray(arr).save(os.path.join(OUT, fn))
            cells.append(f'<img src="{fn}" title="{name}">')
        kind = '偏亮（热点 / 亮点）' if d['kind'] == 'hot' else '偏暗（暗点）'
        rows.append(f'<tr><td>{k + 1}</td><td>{kind}</td><td>x {d["x"]}, y {d["y"]}</td>'
                    f'<td>{d["hits"]} / {d["usable"]} 张</td><td>{"".join(cells)}</td></tr>')
    html = f"""<!doctype html><meta charset="utf-8"><title>像素映射：图库里找到的坏点</title>
<style>body{{font:14px -apple-system,sans-serif;background:#1b1b1b;color:#ddd;margin:24px}}td{{padding:4px 10px;border-bottom:1px solid #333}}
img{{margin-right:6px;image-rendering:pixelated}}p{{max-width:900px;line-height:1.6}}</style>
<h2>像素映射：图库里找到的坏点（{len(D)} 个）</h2>
<p>用你的 {len(np.load(os.path.join(OUT, 'counts.npz'))['names'])} 张原厂 DNG 找：同一个像素在很多张照片里都比周围 8 个同色像素明显亮或明显暗，就是坏点。
相机出厂坏点表里的点在 DNG 里已经修过了，所以这里找到的都是出厂表里<b>没有</b>的。
每个点给 3 张照片里它周围的 RAW：只取和它同一种颜色的像素（13×13 个，放大 10 倍，灰度），红线上下夹住的就是坏点。</p>
<table><tr><th>#</th><th>类型</th><th>位置</th><th>出现次数</th><th>照片</th></tr>{''.join(rows)}</table>"""
    open(os.path.join(OUT, 'index.html'), 'w').write(html)
    print('wrote', os.path.join(OUT, 'index.html'))


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'report'
    if cmd == 'page':
        page()
    elif cmd == 'scan':
        paths = sys.argv[2:]
        if not paths:
            a = json.load(open(os.path.join(ROOT, 'work', 'refset', 'all.json')))
            paths = [(os.path.join(a['src'], p['dir'], p['name'] + '.DNG'), p['shutter']) for p in a['pairs']]
        else:
            paths = [(p, 0.0) for p in paths]
        scan(paths)
    else:
        report()

