#!/usr/bin/env python3
"""Test of step 140 (tools/pinfofit140.py): the information page of the playback shows every word, in every language of the camera.

The camera takes one picture (DNG & JPG), then for each language: PLAY, INFO. The simulator reports each time the drawing code breaks a text into a second line
(0x89374); the boxes of this page are one line high, so a break means that words are missing. The pictures of all pages go to work/uitest/<sha>/ (pinfo-*.png).
Build 139 fails in every language.

    python3 tools/pinfofit140test.py mods/m9-plus/mod-menu140.json [--only a|b|c] [--cover FILE]
"""
import argparse
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.update(M9_MCU_LOG='1', M9_MSG_LOG='1')
import captest as C
import ckeeptest as K
import modpath
import swproftest as W
from m9fw import parse_trans
from menu119test import language
from pixopts import ROOT, built_image
from uitest import Part, sha

BREAK, LABEL_DRAW = 0x89374, (0x57490, 0x574c8)                                                  # a text goes on in a new line; called by Leica's label
SCENE = os.path.join(C.SEL, '07_L1004235.DNG')
N_LANG = 1 + len(parse_trans(open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', 'TRANS'), 'rb').read())[1])                          # English is in the program itself
PARTS = 'abc'


def breaks(log):
    """how many texts of labels were broken into a second line"""
    lab = {f'{a:08x}' for a in LABEL_DRAW}; return sum(bool(lab & set(c.split())) for c in re.findall(rf'reached {BREAK:08x} .*\n(?:.*\[R1\].*\n)?.*call chain:(.*)', log))


def part(mod, k, cover):
    m = json.load(open(mod)); st = W.Settings(built_image(m)); st.quick = 0xa7000fff | 1 << 17 | 1 << 20; bad = []
    for s in (st.A, st.P[3]): s[0x9c] = 6; s[0xa0] = 4                                   # DNG & JPG fine, 1 MP (a large one takes minutes to show)
    os.environ['M9_TRACE_PCS'] = f'{BREAK:x}'; out = os.path.join(ROOT, 'work', 'uitest', sha(modpath.upd(mod))); os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='m9pi-') as d:
        cam = os.path.join(d, 'cam'); os.makedirs(cam); st.store(os.path.join(cam, 'nvram.bin'))
        with C.Cam(K.emu_build(mod, m, d), cam, SCENE, speed=4, cover=cover and f'{cover}.{k}') as e:
            p = Part(e, f'pinfo-{k}', out); p.row = 0; e.ready(); e.shoot(); e.sleep(1500); e.half(); at = 0
            for n in range(PARTS.index(k), N_LANG, len(PARTS)):
                if n != at: language(p, n - at if n - at <= N_LANG // 2 else n - at - N_LANG); at = n
                e.half(); e.tap('key_v', 6000, 1500); e.settle(quiet=1500); s = len(e.log()); f = e.tap('info', 6000, 1500); e.sleep(800); f = p.shot(f'{n:02d}', e.settle()); b = breaks(e.log()[s:])
                ok = b == 0 and f[60:, :150].any(); print(f'  {"ok   " if ok else "WRONG"} language {n}: {b} texts broken', flush=True)
                if not ok: bad.append(n)
                e.half()
            if e.crashed(): bad.append('crash'); print('  WRONG', e.crashed())
    return bad


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args(); t = time.time()
    if a.only:
        try: bad = part(a.mod, a.only, a.cover)
        except Exception as x: bad = [f'{type(x).__name__}: {x}']; print('  WRONG', bad[0])
        print(f'{a.only}: ' + (f'{len(bad)} WRONG' if bad else 'OK') + f' ({time.time() - t:.0f} s)'); sys.exit(bool(bad))
    run = lambda k: subprocess.run([sys.executable, __file__, a.mod, '--only', k] + (['--cover', a.cover] if a.cover else []), stdout=subprocess.PIPE, text=True)
    with ThreadPoolExecutor(3) as x: P = list(x.map(run, PARTS))
    for p in P: print(p.stdout, end='')
    n = sum(p.returncode != 0 for p in P); print('pinfofit140test:', f'{n} BAD' if n else 'OK'); sys.exit(n)


if __name__ == '__main__': main()
