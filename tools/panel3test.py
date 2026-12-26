#!/usr/bin/env python3
"""Step 129 (tools/panel3_129.py): the DELETE panel with three functions and its page. Build 128 fails every part.

  page   快捷操作, DELETE 快调面板: every key in every place against tools/panel3_129.KEYS; every picture against a drawing made here from the
         font file (icons, names, red corners, hint); the row switches; MENU / left go back
  menu   the small menu at the three places: all twelve names, marks and the chosen line against a drawing; every move; MENU changes nothing; a
         function that is used already changes places; left open when the page is closed by the half-press: closed when MENU opens the page again
  use    the panel starts with the middle place every time, on the dark screen and on INFO; left / right go round
  none, old, new   the stored settings have no such record / one of an older build (panel off, choices of C and 自拍档 stay, the functions are the factory
         ones) / one of this build; changed on the page, switched off and on

    python3 tools/panel3test.py mods/m9-plus/mod-menu129.json [--only PART] [--cover FILE]        screenshots: work/tests/panel3/"""
import argparse, json, os, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np
from PIL import Image

import ckeeptest as K
import dotfont117 as d
import panel3_129 as T
import panel117test as W
import quick100 as q
import safe115test as F
from emudrive import Emu
from infopatch import FONT1
from menupatch import SUB, WHITE, pen
from pixopts import ROOT, built_image
from uitest import Part

KEYNAME = {'l': 'left', 'r': 'right', 'u': 'up', 'd': 'down', 's': 'set', 'm': 'menu'}
FACTORY = [q.WB, q.EV, q.FILM]


def press(e, k): return e.wheel(1 if k == 'w' else -1) if k in 'wc' else e.tap(KEYNAME[k])


def rect(a, x, y, w, h, c): a[y:y + h, x:x + w] = W.rgb(c)


def page(b, items, sel):
    """y 32 .. 201 of the page"""
    a = np.zeros((240, 320, 3))
    for k, n in enumerate(items):
        x = T.X0 + T.DX * k; c = WHITE if k == sel else SUB
        if k == sel:
            for i in range(8): dx, y, w, h = struct.unpack_from('<b3B', b.corners, 4 * i); rect(a, x + dx, y, w, h, T.RED)
            b.fit(a, b.tr(T.T_HINT), x, T.Y_HINT - 14, T.NAME_W, SUB)
        b.f1.draw(a, chr(d.ICON + n), x - 20, T.Y_ICON - d.MID, c); b.fit(a, b.name[n], x, T.Y_NAME - 14, T.NAME_W, c)
    return a


def menu(b, items, sel, line):
    """the inside of the small menu"""
    a = np.zeros((240, 320, 3)); a[:] = W.rgb(T.FILL); f = b.f1
    for i, n in enumerate(q.ORDER):
        x, y = T.COL[i // 6], T.TOP + T.IH * (i % 6); t = y + pen(0, T.IH, FONT1)
        if i == line: rect(a, x, y, T.IW, T.IH, T.PICK); rect(a, x, y + 6, 3, T.IH - 12, T.RED)
        f.draw(a, b.name[n], x + 10, t, WHITE if i == line else T.TXT)
        if n in items: f.draw(a, chr(d.DOT + 1), x + T.IW - 16, y + T.IH // 2 - d.MID, T.RED)
    return a


class See:
    def __init__(self, p, b): self.p, self.b, self.items, self.n = p, b, list(FACTORY), 0

    def same(self, f, w, box, what):
        y0, y1, x0, x1 = box; z = np.abs(w - f).max(2)[y0:y1, x0:x1] > 12; self.n += 1; self.p.shot(what.replace(' ', '-').replace(':', ''), f)
        if z.any(): y, x = np.nonzero(z); self.p.bad.append(f'{what}: {len(y)} pixels differ, x {x.min() + x0}..{x.max() + x0} y {y.min() + y0}..{y.max() + y0}'); Image.fromarray(np.clip(np.rint(w), 0, 255).astype(np.uint8)).save(os.path.join(self.p.out, f'{self.p.name}-want.png'))

    def page(self, f, sel, what):
        self.same(f, page(self.b, self.items, sel), (32, 202, 0, 320), what); lit = bool((f[210:228, :3].astype(int).max(2) > 150).any()); self.p.check(lit == (sel == 3), f'{what}: the row is {"" if lit else "not "}lit')

    def menu(self, f, sel, line, what): self.same(f, menu(self.b, self.items, sel, line), (T.TOP, T.TOP + 180, 26, 294), what); self.p.check(not f[236:].any(), f'{what}: something below the menu')


def p_page(p, b, a):
    e = p.e; W.chinese(p); v = See(p, b); f = p.delete_page(); v.page(f, 0, 'page'); sel, last = 0, 0; done = set()
    go = {(s, k): t[s] for k, t in T.KEYS.items() if k not in 'sm' for s in range(4) if t[s] < 4 or t[s] == T.LAST}
    while len(done) < len(go):                                                                   # the nearest place with a key not tried yet
        k = next((k for s, k in go if s == sel and (s, k) not in done), None)
        if k is None: k = next(k for s, k in go if s == sel and any(x[0] == (last if go[s, k] == T.LAST else go[s, k]) and x not in done for x in go)) if any(x not in done for x in go) else 'w'
        done.add((sel, k)); n = go[sel, k]; was, sel = sel, last if n == T.LAST else n; last = sel if sel < 3 else last; v.page(press(e, k), sel, f'{was} {k}')
    f = e.settle()
    if sel != 3: f = press(e, 'd'); v.page(f, 3, 'row')
    g = p.shot('off', e.tap('set')); p.check((f != g).any(2)[204:236].any() and not (f != g).any(2)[:200].any(), 'the row: SET changes the picture elsewhere, or nothing'); p.check(np.array_equal(e.tap('right'), f), 'the row: right does not switch back')
    q0 = p.shot('back', e.tap('left')); p.check(q0[4:28, 220:312].any() and not np.array_equal(q0, f), 'the row: left does not go back'); f = e.tap('right'); v.page(f, 0, 'again: the first place'); p.check(np.array_equal(e.tap('menu'), q0), 'MENU does not go back'); p.leave(); return v


def p_menu(p, b, a):
    e = p.e; W.chinese(p); v = See(p, b); p.delete_page(); O = q.ORDER
    def move(sel, line, keys):
        for k in keys: line = (line + T.MOVES[k]) % 12; v.menu(press(e, k), sel, line, f'place {sel} {k} to {line}')
        return line
    f = e.settle(); v.menu(e.tap('set'), 0, 1, 'open left'); move(0, 1, 'uudwrdlc'); p.check(np.array_equal(e.tap('menu'), f), 'MENU: the page is not as before')
    v.menu(e.tap('set'), 0, 1, 'open again'); n = move(0, 1, 'u'); f = e.tap('set'); v.items = [q.EV, q.WB, q.FILM]; v.page(f, 0, 'taken from the middle: they change places')
    press(e, 'w'); v.menu(e.tap('set'), 1, 1, 'open middle'); n = move(1, 1, 'rddd'); f = e.tap('set'); v.items[1] = O[n]; v.page(f, 1, 'a new one in the middle'); p.check(O[n] == q.LENS, 'not 镜头')
    press(e, 'r'); v.menu(e.tap('set'), 2, O.index(q.FILM), 'open right'); f = e.tap('set'); v.page(f, 2, 'the same one again')
    e.tap('set'); move(2, 9, 'd'); p.close(); v.page(e.tap('menu'), 2, 'closed by the half-press, MENU again'); p.leave()
    f = p.open_panel(); w = W.Walk(b, p, q.ORDER); w.ring, w.at = v.items, 1; w.b.opts[q.LENS] = w.b.opts[q.LENS] or ['']; x = b.panel(q.LENS, 0, (v.items[0], ''), (v.items[2], ''), value=' ', opts=[' '] * 42)
    y = np.abs(x - f).max(2) > 12; y[30:214, 80:240] = y[162:214] = False; p.shot('panel', f); p.check(not y.any(), f'the panel does not show them: {int(y.sum())} pixels differ'); return v


def p_use(p, b, a):
    e = p.e; W.chinese(p); v = See(p, b); w = W.Walk(b, p, q.ORDER); w.ring, w.at = FACTORY, 1; w.val = {}
    f = p.open_panel(); w.check(f, 'middle'); first = f; w.check(w.left(), 'left'); w.check(w.left(), 'left-left'); f = w.left(); w.check(f, 'round'); p.check(np.array_equal(f, first), 'three times left: not round'); f = w.right(); w.check(f, 'right')
    f = e.wheel(1); w.cur[w.ring[w.at]] = 1; w.check(f, 'value'); e.wheel(-1); w.cur[w.ring[w.at]] = 0; e.up('key_x'); p.wait_dark('released')
    f = p.open_panel(); p.check(np.array_equal(f, first), 'opened again: not the middle one'); e.up('key_x'); p.wait_dark('released')
    i = e.tap('info'); p.shot('info', i); f = p.open_panel(); p.check(np.array_equal(p.shot('on-info', f), first), 'on INFO: not the middle one'); e.tap('left'); e.up('key_x'); e.sleep(4000); p.check(np.array_equal(p.shot('info-again', e.settle()), i), 'INFO is not back')
    f = p.open_panel(); p.check(np.array_equal(f, first), 'on INFO again: not the middle one'); e.up('key_x'); v.n = w.n; return v


def add_record(f, tag, word):
    """one more record in a settings store written by ckeeptest.Settings.store"""
    x = open(f, 'rb').read(); n, ver, cnt = struct.unpack_from('<III', x, 4); r = x[16:n] + struct.pack('<HHI', tag, 4, word); n = 16 + len(r); h = struct.pack('<III', n, ver, cnt + 1) + r
    y = struct.pack('<I', K.crc((h + bytes(4))[:n])) + h + bytes(4); open(f, 'wb').write(y.ljust(len(x), b'\0'))


def keep(a, b, upd, name, stored, want, first):
    """stored word, the word the camera has then, the function in the middle"""
    img = built_image(b.m); st = K.Settings(img); bad = []
    with tempfile.TemporaryDirectory(prefix='m9p3-') as t:
        c = F.Cam(st, upd, t, {}); stored is None or add_record(c.nv, q.TAG, stored); QK = 0x98d68
        with Emu(None, t, cover=a.cover and f'{a.cover}.{name}') as e:
            p = Part(e, name, a.out); e.on(); p.ready(); g = c.peek(e, [QK])[QK]; c.ok(g == want, f'{name}: {g:#x}, expected {want:#x}')
            if want >> 16 & 1: x = e.frame(); e.down('key_x'); e.sleep(1000); c.ok(np.array_equal(e.frame(), x), f'{name}: the panel stays off'); e.up('key_x')
            else: f = p.shot('panel', p.open_panel()); e.up('key_x'); p.wait_dark('released')
            p.three = [want >> 4 * k & 15 for k in range(3)]; p.shot('page', p.places(q.PROFILE, q.ISO, q.ORDER[want & 15])); p.leave(); new = (want & ~0xfff) | sum(q.ORDER.index(k) << 4 * i for i, k in enumerate((q.PROFILE, q.ISO, q.ORDER[want & 15])))
            g = c.peek(e, [QK])[QK]; c.ok(g == new, f'{name}, changed: {g:#x}, expected {new:#x}'); e.off(); e.on(); p.ready(); g = c.peek(e, [QK])[QK]; c.ok(g == new, f'{name}, off and on: {g:#x}, expected {new:#x}')
        return c.bad + p.bad + [f'simulator log: {x}' for x in e.crashed()]


_M, _O = q.MAGIC << 24, T.FLAG | 10 | 3 << 4 | 11 << 8        # new: 镜头, ISO, 个人设定
STORED = {'none': (None, T.DEF, q.EV), 'old': (_M | 1 << 16 | 3 << 17 | 2 << 20 | 0x3ff, T.DEF | 1 << 16 | 3 << 17 | 2 << 20, None), 'new': (_M | _O, _O, q.ISO)}
PARTS = dict(page=p_page, menu=p_menu, use=p_use, **STORED)


def run(a, name):
    b = W.Build(a.mod); n = int(''.join(x for x in os.path.basename(a.mod) if x.isdigit())); upd = os.path.join(ROOT, 'build', f'm9-plus-menu{n}', 'M9-1_216.UPD'); t = time.time(); a.out = os.path.join(ROOT, 'work', 'tests', 'panel3', str(n)); os.makedirs(a.out, exist_ok=True)
    if not b.three: print(f'{name}: 1 BAD: this build has no three places'); return 1
    img = built_image(b.m); i = T.c1.note_addr(b.m, 129, 'pg_ct')[0] - T.BASE; b.corners = img[i:i + 32]
    if name in STORED: bad, k = keep(a, b, upd, name, *STORED[name]), 1
    else:
        with tempfile.TemporaryDirectory(prefix='m9p3-') as t0:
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
