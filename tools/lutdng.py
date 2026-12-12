#!/usr/bin/env python3
"""LUT preview from the DNG (docs/refset.md): develop every reference DNG to a neutral base image, then
apply each LUT to that base -- the way these looks are meant to be used (Lightroom: raw -> default
profile -> look), instead of on top of the stock Leica JPG.

Neutral development (our own; Lightroom is not installed, so this approximates its default rendering):
  raw (8-bit + LinearizationTable) - black, / (white - black), DefaultCrop
  -> half size: each RGGB quad -> one RGB pixel (no demosaic artefacts), 2606 x 1734
  -> camera -> XYZ: ColorMatrix1 (std. A) / ColorMatrix2 (D65) interpolated by the white's colour
     temperature (DNG spec), white = AsShotNeutral, Bradford to D50 -> linear sRGB
  -> white balance, every channel clipped at 1.0 (blown highlights stay white, not pink)
  -> exposure: BaselineExposure (-0.5 EV on the M9)
  -> tone: NEUTRAL_CURVE (stops below clipping -> 8-bit sRGB), a moderate default-style curve
The base is 8-bit RGB, like the camera's RGB888 stage; each LUT is applied with the camera method
(u8 table, integer tetrahedral interpolation, tools/lutsim.py).

  python3 tools/lutdng.py add NAME LUT.cube   register a LUT (work/refset/lut/luts.json)
  python3 tools/lutdng.py run                 develop + apply all registered LUTs, write the page
  python3 tools/lutdng.py page                rewrite work/refset/lut/index.html only
"""
import json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m9tiff
from lutsim import read_cube, cam_table, apply_cam, apply_ref, GREY_IN, COLOURS

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(ROOT, 'work', 'refset')
OUT = os.path.join(REF, 'lut')
REG = os.path.join(OUT, 'luts.json')
BASE = '_dng'                                 # folder of the neutral developments
PREV_W = 1300

# stops below raw clipping -> 8-bit sRGB output (monotone, interpolated in log2)
NEUTRAL_CURVE = [(-12, 0), (-9, 1.5), (-8, 3), (-7, 8), (-6, 18), (-5, 36), (-4, 66), (-3, 108), (-2, 158),
                 (-1, 210), (-0.5, 234), (0, 255)]

XYZ50_TO_SRGB = np.array([[3.1338561, -1.6168667, -0.4906146],
                          [-0.9787684, 1.9161415, 0.0334540],
                          [0.0719453, -0.2289914, 1.4052427]])
BRADFORD = np.array([[0.8951, 0.2664, -0.1614], [-0.7502, 1.7135, 0.0367], [0.0389, -0.0685, 1.0296]])
D50 = np.array([0.9642, 1.0, 0.8249])
T_A, T_D65 = 2856.0, 6504.0


def cct(xyz):
    x, y = xyz[0] / xyz.sum(), xyz[1] / xyz.sum()
    n = (x - 0.3320) / (0.1858 - y)                 # McCamy
    return max(2000.0, min(12000.0, 449 * n ** 3 + 3525 * n ** 2 + 6823.3 * n + 5520.33))


def cam_to_srgb(cm1, cm2, neutral):
    """3x3 matrix: camera RGB (not white-balanced) -> linear sRGB, white -> (1, 1, 1)"""
    cm = cm2
    for _ in range(8):
        w = np.linalg.solve(cm, neutral)            # XYZ of the white
        g = (1 / cct(w) - 1 / T_D65) / (1 / T_A - 1 / T_D65)
        g = min(1.0, max(0.0, g))
        cm = g * cm1 + (1 - g) * cm2
    inv = np.linalg.inv(cm)
    w = inv @ neutral; w = w / w[1]
    src, dst = BRADFORD @ w, BRADFORD @ D50
    adapt = np.linalg.inv(BRADFORD) @ np.diag(dst / src) @ BRADFORD
    m = XYZ50_TO_SRGB @ adapt @ inv / (inv @ neutral)[1]
    return m / (m @ neutral)[:, None]               # exact (1, 1, 1) for the white


def tone_table():
    """linear (0..1 of clipping, 65536 steps) -> 8-bit"""
    xs = np.array([p[0] for p in NEUTRAL_CURVE]); ys = np.array([p[1] for p in NEUTRAL_CURVE], float)
    lin = np.arange(65536) / 65535
    st = np.log2(np.maximum(lin, 2.0 ** -12))
    out = np.interp(st, xs, ys)
    return np.clip(np.rint(out), 0, 255).astype(np.uint8)


TONE = tone_table()


def develop(path):
    b = open(path, 'rb').read()
    d = dict(m9tiff.ifds(b)[0])
    t0, raw = d['IFD0'], d['SUB0']
    W, H = raw[0x100], raw[0x101]
    so = raw[0x111]; so = so if isinstance(so, list) else [so]
    sc = raw[0x117]; sc = sc if isinstance(sc, list) else [sc]
    assert raw[0x102] == 8 and list(raw[0x828e]) == [0, 1, 1, 2], 'expects 8-bit RGGB'
    a = np.frombuffer(b''.join(b[o:o + c] for o, c in zip(so, sc)), np.uint8)[:W * H].reshape(H, W)
    ox, oy = raw.get(0xc61f, [0, 0]); cw, ch = raw.get(0xc620, [W, H])
    ox, oy, cw, ch = int(ox) & ~1, int(oy) & ~1, int(cw) & ~1, int(ch) & ~1
    a = a[oy:oy + ch, ox:ox + cw]
    lin = (np.array(raw[0xc618], np.float32) - raw[0xc61a]) / (raw[0xc61d] - raw[0xc61a])
    v = lin[a]
    cam = np.stack([v[0::2, 0::2], (v[0::2, 1::2] + v[1::2, 0::2]) / 2, v[1::2, 1::2]], -1)
    neutral = np.array(t0[0xc628], float)
    m = cam_to_srgb(np.array(t0[0xc621], float).reshape(3, 3), np.array(t0[0xc622], float).reshape(3, 3), neutral)
    # white balance first and clip every channel where the first one clips, so blown highlights stay
    # white instead of turning pink (green clips first; the R / B gains would lift them past it)
    wb = np.minimum(cam / (neutral / neutral.max()).astype(np.float32), 1.0)
    m = m @ np.diag(neutral / neutral.max())
    gain = 2.0 ** float(t0.get(0xc62a, 0.0))
    rgb = np.einsum('hwc,kc->hwk', wb, (m * gain).astype(np.float32))
    q = np.clip(np.rint(rgb * 65535), 0, 65535).astype(np.uint16)
    return TONE[q], d.get('EXIF', {})


def job(args):
    name, luts = args
    base, _ = develop(os.path.join(REF, 'pairs', name + '.DNG'))
    h = round(base.shape[0] * PREV_W / base.shape[1])
    save = lambda arr, sub: Image.fromarray(arr).resize((PREV_W, h), Image.LANCZOS).save(
        os.path.join(OUT, sub, 'prev', name + '.jpg'), quality=88)
    save(base, BASE)
    Image.fromarray(base).save(os.path.join(OUT, BASE, 'full', name + '.jpg'), quality=95)
    jp = Image.open(os.path.join(REF, 'pairs', name + '.JPG')).convert('RGB')
    jp.resize((PREV_W, round(jp.height * PREV_W / jp.width)), Image.LANCZOS).save(
        os.path.join(OUT, '_jpg', 'prev', name + '.jpg'), quality=88)
    for lname, cube in luts.items():
        out = apply_cam(base, cam_table(read_cube(cube)))
        save(out, lname)
        Image.fromarray(out).save(os.path.join(OUT, lname, 'full', name + '.jpg'), quality=95)
    return name


def registry():
    return json.load(open(REG)) if os.path.exists(REG) else {}


def page():
    luts = registry()
    S = json.load(open(os.path.join(REF, 'set.json')))
    info = [(p['name'], p.get('group', ''), p.get('iso')) for p in S['pairs']]
    cols = [('_jpg', '原厂 JPG'), (BASE, 'DNG 中性底片')] + [(k, k) for k in luts]
    per_row = (len(cols) + 1) // 2
    grey, swat = {}, {}
    for k, cube in luts.items():
        lut = read_cube(cube)
        grey[k] = [int(round(float(apply_ref(np.full((1, 1, 3), v, np.uint8), lut)[0, 0].mean()))) for v in GREY_IN]
        swat[k] = {c: [int(x) for x in apply_ref(np.array([[rgb]], np.uint8), lut)[0, 0]] for c, rgb in COLOURS.items()}
    sw = lambda c: f'<span class="sw" style="background:rgb({c[0]},{c[1]},{c[2]})"></span>'
    head = ''.join(f'<th>{k}<div class="f">{os.path.basename(luts[k])}</div></th>' for k in luts)
    rows = ['<tr><td>灰阶（输入 → 输出）</td><td>' + ' '.join(map(str, GREY_IN)) + '</td>'
            + ''.join(f'<td>{" ".join(map(str, grey[k]))}</td>' for k in luts) + '</tr>']
    for c, rgb in COLOURS.items():
        rows.append(f'<tr><td>{c}</td><td>{sw(rgb)}</td>' + ''.join(f'<td>{sw(swat[k][c])}</td>' for k in luts) + '</tr>')
    body = []
    for n, g, iso in info:
        cells = ''.join(f'<div class="t" data-i="{i}"><img src="{d}/prev/{n}.jpg" loading="lazy"><span>{t}</span></div>'
                        for i, (d, t) in enumerate(cols))
        body.append(f'<section data-n="{n}"><h3>{n} <small>{g} · ISO {iso}</small></h3><div class="row">{cells}</div></section>')
    names = [t for _, t in cols]
    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>LUT 对比（DNG 显影后套用）</title>
<style>
body{{background:#151517;color:#ddd;font:14px -apple-system,"PingFang SC",sans-serif;margin:0;padding:20px 28px}}
h1{{font-size:20px;margin:0 0 6px}} p{{color:#999;max-width:1150px;line-height:1.6;margin:4px 0 12px}}
table{{border-collapse:collapse;margin:8px 0 22px;font-size:13px}} td,th{{border:1px solid #333;padding:5px 10px;text-align:left;vertical-align:top}}
th{{background:#222}} .f{{color:#888;font-weight:normal;font-size:12px}}
.sw{{display:inline-block;width:46px;height:18px;border-radius:3px;vertical-align:middle}}
h3{{font-size:14px;margin:22px 0 6px}} h3 small{{color:#888;font-weight:normal;margin-left:6px}}
.row{{display:grid;grid-template-columns:repeat({per_row},1fr);gap:6px}}
.t{{position:relative;cursor:zoom-in}} .t img{{width:100%;display:block;border-radius:4px}}
.t span{{position:absolute;left:6px;top:6px;background:#000b;color:#fff;font-size:12px;padding:1px 6px;border-radius:3px}}
#lb{{position:fixed;inset:0;background:#000e;display:none;align-items:center;justify-content:center;flex-direction:column;z-index:9}}
#lb img{{max-width:96vw;max-height:88vh}} #lb div{{color:#fff;margin-top:8px;font-size:15px}}
</style></head><body>
<h1>LUT 对比：从 DNG 显影后套用（{len(luts)} 个 LUT · 对照库 {len(info)} 组）</h1>
<p>每张照片两行：原厂 JPG（参考）、DNG 中性底片（不套 LUT），后面是各个 LUT 套在 DNG 中性底片上的效果。
DNG 中性底片：按 DNG 里的白平衡和色彩矩阵转成 sRGB，再加一条中性的默认色调曲线（近似 Lightroom 默认显影；这台电脑没装 Lightroom，所以是我们自己的显影），半尺寸（2606×1734）。
LUT 用相机里将来的算法套（8 位表、整数插值）。点任意一张放大；放大后 ← → 换版本，↑ ↓ 换照片，Esc 关闭。</p>
<table><tr><th></th><th>输入</th>{head}</tr>{"".join(rows)}</table>
{"".join(body)}
<div id="lb"><img><div></div></div>
<script>
const cols={json.dumps(names, ensure_ascii=False)};
const secs=[...document.querySelectorAll('section')]; let si=0,ci=0; const lb=document.getElementById('lb');
function show(){{const im=secs[si].querySelectorAll('.t img')[ci]; lb.querySelector('img').src=im.src;
  lb.querySelector('div').textContent=secs[si].dataset.n+'  ·  '+cols[ci]+'   ('+(ci+1)+'/'+cols.length+')'; lb.style.display='flex';}}
secs.forEach((s,i)=>s.querySelectorAll('.t').forEach(t=>t.onclick=()=>{{si=i;ci=+t.dataset.i;show();}}));
lb.onclick=()=>lb.style.display='none';
document.onkeydown=e=>{{if(lb.style.display!=='flex')return;
  if(e.key==='ArrowRight')ci=(ci+1)%cols.length; else if(e.key==='ArrowLeft')ci=(ci+cols.length-1)%cols.length;
  else if(e.key==='ArrowDown')si=Math.min(secs.length-1,si+1); else if(e.key==='ArrowUp')si=Math.max(0,si-1);
  else if(e.key==='Escape'){{lb.style.display='none';return;}} else return; e.preventDefault(); show();}};
</script></body></html>'''
    open(os.path.join(OUT, 'index.html'), 'w').write(html)
    print(f'page: {len(cols)} versions x {len(info)} photos, {per_row} per row')


def run():
    luts = registry()
    for d in [BASE, '_jpg'] + list(luts):
        for sub in ('prev', 'full'):
            os.makedirs(os.path.join(OUT, d, sub), exist_ok=True)
    names = [p['name'] for p in json.load(open(os.path.join(REF, 'set.json')))['pairs']]
    with Pool(6) as pool:
        for i, n in enumerate(pool.imap_unordered(job, [(n, luts) for n in names])):
            pass
    page()


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'add':
        r = registry(); r[sys.argv[2]] = os.path.abspath(sys.argv[3])
        json.dump(r, open(REG, 'w'), indent=1, ensure_ascii=False); print(r)
    elif cmd == 'run':
        run()
    elif cmd == 'page':
        page()
    else:
        print(__doc__)
