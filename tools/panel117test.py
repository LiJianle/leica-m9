#!/usr/bin/env python3
"""Step 117 (new look of the DELETE panel): every picture of the panel compared, pixel by pixel, with a drawing made here from the
font files, the option tables and the texts of the build. The language is Simplified Chinese (the owner's).

Parts, each its own emulator, started at the same time by tools/alltests.py:
  ev  wb  iso  rest   all values of the ten functions shown from the start, up and down to both ends
  items               镜头 and 个人设定 shown as well: order of the twelve functions, all profiles, some lenses
  gray                white balance 灰卡 (only in the list while it is chosen);  snap  the same for 速写
A build with the old panel (116 and before) fails every part. From step 126 on: the name large in the middle, the sides smaller, a dot per function.
From step 131 on: what has a size stands with the larger value above, and the up key goes there (UP); the wheel clockwise still goes to the larger one.
  info                an INFO card with 曝光补偿: the same way up, + above
From step 129 on: three functions, their names at the sides, no dots; the parts put the functions they look at into the three places.

    python3 tools/panel117test.py mods/m9-plus/mod-menu117.json [--only PART] [--cover FILE]
"""
import argparse
import json
import os
import re
import struct
import subprocess
import sys
import tempfile
import time

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modpath
import dotfont117 as d
import panelfont126 as pf
import panelfont129 as pn
import panelicon138 as pt
import quick100 as q
from captest import NORMAL, SEL, Cam
from emudrive import ROOT, Emu, TestFail
from m9fw import lang_code, parse_trans
from pixopts import built_image
from uitest import Part, sha
from xpanel117 import CY, DOT_Y, GREY1, GREY2, DOTC, MAXW, NAME_X, NUM_R, OPT_W, PLAIN_W, RED, SIDE_DX, SIDE_W, SPAN, STEP
from menupatch import SUB, WHITE

BASE = 0x20000
ISO, WB, EV, FMT, LENS, PROFILE = 0, 1, 2, 3, 5, 13
UP = (0, 2, 4, 9, 11, 12)          # functions with the larger value above
ISOS = '160 200 250 320 400 500 640 800 1000 1250 1600 2000 2500'.split()


def rgb(c): return c >> 8 & 255, c >> 16 & 255, c >> 24 & 255                      # colour word of the camera 0xBBGGRR00


class Font:
    def __init__(self, path): self.b = open(path, 'rb').read(); self.tab = struct.unpack_from('<5I', self.b, len(self.b) - 20)[3]
    def tw(self, t): return sum(self.b[self.tab + 12 * ord(c) + 4] for c in t) + 1        # as the camera's text width function

    def draw(self, a, t, x, y, col):
        for c in t:
            e = self.tab + 12 * ord(c); o = int.from_bytes(self.b[e + 5:e + 8], 'little')
            if o:
                dx, dy, w, h = struct.unpack_from('<bbBB', self.b, o); m = np.frombuffer(self.b, np.uint8, w * h, o + 4).reshape(h, w) / 16
                X, Y = x + dx, y + dy; x0, y0, x1, y1 = max(X, 0), max(Y, 0), min(X + w, 320), min(Y + h, 240)
                if x1 > x0 and y1 > y0: k = m[y0 - Y:y1 - Y, x0 - X:x1 - X, None]; a[y0:y1, x0:x1] = a[y0:y1, x0:x1] * (1 - k) + np.array(rgb(col)) * k
            x += self.b[e + 4]


class Build:
    ny = 20                                                       # middle of the name

    def __init__(self, mod):
        self.m = m = json.load(open(mod)); self.items = q.ITEMS; r = m['replace']; d0 = os.path.dirname(os.path.abspath(mod)); self.f1, self.f2 = (Font(os.path.join(d0, r[f'GUI/FONT{k}'])) for k in (1, 2))
        T = {lang_code(x): dict(p) for x, p in parse_trans(open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'TRANS'), 'rb').read())[1]}['zh_s']
        img = bytes(built_image(m)); w = lambda x: struct.unpack_from('<I', img, x - BASE)[0]
        s = lambda x: img[x - BASE:img.index(b'\0', x - BASE)].decode()
        self.menu119 = b'Hold DELETE\0' in img; self.new = '第 126 步' in m['name']; self.three = '第 129 步' in m['name']; self.up = '第 131 步' in m['name']; self.pick = '第 132 步' in m['name']
        if '第 134 步' in m['name']: pf.new_name()
        if '第 135 步' in m['name']: pf.smaller(); d.align(); Build.ny = 25
        if '第 137 步' in m['name']: d.meter()
        self.icon = '第 138 步' in m['name']
        self.tr = tr = lambda t: m['text_add']['zh_s'].get(t) or m['text'].get('zh_s', {}).get(t) or T.get(t) or t
        short = {'DNG & JPG fine': 'DNG+fine', 'DNG & JPG basic': 'DNG+bas.'}; self.name, self.opts = {}, {}
        for k in q.ORDER:
            t, _, tab, _ = struct.unpack_from('<4I', img, self.items + 16 * k - BASE); L = []
            while BASE <= tab < BASE + len(img) and w(tab): L.append((tr(short.get(s(w(tab)), s(w(tab)))), w(tab + 4))); tab += 20
            self.name[k] = tr(s(t)); self.opts[k] = L
        self.opts[ISO] = [(tr('AUTO ISO'), 0), ('PULL 80', 0)] + [(x, 0) for x in ISOS]
        self.all = {k: [t for t, _ in L] for k, L in self.opts.items()}
        self.opts = {k: [t for t, v in L if not (k == WB and v == 8 or k == PROFILE and v == 1)] for k, L in self.opts.items()}
        self.opts[PROFILE] = [t if t[0] != 'p' else tr('Profile ' + t[1]) for t in self.opts[PROFILE]]

    def dots(self, t):
        f = self.f1
        if all(' ' <= c < '\x7f' or c == '±' for c in t):
            for b in (d.FIG, d.SMALL):
                if b == d.FIG and any(c >= '`' for c in t.replace('±', '')): continue
                g = ''.join(chr(b + (0x7f if c == '±' else ord(c))) for c in t)
                if f.tw(g) <= MAXW: return g
        if all(c in d.ZH for c in t):
            g = ''.join(chr(d.HAN + d.CUT * d.ZH.index(c) + k) for c in t for k in range(d.CUT))
            if f.tw(g) <= MAXW: return g

    def fit(self, a, t, cx, top, width, col, big=False):          # pn_ct: centred; FONT2 -> FONT1 -> cut
        f = self.f2 if big and self.f2.tw(t) <= width else self.f1
        while f.tw(t) > width: t = t[:-1]
        f.draw(a, t, cx - f.tw(t) // 2, top + (2 if f is self.f2 else 5), col)

    def short(self, k, v):
        """step 119: 个人设定 beside another function keeps its number"""
        return v[2:] if k == PROFILE and self.menu119 and v and v[-1] in '123456789' and '一' <= v[0] else v

    def title(self, a, k, name=None):
        """the function's name at the top (name: in another language, stock letters), from step 138 on with its icon"""
        t = pf.convert(self.name[k], pf.BIG); f = self.f2 if name and self.f2.tw(name) <= 190 else self.f1; w = min(190, f.tw(name)) if name else f.tw(t); x = 160 - w // 2
        if self.icon and k != ISO: x = 160 - (w + pt.WIDE) // 2; self.f1.draw(a, chr(pt.TICON + k), x, self.ny - d.MID, WHITE); x += pt.WIDE
        if name: self.fit(a, name, x + w // 2, self.ny - 13, 190, WHITE, True)
        else: f.draw(a, t, x, self.ny - pf.BMID, WHITE)

    def panel(self, k, i, left, right, value=None, opts=None, at=(0, 1)):
        """function k with option i chosen; left / right = (function, its value); at = number of the function, how many"""
        if self.new: return self.panel126(k, i, left, right, value, opts, at)
        a = np.zeros((240, 320, 3)); f = self.f1; L = opts or self.opts[k]; n = len(L); f.draw(a, self.name[k], NAME_X, 9, WHITE)
        for j, y, c in ((-2, -75, GREY2), (-1, -47, GREY1), (1, 47, GREY1), (2, 75, GREY2)):
            if 0 <= i + j < n: self.fit(a, L[i + j], 160, CY + y - 14, OPT_W, c)
        s = f'{i + 1}/{n}'; f.draw(a, s, NUM_R - f.tw(s), 9, GREY2); t = value or L[i]; g = self.dots(t)
        if g: f.draw(a, g, 160 - f.tw(g) // 2, CY - d.MID, WHITE)
        else: self.fit(a, t, 160, CY - 13, PLAIN_W, WHITE, True)
        for x, (o, v) in ((160 - SIDE_DX, left), (160 + SIDE_DX, right)):
            f.draw(a, chr(d.ICON + o), x - 20, CY - 12 - d.MID, SUB); self.fit(a, self.short(o, v), x, CY + 7, SIDE_W, WHITE)
        sp = min(SPAN, STEP * (n - 1))
        for j in range(n): f.draw(a, chr(d.DOT + (j == i)), 160 - 4 - sp // 2 + sp * j // (n - 1), DOT_Y - d.MID, RED if j == i else DOTC)
        return a

    def panel126(self, k, i, left, right, value, opts, at):
        a = np.zeros((240, 320, 3)); f = self.f1; L = opts or self.opts[k]; n = len(L); cy = 133; self.title(a, k)
        for j, y, c in ((-2, 61, GREY2), (-1, 88, GREY1), (1, 178, GREY1), (2, 203, GREY2)):
            if k in UP: j = -j
            if 0 <= i + j < n: self.fit(a, L[i + j], 160, y - 14, OPT_W, c)
        s = f'{i + 1}/{n}'; self.pick or f.draw(a, s, NUM_R - f.tw(s), 9, GREY2); t = value or L[i]; g = self.dots(t); r, n = at
        near = 3 * ((t[-1] in '自日白') - (t[0] in '自日白')) if self.pick and g and ord(g[0]) >= d.HAN else 0                      # narrow characters at the ends
        if g: f.draw(a, g, 160 - f.tw(g) // 2 + near, cy - d.MID, WHITE)
        else: self.fit(a, t, 160, cy - 13, PLAIN_W, WHITE, True)
        for x, (o, v) in ((38, left), (282, right)) if not self.pick or n > 2 else () if n < 2 else ((282, right),) if r == 0 else ((38, left),):
            f.draw(a, chr(d.ICON + o), x - 20, cy - 11 - d.MID, SUB)
            if self.three: t = pf.convert(self.name[o], pn.NAME); f.draw(a, t, x - f.tw(t) // 2, cy + 18 - pf.SMID, SUB); continue
            t = pf.convert(self.short(o, v), pf.SMALL)
            while f.tw(t) > 76: t = t[:-1]
            f.draw(a, t, x - f.tw(t) // 2, cy + 18 - pf.SMID, WHITE)
        if self.three and not (self.pick and n > 3): n = 1
        sp = min(200, 22 * (n - 1))
        for j in range(n if n > 1 else 0): f.draw(a, chr(d.DOT + (j == r)), 156 - sp // 2 + sp * j // (n - 1), 226 - d.MID, RED if j == r else DOTC)
        return a


class Walk:
    """the panel in the emulator beside what it should be: cur[k] = chosen option of function k"""
    def __init__(self, b, p, ring):
        self.b, self.p, self.ring, self.at = b, p, ring, 0; self.val = {}; self.n = 0
        first = {WB: tr0(b, 'Auto'), 11: b.opts[11][1], ISO: '160', 8: b.opts[8][0], FMT: 'DNG', 4: b.opts[4][0 if '第 137 步' in b.m['name'] else -1], EV: '±0', PROFILE: '---', LENS: b.tr('Uncoded')}
        self.cur = {k: b.opts[k].index(first[k]) if first.get(k) in b.opts[k] else 0 for k in ring}; self.val = {k: first[k] for k in (PROFILE, LENS) if k in ring}

    def text(self, k): return self.val.get(k) or self.b.opts[k][self.cur[k]]

    def check(self, f, what=None, opts=None):
        k = self.ring[self.at]; l, r = (self.ring[(self.at + s) % len(self.ring)] for s in (-1, 1)); self.n += 1
        w = self.b.panel(k, self.cur[k], (l, self.text(l)), (r, self.text(r)), self.text(k), opts, (self.at, len(self.ring))); x = np.abs(w - f).max(2) > 12
        name = what or f'{k}-{self.cur[k]}'; self.p.shot(name, f)
        if x.any():
            y, c = np.nonzero(x); Image.fromarray(np.clip(np.rint(w), 0, 255).astype(np.uint8)).save(os.path.join(self.p.out, f'{self.p.name}-want-{name}.png'))
            self.p.bad.append(f'{self.b.name[k]} {self.text(k)}: {len(y)} pixels differ, x {c.min()}..{c.max()} y {y.min()}..{y.max()}')

    def right(self): self.at = (self.at + 1) % len(self.ring); return self.p.e.tap('right', change=800, quiet=200)
    def left(self): self.at = (self.at - 1) % len(self.ring); return self.p.e.tap('left', change=800, quiet=200)

    def open(self, *three):
        """build 129 on: these functions in the three places, the panel opens with the middle one"""
        self.p.places(*three); self.p.leave(); self.ring, self.at = (sorted(three, key=q.ORDER.index), 0) if self.b.pick else (list(three), 1); return self.p.open_panel()

    def function(self, f):
        """to the first option, then through all of them; the ends must hold"""
        e, k = self.p.e, self.ring[self.at]; self.check(f, f'{k}-start')
        for _ in range(60):
            g = e.wheel(-1, change=600, quiet=150)
            if np.array_equal(f, g): break
            f = g
        self.val.pop(k, None)
        for i in range(len(self.b.opts[k])):
            if i: f = e.wheel(1, change=900, quiet=150)
            self.cur[k] = i
            if k == WB and i == len(self.b.opts[k]) - 1: self.val[k] = '2000 K'                 # factory setting of the colour temperature
            self.check(f)
            if i == 1:                                                                             # the keys: up = the value shown above
                for key, j in (('up', 1 if k in UP else -1), ('down', -1 if k in UP else 1)):
                    if 0 <= i + j < len(self.b.opts[k]) - (k == WB): self.cur[k] = i + j; self.check(e.tap(key, change=900, quiet=150), f'{k}-{key}'); f = e.tap('down' if key == 'up' else 'up', change=900, quiet=150); self.cur[k] = i; self.check(f, f'{k}-back-{key}')
        self.p.check(np.array_equal(f, e.wheel(1, change=600)), f'{self.b.name[k]}: more options than expected'); return f


def tr0(b, t): return b.tr(t) if b.tr(t) in b.opts[WB] else b.opts[WB][0]


def chinese(p):
    e = p.e; e.on(); p.ready(); e.tap('menu'); e.wheel(e.end(-9)); e.tap('set'); e.wheel(-2); e.tap('set', change=4000); e.settle(quiet=1000); p.row = e.end(-9); p.close()


def p_values(p, b, lo, hi):
    chinese(p); w = Walk(b, p, q.ORDER[:10])
    if b.three:
        todo, rest = q.ORDER[lo:hi], q.ORDER[:lo] + q.ORDER[hi:10]
        if b.pick:                                                                                 # with 2 to 5 functions in the panel, so all rows of dots are seen
            n = {(0, 1): 4, (1, 3): 2, (3, 5): 3}.get((lo, hi), 5); f = w.open(*(todo + rest)[:n])
            for _ in range(n): f = w.function(f) if w.ring[w.at] in todo else w.check(f); f = w.right()
            w.check(f); p.e.up('key_x'); p.wait_dark('released'); return w
        while todo:
            t, todo = todo[:3], todo[3:]; f = w.open(*((t + rest)[k] for k in (2, 0, 1)))                # from the middle one to the right
            for i in range(len(t)): w.function(f); f = w.right()
            w.check(f); p.e.up('key_x'); p.wait_dark('released')
        return w
    f = p.open_panel()
    for _ in range(lo): f = w.right()
    for i in range(lo, hi): w.function(f); f = w.right()
    w.check(f); return w


def p_items(p, b):
    chinese(p); e = p.e; w = Walk(b, p, q.ORDER)
    if b.three: f = w.open(WB, LENS, PROFILE); f = w.right() if b.pick else f
    else:
        p.delete_page(); e.wheel(-1); e.tap('set'); e.wheel(-1); e.tap('set'); p.close(); f = p.open_panel(); w.check(f)
        for _ in range(9): f = w.right(); w.check(f)
        f = w.right()
    lens = f; p.shot('lens', f); beside = [(10, ''), (PROFILE, '')] if not b.three else [(WB, ''), (PROFILE, '')]
    def number(f, i):                                                                             # the counter and the dots say option i + 1 of 42
        a = b.panel(LENS, i, *beside, value=' ', opts=[' '] * 42, at=(w.at, len(w.ring))); y = np.abs(a - f).max(2) > 12; y[30:214] = False
        p.check(not y.any(), f'lens: not {i + 1}/42')
    for j in range(1, 5): g = e.wheel(1); p.check(not np.array_equal(f, g), 'lens: value did not change'); f = p.shot(f'lens{j}', g); number(f, j)
    for j in (3, 2, 1, 0): f = p.shot(f'lens-back{j}', e.wheel(-1)); number(f, j)
    p.check(np.array_equal(f, lens), 'lens: 自动 again, but the picture is not as before'); p.check(np.array_equal(f, e.wheel(-1, change=600)), 'lens: more options above 自动'); f = w.right(); p.shot('profile', f)                                   # nothing saved, none chosen: '---' and the list below it
    f = e.wheel(1); e.sleep(2500); w.val.pop(PROFILE); w.cur[PROFILE] = 0                                    # the camera stores the choice, a step meanwhile is lost (116 too)
    for i in range(4):
        if i: f = e.wheel(1); e.sleep(2500)
        w.cur[PROFILE] = i; p.shot(f'profile{i}', f)
        a = b.panel(PROFILE, i, (LENS, ''), (WB, '') if b.three else (EV, '±0'), at=(w.at, len(w.ring))); y = np.abs(a - f).max(2) > 12; y[134:165, :80] = False       # the lens at the left depends on the lens detection
        p.check(not y.any(), f'profile {i + 1}: {int(y.sum())} pixels differ')
    p.check(np.array_equal(f, e.wheel(1, change=600)), 'more profiles than expected'); return w


def p_lens(p, b):
    """step 126: a value too long for the side is cut there; Japanese and Russian names of the lens are not in the large letters: FONT2, in the middle"""
    from menu119test import LANGS, language
    chinese(p); e = p.e
    if b.three: return p_names(p, b)
    p.delete_page(); e.wheel(-1); e.tap('set'); e.wheel(-1); e.tap('set'); p.leave(); w = Walk(b, p, q.ORDER); p.open_panel(); e.tap('left'); p.shot('lens', e.tap('left')); p.shot('lens1', e.wheel(1)); e.sleep(2500)
    w.at = len(w.ring) - 1; f = p.shot('beside', e.tap('right')); L = [t for t in b.opts[PROFILE]]; t = '16-18-21 ASPH. f/4 @ 16mm 11626'; a = b.panel(PROFILE, 0, (LENS, t), (EV, '±0'), at=(w.at, len(w.ring)))
    p.check(b.f1.tw(pf.convert(t, pf.SMALL)) > 76, 'the lens name is not too long'); y = (np.abs(a - f).max(2) > 12)[100:170]; y[:, 84:236] = False; p.check(not y.any(), f'long value at the left: {int(y.sum())} pixels differ')
    at = -2
    for lang, name in (('ja', 'レンズ'), ('ru', 'Объектив')):
        e.up('key_x'); e.sleep(800); p.close(); language(p, LANGS[lang] - at); at = LANGS[lang]; f = p.open_panel(); a = np.zeros((240, 320, 3)); assert pf.convert(name, pf.BIG) is None
        b.title(a, LENS, name); same = lambda f: not (np.abs(a - f).max(2) > 12)[:b.ny + 22, :262].any()
        for _ in range(len(w.ring)):                                                              # the panel opens where it was left
            if same(f): break
            f = e.tap('left')
        p.shot(lang, f); p.check(a.any() and same(f), f'{lang}: no page has the name {name}')
    w.n = 3; return w


def p_names(p, b):
    """step 129: names in languages without small / large letters of their own: the camera's normal ones, cut where they are too wide"""
    from menu119test import LANGS, language
    e = p.e; w = Walk(b, p, q.ORDER); w.open(EV, LENS, 8); at = -2; T = {lang_code(x): dict(t) for x, t in parse_trans(open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'TRANS'), 'rb').read())[1]}
    img = bytes(built_image(b.m)); name = lambda k: img[(o := struct.unpack_from('<I', img, b.items + 16 * k - BASE)[0] - BASE):img.index(b'\0', o)].decode()
    for lang in ('ja', 'ru'):
        code = 'jp' if lang == 'ja' else lang; D = {**T[code], **b.m['text'].get(code, {}), **b.m['text_add'].get(code, {})}; tr = lambda k: D.get(name(k)) or name(k)
        assert pf.convert(tr(LENS), pf.BIG) is None and pf.convert(tr(LENS), pn.NAME) is None
        e.up('key_x'); e.sleep(800); p.close(); language(p, LANGS[lang] - at); at = LANGS[lang]; f = p.shot(lang, p.open_panel())
        for what, mid, sides in ((lang, LENS, (EV, 8)), (f'{lang}, right', None, (LENS, EV))) if not b.pick else ((lang, None, (LENS, 8)), (f'{lang}, left', LENS, (8, EV))):                  # 镜头 in the middle, then on the left
            a = np.zeros((240, 320, 3))
            if mid: b.title(a, mid, tr(mid))
            if what != lang: f = p.shot(f'{lang}-side', e.tap('left' if b.pick else 'right'))
            for x, k in zip((38, 282), sides):
                t = pf.convert(tr(k), pn.NAME)
                if t and b.f1.tw(t) <= 76: b.f1.draw(a, t, x - b.f1.tw(t) // 2, 151 - pf.SMID, SUB)
                elif b.f1.tw(tr(k)) <= 76: b.fit(a, tr(k), x, 137, 76, SUB)
                else: t = tr(k); t = t[:next(c for c in range(len(t), 0, -1) if b.f1.tw(t[:c]) <= 76)]; b.f1.draw(a, t, x - 38, 142, SUB)       # cut: centred as if it filled the 76
            y = np.abs(a - f).max(2) > 12; z = y[:b.ny + 22, 60:262].copy(); y[:140] = y[165:] = y[:, 80:240] = False
            if mid: p.check(not z.any(), f'{what}: the name in the middle, {int(z.sum())} pixels differ')
            p.check(not y.any(), f'{what}: names at the sides, {int(y.sum())} pixels differ'); w.n += 1
    return w


def p_gray(p, b):
    """灰卡 chosen on the SET page: it is the present option, 8 of 10; one step away it is gone from the list"""
    chinese(p); e = p.e; e.tap('set'); e.tap('set'); e.wheel(8); p.shot('set', e.frame()); p.shot('notice', e.tap('set'))
    for st, on in (('half', True), ('full', True), ('full', False), ('half', False)): e.ctl(op='release', stage=st, down=on); e.sleep(400)
    for i in range(8): e.sleep(2500); p.shot(f'taken{i}', e.frame())
    p.close(); w = Walk(b, p, q.ORDER[:10]); L = b.all[WB]; i = L.index(b.tr('Manual'))
    if b.three: w.ring, w.at = ([EV, WB, 8], 0) if b.pick else ([WB, EV, 8], 1)
    w.val[WB] = L[i]; f = p.open_panel(); w.check(f, 'ev'); f = w.left() if b.three and not b.pick else w.right(); w.cur[WB] = i; w.check(f, 'gray', L)
    f = e.wheel(-1); w.val.pop(WB); w.cur[WB] = i - 1; w.check(f, 'before'); f = e.wheel(1); w.cur[WB] = i; w.val[WB] = '2000 K'; w.check(f, 'after'); return w


def p_snap(p, b):
    """速写 chosen on the SET page: 1 of 5 while it is chosen; the panel does not leave it (step 93), so no options around it"""
    chinese(p); e = p.e; p.places(PROFILE, EV, 10) if b.three else (p.delete_page(), e.wheel(-1), e.tap('set')); p.close(); e.tap('set'); e.wheel(-1); e.tap('set'); e.tap('set'); p.close()
    w = Walk(b, p, q.ORDER[:10] + [PROFILE]); L = [b.all[PROFILE][0]] + b.opts[PROFILE]; p.shot('dark', e.frame()); f = p.open_panel(); p.shot('ev', f); f = e.tap('left'); p.shot('snap', f)
    a = b.panel(PROFILE, 0, (10 if b.three else w.ring[-2], ''), (EV, ''), opts=L, at=(2, 3) if b.pick else (len(w.ring) - 1, len(w.ring))); y = np.abs(a - f).max(2) > 12; y[134:165, :84] = y[134:165, 236:] = False; z = 216 if b.new else 212; y[155:z, 80:240] = False
    p.check(not f[155:z, 80:240].any(), '速写: options below it'); p.check(np.array_equal(f, e.wheel(1)), '速写: the wheel changes something')
    p.check(not y.any(), f'速写: {int(y.sum())} pixels differ'); Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8)).save(os.path.join(p.out, 'snap-want.png')); w.n = 1; return w


def p_info(p, b):
    """曝光补偿 on an INFO card, seen again in the panel: up = plus, the wheel clockwise = plus; nothing above +3, nothing below -3"""
    chinese(p); e = p.e; w = Walk(b, p, q.ORDER); f = w.open(WB, EV, 10); w.check(f, 'start'); ring = w.at, w.ring; e.up('key_x'); p.wait_dark('released'); p.quick(); e.tap('set'); p.shot('layout', e.wheel(-3)); e.tap('set'); p.leave()
    e.tap('info'); f = p.shot('card', e.tap('right')); zero = b.opts[EV].index('±0'); line = lambda f, y: f[y:y + 16, 12:90].max() > 90                              # the lines above / below the value on the card
    for name, act, i in (('up', lambda: e.tap('up'), 1), ('up2', lambda: e.tap('up'), 2), ('down', lambda: e.tap('down'), 1), ('wheel', lambda: e.wheel(3), 4), ('back', lambda: e.wheel(-6), -2), ('top', lambda: e.wheel(12, change=1500), 9), ('bottom', lambda: e.wheel(-20, change=1500), -9)):
        p.shot(name, act()); e.sleep(600); f = e.settle(); p.shot(name + '-card', f); p.check((line(f, 159), line(f, 202)) == (i < 9, i > -9), f'{name}: lines above / below {line(f, 159), line(f, 202)}'); g = p.open_panel(); w.at, w.ring = ring; w.cur[EV] = zero + i; w.check(g, f'{name}-panel'); e.up('key_x'); e.sleep(2600); e.settle()              # back on the INFO page, the card still chosen
    return w


PARTS = {'ev': (0, 1), 'wb': (1, 3), 'iso': (3, 5), 'rest': (5, 10), 'items': p_items, 'gray': p_gray, 'snap': p_snap, 'lens': p_lens, 'info': p_info}


def run(a, name):
    b = Build(a.mod); upd = modpath.upd(a.mod); t = time.time()
    out = os.path.join(ROOT, 'work', 'paneltest', sha(upd)); os.makedirs(out, exist_ok=True); w = None
    for x in os.listdir(out):
        if x.startswith(name + '-'): os.remove(os.path.join(out, x))
    with tempfile.TemporaryDirectory(prefix='m9pn-') as t0:
        with (Cam(upd, t0, os.path.join(SEL, NORMAL), speed=4, cover=a.cover and f'{a.cover}.{name}') if name == 'gray' else Emu(upd, t0, cover=a.cover and f'{a.cover}.{name}')) as e:
            p = Part(e, name, out); f = PARTS[name]
            try: w = p_values(p, b, *f) if isinstance(f, tuple) else f(p, b)
            except TestFail as x: p.bad.append(str(x))
            e.up('key_x'); p.check(e.state()['power'] == 'on', 'camera is no longer on')
        p.bad += ['simulator log: ' + c for c in e.crashed()]
    print(f'{name}: {w.n if w else 0} pictures compared, {time.time() - t:.0f} s, ' + ('OK' if not p.bad else f'{len(p.bad)} BAD: ' + '; '.join(p.bad[:6]))); return len(p.bad)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a, a.only) else 0)
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in PARTS if n != 'lens' or Build(a.mod).new]
    bad = sum(p.wait() != 0 for p in ps); print('all OK' if not bad else f'{bad} parts BAD'); sys.exit(int(bad > 0))


if __name__ == '__main__':
    main()
