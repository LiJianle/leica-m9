#!/usr/bin/env python3
"""Simulate the M9's own JPEG colour stage from the DNG, to preview tone-table changes (docs/shadow-recovery.md).

Camera (BF561, docs/bf561-map.md 3.3), per pixel, 14-bit data with the black level kept as a base:
  white balance  x = blk + (in - blk) * g >> 14, clamp 0..16383   (g = Q14 gain, from AsShotNeutral here)
  colour matrix  x - offset (offset = black level), clamp >= 0; pair[0] if G <= R else pair[1] (Q13);
                 v = (sum c * x) >> 16, clamp 0..2047               (11 bits)
  tone           out = T[v]                                         (u8[2048], LUTS/PROCESS/LUTS 0xcf8)
The DNG holds the same 14-bit data (after flat-field etc.), so feeding it through these steps gives the
camera's JPEG minus demosaic / noise / sharpening detail. Half size: each RGGB quad -> one pixel.

  python3 tools/tonesim.py check            which matrix pair reproduces the stock JPGs, and how well
  python3 tools/tonesim.py run              all curve variants on the 29 reference photos -> work/refset/tone/
"""
import json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m9tiff

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(ROOT, 'work', 'refset')
OUT = os.path.join(REF, 'tone')
LUTS = open(os.path.join(ROOT, 'work', 'unpacked', 'LUTS', 'PROCESS', 'LUTS'), 'rb').read()
PREV_W = 1300


def table(i):
    return np.frombuffer(LUTS[0xcf8 + 2048 * i: 0xcf8 + 2048 * (i + 1)], np.uint8)


def pair(k):
    m = np.frombuffer(LUTS[0xb44 + 36 * k: 0xb44 + 36 * (k + 1)], '<i2').astype(np.int64).reshape(2, 3, 3)
    return m[0], m[1]


def load(name):
    """-> 14-bit signal per channel (black removed, white-balanced, clipped like Process_WB), int64 H x W x 3"""
    b = open(os.path.join(REF, 'pairs', name + '.DNG'), 'rb').read()
    d = dict(m9tiff.ifds(b)[0]); t0, raw = d['IFD0'], d['SUB0']
    W, H = raw[0x100], raw[0x101]
    so = raw[0x111]; so = so if isinstance(so, list) else [so]
    sc = raw[0x117]; sc = sc if isinstance(sc, list) else [sc]
    a = np.frombuffer(b''.join(b[o:o + c] for o, c in zip(so, sc)), np.uint8)[:W * H].reshape(H, W)
    ox, oy = raw.get(0xc61f, [0, 0]); cw, ch = raw.get(0xc620, [W, H])
    ox, oy, cw, ch = int(ox) & ~1, int(oy) & ~1, int(cw) & ~1, int(ch) & ~1
    a = a[oy:oy + ch, ox:ox + cw]
    blk = int(raw[0xc61a])
    lin = np.array(raw[0xc618], np.int64)
    v = lin[a]
    q = [v[0::2, 0::2], v[0::2, 1::2], v[1::2, 0::2], v[1::2, 1::2]]
    neutral = np.array(t0[0xc628], float)
    g = np.rint(16384 * neutral[1] / neutral).astype(np.int64)          # Q14 gains, green = 1.0
    def wb(x, gi):
        return np.clip(blk + (((x - blk) * gi) >> 14), 0, 16383) - blk   # Process_WB, then the kernel's offset
    r, g1, g2, bl = wb(q[0], g[0]), wb(q[1], g[1]), wb(q[2], g[1]), wb(q[3], g[2])
    x = np.stack([r, (g1 + g2) >> 1, bl], -1)
    return np.maximum(x, 0)


def matrix11(x, k):
    """the kernel's 11-bit matrix output for pair k"""
    m0, m1 = pair(k)
    sel = (x[..., 1] > x[..., 0])[..., None]
    v = np.where(sel, np.einsum('hwc,kc->hwk', x, m1), np.einsum('hwc,kc->hwk', x, m0)) >> 16
    return np.clip(v, 0, 2047).astype(np.int32)


def jpg_small(name, shape):
    j = Image.open(os.path.join(REF, 'pairs', name + '.JPG')).convert('RGB')
    return np.asarray(j.resize((shape[1], shape[0]), Image.BOX), np.float64)


def err(name_k):
    name, k, ti = name_k
    v = matrix11(load(name), k)
    sim = table(ti)[v]
    small = (sim.shape[0] // 4, sim.shape[1] // 4)
    s = np.asarray(Image.fromarray(sim).resize((small[1], small[0]), Image.BOX), np.float64)
    j = jpg_small(name, small)
    return name, k, float(np.abs(s - j).mean()), (s - j).mean(axis=(0, 1)).round(1).tolist()


def check():
    P = json.load(open(os.path.join(REF, 'set.json')))['pairs']
    test = [p['name'] for p in P if p['iso'] == 160 and p['saturation'] == 0][:4]
    with Pool(6) as pool:
        R = pool.map(err, [(n, k, 2) for n in test for k in range(10)])
    for k in range(10):
        e = [r[2] for r in R if r[1] == k]
        print(f'pair {k}: mean |sim - jpg| {np.mean(e):.2f}', [r[3] for r in R if r[1] == k][:2])


# ------------------------------------------------------------------ curve variants (from stock table 2)
import tonemod


def shadow_lift(t, k):
    """the camera's 暗部 lift (tools/tonemod.py) with strength k, shadows only (v < V1)"""
    if k == 0:
        return np.array(t, np.int32)
    n = np.frombuffer(tonemod.make(bytes(t), k), np.uint8).astype(np.int32)   # only v < V1 is used
    out = np.array(t, np.int32); out[:tonemod.V1] = n[:tonemod.V1]
    return out


def soft_shoulder(t, y_start, k=None):
    """stock up to the input vs where it reaches y_start; above it an exponential roll-off
    out = t[vs] + (255 - t[vs]) * (1 - exp(-k u)) / (1 - exp(-k)), u = 0..1 over vs..2047, so the
    curve reaches 255 only at 2047. k = None: k chosen so the slope at vs equals the stock slope
    (no kink); a smaller k compresses the highlights more (darker, more separation)."""
    t = np.array(t, np.float64)
    vs = int(np.argmax(t >= y_start)); L = 2047 - vs
    def g(k):
        return 1.0 if abs(k) < 1e-9 else k / (1 - np.exp(-k))
    if k is None:
        r = (t[min(vs + 8, 2047)] - t[vs - 8]) / 16 * L / (255 - t[vs])
        lo, hi = -60.0, 60.0
        for _ in range(100):
            k = (lo + hi) / 2
            lo, hi = (k, hi) if g(k) < r else (lo, k)
    u = (np.arange(vs, 2048) - vs) / L
    f = u if abs(k) < 1e-9 else (1 - np.exp(-k * u)) / (1 - np.exp(-k))
    out = t.copy(); out[vs:] = t[vs] + (255 - t[vs]) * f
    return out, vs


def camera_v1_shoulder(t):
    n = np.frombuffer(tonemod.make(bytes(t), 1.0), np.uint8).astype(np.float64)
    out = np.array(t, np.float64); out[tonemod.V1:] = n[tonemod.V1:]
    return out


def finish(x):
    x = np.clip(np.rint(x), 0, 255).astype(np.int32)
    return np.maximum.accumulate(x).astype(np.uint8)


def variants():
    t = table(2)
    V = {}
    V['原厂'] = t.copy()
    cam = shadow_lift(t, 1).astype(np.float64); cam[tonemod.V1:] = camera_v1_shoulder(t)[tonemod.V1:]
    V['现在相机里（暗部×1）'] = finish(cam)
    for name, k, ys, kk in (('暗部×1 + 高光轻压', 1, 215, None), ('暗部×2 + 高光轻压', 2, 215, None),
                            ('暗部×2 + 高光中压', 2, 195, None), ('暗部×3 + 高光强压', 3, 195, 0.3)):
        sh, vs = soft_shoulder(t, ys, kk)
        x = shadow_lift(t, k).astype(np.float64); x[vs:] = sh[vs:]
        V[name] = finish(x)
    return V


def sat_pair(p):
    return {0: 2, 1: 1, 2: 3}.get(p.get('saturation') or 0, 2)


def job(args):
    p, V = args
    name = p['name']
    v = matrix11(load(name), sat_pair(p))
    stats = {}
    for i, (vn, t) in enumerate(V.items()):
        img = t[v]
        h = round(img.shape[0] * PREV_W / img.shape[1])
        Image.fromarray(img).resize((PREV_W, h), Image.LANCZOS).save(os.path.join(OUT, f'v{i}', name + '.jpg'), quality=90)
        y = img @ np.array([0.299, 0.587, 0.114])
        stats[vn] = [round(float((y >= 254.5).mean() * 100), 2), round(float((y <= 2).mean() * 100), 2)]
    j = Image.open(os.path.join(REF, 'pairs', name + '.JPG')).convert('RGB')
    j.resize((PREV_W, round(j.height * PREV_W / j.width)), Image.LANCZOS).save(os.path.join(OUT, 'jpg', name + '.jpg'), quality=90)
    return name, stats


def curve_svg(V, w=760, h=300):
    cols = ['#999', '#e8e8e8', '#4fc3f7', '#81c784', '#ffb74d', '#e57373']
    def pl(t, x0, x1, y0, y1, X, Y, W, H):
        pts = []
        for v in range(x0, x1 + 1, max(1, (x1 - x0) // 200)):
            pts.append(f'{X + (v - x0) / (x1 - x0) * W:.1f},{Y + H - (int(t[v]) - y0) / (y1 - y0) * H:.1f}')
        return ' '.join(pts)
    g = []
    panels = [('暗部（输入 0–256，输出 0–80）', 0, 256, 0, 80, 10), ('高光（输入 1400–2047，输出 200–255）', 1400, 2047, 200, 255, w // 2 + 10)]
    for title, x0, x1, y0, y1, X in panels:
        W, H, Y = w // 2 - 30, h - 50, 25
        g.append(f'<text x="{X}" y="16" fill="#aaa" font-size="13">{title}</text><rect x="{X}" y="{Y}" width="{W}" height="{H}" fill="none" stroke="#444"/>')
        for i, t in enumerate(V.values()):
            g.append(f'<polyline fill="none" stroke="{cols[i]}" stroke-width="{1.5 if i else 2.5}" points="{pl(t, x0, x1, y0, y1, X, Y, W, H)}"/>')
    leg = ''.join(f'<span style="color:{cols[i]};margin-right:14px">━ {n}</span>' for i, n in enumerate(V))
    return f'<svg width="{w}" height="{h}">{"".join(g)}</svg><div>{leg}</div>'


def run():
    V = variants()
    P = json.load(open(os.path.join(REF, 'set.json')))['pairs']
    for d in ['jpg'] + [f'v{i}' for i in range(len(V))]:
        os.makedirs(os.path.join(OUT, d), exist_ok=True)
    with Pool(6) as pool:
        R = dict(pool.map(job, [(p, V) for p in P]))
    json.dump({'variants': {k: t.tolist() for k, t in V.items()}, 'stats': R}, open(os.path.join(OUT, 'tone.json'), 'w'), ensure_ascii=False)
    names = list(V)
    cols = [('jpg', '相机原厂 JPG')] + [(f'v{i}', n) for i, n in enumerate(names)]
    per_row = (len(cols) + 1) // 2
    t = V['原厂']
    rows = ''.join(f'<tr><td>{n}</td>' + ''.join(f'<td>{int(V[n][v])}</td>' for v in (8, 16, 32, 64, 128, 1000, 1400, 1600, 1800, 1967)) + '</tr>' for n in names)
    body = []
    for p in P:
        n = p['name']; st = R[n]
        cells = ''.join(f'<div class="t" data-i="{i}"><img src="{d}/{n}.jpg" loading="lazy"><span>{lab}'
                        + (f'<em>白 {st[lab][0]}% · 黑 {st[lab][1]}%</em>' if lab in st else '') + '</span></div>'
                        for i, (d, lab) in enumerate(cols))
        body.append(f'<section data-n="{n}"><h3>{n} <small>{p.get("group","")} · ISO {p.get("iso")}</small></h3><div class="row">{cells}</div></section>')
    html = f'''<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8"><title>暗部 / 高光曲线对比</title>
<style>
body{{background:#151517;color:#ddd;font:14px -apple-system,"PingFang SC",sans-serif;margin:0;padding:20px 28px}}
h1{{font-size:20px;margin:0 0 6px}} p{{color:#999;max-width:1150px;line-height:1.6;margin:4px 0 12px}}
table{{border-collapse:collapse;margin:8px 0 18px;font-size:13px}} td,th{{border:1px solid #333;padding:4px 9px}} th{{background:#222}}
h3{{font-size:14px;margin:22px 0 6px}} h3 small{{color:#888;font-weight:normal;margin-left:6px}}
.row{{display:grid;grid-template-columns:repeat({per_row},1fr);gap:6px}}
.t{{position:relative;cursor:zoom-in}} .t img{{width:100%;display:block;border-radius:4px}}
.t span{{position:absolute;left:6px;top:6px;background:#000b;color:#fff;font-size:12px;padding:1px 6px;border-radius:3px}}
.t em{{font-style:normal;color:#aaa;margin-left:6px}}
#lb{{position:fixed;inset:0;background:#000e;display:none;align-items:center;justify-content:center;flex-direction:column;z-index:9}}
#lb img{{max-width:96vw;max-height:88vh}} #lb div{{color:#fff;margin-top:8px;font-size:15px}}
</style></head><body>
<h1>暗部 / 高光微调曲线（从 DNG 按相机自己的流程出 JPG · 对照库 {len(P)} 组）</h1>
<p>除第一张是相机真正拍出的原厂 JPG 外，其余都是用 DNG 按相机自己的步骤算出来的（相机的白平衡、徕卡色彩矩阵、11 位色调表，算法照 BF561 反汇编）。「原厂」那张就是模拟的相机原厂效果，和真 JPG 平均只差约 2 级，所以和它比就是只看曲线的区别。
暗部 ×1 = 现在相机里「暗部高光细节」开关的强度，×2 / ×3 是它的两倍、三倍；「高光轻压 / 中压 / 强压」= 亮部开始慢慢过渡到白，压得越多，亮处越暗一点、层次越多。注意：传感器本身已经过曝的地方（数据到顶）曲线救不回来，只能让「快到顶」的那一段多出层次。每张左上角是纯白 / 纯黑像素的比例。
点任意一张放大；放大后 ← → 换曲线，↑ ↓ 换照片，Esc 关闭。半尺寸（2606×1734），没有相机的锐化。</p>
{curve_svg(V)}
<table><tr><th>曲线（11 位输入 → 8 位输出）</th>{"".join(f"<th>{v}</th>" for v in (8, 16, 32, 64, 128, 1000, 1400, 1600, 1800, 1967))}</tr>{rows}</table>
{"".join(body)}
<div id="lb"><img><div></div></div>
<script>
const cols={json.dumps([c[1] for c in cols], ensure_ascii=False)};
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
    print('variants:', names)
    for n in names:
        print(n, [int(V[n][v]) for v in (8, 16, 32, 64, 128, 1000, 1400, 1600, 1800, 1967)])


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else ''
    if cmd == 'run':
        run()
    elif cmd == 'check':
        check()
    else:
        print(__doc__)
