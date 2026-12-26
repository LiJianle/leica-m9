#!/usr/bin/env python3
"""Steps 132 / 134 (tools/panelpick132.py): the page of the DELETE panel with its switch and twelve functions, and the panel with one to five. Build 131 fails
every part.

  page     every key in every place against panelpick132.goes, every picture against a drawing made here from the font file; the switch; MENU / left go back;
           closed by the half-press and opened again
  choose   up to five: 4/5, 5/5, then the others are dim and SET does nothing on them; down to one, which cannot be taken out
  panel    what is chosen is in the panel, in the order of the page: five, four (dots); panel2  three, two (the other one at one side), one (nothing beside it)
  use      left / right go round, a value, on the dark screen and on INFO; opened again: the first function (builds 132 - 140; from 141 on uitest.open_panel
           goes there, what the panel really opens with is tested by recall141test)
  names    every name stands in the middle of its box (visible width and height, at most 1.5 px beside it), in English and Chinese, and the red dot is clear of it;
           every large value of the panel at most 2 px beside the middle
  none, old, three, six, empty, new   stored settings: no such record / one of build 128 or older (panel off, choices of C and 自拍档 stay, the functions are
           the factory ones) / three numbers of builds 129 - 131 / more than five / none / one of this build; changed on the page, switched off and on

    python3 tools/pick132test.py mods/m9-plus/mod-menu134.json [--only PART] [--cover FILE]        screenshots: work/tests/pick/"""
import argparse, os, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image

import modpath
import ckeeptest as K
import dotfont117 as d
import panel117test as W
import panelpick132 as T
import quick100 as q
import safe115test as F
from emudrive import Emu
from infopatch import FONT1
from menu119test import language
from menupatch import CARD, RED, ROW, SUB, WHITE, pen
from panel3test import add_record
from pixopts import ROOT, built_image
from uitest import Part

KEYNAME = {'l': 'left', 'r': 'right', 'u': 'up', 'd': 'down', 's': 'set', 'm': 'menu'}
FACTORY = {q.ORDER.index(k) for k in T.FIRST}
N = len(q.ORDER)


def press(e, k): return e.wheel(1 if k == 'w' else -1) if k in 'wc' else e.tap(KEYNAME[k])


def page(b, chosen, at):
    """y 68 .. 239 of the page; the corners of the boxes are left out by the comparison"""
    a = np.zeros((240, 320, 3)); f = b.f1; t = T.CAP_Y + pen(0, 20, FONT1); s = f'{len(chosen)}/{T.MOST}'
    f.draw(a, b.tr('Functions'), T.CAP_X, t, SUB); f.draw(a, s, T.NUM_X - f.tw(s), t, WHITE)
    for i in range(T.MOST): f.draw(a, chr(d.DOT + (i < len(chosen))), T.DOTS_X + T.DOTS_P * i - 4, T.CAP_Y + 10 - d.MID, RED if i < len(chosen) else T.OFF_DOT)
    for i in range(N):
        x, y = T.XS[i % 3], T.YS[i // 3]; sel = i + 1 == at; a[y:y + T.CH, x:x + T.CW] = W.rgb(ROW if sel else CARD)
        if sel: a[y + 8:y + T.CH - 8, x:x + 3] = W.rgb(RED)
        if i in chosen: f.draw(a, chr(d.DOT + 1), x + T.DOT_X - 4, y + T.DOT_DY - d.MID, RED)
        b.fit(a, b.name[q.ORDER[i]], x + T.CW // 2, y + T.CH // 2 - 16, T.NAME_W, WHITE if sel else T.TXT if i in chosen else T.DIM if len(chosen) == T.MOST else SUB)
    return a


CORNER = np.zeros((240, 320), bool)
for _x in T.XS:
    for _y in T.YS:
        for _u in (_x, _x + T.CW - 4):
            for _v in (_y, _y + T.CH - 4): CORNER[_v:_v + 4, _u:_u + 4] = True


class See:
    def __init__(self, p, b): self.p, self.b, self.n, self.chosen = p, b, 0, set(FACTORY)

    def page(self, f, at, what):
        w = page(self.b, self.chosen, at); z = (np.abs(w - f).max(2) > 12) & ~CORNER; z[:68] = False; self.n += 1; self.p.shot(what.replace(' ', '-').replace(':', ''), f)
        if z.any(): y, x = np.nonzero(z); self.p.bad.append(f'{what}: {len(y)} pixels differ, x {x.min()}..{x.max()} y {y.min()}..{y.max()}'); Image.fromarray(np.clip(np.rint(w), 0, 255).astype(np.uint8)).save(os.path.join(self.p.out, f'{self.p.name}-want.png'))
        lit = bool((f[38:60, :4].astype(int).max(2) > 150).any()); self.p.check(lit == (at == 0), f'{what}: the switch is {"" if lit else "not "}lit')

    def go(self, at, to):                                                                        # by the wheel
        f = self.p.e.wheel(to - at) if to != at else self.p.e.frame(); return f, to


def p_page(p, b, a):
    e = p.e; W.chinese(p); v = See(p, b); f = p.delete_page(); v.page(f, 0, 'page'); at, done = 0, set()
    rule = {(s, k): n for s in range(N + 1) for k in 'lrudcw' for n in [T.goes(s, k)] if isinstance(n, int)}
    while len(done) < len(rule):                                                                  # a key not tried here, else the way to the nearest place that has one
        k = next((k for s, k in rule if s == at and (s, k) not in done), None)
        if k is None: k = 'w' if min((s for s, x in rule if (s, x) not in done), key=lambda s: abs(s - at)) > at else 'c'
        n = rule[at, k]; new = (at, k) not in done; done.add((at, k)); f = press(e, k); was, at = at, n
        if new: v.page(f, at, f'{was} {k}')
    f, at = v.go(at, 0); q0 = None
    g = p.shot('off', e.tap('set')); x = (f != g).any(2); p.check(x[32:66].any() and not x[:30].any() and not x[68:].any(), 'the switch: SET changes the picture elsewhere, or nothing'); p.check(np.array_equal(e.tap('right'), f), 'the switch: right does not switch back')
    q0 = p.shot('back', e.tap('left')); p.check(not np.array_equal(q0, f), 'the switch: left does not go back'); p.check(np.array_equal(e.tap('right'), f), 'opened again: not at the switch'); e.wheel(5); p.check(np.array_equal(e.tap('menu'), q0), 'MENU does not go back')
    e.tap('set'); v.page(e.wheel(4), 4, 'fourth'); p.close(); f = p.shot('again', e.tap('menu')); v.page(f, 4, 'closed by the half-press, MENU again'); e.tap('menu'); p.check(np.array_equal(e.frame(), q0), 'after that MENU does not go back'); p.leave(); return v


def p_choose(p, b, a):
    e = p.e; W.chinese(p); v = See(p, b); p.delete_page(); at = 0
    def pick(i, may=True):
        nonlocal at
        f, at = v.go(at, i + 1); v.page(f, at, f'at {i}'); g = e.tap('set')
        if may: v.chosen ^= {i}
        v.page(g, at, f'SET {i}, {len(v.chosen)} chosen'); p.check(np.array_equal(f, g) != may, f'SET on {i} with {len(v.chosen)} chosen')
    for i in (3, 11): pick(i)                                                                     # 4, 5
    for i in (2, 4, 10): pick(i, False)
    pick(9); pick(10); pick(8, False)
    for i in (0, 1, 3, 10): pick(i)                                                               # down to one
    pick(11, False); pick(5); pick(11); pick(5, False); p.leave(); f = p.open_panel(); w = W.Walk(b, p, q.ORDER); w.ring, w.at = [q.ORDER[5]], 0; w.check(f, 'only one'); return v


def p_panel(p, b, a, sets=((11, 0, 9, 4, 2), (8, 2, 0, 9))):
    e = p.e; W.chinese(p); v = See(p, b); w = W.Walk(b, p, q.ORDER)
    for want in sets:
        f = w.open(*want); n = len(want); w.check(f, f'{n} functions'); first = f
        for i in range(n): f = w.right(); w.check(f, f'{n} functions, right {i + 1}')
        p.check(np.array_equal(f, first), f'{n} functions: {n} times right is not round'); f = w.left(); w.check(f, f'{n} functions, left')
        k = w.ring[w.at]; j = 1 if w.cur[k] == 0 else -1; f = e.wheel(j, change=900); w.cur[k] += j; w.val.pop(k, None); w.check(f, f'{n} functions, a value'); w.check(w.right(), f'{n} functions, beside it'); e.up('key_x'); p.wait_dark('released')
    v.n = w.n; return v


def p_panel2(p, b, a): return p_panel(p, b, a, ((9, 1, 3), (9, 0), (12,)))


def p_use(p, b, a):
    e = p.e; W.chinese(p); v = See(p, b); w = W.Walk(b, p, q.ORDER); w.ring, w.at = [q.EV, q.WB, q.FILM], 0; w.val = {}
    f = p.open_panel(); w.check(f, 'first'); first = f; w.check(w.left(), 'left'); f = e.wheel(1); w.cur[w.ring[w.at]] += 1; w.val.pop(w.ring[w.at], None); w.check(f, 'value'); e.wheel(-1); w.cur[w.ring[w.at]] -= 1; w.val.pop(w.ring[w.at], None); e.up('key_x'); p.wait_dark('released')
    f = p.open_panel(); p.check(np.array_equal(f, first), 'opened again: not the first one'); e.up('key_x'); p.wait_dark('released')
    i = e.tap('info'); p.shot('info', i); f = p.open_panel(); p.check(np.array_equal(p.shot('on-info', f), first), 'on INFO: not the first one'); e.tap('right'); e.up('key_x'); e.sleep(4000); p.check(np.array_equal(p.shot('info-again', e.settle()), i), 'INFO is not back')
    f = p.open_panel(); p.check(np.array_equal(f, first), 'on INFO again: not the first one'); e.up('key_x'); v.n = w.n; return v


def p_names(p, b, a):
    e = p.e; v = See(p, b); e.on(); p.ready()
    def look(lang):
        f = p.shot(lang, p.delete_page()); v.n += 1
        for i in range(N):
            x, y = T.XS[i % 3], T.YS[i // 3]; c = f[y:y + T.CH, x:x + T.CW].astype(int); ink = c.min(2) > 95; yy, xx = np.nonzero(ink); p.check(len(xx) > 20, f'{lang}, function {i}: no name')
            if len(xx):
                off = (xx.min() + xx.max() + 1) / 2 - T.CW / 2, (yy.min() + yy.max() + 1) / 2 - T.CH / 2; p.check(max(map(abs, off)) <= 1.5, f'{lang}, {b.name[q.ORDER[i]]}: {off[0]:+.1f} / {off[1]:+.1f} px beside the middle of its box')
            red = (c[..., 0] > 120) & (c[..., 1] < 80); red[8:, :4] = False; p.check(bool(red.any()) == (i in FACTORY), f'{lang}, function {i}: red dot'); ry, rx = np.nonzero(red)
            if len(rx) and len(xx): p.check(min(np.hypot(ry - q0, rx - q1).min() for q0, q1 in zip(yy, xx)) >= 2.5, f'{lang}, {b.name[q.ORDER[i]]}: the red dot touches the name')
        p.leave()
    look('en'); language(p, -2); look('zh'); want = b.tr('Format'); p.check(want == '保存格式' and b.tr('Compression') == want or not b.save, f'Format is called {want}, Compression {b.tr("Compression")}')
    for k, L in b.opts.items():
        for t in L:
            g = b.dots(t); f = b.panel(k, L.index(t), (0, ''), (0, ''), at=(0, 1)); f[:105] = f[162:] = 0; xx = np.nonzero(f.max((0, 2)) > 60)[0]                       # (what the camera draws is compared with this drawing by panel117test)
            if g: v.n += 1; p.check(abs((xx.min() + xx.max() + 1) / 2 - 160) <= 2, f'{b.name[k]} {t}: {(xx.min() + xx.max() + 1) / 2 - 160:+.1f} px beside the middle')
    return v


def keep(a, b, upd, name, stored, want):
    """stored word, the word the camera has then"""
    img = built_image(b.m); st = K.Settings(img); bits = lambda w: {i for i in range(N) if w >> i & 1}
    with tempfile.TemporaryDirectory(prefix='m9pk-') as t:
        c = F.Cam(st, upd, t, {}); stored is None or add_record(c.nv, q.TAG, stored); QK = st.at(0x98d68)
        with Emu(None, t, cover=a.cover and f'{a.cover}.{name}') as e:
            p = Part(e, name, a.out); e.on(); p.ready(); g = c.peek(e, [QK])[QK]; c.ok(g == want, f'{name}: {g:#x}, expected {want:#x}')
            if want >> 16 & 1: x = e.frame(); e.down('key_x'); e.sleep(1000); c.ok(np.array_equal(e.frame(), x), f'{name}: the panel stays off'); e.up('key_x')
            else: f = p.open_panel(); p.panel('panel', f, many=len(bits(want)) > 3); e.up('key_x'); p.wait_dark('released')
            p.chosen = bits(want); p.shot('page', p.places(q.PROFILE, q.ISO, q.ORDER[min(bits(want))])); p.leave(); new = (want & ~0xfff) | sum(1 << i for i in {q.ORDER.index(q.PROFILE), q.ORDER.index(q.ISO), min(bits(want))})
            g = c.peek(e, [QK])[QK]; c.ok(g == new, f'{name}, changed: {g:#x}, expected {new:#x}'); e.off(); e.on(); p.ready(); g = c.peek(e, [QK])[QK]; c.ok(g == new, f'{name}, off and on: {g:#x}, expected {new:#x}')
        return c.bad + p.bad + [f'simulator log: {x}' for x in e.crashed()]


_M, _S, _B, _C = q.MAGIC << 24, T.FLAG | T.NEW_BIT, T.FLAG | 10 | 3 << 4 | 11 << 8, 3 << 17 | 2 << 20        # _B: 镜头, ISO, 个人设定 as three numbers; _C: choices of C and 自拍档
STORED = {'none': (None, T.DEF), 'old': (_M | 1 << 16 | _C | 0x3ff, T.DEF | 1 << 16 | _C), 'three': (_M | _B | _C, _S | _C | 1 << 10 | 1 << 3 | 1 << 11), 'six': (_M | _S | 0x3f << 2, _S | 0x1f << 2),
          'empty': (_M | _S, T.DEF), 'new': (_M | _S | 1 << 5 | 1 << 8, _S | 1 << 5 | 1 << 8)}
PARTS = dict(page=p_page, choose=p_choose, panel=p_panel, panel2=p_panel2, use=p_use, names=p_names, **STORED)


def run(a, name):
    b = W.Build(a.mod); n = int(''.join(x for x in os.path.basename(a.mod) if x.isdigit())); upd = modpath.upd(a.mod); t = time.time(); a.out = os.path.join(ROOT, 'work', 'tests', 'pick', str(n)); os.makedirs(a.out, exist_ok=True)
    if not b.pick: print(f'{name}: 1 BAD: this build has no page to choose from'); return 1
    b.save = '第 134 步' in b.m['name']
    if name in STORED: bad, k = keep(a, b, upd, name, *STORED[name]), 1
    else:
        with tempfile.TemporaryDirectory(prefix='m9pk-') as t0:
            with Emu(upd, t0, cover=a.cover and f'{a.cover}.{name}') as e:
                p = Part(e, name, a.out)
                try: k = PARTS[name](p, b, a).n
                except W.TestFail as x: p.bad.append(str(x)); k = 0
            bad = p.bad + ['simulator log: ' + c for c in e.crashed()]
    print(f'{name}: {k} pictures / cases, {time.time() - t:.0f} s, ' + ('OK' if not bad else f'{len(bad)} BAD: ' + '; '.join(bad[:8]))); return len(bad)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a, a.only) else 0)
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in PARTS]; bad = sum(p.wait() != 0 for p in ps); print('all OK' if not bad else f'{bad} parts BAD'); sys.exit(int(bad > 0))


if __name__ == '__main__':
    main()
