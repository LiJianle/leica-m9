#!/usr/bin/env python3
"""Step 128 (tools/quickgroup128.py): the page 快捷操作. Build 127 fails every part.

  look   DELETE 快调面板 right under INFO 页布局, then one block of four joined rows with lines between them; every row selected leaves the others as
         they were; the lists open and close without a trace; the DELETE page goes back to its row
  tell   choosing for C 档 / 自拍档 (profile, stock, own one while empty) opens no notice; the rows that save still do
  fail   the own profile chosen while empty and the card does not take it: a notice, the row stays as it was; the next time it is saved

    python3 tools/quickgroup128test.py mods/m9-plus/mod-menu128.json [--only look] [--cover FILE]      screenshots: work/tests/quick/"""
import argparse, json, os, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np

import ckeeptest as K
import safe115test as F
import swproftest as W
from emudrive import Emu, TestFail
from pixopts import ROOT, built_image
from uitest import Part


def runs(v):
    """[(first, last)] of the stretches where v is true"""
    d = np.flatnonzero(np.diff(np.r_[0, v.astype(int), 0])); return [(int(a), int(b) - 1) for a, b in zip(d[::2], d[1::2])]


def words(f):
    """the bright letters of a stripe, cut to their size"""
    m = f.min(2) > 120; y, x = np.nonzero(m); return m[y.min():y.max() + 1, x.min():x.max() + 1] if len(y) else m[:0]


def choice(e):
    """SET in an open list, a moment later the picture"""
    e.tap('set', change=300, quiet=50); e.sleep(500); return e.settle(quiet=50)


is_page = lambda f: f[4:28, 220:312].max() > 100                                         # 「MENU 返回」, not there on a notice


def look(p, c, a):
    e = p.e; W.chinese(e, p); N = 2 if e.two else 4; f = [p.shot('row0', p.quick())] + [p.shot(f'row{k}', e.wheel(1)) for k in range(1, N + 2)]; g = f[0]      # N rows in the block
    lit = runs(g[30:, 172].max(1) > 20); lit = [(x + 30, y + 30) for x, y in lit]; p.check(len(lit) == 3, f'cards at {lit}, not two rows and a block')
    if len(lit) == 3:
        (a0, a1), (b0, b1), (c0, c1) = lit; p.check(c1 - c0 > 32 * N - 13 and a1 - a0 == b1 - b0 < 32, f'cards at {lit}'); p.check(c0 - b1 >= 2 * (b0 - a1), 'the gap above the block is not wider than the one between the first two rows')
    lines = [y for y in range(106, 236) if np.ptp(g[y, 16:300].astype(int), axis=0).max() == 0 and g[y, 16].max() > 36]; p.check(len(lines) == 1 if e.two else len(lines) == 3 and g[lines[1], 16].max() > g[lines[0], 16].max() == g[lines[2], 16].max(), f'lines between the rows at {lines}')
    red = [np.flatnonzero(((h[..., 0] > 150) & (h[..., 1] < 80))[30:, :8].any(1)) + 30 for h in f]; at = [(int(r[0]), int(r[-1])) if len(r) else (0, 0) for r in red]; p.check(all(x[1] < y[0] for x, y in zip(at, at[1:])), f'red bars at {at}')
    row = [(32, 66), (66, 100)] + [(108 + 32 * k, 140 + 32 * k) for k in range(N)]; p.check(all(r[0] < x[0] and x[1] < r[1] for r, x in zip(row, at)), f'red bars at {at}, rows {row}')
    for k in range(1, N + 2):
        keep = np.ones(240, bool); keep[slice(*row[0])] = keep[slice(*row[k])] = False; p.check(np.array_equal(f[k][keep], g[keep]), f'row {k} selected: something else changed')
    e.wheel(1); p.check(np.array_equal(e.frame(), g), 'the list does not go round'); q = e.wheel(1); t = p.shot('delete', e.tap('set')); u, v = words(t[4:28, :200]), words(q[70:96, :200]); h, w = np.minimum(u.shape, v.shape)      # the name of the row is the title of its page (another ground: the soft edges differ a little)
    p.check(w > 60 and np.abs(np.subtract(u.shape, v.shape)).max() <= 1 and (u[:h, :w] == v[:h, :w]).mean() > 0.9, f'the second row is not DELETE 快调面板 ({u.shape}, {v.shape}, {(u[:h, :w] == v[:h, :w]).mean():.2f})')
    p.check(np.array_equal(p.shot('back', e.tap('menu')), q), 'DELETE page: not back at its row'); e.tap('right'); e.tap('down') if e.three and not e.pick else None; p.check(np.array_equal(e.tap('left'), q), 'DELETE page, left: not back at its row')
    for k, n in ((1, 'C'), (1 if e.two else 2, 'T')):
        q = e.wheel(k); h = p.shot(f'list-{n}', e.tap('set')); p.check(not np.array_equal(q, h), f'{n}: no list'); keep = slice(*(row[2] if n == 'C' else row[-1 if e.two else 4])); p.check(np.array_equal(h[keep, 12:150], q[keep, 12:150]), f'{n}: the row looks different beside its list')
        e.wheel(-1); p.check(np.array_equal(e.tap('menu'), q), f'{n}: the closed list leaves something')
    p.leave()


def tell(p, c, a):
    e = p.e; e.on(); p.ready(); p.quick(); at = 0
    if e.two:                                                   # step 130: only 使用当前配置 tells, every time
        for n in 'TC':
            f = e.wheel(e.qk(n) - at); at = e.qk(n); now = 0
            for want in (1, 2, 0, 5, 0, 3, 5):
                e.tap('set'); e.wheel(e.step(now, want)); g = p.shot(f'{n}-{want}', choice(e)); p.check(is_page(g) == (want < 5), f'{n}, choice {want}: ' + ('a notice' if want < 5 else 'no notice')); now = want
                if want == 5: e.sleep(4500); g = p.shot(f'{n}-{want}-row', e.settle()); p.check(is_page(g), f'{n}: the notice stays'); p.check(np.array_equal(g[:100], f[:100]), f'{n}: another page')
                else: e.sleep(2500); p.check(np.array_equal(e.frame(), g), f'{n}, choice {want}: something appears later')
                p.check(not np.array_equal(f, g), f'{n}, choice {want}: nothing changed'); f = g
        return p.leave()
    for n, own in (('T', 'saveT'), ('C', 'saveC')):
        f = e.wheel(e.qk(n) - at); at = e.qk(n)
        for d, what in ((1, 'profile 1'), (1, 'profile 2'), (-2, 'stock'), (-1, 'its own one, empty'), (1, 'stock again'), (3, 'profile 3')):
            e.tap('set'); e.wheel(d); g = p.shot(f'{n}-{what.split(",")[0].replace(" ", "")}', choice(e)); p.check(is_page(g), f'{n}, {what}: a notice'); p.check(not np.array_equal(f, g), f'{n}, {what}: nothing changed')
            if not is_page(g): e.tap('menu')
            e.sleep(2500); p.check(np.array_equal(e.frame(), g) or not is_page(g), f'{n}, {what}: something appears later'); f = e.settle()
        h = e.wheel(e.qk(own) - at); at = e.qk(own); g = p.shot(f'{own}-notice', choice(e)); p.check(not is_page(g), f'{own}: no notice'); e.sleep(4500); p.check(is_page(e.settle()), f'{own}: the notice stays'); p.check(np.array_equal(e.frame()[:100], h[:100]), f'{own}: another page')
    p.leave()


def fail(p, c, a):
    if p.e.two:
        e = p.e; e.on(); p.ready(); p.quick(); r = e.wheel(e.qk('T')); f = p.shot('not-saved', e.own(0)); p.check(not is_page(f), 'no notice'); p.check(c.peek(e, [c.left])[c.left] == 0, 'the write did not fail')
        e.sleep(4500); p.check(np.array_equal(p.shot('row', e.settle()), r), 'not saved: the row has changed'); p.check(c.file('CMODE.BIN') in (None, bytes(2 * W.REC), b''), 'something is on the card')
        h = p.shot('saved', e.own(0)); p.check(not is_page(h) and not np.array_equal(f, h), 'saved: no notice, or the one of the failure'); e.sleep(4500); p.check(not np.array_equal(p.shot('row2', e.settle()), r), 'saved: the row says the same as before')
        x = c.file('CMODE.BIN'); p.check(x and x[W.REC:W.REC + 4] == F.profile(c.st)[:4], 'the set is not on the card'); return p.leave()
    e = p.e; e.on(); p.ready(); p.quick(); e.wheel(e.qk('T')); e.tap('set'); e.wheel(-1); f = p.shot('not-saved', choice(e)); p.check(not is_page(f), 'the card did not take it: no notice'); p.check(c.peek(e, [c.left])[c.left] == 0, 'the write did not fail')
    e.sleep(4500); f = p.shot('row', e.settle()); p.check(is_page(f), 'the notice stays'); e.tap('set'); g = p.shot('list', e.wheel(-1)); e.wheel(1); e.tap('menu'); p.check(c.file('CMODE.BIN') in (None, bytes(2 * W.REC), b''), 'something is on the card')
    e.tap('set'); e.wheel(-1); h = p.shot('saved', choice(e)); p.check(is_page(h), 'saved: a notice'); p.check(not np.array_equal(f, h), 'saved: the row says the same as before'); x = c.file('CMODE.BIN'); p.check(x and x[W.REC:W.REC + 4] == F.profile(c.st)[:4], 'the profile is not on the card'); p.leave()


PARTS = dict(look=look, tell=tell, fail=fail)


def run(a):
    m = json.load(open(a.mod)); st = W.Settings(built_image(m)); t = time.time(); out = os.path.join(ROOT, 'work', 'tests', 'quick', os.path.basename(a.mod)[:-5]); os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='m9qg-') as d:
        left = F.failing(m, a.mod, bytes(4), 1, st.at(F.FWRITE)) if a.only == 'fail' else None; c = W.Cam(st, K.emu_build(a.mod, m, d), os.path.join(d, 'cam'), {}); c.left = left
        with Emu(None, c.d, cover=a.cover and f'{a.cover}.{a.only}') as e:
            p = Part(e, a.only, out)
            try: PARTS[a.only](p, c, a)
            except TestFail as x: p.bad.append(str(x))
            p.check(e.state()['power'] == 'on', 'camera is no longer on')
        p.bad += ['simulator log: ' + x for x in e.crashed()]
    print(f'{a.only}: ' + (f'{len(p.bad)} BAD: ' + '; '.join(p.bad) if p.bad else 'OK') + f' ({time.time() - t:.0f} s)'); return len(p.bad)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a) else 0)
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in PARTS]
    sys.exit(int(any([p.wait() for p in ps])))


if __name__ == '__main__': main()
