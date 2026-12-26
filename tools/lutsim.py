#!/usr/bin/env python3
"""Simulate an in-camera 3D LUT on the reference set (docs/refset.md).

The LUT sits where the camera would apply it: on the RGB888 image right after the stock tone curve,
before YCbCr / JPEG. So applying it to the stock JPG is the faithful preview (JPG->JPG simulation was
checked against the camera before: error < 1 level).

Camera path ("cam"): the .cube is quantised to u8 (33^3 x 3 = 108 KB) and applied per pixel with
integer-only tetrahedral interpolation (4 table reads, weights in 1/256). A float trilinear reference
("ref") is computed too, to show what the quantisation and the integer maths cost.

  python3 tools/lutsim.py LUT.cube [--name NAME]   -> work/refset/lut/<name>/ (full-size JPGs, previews,
                                                      index.html side-by-side page, stats.json)
  python3 tools/lutsim.py --compare               -> work/refset/lut/index.html: every simulated LUT side
                                                      by side for each photo, plus a grey ramp / colour table
"""
import argparse, json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(ROOT, 'work', 'refset')
PREVIEW_W = 1600


def read_cube(path):
    size, rows = None, []
    for line in open(path, encoding='utf-8', errors='replace'):
        t = line.strip()
        if not t or t.startswith('#'):
            continue
        k = t.split()
        if k[0] == 'LUT_3D_SIZE':
            size = int(k[1])
        elif k[0] in ('TITLE', 'DOMAIN_MIN', 'DOMAIN_MAX', 'LUT_1D_SIZE'):
            if k[0] == 'DOMAIN_MIN' and any(float(x) != 0 for x in k[1:]):
                sys.exit('DOMAIN_MIN other than 0 not supported')
            if k[0] == 'DOMAIN_MAX' and any(float(x) != 1 for x in k[1:]):
                sys.exit('DOMAIN_MAX other than 1 not supported')
            if k[0] == 'LUT_1D_SIZE':
                sys.exit('1D LUT not supported')
        else:
            rows.append([float(x) for x in k[:3]])
    lut = np.array(rows, np.float64)
    assert size and len(lut) == size ** 3, (size, len(lut))
    # .cube order: red changes fastest -> index [b, g, r]
    return lut.reshape(size, size, size, 3)


def cam_table(lut):
    """u8 table [b, g, r, ch], what the camera would store"""
    return np.clip(np.rint(lut * 255), 0, 255).astype(np.uint8)


def apply_cam(img, t8):
    """integer tetrahedral interpolation; img uint8 HxWx3 (RGB)"""
    n = t8.shape[0] - 1
    flat = t8.reshape(-1, 3).astype(np.int32)
    s1 = (n + 1) ** 2, n + 1, 1                        # strides for b, g, r
    out = np.empty_like(img)
    for y0 in range(0, img.shape[0], 256):
        blk = img[y0:y0 + 256].astype(np.int32)
        # position in grid units * 256: v * n * 256 / 255
        p = (blk * (n * 256) + 127) // 255
        i, f = p >> 8, p & 255
        i = np.minimum(i, n - 1); f = np.where(p >> 8 >= n, 256, f)
        ir, ig, ib = i[..., 0], i[..., 1], i[..., 2]
        fr, fg, fb = f[..., 0], f[..., 1], f[..., 2]
        base = ib * s1[0] + ig * s1[1] + ir
        R, G, B = 1, s1[1], s1[0]
        # tetrahedron by ordering of fr, fg, fb
        c = [(fr >= fg) & (fg >= fb), (fr >= fb) & (fb > fg), (fb > fr) & (fr >= fg),
             (fg > fr) & (fr >= fb), (fg >= fb) & (fb > fr), (fb > fg) & (fg > fr)]
        # for each case: (first axis step, second, third), weights (w0, w1, w2, w3)
        cases = [((R, G, B), (fr, fg, fb)), ((R, B, G), (fr, fb, fg)), ((B, R, G), (fb, fr, fg)),
                 ((G, R, B), (fg, fr, fb)), ((G, B, R), (fg, fb, fr)), ((B, G, R), (fb, fg, fr))]
        acc = np.zeros(blk.shape, np.int32)
        for m, ((a1, a2, a3), (x1, x2, x3)) in zip(c, cases):
            if not m.any():
                continue
            b0 = base[m]
            v0, v1 = flat[b0], flat[b0 + a1]
            v2, v3 = flat[b0 + a1 + a2], flat[b0 + a1 + a2 + a3]
            w1, w2, w3 = x1[m], x2[m], x3[m]
            acc[m] = (v0 * (256 - w1)[:, None] + v1 * (w1 - w2)[:, None] + v2 * (w2 - w3)[:, None]
                      + v3 * w3[:, None] + 128) >> 8
        out[y0:y0 + 256] = np.clip(acc, 0, 255).astype(np.uint8)
    return out


def apply_ref(img, lut):
    """float trilinear on the original float table"""
    n = lut.shape[0] - 1
    out = np.empty(img.shape, np.float64)
    for y0 in range(0, img.shape[0], 256):
        x = img[y0:y0 + 256].astype(np.float64) / 255 * n
        i = np.minimum(np.floor(x).astype(int), n - 1); f = x - i
        r, g, b = i[..., 0], i[..., 1], i[..., 2]
        fr, fg, fb = f[..., 0:1], f[..., 1:2], f[..., 2:3]
        acc = 0
        for db in (0, 1):
            for dg in (0, 1):
                for dr in (0, 1):
                    w = (fr if dr else 1 - fr) * (fg if dg else 1 - fg) * (fb if db else 1 - fb)
                    acc = acc + w * lut[b + db, g + dg, r + dr]
        out[y0:y0 + 256] = acc
    return np.clip(np.rint(out * 255), 0, 255).astype(np.uint8)


def job(args):
    name, lut_path, outdir = args
    lut = read_cube(lut_path); t8 = cam_table(lut)
    src = Image.open(os.path.join(REF, 'pairs', name + '.JPG'))
    exif = src.info.get('exif', b'')
    a = np.asarray(src.convert('RGB'))
    cam = apply_cam(a, t8)
    # error vs. float reference on a 1/4-size copy (cheap and representative)
    small = np.asarray(src.convert('RGB').reduce(4))
    d = np.abs(apply_cam(small, t8).astype(int) - apply_ref(small, lut).astype(int))
    im = Image.fromarray(cam)
    im.save(os.path.join(outdir, 'full', name + '.jpg'), quality=95, exif=exif)
    h = round(a.shape[0] * PREVIEW_W / a.shape[1])
    src.convert('RGB').resize((PREVIEW_W, h), Image.LANCZOS).save(os.path.join(outdir, 'prev', name + '_a.jpg'), quality=88)
    im.resize((PREVIEW_W, h), Image.LANCZOS).save(os.path.join(outdir, 'prev', name + '_b.jpg'), quality=88)
    return name, {'max_err': int(d.max()), 'mean_err': round(float(d.mean()), 3),
                  'p999_err': int(np.percentile(d, 99.9))}


def page(outdir, title, pairs, stats, lutfile):
    S = json.load(open(os.path.join(REF, 'set.json')))
    info = {p['name']: p for p in S['pairs']}
    worst = max(s['max_err'] for s in stats.values())
    mean = sum(s['mean_err'] for s in stats.values()) / len(stats)
    cards = []
    for n in pairs:
        p = info.get(n, {})
        sub = ' · '.join(x for x in (p.get('group', ''), str(p.get('time', ''))[:10].replace(':', '-'),
                                     f"ISO {p['iso']}" if 'iso' in p else '') if x)
        cards.append(f'''<figure class="c" data-n="{n}">
  <div class="v"><img class="a" src="prev/{n}_a.jpg" loading="lazy"><img class="b" src="prev/{n}_b.jpg" loading="lazy">
  <div class="tag ta">原厂</div><div class="tag tb">{title}</div></div>
  <figcaption><b>{n}</b> <span>{sub}</span> <a href="../../pairs/{n}.JPG">原厂原图</a> · <a href="full/{n}.jpg">套用后原图</a></figcaption>
</figure>''')
    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>LUT 模拟：{title}</title>
<style>
body{{background:#151517;color:#ddd;font:14px -apple-system,"PingFang SC",sans-serif;margin:0;padding:20px 28px}}
h1{{font-size:20px;margin:0 0 6px}} p{{color:#999;margin:4px 0 14px;max-width:1100px;line-height:1.6}}
.bar{{position:sticky;top:0;background:#151517;padding:10px 0;z-index:5;display:flex;gap:8px;align-items:center;flex-wrap:wrap}}
.bar button{{background:#2a2a2e;color:#ddd;border:1px solid #3a3a40;border-radius:6px;padding:6px 12px;cursor:pointer;font:inherit}}
.bar button.on{{background:#c8102e;border-color:#c8102e;color:#fff}}
.grid{{display:grid;grid-template-columns:repeat(auto-fill,minmax(560px,1fr));gap:18px}}
body.one .grid{{grid-template-columns:1fr}}
.c{{margin:0;background:#1e1e21;border-radius:8px;overflow:hidden}}
.v{{position:relative;cursor:ew-resize;user-select:none}} .v img{{display:block;width:100%}}
.v .b{{position:absolute;inset:0;clip-path:inset(0 0 0 var(--x,50%))}}
.v::after{{content:"";position:absolute;top:0;bottom:0;left:var(--x,50%);width:2px;background:#fff;opacity:.85;pointer-events:none}}
body.side .v{{display:grid;grid-template-columns:1fr 1fr;gap:2px;cursor:default}} body.side .v .b{{position:static;clip-path:none}}
body.side .v::after{{display:none}}
body.only-a .v .b{{display:none}} body.only-a .v::after{{display:none}}
body.only-b .v .b{{clip-path:none}} body.only-b .v::after{{display:none}}
.tag{{position:absolute;top:8px;background:#000a;color:#fff;font-size:12px;padding:2px 8px;border-radius:4px}}
.ta{{left:8px}} .tb{{right:8px}} body.side .tb{{right:8px}}
figcaption{{padding:8px 12px;color:#aaa;font-size:13px}} figcaption b{{color:#eee;margin-right:6px}} a{{color:#8ab4ff}}
</style></head><body class="">
<h1>LUT 模拟：{title}（对照库 {len(pairs)} 组）</h1>
<p>左边原厂 JPG，右边套上 <code>{os.path.basename(lutfile)}</code> 之后。在图上左右拖动看分界。模拟方式和相机里将来的做法一样：原厂色调曲线之后、JPEG 压缩之前，对每个像素查表；表存成 8 位（108 KB），用整数四面体插值。
和浮点精确算法相比：平均差 {mean:.2f} 级，最大 {worst} 级（0–255）。</p>
<div class="bar"><button data-m="" class="on">拖动对比</button><button data-m="side">左右并排</button><button data-m="only-a">只看原厂</button><button data-m="only-b">只看 LUT</button><button data-m="one" id="one">单列大图</button></div>
<div class="grid">
{chr(10).join(cards)}
</div>
<script>
const modes=["side","only-a","only-b"];
document.querySelectorAll('.bar button').forEach(b=>b.onclick=()=>{{
  if(b.id==='one'){{document.body.classList.toggle('one');b.classList.toggle('on');return;}}
  modes.forEach(m=>document.body.classList.remove(m)); if(b.dataset.m)document.body.classList.add(b.dataset.m);
  document.querySelectorAll('.bar button:not(#one)').forEach(x=>x.classList.toggle('on',x===b));
}});
document.querySelectorAll('.v').forEach(v=>{{
  const set=e=>{{const r=v.getBoundingClientRect();v.style.setProperty('--x',Math.max(0,Math.min(100,(e.clientX-r.left)/r.width*100))+'%');}};
  v.addEventListener('pointermove',e=>{{if(!document.body.className.match(/side|only/))set(e);}});
}});
</script></body></html>'''
    open(os.path.join(outdir, 'index.html'), 'w').write(html)


def lut_facts(lut):
    """grey ramp and a few reference colours through the LUT (float reference)"""
    grey = [int(round(float(apply_ref(np.full((1, 1, 3), v, np.uint8), lut)[0, 0].mean()))) for v in GREY_IN]
    cols = {k: [int(x) for x in apply_ref(np.array([[c]], np.uint8), lut)[0, 0]] for k, c in COLOURS.items()}
    return grey, cols


GREY_IN = (16, 32, 64, 128, 192, 224, 255)
COLOURS = {'肤色': (224, 172, 140), '天蓝': (110, 150, 210), '草绿': (90, 150, 70), '正红': (200, 40, 40)}


def compare_page():
    base = os.path.join(REF, 'lut')
    luts = sorted(d for d in os.listdir(base) if os.path.isfile(os.path.join(base, d, 'stats.json')))
    S = json.load(open(os.path.join(REF, 'set.json')))
    info = [(p['name'], p.get('group', '')) for p in S['pairs']]
    facts = {}
    for d in luts:
        st = json.load(open(os.path.join(base, d, 'stats.json')))
        facts[d] = (os.path.basename(st['lut']),) + lut_facts(read_cube(st['lut']))
    sw = lambda c: f'<span class="sw" style="background:rgb({c[0]},{c[1]},{c[2]})"></span>'
    head = ''.join(f'<th>{d}<div class="f">{facts[d][0]}</div></th>' for d in luts)
    rows = ['<tr><td>灰阶（输入 → 输出）</td><td>' + ' '.join(map(str, GREY_IN)) + '</td>' +
            ''.join(f'<td>{" ".join(map(str, facts[d][1]))}</td>' for d in luts) + '</tr>']
    for k, c in COLOURS.items():
        rows.append(f'<tr><td>{k}</td><td>{sw(c)}</td>' + ''.join(f'<td>{sw(facts[d][2][k])}</td>' for d in luts) + '</tr>')
    cols = ['原厂'] + luts
    body = []
    for n, g in info:
        cells = [f'<div class="t" data-i="0"><img src="{luts[0]}/prev/{n}_a.jpg" loading="lazy"><span>原厂</span></div>']
        cells += [f'<div class="t" data-i="{i + 1}"><img src="{d}/prev/{n}_b.jpg" loading="lazy"><span>{d}</span></div>'
                  for i, d in enumerate(luts)]
        body.append(f'<section data-n="{n}"><h3>{n} <small>{g}</small></h3><div class="row">{"".join(cells)}</div></section>')
    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>LUT 对比（{len(luts)} 个）</title>
<style>
body{{background:#151517;color:#ddd;font:14px -apple-system,"PingFang SC",sans-serif;margin:0;padding:20px 28px}}
h1{{font-size:20px;margin:0 0 6px}} p{{color:#999;max-width:1100px;line-height:1.6;margin:4px 0 12px}}
table{{border-collapse:collapse;margin:8px 0 22px;font-size:13px}} td,th{{border:1px solid #333;padding:5px 10px;text-align:left;vertical-align:top}}
th{{background:#222}} .f{{color:#888;font-weight:normal;font-size:12px}}
.sw{{display:inline-block;width:46px;height:18px;border-radius:3px;vertical-align:middle}}
h3{{font-size:14px;margin:18px 0 6px}} h3 small{{color:#888;font-weight:normal;margin-left:6px}}
.row{{display:grid;grid-template-columns:repeat({len(cols)},1fr);gap:6px}}
.t{{position:relative;cursor:zoom-in}} .t img{{width:100%;display:block;border-radius:4px}}
.t span{{position:absolute;left:6px;top:6px;background:#000a;color:#fff;font-size:12px;padding:1px 6px;border-radius:3px}}
#lb{{position:fixed;inset:0;background:#000e;display:none;align-items:center;justify-content:center;flex-direction:column;z-index:9}}
#lb img{{max-width:96vw;max-height:88vh}} #lb div{{color:#fff;margin-top:8px;font-size:15px}}
</style></head><body>
<h1>LUT 对比：原厂 + {len(luts)} 个 LUT（对照库 {len(info)} 组）</h1>
<p>每行一张照片，从左到右：原厂、{"、".join(luts)}。点任意一张放大；放大后用 ← → 键换 LUT，↑ ↓ 键换照片，Esc 关闭。模拟方式和相机里一样（8 位表、整数插值，套在原厂 JPG 上）。</p>
<table><tr><th></th><th>原厂</th>{head}</tr>{"".join(rows)}</table>
{"".join(body)}
<div id="lb"><img><div></div></div>
<script>
const cols={json.dumps(cols, ensure_ascii=False)};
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
    open(os.path.join(base, 'index.html'), 'w').write(html)
    print(f'{len(luts)} LUTs x {len(info)} photos -> {base}/index.html')
    for d in luts:
        print(d, 'grey', facts[d][1], {k: tuple(v) for k, v in facts[d][2].items()})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('cube', nargs='?'); ap.add_argument('--name'); ap.add_argument('--compare', action='store_true')
    a = ap.parse_args()
    if a.compare:
        return compare_page()
    name = a.name or os.path.splitext(os.path.basename(a.cube))[0]
    outdir = os.path.join(REF, 'lut', name)
    for d in ('full', 'prev'):
        os.makedirs(os.path.join(outdir, d), exist_ok=True)
    S = json.load(open(os.path.join(REF, 'set.json')))
    pairs = [p['name'] for p in S['pairs']]
    with Pool(6) as pool:
        stats = dict(pool.map(job, [(n, a.cube, outdir) for n in pairs]))
    json.dump({'lut': a.cube, 'stats': stats}, open(os.path.join(outdir, 'stats.json'), 'w'), indent=1, ensure_ascii=False)
    page(outdir, name, pairs, stats, a.cube)
    print(f'{len(pairs)} pairs -> {outdir}; err vs float: mean',
          round(sum(s['mean_err'] for s in stats.values()) / len(stats), 3), 'max', max(s['max_err'] for s in stats.values()))


if __name__ == '__main__':
    main()
