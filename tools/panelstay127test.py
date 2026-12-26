#!/usr/bin/env python3
"""Step 127: after the key is let go the DELETE panel stays as long as the ISO page, measured in the emulator (simulated ms).

Each part (its own emulator, all at the same time) first measures the ISO page: hold ISO, let go -> ms until the screen is dark.
  open    dark: hold DELETE on the dark screen, let go -> as long;  info: the same on the INFO page -> back on that page
  count   adjust: turn the wheel after letting go -> a new count from there;  again: press DELETE again -> stays while held, then a new count
  half    half-press after letting go -> dark at once, not after 2 s
Build 126 (1 s) fails open and count.

    python3 tools/panelstay127test.py mods/m9-plus/mod-menu127.json [--only PART] [--cover FILE]
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import modpath
from emudrive import ROOT, Emu, TestFail
from uitest import Part, sha

TOL = 350                                                   # ms: the pages differ in how long they take to close and draw


def until(e, want, ms=6000):
    """simulated ms until want(picture)"""
    t0 = e.ms(); wall = time.time()
    while not want(e.frame()):
        if e.ms() - t0 > ms or time.time() - wall > 120: raise TestFail(f'nothing happens for {ms} ms')
        time.sleep(0.004)
    return e.ms() - t0


def dark(f): return not f.any()


def hold(p, k, what):
    e = p.e; b = e.frame(); e.down(k); f = e.settle(b); p.shot(what, f); p.check(not np.array_equal(b, f), f'{what}: no page'); return f


def close(p, k, want=dark):
    """let the key go -> ms until want(picture)"""
    p.e.up(k); return until(p.e, want)


def p_open(p, r):
    e = p.e; hold(p, 'key_x', 'dark'); r['dark'] = close(p, 'key_x'); e.sleep(500)
    i = e.tap('info'); p.shot('info', i); hold(p, 'key_x', 'over-info'); r['info'] = close(p, 'key_x', lambda g: np.array_equal(g, i)); p.close()


def p_count(p, r):
    e = p.e; f = hold(p, 'key_x', 'adjust'); e.up('key_x'); e.sleep(600); e.ctl(op='wheel', steps=1); t = e.ms()
    until(e, lambda g: not np.array_equal(f, g)); p.check(not dark(e.frame()), 'adjust: the panel closed on turning the wheel'); until(e, dark); r['adjust'] = e.ms() - t; e.sleep(500)
    hold(p, 'key_x', 'again'); e.up('key_x'); e.sleep(600); e.down('key_x'); e.sleep(3000)
    p.check(not dark(e.frame()), 'again: closed while held'); r['again'] = close(p, 'key_x')


def p_half(p, r):
    e = p.e; hold(p, 'key_x', 'half'); e.up('key_x'); e.ctl(op='release', stage='half', down=True); h = until(e, dark); e.ctl(op='release', stage='half', down=False)
    e.sleep(2500); p.check(h < 1000, f'half-press: dark only after {h} ms'); p.check(dark(e.frame()), 'half-press: something appears later'); p.note.append(f'half-press {h} ms')


PARTS = dict(open=p_open, count=p_count, half=p_half)


def run(a, name):
    upd = modpath.upd(a.mod); t = time.time(); r = {}
    out = os.path.join(ROOT, 'work', 'paneltest', sha(upd)); os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='m9ps-') as d:
        with Emu(upd, d, cover=a.cover and f'{a.cover}.stay{name}') as e:
            p = Part(e, 'stay-' + name, out)
            try:
                e.on(); p.first_light(); e.up('key_x'); e.sleep(2500); p.close()
                hold(p, 'key_t', 'iso'); r['ISO'] = close(p, 'key_t'); e.sleep(500); PARTS[name](p, r)
            except TestFail as x: p.bad.append(str(x))
            p.check(e.state()['power'] == 'on', 'camera is no longer on')
        p.bad += ['simulator log: ' + c for c in e.crashed()]
    p.check(1700 < r.get('ISO', 0) < 2700, f"ISO page: {r.get('ISO')} ms, 2000 expected")
    p.bad += [f"{k}: {v} ms, ISO {r['ISO']} ms" for k, v in r.items() if abs(v - r['ISO']) > TOL]
    print(f'{name}: ' + ', '.join([f'{k} {v} ms' for k, v in r.items()] + p.note) + f'; {time.time() - t:.0f} s, ' + ('OK' if not p.bad else f'{len(p.bad)} BAD: ' + '; '.join(p.bad))); return len(p.bad)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a, a.only) else 0)
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in PARTS]
    sys.exit(int(any([p.wait() for p in ps])))


if __name__ == '__main__':
    main()
