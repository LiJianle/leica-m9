#!/usr/bin/env python3
"""Preview higher JPEG quality settings for the M9 (docs/jpeg-quality.md).

The BF547 JPEG encoder (Analog Devices library, L1 code) scales the standard IJG tables:
  scale = (100 - q) / 50          (q > 49)
  Q[i]  = clamp(int(base[i] * scale + 0.5), 1, 255)
Stock: JPG fine q = 97, basic q = 94 (record +0x38, set in acqrec_fill_metadata 0x37874), chroma 4:2:2.

This renders a full-resolution 8-bit image from each DNG (WB, matrix, tone table like tools/tonesim.py,
bilinear demosaic, light sharpening), encodes it with the camera's tables at several q, and reports size and error.

  python3 tools/jpegq.py tables              print the tables for q 94..100
  python3 tools/jpegq.py run [N]             N reference photos -> work/refset/jpegq/ (stats + crops)
"""
import io, json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image, ImageFilter

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m9tiff
import tonesim

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
REF = os.path.join(ROOT, 'work', 'refset')
OUT = os.path.join(REF, 'jpegq')

ZZ = [0, 1, 8, 16, 9, 2, 3, 10, 17, 24, 32, 25, 18, 11, 4, 5, 12, 19, 26, 33, 40, 48, 41, 34, 27, 20, 13, 6, 7, 14, 21, 28,
      35, 42, 49, 56, 57, 50, 43, 36, 29, 22, 15, 23, 30, 37, 44, 51, 58, 59, 52, 45, 38, 31, 39, 46, 53, 60, 61, 54, 47, 55, 62, 63]
LUMA = [16, 11, 10, 16, 24, 40, 51, 61, 12, 12, 14, 19, 26, 58, 60, 55, 14, 13, 16, 24, 40, 57, 69, 56, 14, 17, 22, 29, 51, 87, 80, 62,
        18, 22, 37, 56, 68, 109, 103, 77, 24, 35, 55, 64, 81, 104, 113, 92, 49, 64, 78, 87, 103, 121, 120, 101, 72, 92, 95, 98, 112, 100, 103, 99]
CHROMA = [17, 18, 24, 47, 99, 99, 99, 99, 18, 21, 26, 66, 99, 99, 99, 99, 24, 26, 56, 99, 99, 99, 99, 99, 47, 66, 99, 99, 99, 99, 99, 99] + [99] * 32

MODES = [('q97 4:2:2 (stock fine)', 97, 1), ('q98 4:2:2', 98, 1), ('q99 4:2:2', 99, 1), ('q100 4:2:2', 100, 1),
         ('q97 4:4:4', 97, 0), ('q100 4:4:4', 100, 0)]


def cam_table(base, q):
    """the camera's table in natural order (float maths as in jpeg_write_dqt 0x23a3c)"""
    s = (100 - q) / 50 if q > 49 else 50 / q
    return [max(1, min(255, int(np.float32(v) * np.float32(s) + np.float32(0.5)))) for v in base]


def encode(img, q, sub):
    bio = io.BytesIO()
    Image.fromarray(img).save(bio, 'JPEG', qtables=[cam_table(LUMA, q), cam_table(CHROMA, q)], subsampling=sub)
    return bio.getvalue()


def check_tables():
    """make sure PIL writes our natural-order tables the way the camera does (compare with a camera file)"""
    img = np.zeros((16, 16, 3), np.uint8)
    b = encode(img, 97, 1)
    i = b.index(b'\xff\xdb')
    seg = b[i + 5:i + 5 + 64]
    want = bytes(cam_table(LUMA, 97)[k] for k in ZZ)
    assert seg == want, 'PIL table order differs from the camera'


def render(name):
    """full-resolution 8-bit RGB, roughly what the BF561 hands the BF547 encoder"""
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
    v = np.array(raw[0xc618], np.float32)[a] - blk
    neutral = np.array(t0[0xc628], float)
    g = neutral[1] / neutral
    h, w = v.shape
    m = np.zeros((3, h, w), np.float32)
    m[0, 0::2, 0::2] = 1; m[1, 0::2, 1::2] = 1; m[1, 1::2, 0::2] = 1; m[2, 1::2, 1::2] = 1
    k = np.array([[1, 2, 1], [2, 4, 2], [1, 2, 1]], np.float32)

    def conv(x):
        p = np.pad(x, 1, mode='reflect')
        return sum(k[i, j] * p[i:i + h, j:j + w] for i in range(3) for j in range(3))
    rgb = np.empty((h, w, 3), np.float32)
    for c in range(3):
        rgb[..., c] = conv(v * m[c]) / np.maximum(conv(m[c]), 1e-6) * g[c]
    x = np.clip(rgb, 0, 16383 - blk).astype(np.int64)
    p = json.load(open(os.path.join(REF, 'set.json')))['pairs']
    pp = next(q for q in p if q['name'] == name)
    v11 = tonesim.matrix11(x, tonesim.sat_pair(pp))
    img = tonesim.table(2)[v11]
    im = Image.fromarray(img).filter(ImageFilter.UnsharpMask(radius=1.0, percent=60, threshold=1))
    return np.asarray(im)


def ycc(x):
    x = x.astype(np.float64)
    y = x @ [0.299, 0.587, 0.114]
    cb = x @ [-0.168736, -0.331264, 0.5]
    cr = x @ [0.5, -0.418688, -0.081312]
    return y, cb, cr


def psnr(a, b):
    e = np.mean((a - b) ** 2)
    return 99.0 if e == 0 else 10 * np.log10(255 ** 2 / e)


def job(name):
    img = render(name)
    y0, cb0, cr0 = ycc(img)
    res = {}
    dec = {}
    for label, q, sub in MODES:
        data = encode(img, q, sub)
        d = np.asarray(Image.open(io.BytesIO(data)).convert('RGB'))
        y, cb, cr = ycc(d)
        res[label] = dict(mb=round(len(data) / 1e6, 2), y=round(psnr(y0, y), 2),
                          c=round(psnr(np.stack([cb0, cr0]), np.stack([cb, cr])), 2))
        dec[label] = d
    # crop: the 400x300 block with the most detail (sum of |gradient|)
    gy = np.abs(np.diff(y0, axis=0))[:, :-1] + np.abs(np.diff(y0, axis=1))[:-1]
    bh, bw = 300, 400
    best, at = -1, (0, 0)
    for r in range(0, gy.shape[0] - bh, 150):
        for c in range(0, gy.shape[1] - bw, 200):
            s = gy[r:r + bh, c:c + bw].mean()
            if s > best:
                best, at = s, (r, c)
    r, c = at
    os.makedirs(os.path.join(OUT, name), exist_ok=True)
    Image.fromarray(img[r:r + bh, c:c + bw]).save(os.path.join(OUT, name, 'ref.png'))
    for i, (label, q, sub) in enumerate(MODES):
        crop = dec[label][r:r + bh, c:c + bw]
        Image.fromarray(crop).save(os.path.join(OUT, name, f'm{i}.png'))
        diff = np.abs(crop.astype(np.int32) - img[r:r + bh, c:c + bw].astype(np.int32))
        Image.fromarray(np.clip(diff * 16, 0, 255).astype(np.uint8)).save(os.path.join(OUT, name, f'd{i}.png'))
    return name, res


def run(n):
    check_tables()
    os.makedirs(OUT, exist_ok=True)
    P = json.load(open(os.path.join(REF, 'set.json')))['pairs']
    names = [p['name'] for p in P][:n]
    with Pool(3) as pool:
        R = dict(pool.map(job, names))
    json.dump(R, open(os.path.join(OUT, 'stats.json'), 'w'), indent=1)
    print('mode'.ljust(24), 'MB(mean)  xstock  Y-PSNR  C-PSNR')
    base = np.mean([R[k][MODES[0][0]]['mb'] for k in R])
    for label, _, _ in MODES:
        mb = np.mean([R[k][label]['mb'] for k in R])
        print(label.ljust(24), f'{mb:7.2f}  {mb / base:6.2f}  {np.mean([R[k][label]["y"] for k in R]):6.2f}  '
              f'{np.mean([R[k][label]["c"] for k in R]):6.2f}')


if __name__ == '__main__':
    if sys.argv[1:2] == ['tables']:
        for q in range(94, 101):
            t = cam_table(LUMA, q)
            print(q, 'luma', [t[i * 8:i * 8 + 8] for i in range(2)], 'max', max(t), 'chroma max', max(cam_table(CHROMA, q)))
    elif sys.argv[1:2] == ['run']:
        run(int(sys.argv[2]) if len(sys.argv) > 2 else 8)
    else:
        print(__doc__)
