#!/usr/bin/env python3
"""What the sensor board and the image chips deliver when the emulator takes a picture (started by emu/m9cap.c):

    capture.py preview SCENE.DNG DIR              DIR/preview: small picture 320 x 214 RGB (16 bit scale, i32) + metering grid,
                                                   both without black and with lens shading corrected, as in the DNG; DIR/message: exposure values
    capture.py image   SCENE.DNG DIR SETTINGS     DIR/image: the picture as the chips send it (DNG lines or 4:2:2 MCUs)

SCENE.DNG.json (optional) = {"ev": -2, "comp": -1}: the scene exposed 2 EV less, exposure correction set to -1.
SETTINGS = the 37 bytes the camera program sent (docs/bf561-map.md, section 5). DIR/luts = its LUTS archive (tone tables,
matrices). The chip's stages that matter for brightness and colour follow the firmware's arithmetic: white balance incl.
highlight reconstruction (steps 51 / 78) and exposure (step 112), matrix pair, tone table; so does 坏点屏蔽 (DIR/points = its
table, byte 0xd bit 0 = on). Demosaicing is plain bilinear;
noise reduction and sharpening are left out.
"""
import json
import math
import os
import shutil
import struct
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
import m9tiff

W, H = 5216, 3472
SIZES = ((5216, 3472), (3840, 2592), (2592, 1728), (1728, 1152), (1280, 864))


def maker(b, e):
    """maker notes of an M9 DNG: 0x3901 settings, 0x3903 metering grid"""
    out = {}
    try:
        d = e[0x927c]; mk = b[d[1]:d[1] + d[2]]
        def rd(p, depth=0):
            for k in range(struct.unpack_from('<H', mk, p)[0]):
                t, ty, c, u = struct.unpack_from('<HHII', mk, p + 2 + 12 * k)
                if t in (0x3000, 0x3100, 0x3400, 0x3900) and depth < 3: rd(u if u < len(mk) else u - d[1], depth + 1)
                elif c > 4 and u + c <= len(mk): out[t] = mk[u:u + c]
        rd(8)
    except (KeyError, struct.error, IndexError, TypeError): pass
    return out


def load(path):
    b = open(path, 'rb').read(); I = m9tiff.ifds(b)[0]; d = dict(I); t = d['IFD0']; e = d.get('EXIF', {})
    raw = next(v for k, v in I if v.get(0x106) == 32803); w, h = raw[0x100], raw[0x101]; bits = raw[0x102]
    off = raw[0x111]; off = off[0] if isinstance(off, list) else off
    if raw.get(0x103, 1) != 1: raise SystemExit('compressed raw data: use an uncompressed M9 DNG')
    v = np.frombuffer(b, np.uint8 if bits == 8 else '<u2', w * h, off).reshape(h, w)
    if bits == 8:
        q = raw[0xc618]; lut = np.array(q if isinstance(q, list) and not isinstance(q, tuple) else struct.unpack_from('<%dH' % q[2], b, q[1]), np.uint16); v = lut[v]
    blk = raw.get(0xc61a, 0); blk = int(blk[0] if isinstance(blk, list) else blk)
    o = json.load(open(path + '.json')) if os.path.exists(path + '.json') else {}         # {"ev": -2, "comp": -1}: exposed 2 EV less, correction set to -1
    if o.get('ev'): v = np.clip(np.rint(blk + (v.astype(np.float32) - blk) * 2 ** o['ev']), 0, 0x3fff)
    if h < H or w < W: v = np.pad(v, ((0, max(0, H - h)), (0, max(0, W - w))), 'edge')
    n = maker(b, e)
    if o.get('ev') and len(n.get(0x3903, b'')) == 3712:
        g = np.frombuffer(n[0x3903], '<u2').copy(); g[:1800] = np.minimum(np.rint(g[:1800] * 2.0 ** o['ev']), 65535); n[0x3903] = g.tobytes()
    f = lambda k, z: float(e.get(k, z) or z)
    return v[:H, :W].astype(np.uint16), blk, n, dict(t=f(0x829a, 1 / 125), f=f(0x829d, 4), mm=f(0x920a, 50), iso=int(f(0x8827, 160)), ev=float(o.get('comp', e.get(0x9204, 0) or 0)))


def neutral(n): return 1 / np.maximum(np.float32([float(x) for x in n]), .05) if n else np.ones(3, np.float32)


def preview(scene, d):
    v, blk, n, x = load(scene); p = [a.astype(np.int64) - blk for a in (v[0::2, 0::2], v[0::2, 1::2], v[1::2, 0::2], v[1::2, 1::2])]
    rgb = np.stack([p[0], (p[1] + p[2]) >> 1, p[3]], -1) * 4                       # 14 bit -> 16 bit
    # one pixel = 16.5 x 16.4 sensor pixels, first centre at (-9.85, -16.25) + half a pixel (halves of sensor pixels here)
    k = np.linspace(-.5, .5, 8); c = lambda i, s, o, m: np.clip(((np.arange(i) + .5) * s - o)[:, None] + k * s, 0, m - 1).astype(int)
    y, q = c(214, 8.2, 9.85, H // 2), c(320, 8.25, 16.25, W // 2)
    small = np.rint(rgb[y[:, None, :, None], q[None, :, None, :]].mean((2, 3))).astype('<i4')
    g = n.get(0x3903)
    if not g or len(g) != 3712:                                                  # not an M9 file: 8 x 8 pixel patches
        cy, cx = ((np.arange(20) + .5) * H / 40).astype(int), ((np.arange(30) + .5) * W / 60).astype(int)
        g = np.array([[np.maximum(rgb[a:a + 4, b:b + 4].mean((0, 1)) / 4, 0) for b in cx] for a in cy]).astype('<u2').tobytes() + bytes(112)
    open(os.path.join(d, 'preview'), 'wb').write(small.tobytes() + g)
    ev = lambda a: max(-32768, min(32767, round(256 * a))) & 0xffff
    m = bytearray(27); st = n.get(0x3901) if len(n.get(0x3901, b'')) >= 37 else None; q = lambda o: struct.unpack_from('<h', st, o)[0] & 0xffff
    # 2/3 Tv, 4/5 Av, 6/7 ?, 8/9 Bv, 0xa/0xb Sv (-> ISO index 0..16), 0xc/0xd exposure compensation (1/256 EV), 0x13 mode, 0x14 lens code
    tv = q(0x23) if st else ev(-math.log2(x['t'])); av = q(0x1f) if st else ev(2 * math.log2(x['f'])); sv = 256 * round(3 * math.log2(x['iso'] / 3.125)) // 3     # exactly as in the table 0xe99ec
    bv = q(0x21) if st else (tv + av - sv) & 0xffff
    for o, w in ((2, tv), (4, av), (6, sv), (8, bv), (0xa, sv), (0xc, ev(x['ev']))): struct.pack_into('<H', m, o, w)
    m[0x13] = 0x11; m[0x14] = st[0x16] if st else 0
    if os.environ.get('M9_SCENE_MSG'): m[1:] = bytes.fromhex(os.environ['M9_SCENE_MSG']).ljust(26, b'\0')     # bytes 1.. of message 0x91
    open(os.path.join(d, 'message'), 'wb').write(m)
    print(f'[m9] capture: {os.path.basename(scene)} 1/{1 / x["t"]:.0f} s, ISO {x["iso"]}, correction {x["ev"]:+.1f} EV' + ('' if st else ' (no M9 maker notes)'))


def bayer(p, blk):
    """the four WB outputs -> full-size R, G, B (bilinear), black off"""
    r, g1, g2, b = (np.maximum(a - blk, 0).astype(np.float32) for a in p); h, w = r.shape; o = np.empty((2 * h, 2 * w, 3), np.float32)
    dn = lambda a: np.concatenate([a[1:], a[-1:]]); up = lambda a: np.concatenate([a[:1], a[:-1]]); rt = lambda a: np.concatenate([a[:, 1:], a[:, -1:]], 1); lt = lambda a: np.concatenate([a[:, :1], a[:, :-1]], 1)
    o[0::2, 0::2, 0] = r; o[0::2, 1::2, 0] = (r + rt(r)) / 2; o[1::2, 0::2, 0] = (r + dn(r)) / 2; o[1::2, 1::2, 0] = (r + rt(r) + dn(r) + rt(dn(r))) / 4
    o[1::2, 1::2, 2] = b; o[1::2, 0::2, 2] = (b + lt(b)) / 2; o[0::2, 1::2, 2] = (b + up(b)) / 2; o[0::2, 0::2, 2] = (b + lt(b) + up(b) + lt(up(b))) / 4
    o[0::2, 1::2, 1] = g1; o[1::2, 0::2, 1] = g2; o[0::2, 0::2, 1] = (g1 + lt(g1) + g2 + up(g2)) / 4; o[1::2, 1::2, 1] = (g2 + rt(g2) + g1 + dn(g1)) / 4
    return o


def wb(v, gains, blk):
    import hlrec, remjpg112
    hlrec.set_knee(hlrec.KNEE78); q = [a.astype(np.int64) for a in (v[0::2, 0::2], v[0::2, 1::2], v[1::2, 0::2], v[1::2, 1::2])]; r, g, b = gains
    if g == hlrec.G_FLAG: return hlrec.quad(*q, r, b, blk)
    if 0x4000 not in gains: return remjpg112.quad(*q, gains, blk)
    return [np.clip(blk + (((a - blk) * k) >> 14), 0, 0x3fff) for a, k in zip(q, (r, g, g, b))]


def repair(v, f):
    """坏点屏蔽 (tools/pixfix.py): every point of the table becomes the mean of its 8 same-colour neighbours that are not in the table"""
    b = open(f, 'rb').read() if os.path.exists(f) else bytes(8); magic, n = struct.unpack_from('<II', b)
    if magic != 0x314d5055 or not 0 < n <= 4096: return 0                      # 'UPM1'
    P = {(x - 26, y - 22) for x, y in struct.iter_unpack('<HH', b[8:8 + 4 * n])}; old = v.copy(); z = 2
    for x, y in P:
        q = [int(old[y + j, x + i]) for j in (-z, 0, z) for i in (-z, 0, z) if (i or j) and (x + i, y + j) not in P and 0 <= x + i < W and 0 <= y + j < H]
        if q and 0 <= x < W and 0 <= y < H: v[y, x] = sum(q) // len(q)
    print(f'[m9] capture: {len(P)} bad pixels repaired'); return len(P)


def image(scene, d, hexset):
    s = bytes.fromhex(hexset); v, blk, n, x = load(scene); out = os.path.join(d, 'image'); keep = os.environ.get('M9_SCENE_KEEP')
    if keep: shutil.copy(os.path.join(d, 'luts'), keep)                                  # for tools/captest.py
    if s[0xd] & 1: v = v.copy(); repair(v, os.path.join(d, 'points'))
    if s[4] != 3: v.astype('<u2').tofile(out); print('[m9] capture: DNG lines sent'); return
    L = open(os.path.join(d, 'luts'), 'rb').read(); h1, h2 = struct.unpack_from('<II', L, 4); assert h2 == 0xb44, 'LUTS archive not found'
    con, sat, cs, iso, res = s[0xa], s[0xb], s[0xe], s[9], s[5]
    T = np.frombuffer(L, np.uint8, 2048, h1 + 2048 * (10 * (iso == 1) + 5 * cs + con))
    M = np.array(struct.unpack_from('<18h', L, h2 + 36 * (10 if sat == 5 else 5 * cs + sat)), np.float32).reshape(2, 3, 3) / 65536
    gains = struct.unpack_from('<3H', s, 0xf); full = bayer(wb(v, gains, blk), blk); w, h = SIZES[res if res < 5 else 0]
    if res:
        yy, xx = (np.arange(h) * H / h).astype(int), (np.arange(w) * W / w).astype(int); full = full[yy][:, xx]
    parts = []
    for y in range(0, h, 16 * 31):
        p = full[y:y + 16 * 31]; a, b = p @ M[0].T, p @ M[1].T; i = np.where((p[..., 1] > p[..., 0])[..., None], b, a)
        c = T[np.clip(np.floor(i), 0, 2047).astype(np.int32)].astype(np.float32)
        Y = c @ np.float32([.299, .587, .114]); cb = 128 + (c[..., 2] - Y) * .564334; cr = 128 + (c[..., 0] - Y) * .713267
        u8 = lambda a: np.clip(np.rint(a), 0, 255).astype(np.uint8); half = lambda a: (a[:, 0::2] + a[:, 1::2]) / 2
        Y, cb, cr = u8(Y), u8(half(cb)), u8(half(cr)); k = Y.shape[0]
        mcu = [Y.reshape(k // 8, 8, w // 16, 2, 8).transpose(0, 2, 3, 1, 4).reshape(k // 8, w // 16, 128)] + [q.reshape(k // 8, 8, w // 16, 8).transpose(0, 2, 1, 3).reshape(k // 8, w // 16, 64) for q in (cb, cr)]
        parts.append(np.concatenate(mcu, 2).tobytes())
    open(out, 'wb').write(b''.join(parts))
    if keep: shutil.copy(out, os.path.join(keep, 'image-jpg'))
    print(f'[m9] capture: JPG {w} x {h} sent: gains {[hex(g) for g in gains]}, tone table {con}, matrix {sat}')


if __name__ == '__main__':
    {'preview': preview, 'image': image}[sys.argv[1]](*sys.argv[2:])
