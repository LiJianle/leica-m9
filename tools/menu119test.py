#!/usr/bin/env python3
"""Step 119 (tools/menu119.py), what the other tests do not see. Build 118 fails every part.

  wheel    DELETE panel, 个人设定: three quick turns, the later ones while the camera still stores the first choice -> three steps;
           in Japanese (プロファイル3, too wide) the number is what stays of the name beside another function
  lang     in five languages the off state of 白平衡偏移 is the same word as that of 高 ISO 降噪
  keep     画质设置: a row switched with SET / right is stored like one chosen from the list: the same after switching off and on
  titles   no simulator: names of the INFO cards are narrow enough for a card in every language

    python3 tools/menu119test.py MOD.json [--only PART] [--cover FILE]
"""
import argparse, json, os, re, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np

import modpath
import m9fw
import quick100 as q
from emudrive import Emu
from pixopts import ROOT, built_image
from uitest import Part, sha

CARD = 88                                                  # px from the text's left end to the edge of an INFO card
LANGS = {'zh': -3, 'ja': -4, 'ru': -1, 'de': 1}            # rows of the language list from English


def start(p): p.e.on(); p.ready()


def image(p): p.main_row(-4); return p.e.tap('set')


def language(p, d):                                         # d rows on in the list of languages
    e = p.e; e.tap('menu'); r = e.end(-9) - p.row; p.row = e.end(-9); e.wheel(r) if r else None; e.tap('set'); e.wheel(d); e.tap('set', change=4000); e.settle(quiet=1000); p.leave()


def wheel(p):
    e = p.e; start(p); p.places(13, 2, 8) if e.three else (p.delete_page(), e.wheel(-1), e.tap('set')); p.leave(); p.open_panel(); p.shot('panel', e.tap('left'))
    for _ in range(3): e.ctl(op='wheel', steps=1); e.sleep(250)
    e.sleep(9000); f = p.shot('quick', e.settle()); g = f
    for _ in range(5):                                     # on to the last profile, slowly
        h = e.wheel(1, change=900); e.sleep(4000)
        if np.array_equal(h, g): break
        g = h
    g = p.shot('one-before-last', e.wheel(-1)); p.check(np.array_equal(f, g), 'three quick turns of the wheel are not profile 3 of 4')
    if e.three: e.up('key_x'); return                       # no values at the sides any more
    e.up('key_x'); e.sleep(800); p.close(); language(p, LANGS['ja']); p.open_panel(); f = p.shot('beside', e.tap('right')); x = np.where((f[140:165, :80].max(2) > 100).any(0))[0]; p.check(len(x) and np.ptp(x) < 14, f'ja: the name beside 曝光補正 is not only its number (columns {x.min() if len(x) else None}-{x.max() if len(x) else None})'); e.up('key_x')


def lang(p):
    e = p.e; start(p); at = 0
    for n, k in LANGS.items():
        language(p, k - at); at = k
        f = p.shot(n, image(p)); p.leave(); v = lambda r: f[32 + 34 * r + 5:32 + 34 * r + 29, 200:312].max(2) > 100
        p.check(v(1).any() and np.array_equal(v(1), v(3)), f'{n}: 白平衡偏移 has another word for off than 高 ISO 降噪')


def keep(p):
    e = p.e; start(p); a = image(p); p.shot('before', a); e.tap('set'); e.wheel(3); e.tap('right'); e.wheel(1); e.tap('set'); e.wheel(1); e.tap('right'); b = p.shot('switched', e.wheel(1)); p.leave()
    n = [k for k in range(6) if (a[32 + 34 * k:64 + 34 * k] != b[32 + 34 * k:64 + 34 * k]).any()]; p.check(n == [0, 3, 4, 5], f'rows {n} changed')
    e.off(); e.on(); p.ready(); c = p.shot('again', image(p)); val = lambda f: f
    p.check(np.array_equal(val(b), val(c)), 'not the same after switching off and on')


def titles(mod):
    m = json.load(open(mod)); items = q.ITEMS; fw = m9fw.Firmware.load(os.path.join(ROOT, 'firmware', 'stock', 'm9-1_216.upd')); m9fw.apply_mod(fw, m, os.path.dirname(os.path.abspath(mod)))
    _, langs = m9fw.parse_trans(m9fw.find(fw.tree, 'GUI/TRANS').data); f = m9fw.find(fw.tree, 'GUI/FONT1').data; tab = struct.unpack_from('<I', f, len(f) - 8)[0]; tab = struct.unpack_from('<5I', f, len(f) - 20)[3]
    img = built_image(m); cs = lambda a: img[a - q.BASE:img.index(b'\0', a - q.BASE)].decode(); bad = []
    for raw, pairs in [(b'en', [])] + list(langs):
        d = dict(pairs)
        for k in range(12):
            t = cs(struct.unpack_from('<I', img, items - q.BASE + 16 * k)[0]); t = d.get(t, t); w = sum(f[tab + 12 * ord(c) + 4] for c in t)
            if w > CARD: bad.append(f'{m9fw.lang_code(raw) if d else "en"} {t}: {w} px')
    return bad


PARTS = dict(wheel=wheel, lang=lang, keep=keep)


def run(a, name):
    t = time.time()
    if name == 'titles': bad = titles(a.mod)
    else:
        upd = modpath.upd(a.mod); out = os.path.join(ROOT, 'work', 'menutest', sha(upd)); os.makedirs(out, exist_ok=True)
        for x in os.listdir(out):
            if x.startswith(name + '-'): os.remove(os.path.join(out, x))
        with tempfile.TemporaryDirectory(prefix='m9mt-') as d:
            with Emu(upd, d, cover=a.cover and f'{a.cover}.{name}') as e:
                p = Part(e, name, out)
                try: PARTS[name](p)
                except Exception as x: p.bad.append(f'{type(x).__name__}: {x}')
                p.check(e.state()['power'] == 'on', 'camera is no longer on')
            p.bad += ['simulator log: ' + c for c in e.crashed()]; bad = p.bad
    print(f'{name}: {time.time() - t:.0f} s, ' + ('OK' if not bad else f'{len(bad)} BAD: ' + '; '.join(bad[:6]))); return len(bad)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=[*PARTS, 'titles']); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a, a.only) else 0)
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in [*PARTS, 'titles']]
    n = sum(p.wait() != 0 for p in ps); print('all OK' if not n else f'{n} BAD'); sys.exit(n > 0)


if __name__ == '__main__': main()
