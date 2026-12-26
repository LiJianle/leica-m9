#!/usr/bin/env python3
"""Take pictures in the emulator and look at the files the camera program writes (emu/m9cap.c, emu/capture.py).

    python3 tools/captest.py UPD [--only PART ...] [--jobs 3] [--out DIR]           the test: every part below, one emulator each
    python3 tools/captest.py UPD --shoot PHOTO.DNG [--set jpg,remeter,...]          take one picture; its files go to --out

The camera program itself runs from the release to the files on the card; only the sensor board and the two image chips are stand-ins.
Settings are made with the keys, as on the camera; 1 MP JPGs keep a part short. Needs work/public-dng/sel9 (not in the repository).

  dng      DNG only: sensor data and metering grid as in the scene, ISO, shutter time, BaselineExposure -0.5
  jpg      DNG + JPG, 二次测光 off: the JPG is what the image chip sent, small picture and picture review agree with it
  dark     二次测光 on, a scene 2.5 EV too dark: DNG, JPG and small picture brightened as in the model
  comp     the same after exposure compensation -1: at most +1 EV
  normal   二次测光 on, a well-exposed scene: nothing changes
  backlit  (step 136 on, only with --only) the switch on, a dark foreground under a bright sky: DNG as it is, dark regions of JPG and small picture lifted
"""
import argparse
import concurrent.futures as cf
import io
import json
import math
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

import numpy as np
from PIL import Image

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path[:0] = [os.path.join(ROOT, 'tools'), os.path.join(ROOT, 'emu')]
import capture
import m9tiff
from emudrive import Emu, TestFail

SEL = os.path.join(ROOT, 'work', 'public-dng', 'sel9')


def card_files(img):
    """{path: bytes} of the emulator's card image (FAT32, emu/mksd.py)"""
    f = open(img, 'rb'); b = f.read(512); p = struct.unpack_from('<I', b, 446 + 8)[0] * 512 if b[450] and b[510] == 0x55 and b[:1] not in (b'\xeb', b'\xe9') else 0
    f.seek(p); b = f.read(512); bps, spc, res, nf = struct.unpack_from('<HBHB', b, 11); fs, = struct.unpack_from('<I', b, 36); root, = struct.unpack_from('<I', b, 44)
    f.seek(p + res * bps); fat = np.frombuffer(f.read(fs * bps), '<u4') & 0xfffffff; data = p + (res + nf * fs) * bps; cs = bps * spc; out = {}

    def chain(c):
        o = []
        while 2 <= c < 0xffffff8: f.seek(data + (c - 2) * cs); o.append(f.read(cs)); c = int(fat[c])
        return b''.join(o)

    def walk(c, path):
        d = chain(c)
        for i in range(0, len(d), 32):
            e = d[i:i + 32]
            if e[0] == 0: break
            if e[0] == 0xe5 or e[11] & 8: continue
            n = e[:8].decode('latin1').strip() + ('.' + e[8:11].decode('latin1').strip()).rstrip('.')
            c = struct.unpack_from('<H', e, 26)[0] | struct.unpack_from('<H', e, 20)[0] << 16
            if n in ('.', '..'): continue
            if e[11] & 16: walk(c, path + n + '/')
            else: out[path + n] = chain(c)[:struct.unpack_from('<I', e, 28)[0]]
    walk(root, ''); return out


class Cam(Emu):
    """an emulator that takes the picture `scene` (change it between shots with .scene(path))"""
    def __init__(self, upd, d, scene, speed=1, **k):               # real time: the picture review is on the screen for only about 1 s of the camera's time
        super().__init__(upd, d, speed=speed, **k); self.link = os.path.join(self.d, 'scene.dng'); self.scene(scene); os.environ['M9_SCENE'] = self.link

    def scene(self, path, **opt):                                  # opt: ev, comp (emu/capture.py)
        if os.path.lexists(self.link): os.unlink(self.link)
        os.symlink(os.path.abspath(path), self.link); json.dump(opt, open(self.link + '.json', 'w'))

    def ready(self): self.on(); self.sleep(6500); self.settle(quiet=600)

    def setup(self, jpg=False, small=False, remeter=False):
        """DNG & JPG fine, 1 MP, 二次测光 on"""
        t = lambda k: self.tap(k, 900, 200); w = lambda n: self.wheel(n, 700, 120)
        if jpg:
            t('set'); w(1); t('set'); w(3); t('set')
            if small: w(1); t('set'); w(1); t('set')
            self.half()
        if remeter and self.menu119: t('menu'); w(self.end(-4)); t('set'); w(-1); t('set'); self.last_menu = self.frame(); t('menu'); t('menu'); self.half()      # last row of 画质设置, switched at once
        elif remeter: t('menu'); w(-1); t('set'); w(1); t('set'); self.last_menu = self.frame(); self.half()

    def shoot(self, full=300, limit=400):
        """press the release, wait until everything is written; returns the log of this shot"""
        n = len(self.log()); self.ctl(op='release', stage='half', down=True); self.sleep(400)
        self.ctl(op='release', stage='full', down=True); self.sleep(full); self.ctl(op='release', stage='full', down=False)
        t = time.time(); self.seen = self.frame(); stop = threading.Event(); w = threading.Thread(target=self.watch, args=(stop,), daemon=True); w.start()
        try: return self.written(n, t, limit)
        finally: stop.set(); w.join(5)

    def watch(self, stop):
        """fetch every new screen; .seen = the one with the most picture lines: the picture review (a plain grey screen comes before it, and it is drawn and wiped
        from the top down; by contrast alone a half-drawn one, black below, can win against the whole picture)"""
        seq = -1; full = lambda f: (int((f[27:].std(1).max(1) > 1.5).sum()), f[27:].std()); best = full(self.seen)
        while not stop.is_set():
            q = urllib.request.urlopen(f'{self.u}/frame?after={seq}', timeout=30)
            if q.status == 204: continue
            seq = int(q.headers['X-Seq']); f = np.frombuffer(q.read(), np.uint8).reshape(-1, 320, 3)[..., [0, 2, 1]]
            if full(f) > best: self.seen, best = f, full(f)
            if getattr(self, 'each', None): self.each(f)

    def written(self, n, t, limit):
        quiet = None
        while True:                                                # written: command 13 09 (LED off) after the last file, then nothing for 1.5 s
            s = self.log()[n:]; now = self.ms()
            if 'readout finished' in s and re.search(r'mcu command 13 0[19]', s.split('readout finished')[-1]):
                k = len(s)
                if quiet is None or quiet[0] != k: quiet = (k, now)
                elif now - quiet[1] > 1500: return s
            if 'capture: error' in s: raise TestFail(s[s.index('capture: error'):][:160])
            if self.crashed(): raise TestFail('crash: ' + ', '.join(self.crashed()))
            if time.time() - t > limit: raise TestFail('the picture is not finished: ' + s[-300:])
            time.sleep(.2)


# ------------------------------------------------------------------ the test
KEYS = 'dng jpg dark comp normal'.split()
DARK, NORMAL, BACKLIT = '06_L1004220.DNG', '07_L1004235.DNG', '08_L1004432.DNG'      # little fine detail: the small picture is averaged before the tone curve, a reduced JPG after it
Yc = np.array([.299, .587, .114])


def tags(b):
    I = dict(m9tiff.ifds(b)[0]); t = I['IFD0']; o = t[0x111]; o = o if isinstance(o, int) else o[0]
    return t, I.get('EXIF', {}), np.frombuffer(b, np.uint8, 320 * 216 * 3, o).reshape(216, 320, 3)


SIZE = {1: 1, 2: 1, 3: 2, 4: 4, 5: 8, 6: 1, 7: 1, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8}


def heads(b, jpg):
    """what is wrong in the file header (TIFF structure of a DNG, or the Exif part of a JPG): no directory and no value may lie over another one"""
    o0 = 0 if not jpg else b.find(b'Exif\0\0') + 6; d = b[o0:]; u = lambda f, o: struct.unpack_from('<' + f, d, o); parts, bad, lens = [(0, 8, 'header')], [], {}

    def walk(o, name):
        n, = u('H', o); parts.append((o, o + 2 + 12 * n + 4, name + ' directory'))
        for i in range(n):
            t, ty, c, v = u('HHII', o + 2 + 12 * i); k = SIZE.get(ty, 1) * c; at = v if k > 4 else o + 2 + 12 * i + 8
            if k > 4: parts.append((v, v + k, f'{name} {t:#x}'))
            if t in (0xa433, 0xa434): lens[t] = d[at:at + k].rstrip(b'\0').decode('latin1')
            if t == 0x102 and name == 'IFD0' and not jpg and list(u(f'{c}H', at)) != [8] * c: bad.append(f'IFD0 BitsPerSample {list(u(f"{c}H", at))}')
            if t in (0x11a, 0x11b) and not (lambda q: q[1] and 1 <= q[0] / q[1] <= 1200)(u('II', v)): bad.append(f'{name} {t:#x}: resolution {u("II", v)}')
            if t == 0x132 and not re.fullmatch(rb'\d{4}:\d\d:\d\d \d\d:\d\d:\d\d\0', d[v:v + 20]): bad.append(f'{name} DateTime {d[v:v + 20]}')
            if t in (0x14a, 0x8769, 0x8825):
                for x in ([v] if c == 1 else u(f'{c}I', v)): walk(x, {0x14a: 'SUB', 0x8769: 'EXIF', 0x8825: 'GPS'}[t])
        x, = u('I', o + 2 + 12 * n)
        if x: walk(x, 'IFD1')
    walk(u('I', 4)[0], 'IFD0'); parts.sort()
    return bad + [f'{q[2]} ({q[0]:#x}) lies over the end of {p[2]} ({p[1]:#x})' for p, q in zip(parts, parts[1:]) if q[0] < p[1]], lens


def ycc(mcu, w, h):
    """the 4:2:2 MCUs the image chip sent -> full-size Y, Cb, Cr"""
    a = np.frombuffer(mcu, np.uint8)[:w * h * 2].reshape(h // 8, w // 16, 256)
    Y = a[..., :128].reshape(h // 8, w // 16, 2, 8, 8).transpose(0, 3, 1, 2, 4).reshape(h, w)
    c = [np.repeat(a[..., k:k + 64].reshape(h // 8, w // 16, 8, 8).transpose(0, 2, 1, 3).reshape(h, w // 2), 2, 1) for k in (128, 192)]
    return np.stack([Y, *c], -1).astype(int)


def spread(rgb):
    """brightness and colour of a picture as a whole: the 10 .. 90 % points of R, G, B, R - G and B - G"""
    from PIL import ImageFilter
    v = np.asarray(Image.fromarray(rgb.clip(0, 255).astype(np.uint8)).filter(ImageFilter.BoxBlur(4))).astype(float).reshape(-1, 3)
    return np.percentile(np.c_[v, v[:, 0] - v[:, 1], v[:, 2] - v[:, 1]], range(10, 91, 10), axis=0)


def expected(scene, opt, on):
    """(c8, exposure S) the metering model gives for this shot"""
    import remeter91model as RM, remjpg112 as J
    if not on: return 0, J.ONE
    t8 = RM.tune112(); g = np.frombuffer(capture.load(scene)[2][0x3903][:3600], '<u2').astype(int).reshape(600, 3)
    c8 = J.capped(RM.model101([int(x) for x in g[:, 1]], 0, [0x4000] * 600, t8), int(opt.get('comp', 0) * 256))
    return c8, J.exp14(c8)


def smooth(src, dst, r=24):
    """the same scene without fine detail (each colour averaged over 4 r x 4 r pixels, twice), metering grid and all else unchanged. The small picture is averaged before the tone
    curve, a reduced JPG after it: with leaves against the sky they differ by 20 levels on any build"""
    b = bytearray(open(src, 'rb').read()); raw = next(z for k, z in m9tiff.ifds(bytes(b))[0] if z.get(0x106) == 32803); w, h, o = raw[0x100], raw[0x101], raw[0x111]; o = o[0] if isinstance(o, list) else o; assert raw[0x102] == 8 and raw.get(0x103, 1) == 1
    T = raw[0xc618]; T = np.array(T if isinstance(T, list) and not isinstance(T, tuple) else struct.unpack_from('<%dH' % T[2], b, T[1])).astype(float); v = T[np.frombuffer(b, np.uint8, w * h, o).reshape(h, w)]
    def box(a):
        for _ in range(2):
            for ax in (0, 1): p = np.pad(a, [(r + 1, r) if k == ax else (0, 0) for k in (0, 1)], 'edge').cumsum(ax); n = p.shape[ax]; a = (p.take(range(2 * r + 1, n), ax) - p.take(range(n - 2 * r - 1), ax)) / (2 * r + 1)
        return a
    for y in (0, 1):
        for x in (0, 1): v[y::2, x::2] = box(v[y::2, x::2])
    i = np.clip(np.searchsorted(T, v), 1, 255); i -= (v - T[i - 1]) < (T[i] - v); b[o:o + w * h] = i.astype(np.uint8).tobytes(); open(dst, 'wb').write(b)


def lift_model(scene, mcu, wh):
    """step 136: (strength, luma and colour of the JPG) for the metering grid of the scene and what the image chip sent"""
    import autotone as at, backlit136 as B, local104 as LL, tone82, tone103
    n = capture.load(scene)[2]; g = np.frombuffer(n[0x3903][:3600], '<u2').astype(int).reshape(600, 3)[:, 1]; bv, = struct.unpack_from('<h', n[0x3901], 0x21); tab = LL.tone(2)
    h = np.bincount([int(tab[min(2047, c * at.SCALE >> 10)]) >> 2 for c in g], minlength=64); s = B.choose(tone82.model([int(c) for c in g], 0, 1, tab, tone103.RULE)[0], h, 1, 1, 20, bv)[1]
    m = ycc(mcu, *wh); Y, cb, cr = m[..., 0].astype(np.uint8), m[:, ::2, 1].astype(np.uint8), m[:, ::2, 2].astype(np.uint8); rgb = np.asarray(Image.merge('YCbCr', [Image.fromarray(m[..., k].astype(np.uint8)) for k in range(3)]).convert('RGB').resize((320, 216), Image.BOX))
    j = LL.model_jpeg(Y, cb, cr, LL.model_map(rgb, s), wh[0], mid=True); return s, B.strength(h, bv), np.stack([j[0], *(np.repeat(c, 2, 1) for c in j[1:])], -1).astype(int)


def part(upd, name, out, cover=None):
    """one emulator, one picture; returns the list of what is wrong"""
    os.environ.update(M9_MSG_LOG='1', M9_MCU_LOG='1'); bad = []; ok = lambda c, s: (print(('  ok    ' if c else '  WRONG ') + s, flush=True), c or bad.append(s))
    src = os.path.join(SEL, DARK if name in ('dark', 'comp') else BACKLIT if name == 'backlit' else NORMAL); opt = {'backlit': dict(ev=-.7), 'dark': dict(ev=-2.5), 'comp': dict(ev=-2.5, comp=-1)}.get(name, {})
    jpg, on = name != 'dng', name in ('dark', 'comp', 'normal', 'backlit')
    with tempfile.TemporaryDirectory() as d:
        if name == 'backlit': smooth(src, os.path.join(d, 'smooth.dng')); src = os.path.join(d, 'smooth.dng')
        keep = os.path.join(d, 'keep'); os.makedirs(keep); os.environ['M9_SCENE_KEEP'] = keep
        with Cam(upd, d, src, cover=cover and f'{cover}.{name}') as e:
            e.scene(src, **opt); link = shutil.copy(e.link + '.json', os.path.join(d, 'opt.json')); e.ready(); e.setup(jpg=jpg, small=jpg, remeter=on); s = e.shoot()
            if out: Image.fromarray(e.seen).save(os.path.join(out, f'{name}-screen.png'))
            v, blk, n, x = capture.load(e.link); e.off(); files = {os.path.basename(k): b for k, b in card_files(e.sd).items()}
            c8, S = expected(e.link, opt, on)
        if out: [open(os.path.join(out, f'{name}-{k}'), 'wb').write(b) for k, b in files.items()]
        ok(sorted(files) == (['L1000001.DNG', 'L1000001.JPG'] if jpg else ['L1000001.DNG']), f'files on the card: {", ".join(sorted(files)) or "none"}')
        if 'L1000001.DNG' not in files: return bad
        code = n.get(0x3901, bytes(37))[0x16]
        for f, z in sorted(files.items()):
            w, lens = heads(z, f.endswith('JPG')); ok(not w, f'{f}: the parts of its header do not touch each other' + ''.join('; ' + x for x in w[:4])); ok(bool(lens) == bool(code), f'{f}: lens {code:#04x} -> {", ".join(lens.values()) or "no name"}')
        b = files['L1000001.DNG']; open(os.path.join(d, 'x.dng'), 'wb').write(b); w, bk, m, y = capture.load(os.path.join(d, 'x.dng')); t, ex, th = tags(b)
        raw = next(z for k, z in m9tiff.ifds(b)[0] if z.get(0x106) == 32803)[0xc618]; raw = np.array(raw if isinstance(raw, list) and not isinstance(raw, tuple) else struct.unpack_from('<%dH' % raw[2], b, raw[1]))
        q = np.abs(np.searchsorted(raw, w) - np.searchsorted(raw, v)).max(); ok(bk == blk and q <= 1, f'DNG: the sensor data are the scene (largest difference {q} step of the 8 bit code, black {bk} / {blk})')
        g = [np.frombuffer(k.get(0x3903, bytes(3600))[:3600], '<u2').astype(int) for k in (m, n)]; ok(np.abs(g[0] - g[1]).max() <= 2, f'DNG: metering grid (largest difference {np.abs(g[0] - g[1]).max()})')
        ok(y['iso'] == x['iso'], f'DNG: ISO {y["iso"]}'); ok(abs(math.log2(y['t'] / x['t'])) < .26, f'DNG: 1/{1 / y["t"]:.0f} s'); ok(abs(float(ex.get(0x9204, 0)) - x['ev']) < .01, f'DNG: exposure compensation {ex.get(0x9204)}')
        be = float(t[0xc62a]); ok(abs(be - (-.5 + c8 / 256)) < .003, f'DNG: BaselineExposure {be:+.3f}, expected {-.5 + c8 / 256:+.3f}')
        if name == 'dark': ok(c8 > 256, f'the model wants more than +1 EV here ({c8 / 256:+.2f})')
        if name == 'comp': ok(c8 == 256, f'after a negative exposure compensation: exactly +1 EV ({c8 / 256:+.2f})')
        if name in ('normal', 'backlit'): ok(abs(c8) < 8, f'a {name} picture: no global correction' if name == 'backlit' else f'a well-exposed picture stays as it is ({c8 / 256:+.2f} EV)')
        if not jpg or 'L1000001.JPG' not in files: return bad
        k = [l for l in s.splitlines() if 'capture: JPG' in l][-1]; r, G, bl = eval(re.search(r"gains (\[.*?\])", k).group(1)); r, G, bl = (int(q, 16) for q in (r, G, bl))
        want = 0x4001 if abs(c8) < 8 else S; ok(abs(G - want) <= 1 or (want == 0x4001 and G == 0x4000), f'image chip: green gain {G:#x}, expected {want:#x}')
        im = Image.open(io.BytesIO(files['L1000001.JPG'])); im.draft('YCbCr', im.size); j = np.asarray(im).astype(int); model = ycc(open(os.path.join(keep, 'image-jpg'), 'rb').read(), *im.size)
        if name == 'backlit':
            sent = model; k, kn, model = lift_model(e.link, open(os.path.join(keep, 'image-jpg'), 'rb').read(), im.size); lo = sent[..., 0] < 60; hi = sent[..., 0] > 200; up = [float((j - sent)[z][:, 0].mean()) for z in (lo, hi)]
            ok(kn > 0 and up[0] > 4 and abs(up[1]) < 1.5, f'backlit: strength {k} ({kn} of it for the bright sky), dark parts {up[0]:+.1f} levels, bright parts {up[1]:+.1f}')
        half = lambda z: np.concatenate([z[..., 0].ravel(), z[..., 1:].reshape(z.shape[0], -1, 2, 2).mean(2).ravel()])       # colour is stored at half width
        q = np.abs(half(j) - half(model)); ok(im.size == (1280, 864) and q.mean() < 1.5, f'JPG {im.size[0]} x {im.size[1]}: encoded as sent by the image chip (mean difference {q.mean():.2f} levels)')
        # the three pictures show slightly different borders, so compare how bright and how coloured they are, not pixel by pixel
        A, B, c = (spread(z.astype(float)) for z in (np.asarray(im.convert('RGB').resize((320, 216), Image.BOX)), th, e.seen[27:]))
        u = np.abs(A - B); ok(u.max() < 8, f'small picture = JPG (brightness and colour: largest difference {u.max():.1f} levels)')
        u = np.abs(c - B); ok(u.max() < 8, f'picture review on the screen = small picture (largest difference {u.max():.1f} levels)')
    return bad


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('upd'); ap.add_argument('--only', nargs='*', choices=KEYS + ['backlit']); ap.add_argument('--cover'); ap.add_argument('--jobs', type=int, default=3); ap.add_argument('--shoot'); ap.add_argument('--out')
    ap.add_argument('--set', default=''); ap.add_argument('--ev', type=float, default=0); ap.add_argument('--comp', type=float)
    a = ap.parse_args(); os.environ.setdefault('M9_MSG_LOG', '1'); os.environ.setdefault('M9_MCU_LOG', '1')
    if a.out: os.makedirs(a.out, exist_ok=True)
    if a.shoot:
        out = a.out or '.'
        with tempfile.TemporaryDirectory() as d:
            with Cam(a.upd, d, a.shoot) as e:
                if a.ev or a.comp is not None: e.scene(a.shoot, ev=a.ev, **({} if a.comp is None else {'comp': a.comp}))
                e.ready(); e.setup(**{k: True for k in a.set.split(',') if k}); s = e.shoot(); Image.fromarray(e.seen).save(os.path.join(out, 'screen.png')); print('\n'.join(l for l in s.splitlines() if 'capture' in l)); e.off()
            for n, b in card_files(os.path.join(d, 'sd.img')).items(): print(n, len(b)); open(os.path.join(out, os.path.basename(n)), 'wb').write(b)
        return
    P = a.only or KEYS
    if len(P) == 1:
        t = time.time(); bad = part(a.upd, P[0], a.out, a.cover); print(f'{P[0]}: ' + (f'{len(bad)} WRONG' if bad else 'OK') + f' ({time.time() - t:.0f} s)'); sys.exit(1 if bad else 0)
    run = lambda p: subprocess.run([sys.executable, __file__, a.upd, '--only', p] + (['--out', a.out] if a.out else []) + (['--cover', a.cover] if a.cover else []), capture_output=True, text=True)
    with cf.ThreadPoolExecutor(a.jobs) as ex: R = list(ex.map(run, P))
    for r in R: print(r.stdout + (r.stderr[-1500:] if r.returncode else ''), end='')
    sys.exit(max(r.returncode != 0 for r in R))


if __name__ == '__main__': main()
