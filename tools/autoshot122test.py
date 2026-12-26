#!/usr/bin/env python3
"""检测坏点 takes its three pictures by itself (step 122). Fails on build 121.

    python3 tools/autoshot122test.py MOD.json [--only good|hints|refuse|cancel|busy|moved|used|on] [--cover F]

  good    lens cap on, dial at 1/30, format JPG, automatic review 1 s: three DNGs (no JPG) with ISO 400, the table of the
          bright dots, the result stays on the screen
  hints   dial at A, B, 1/60 and 1/8, main switch at C and at the self-timer, 包围曝光 on: no picture, the guide says what is wrong; put right,
          the same button starts
  refuse  the controller refuses the release (battery): the result box says so; the camera is as before
  cancel  取消: no picture;  a camera without a card: the result box says so
  busy    the release pressed and MENU, PLAY, DELETE while it runs: it ends properly all the same
  moved   the dial turned after the first picture: it stops there and says why; the settings are as before and the next picture
          is a JPG with the ISO that is set
  used    (step 123) a card that is not empty: a folder of another camera, a folder with another Leica suffix, a file in the camera's own
          folder whose number belongs to another folder, all with higher numbers than ours: the three new pictures are used all the
          same (used1, used2, used3: one of them each). Failed on build 122: it looked in the folder with the highest number
  on      (step 125) 坏点屏蔽 on with a table that has 20 of the 33 dots: the three pictures are not repaired, so the new table has all of them,
          and none of the dots that are at most 124 brighter than their neighbours; the next picture is repaired. Failed on build 124: 13 of the 33
Everything in Simplified Chinese. The pictures come from a scene file (emu/m9cap.c): a public M9 DNG whose raw data are replaced by a dark frame with bright dots."""
import argparse, json, os, subprocess, sys, tempfile, time

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'emu')]
import numpy as np

import autoshot122 as A
import capture
import ckeeptest as K
import live
import m9tiff
from captest import Cam as Shooter, card_files
from emudrive import TestFail
from pixopts import ROOT, built_image
from pixdetect import DNG_TO_SENSOR as OFF
from safe115test import HOT, NEW, PIX_ON, card, scene, table, two_buttons
from uitest import Part

DIAL = [d[0] for d in live.DIAL]


class Shot(Shooter):
    def dial(self, name): self.ctl(op='dial', pos=DIAL.index(name)); self.sleep(300)


class Case(K.Cam):
    def __init__(self, st, upd, d, G): self.st, self.upd, self.d, self.bad, self.cover, self.n, self.G = st, upd, d, [], None, 0, G

    def ok(self, good, what):
        self.n += 1
        if not good: self.bad.append(what); print('  BAD', what, flush=True)

    def files(self): return {k.split('/')[-1]: v for k, v in card_files(os.path.join(self.d, 'sd.img')).items() if 'DCIM' in k or k.endswith('PIXMAP.BIN')}

    def profile(self, e): o, a = self.active(e); return list(self.peek(e, [o + a * 0xac + 4 * i for i in range(43)]).values())

    def state(self, e): return self.peek(e, [self.G['au_data']])[self.G['au_data']]




def fired(e, n=0): return e.log()[n:].count('mcu command 12')


def chinese(e): e.tap('menu'); e.wheel(e.end(-9)); e.tap('set'); e.wheel(-2); e.tap('set', quiet=900); e.wheel(-e.end(-9)); e.tap('menu'); e.half()      # the owner's language; the menu is back at its first row


def guide(e, p, what):
    p.main_row(-2); e.tap('set'); e.wheel(1); return p.shot(what, e.tap('set', quiet=900)).copy()


def until(e, what, test, limit=100):                                                 # seconds of a computer with nothing else to do; twice the time on a busy one
    t = time.time(); limit *= 2
    while not test():
        if e.crashed(): raise TestFail(f'{what}: crash {e.crashed()}')
        if time.time() - t > limit: raise TestFail(f'{what}: not after {limit} s')
        time.sleep(.2)


def ends(c, e, p, what, limit=100):
    """wait for the result box; it must still be there 7 s later"""
    until(e, what + ': state', lambda: c.state(e) == 0, limit); until(e, what + ': result', lambda: two_buttons(e.frame()) and two_buttons(e.settle(quiet=600)), limit); f = p.shot(what, e.settle(quiet=600)).copy(); e.sleep(7000); x = np.array_equal(f, e.frame()); c.ok(x, what + ': the result stays on the screen')
    if not x: p.shot(what + '-7 s later', e.frame())
    return f


def good(c, e, p):
    guide(e, p, 'guide'); e.tap('set', change=4000, quiet=300); n = []
    for k in (1, 2, 3):
        f = [None]
        def box(): f[0] = e.frame().copy(); return (f[0][60:180].max(2) > 150).sum() > 300                # letters
        until(e, f'picture {k}', lambda: c.state(e) == k and box() and c.state(e) == k, 60); n.append(p.shot(f'picture {k}', f[0])[50:190])
    c.ok(not any(np.array_equal(n[i], n[j]) for i, j in ((0, 1), (0, 2), (1, 2))), 'the three boxes 第 k 张 are the same'); ends(c, e, p, 'result', 500)                    # the simulator needs minutes for the detection
    c.ok(fired(e) == 3, f'{fired(e)} releases, not 3'); f = c.files(); c.ok(sorted(k for k in f if k != 'PIXMAP.BIN') == [f'L100000{k}.DNG' for k in (1, 2, 3)], f'files {sorted(f)}'); c.ok(f.get('PIXMAP.BIN') == NEW, 'the table of the bright dots')
    for k, b in f.items():
        if k.endswith('DNG'): x = dict(m9tiff.ifds(b)[0])['EXIF'].get(0x8827); x = x[0] if isinstance(x, (list, tuple)) else x; c.ok(x == 400, f'{k}: ISO {x}, not 400')


def hints(c, e, p):
    seen = []
    def wrong(what):
        f = e.tap('set', change=4000, quiet=900); p.shot(what, f); c.ok(fired(e) == 0 and c.state(e) == 0, f'{what}: it starts'); c.ok(two_buttons(f), what + ': no box'); seen.append(f[50:190].copy()); return f
    e.dial('A'); g = guide(e, p, 'guide'); first = g[50:190].copy()
    for d in ('A', 'B', '1/60', '1/8'): e.dial(d); wrong('dial ' + d.replace('/', '-'))
    c.ok(all(np.array_equal(seen[0], x) for x in seen) and not np.array_equal(seen[0], first), 'the four wrong dials show the same hint, and not the guide'); e.dial('1/30')
    for w in 'CT': e.switch(w); e.sleep(1200); wrong('switch ' + w)
    c.ok(np.array_equal(seen[-1], seen[-2]) and not np.array_equal(seen[-1], seen[0]), 'C and self-timer: the hint of the switch'); e.switch('S'); e.sleep(1200)
    o, a = c.active(e); x = o + a * 0xac + A.BRACKET; e.tap('left'); e.tap('set', quiet=700); c.ok(fired(e) == 0, 'cancel'); e.tap('menu')
    e.tap('set'); e.wheel(4); e.tap('set'); e.wheel(1); e.tap('set', quiet=700); c.ok(c.peek(e, [x])[x] == 1, 'bracketing is on'); e.half(); guide(e, p, 'guide2'); wrong('bracketing'); c.ok(not any(np.array_equal(seen[-1], y) for y in seen[:-1]), 'bracketing: its own hint')
    e.tap('left'); e.tap('set', quiet=700); e.half(); e.tap('set'); e.tap('set'); e.wheel(-1); e.tap('set', quiet=700); e.half(); c.ok(c.peek(e, [x])[x] == 0, 'bracketing is off'); guide(e, p, 'guide3'); e.tap('set', change=4000, quiet=300); until(e, 'after the hints', lambda: fired(e) == 1, 40)


def refuse(c, e, p):
    before = c.profile(e); e.ctl(op='norelease', on=1); guide(e, p, 'guide'); e.tap('set', change=4000, quiet=300); ends(c, e, p, 'refused', 60); c.ok(fired(e) == 1 and not [k for k in c.files() if 'L1' in k], 'one request, no picture'); c.ok(c.profile(e) == before, 'the settings')
    e.ctl(op='norelease', on=0); e.tap('right'); p.shot('retry', e.tap('set', change=4000, quiet=900)); e.tap('set', change=4000, quiet=300); until(e, '再试', lambda: fired(e) == 2, 40)


def cancel(c, e, p):
    guide(e, p, 'guide'); e.tap('left'); e.tap('set', quiet=900); e.sleep(4000); c.ok(fired(e) == 0 and c.state(e) == 0, '取消 takes a picture'); e.half(); e.sleep(500)
    e.ctl(op='card', **{'in': 0}); e.sleep(1500); guide(e, p, 'guide without a card'); e.tap('set', change=4000, quiet=300); ends(c, e, p, 'no card', 60)


def busy(c, e, p):
    guide(e, p, 'guide'); e.tap('set', change=4000, quiet=100); until(e, 'first', lambda: fired(e) == 1, 40); n = 0
    while c.state(e) and n < 60:
        for k in ('menu', 'play', 'delete', 'set', 'left'): e.down(k); e.sleep(60); e.up(k); e.sleep(60)
        e.ctl(op='release', stage='half', down=True); e.sleep(150); e.ctl(op='release', stage='half', down=False); e.sleep(200); n += 1
    c.ok(fired(e) == 3 and c.state(e) == 0, f'{fired(e)} releases, state {c.state(e)}'); e.half(); e.sleep(1000); f = e.tap('menu', change=60000, quiet=900); p.shot('menu afterwards', f); c.ok(f.max() > 200, 'MENU works afterwards')


def moved(c, e, p):
    before = c.profile(e); guide(e, p, 'guide'); e.tap('set', change=4000, quiet=100); until(e, 'first', lambda: fired(e) == 1, 40); e.dial('A'); ends(c, e, p, 'dial turned'); c.ok(fired(e) == 1, f'{fired(e)} releases, not 1')
    e.tap('set', quiet=700); c.ok(c.profile(e) == before, 'the settings are not the same as before'); e.shoot(limit=300); f = c.files(); new = [k for k in f if '0002' in k]; c.ok(new == ['L1000002.JPG'], f'the next picture: {new}, not a JPG')
    s = next((b for k, b in f.items() if '0002' in k), b''); t = m9tiff.ifds(s)[0] if s[:2] == b'II' else m9tiff.ifds(s[s.index(b'Exif\0\0') + 6:])[0]; x = dict(t)['EXIF'].get(0x8827); x = x[0] if isinstance(x, (list, tuple)) else x; c.ok(x != 400, f'the next picture: ISO {x}')



def used(c, e, p):
    have = set(c.files()); guide(e, p, 'guide'); e.tap('set', change=4000, quiet=300); ends(c, e, p, 'result', 500); f = c.files(); new = sorted(set(f) - have - {'PIXMAP.BIN'})
    c.ok(fired(e) == 3 and len(new) == 3, f'{fired(e)} releases, new files {new}'); c.ok(f.get('PIXMAP.BIN') == NEW, 'the table of the bright dots is not there: ' + ('no table' if 'PIXMAP.BIN' not in f else 'another table'))


EDGE = [(700 + 300 * i, 1003 + 40 * i) for i in range(4)]                     # raw values 29, 30 and 31 are 104, 119 and 134 above the dark neighbours at ISO 400 (black level 106)
WEAK = [(800 + 300 * i, 1300 + 40 * i) for i in range(9)]
SENSOR = lambda pts: table([(x + OFF[0], y + OFF[1]) for x, y in pts])


def on(c, e, p):
    def dots(b, pts):
        f = os.path.join(c.d, 'x.DNG'); open(f, 'wb').write(b); v, blk, *_ = capture.load(f); return [int(v[y, x]) - blk for x, y in pts]
    guide(e, p, 'guide'); e.tap('set', change=4000, quiet=300); ends(c, e, p, 'result', 500); f = c.files(); new = sorted(k for k in f if k.endswith('DNG')); c.ok(fired(e) == 3 and len(new) == 3, f'{fired(e)} releases, files {new}')
    for k in new: d = dots(f[k], HOT); c.ok(min(d) > 3000, f'{k}: {sum(x < 3000 for x in d)} of {len(HOT)} dots are repaired in it')
    t = f.get('PIXMAP.BIN', b''); n = len(t) // 4 - 2; c.ok(t == SENSOR(HOT + EDGE), f'the table has {n} points, not the {len(HOT + EDGE)} bright ones'); k = c.st.at(PIX_ON); c.ok(c.peek(e, [k])[k] == 1, '坏点屏蔽 is off afterwards')
    e.tap('set', quiet=700); e.shoot(limit=300); f = c.files(); new = sorted(k for k in f if k.endswith('DNG'))[3:]; c.ok(new == ['L1000004.DNG'], f'the next picture: {new}')
    for k in new: a, w = dots(f[k], HOT + EDGE), dots(f[k], WEAK); c.ok(max(a) < 60, f'the next picture: {sum(x >= 60 for x in a)} bright points not repaired'); c.ok(min(w) > 90, 'the next picture: a point that is not in the table is changed')


OLD = {'used1': {f'DCIM/999CANON/IMG_000{k}.DNG': b'II*\0' + bytes(5000) for k in (1, 2, 3)},                    # another camera
       'used2': {f'DCIM/998ABCDE/L998000{k}.DNG': b'II*\0' + bytes(5000) for k in (1, 2, 3)},                    # a Leica with a folder name of its own
       'used3': {'DCIM/100LEICA/L1000004.JPG': b'\xff\xd8\xff\xd9' + bytes(5000), **{f'DCIM/100LEICA/L101000{k}.DNG': b'II*\0' + bytes(5000) for k in (1, 2, 3)}}}          # copied back into another folder
OLD['used'] = {k: v for f in ('used1', 'used2', 'used3') for k, v in OLD[f].items()}
OLD['on'] = {'PIXMAP.BIN': SENSOR(HOT[:20])}
CASES = dict(good=good, hints=hints, refuse=refuse, cancel=cancel, busy=busy, moved=moved, used=used, on=on)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=[*CASES, *OLD]); ap.add_argument('--cover'); a = ap.parse_args()
    if not a.only:
        P = [subprocess.Popen([sys.executable, __file__, a.mod, '--only', k] + (['--cover', a.cover] if a.cover else []), stdout=subprocess.PIPE, text=True) for k in CASES]
        for q in P: print(q.communicate()[0], end='')
        n = sum(q.returncode != 0 for q in P); print('autoshot122test:', f'{n} BAD' if n else 'OK'); sys.exit(n)
    m = json.load(open(a.mod)); G = {}
    for q in m['patches']:
        if '第 122 步：au_data' in q.get('note', ''): G['au_data'] = int(q['addr'], 16)
    if not G: print(f'{a.only}: BAD: no automatic pictures in this build'); sys.exit(1)
    os.environ['M9_MCU_LOG'] = '1'; st = K.Settings(built_image(m)); t = time.time(); out = os.path.join(ROOT, 'work', 'tests', 'autoshot', os.path.basename(a.mod)[:-5]); os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='m9as-') as d:
        s = os.path.join(d, 'cap.dng'); scene(s, [(*q, 29 + i % 2) for i, q in enumerate(WEAK)] + [(*q, 31) for q in EDGE] if a.only == 'on' else ()); c = Case(st, K.emu_build(a.mod, m, d), os.path.join(d, 'cam'), G); os.makedirs(c.d)
        if a.only in ('good', 'moved'):                                        # JPG only; automatic review 1 s: its end closed our box when it was not left out / permanent
            st.A = dict(st.ok); st.A.update({0x9c: 4, 0x50: 1 if a.only == 'good' else 4}); st.store(os.path.join(c.d, 'nvram.bin'))
        if a.only == 'on': st.A = dict(st.ok); st.A.update({0x9c: 3, 0x50: 1}); st.store(os.path.join(c.d, 'nvram.bin'), 0xa5000012)               # DNG; 坏点屏蔽 on
        if a.only in OLD: card(os.path.join(c.d, 'sd.img'), OLD[a.only])
        try:
            with Shot(c.upd, c.d, s, speed=4, cover=a.cover and f'{a.cover}.{a.only}') as e: e.ready(); e.dial('1/30'); p = Part(e, a.only, out); p.row = 0; chinese(e); CASES[a.only.rstrip('123')](c, e, p)
        except TestFail as x: c.ok(False, str(x))
    print(f'{a.only}: {c.n} checks, {len(c.bad)} bad, {time.time() - t:.0f} s', 'BAD' if c.bad else 'OK'); sys.exit(bool(c.bad))


if __name__ == '__main__': main()
