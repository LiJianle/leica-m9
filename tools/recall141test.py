#!/usr/bin/env python3
"""Step 141 (tools/recall141.py): the DELETE panel opens with the function it was left on. Build 140 fails every part except back.

  again    five functions: left on each of them, closed, opened again: the same picture, on the dark screen and on INFO; the wrap to the last one; a changed value
           there is still shown
  power    switched off and on by hand; switched off by the camera itself after two minutes, woken by the release; at C and at the self-timer position
  choose   other functions chosen on the page: the panel stays on its function while that is in; taken out: the first one
  stored   settings of builds 132 - 140 (no position), a position, one beyond the last function, none chosen; the word in the camera has no position bits
  back     build 140 reads the settings of this build: the same functions, the first one

    python3 tools/recall141test.py mods/m9-plus/mod-menu141.json [--only PART] [--cover FILE]        screenshots: work/tests/recall/"""
import argparse, json, os, re, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import numpy as np

import modpath
import ckeeptest as K
import panelpick132 as T
import quick100 as q
import safe115test as F
from emudrive import Emu, TestFail
from panel3test import add_record
from pixopts import ROOT, built_image
from uitest import Part

FIVE = [q.EV, q.DR, q.ISO, q.DATE, q.PROFILE]               # in the order of the page
WORD = q.MAGIC << 24 | T.FLAG | T.NEW_BIT


class See:
    def __init__(self, p): self.p, self.e, self.n, self.pic = p, p.e, 0, {}

    def close(self): self.e.up('key_x'); self.p.wait_dark(f'closed {self.n}')

    def is_(self, f, want, what):
        self.n += 1; self.p.shot(what.replace(' ', '-').replace(',', ''), f); hit = [k for k, g in self.pic.items() if np.array_equal(f, g)]
        self.p.check(hit == [want], f'{what}: shows function {hit}, expected {want}')

    def learn(self, n):
        """the picture of each of the n functions, from the first one to the right; ends on the first one, panel open"""
        f = self.p.open_panel()
        for i in range(n): self.pic[i] = f; f = self.e.tap('right')
        self.p.check(np.array_equal(f, self.pic[0]) and len({g.tobytes() for g in self.pic.values()}) == n, 'not a round of different functions')

    def go(self, keys, want, what):
        for k in keys: f = self.e.tap({'l': 'left', 'r': 'right'}[k])
        self.is_(f, want, what)

    def again(self, want, what): self.is_(self.p.open_panel(first=False), want, what)


def start(e, name, out):
    p = Part(e, name, out); e.on(); p.ready(); return p, See(p)


def p_again(a, e):
    p, s = start(e, 'again', a.out); p.places(*FIVE); p.leave(); s.learn(5); s.close(); s.again(0, 'first')
    for i in (1, 2, 3, 4): s.go('r', i, f'right to {i}'); s.close(); s.again(i, f'opened again, {i}')
    s.go('ll', 2, 'left to 2'); s.close(); i0 = e.tap('info'); s.again(2, 'on INFO, 2'); s.go('lll', 4, 'on INFO, left round to 4'); e.up('key_x'); e.sleep(4000); p.check(np.array_equal(e.settle(), i0), 'INFO is not back')
    s.again(4, 'on INFO again, 4'); s.go('l', 3, 'on INFO, 3'); e.up('key_x'); e.sleep(4000); e.settle(); p.close(); s.again(3, 'dark screen after INFO, 3')
    f = e.wheel(1); p.check(not np.array_equal(f, s.pic[3]), 'the value does not change'); s.close(); g = p.open_panel(first=False); p.check(np.array_equal(f, g), 'opened again: not the changed value'); e.wheel(-1); s.close(); s.again(3, 'value back, 3'); s.close(); return p, s


def p_power(a, e):
    p, s = start(e, 'power', a.out); p.places(*FIVE); p.leave(); s.learn(5); s.go('rrr', 3, 'to 3'); s.close(); e.off(); e.on(); p.ready(); s.again(3, 'off and on, 3'); s.go('l', 2, 'to 2'); s.close()
    t = e.ms()
    while e.state()['power'] != 'off':
        if e.ms() - t > 400000: raise TestFail('does not switch itself off')
        time.sleep(.2)
    e.ctl(op='release', stage='half', down=True); t = time.time()
    while e.state()['power'] != 'on' and time.time() - t < 60: time.sleep(.2)
    e.sleep(300); e.ctl(op='release', stage='half', down=False); p.ready(); s.again(2, 'after the automatic power-off, 2'); s.close()
    e.switch('C'); e.half(); s.again(2, 'at C, 2'); s.go('r', 3, 'at C, to 3'); s.close(); e.off(); e.on('C'); p.ready(); s.again(3, 'off and on at C, 3'); s.close(); e.switch('T'); e.half(); s.again(3, 'at the self-timer, 3'); s.go('r', 4, 'there to 4'); s.close()
    e.switch('S'); e.half(); s.again(4, 'S again, 4'); s.close(); return p, s


def p_choose(a, e):                                        # every case begins on the date
    p, s = start(e, 'choose', a.out); p.places(*FIVE); p.leave(); s.learn(5); s.go('rrr', 3, 'to the date'); s.close(); at = lambda: e.peek(e.recall)[0] if e.recall else 0
    for want, pos, what in (([q.EV, q.ISO, q.DATE], 2, 'two before it out'), ([q.EV, q.WB, q.ISO, q.DATE, q.LENS], 3, 'one before, one behind it in'), ([q.DATE], 0, 'only this one'), ([q.EV, q.DATE], 1, 'first one in'), ([q.EV, q.LENS], 0, 'this one out')):
        p.places(*want); p.leave(); f = p.shot(what.replace(' ', '-').replace(',', ''), p.open_panel(first=False)); n = at(); s.n += 1; p.check(n == pos, f'{what}: position {n}, expected {pos}')
        g = f
        for _ in range(pos): g = e.tap('left')                                                   # to the first one and back
        p.check(np.array_equal(f, g) == (pos == 0), f'{what}: the picture'); s.pic = {0: f}
        for _ in range(pos): g = e.tap('right')
        s.is_(g, 0, f'{what}, back'); s.close()
    return p, s


def stored(a, b, upd, cases, name):
    """cases: name -> stored word, position the panel opens with, word in the camera"""
    img = built_image(b); st = K.Settings(img); bad = []; n = 0
    for k, (word, pos, want) in cases.items():
        with tempfile.TemporaryDirectory(prefix='m9rc-') as t:
            c = F.Cam(st, upd, t, {}); add_record(c.nv, q.TAG, word); QK = 0x98d68
            with Emu(None, t, cover=a.cover and f'{a.cover}.{name}-{k}') as e:
                p, s = start(e, f'{name}-{k}', a.out); g = e.peek(QK)[0]; c.ok(g == want, f'{k}: {g:#x}, expected {want:#x}'); f = p.shot('open', p.open_panel(first=False)); x = e.peek(q.PN_POS)[0]; c.ok(x == pos, f'{k}: position {x}, expected {pos}')
                m = bin(want & 0xfff).count('1'); s.pic = {}
                for i in range(m): s.pic[(pos + i) % m] = f; f = e.tap('right')
                c.ok(np.array_equal(f, s.pic[pos]), f'{k}: {m} times right is not round'); s.go('l', (pos - 1) % m, f'{k} left'); s.close(); e.off(); e.on(); p.ready(); s.again((pos - 1) % m if name == 'stored' else 0, f'{k} off and on'); s.close(); n += s.n
            bad += c.bad + p.bad + [f'simulator log: {x}' for x in e.crashed()]
    return bad, n


W5 = WORD | sum(1 << q.ORDER.index(k) for k in FIVE); IN5 = W5 & 0xffffff
STORED = {'none': (W5, 0, IN5), 'third': (W5 | 2 << 13, 2, IN5), 'beyond': (W5 | 7 << 13, 0, IN5), 'empty': (WORD | 2 << 13, 2, T.DEF)}


def run(a, name):
    b = json.load(open(a.mod)); upd = modpath.upd(a.mod); t = time.time(); num = re.search(r'menu(\d+)', a.mod)[1]; a.out = os.path.join(ROOT, 'work', 'tests', 'recall', num); os.makedirs(a.out, exist_ok=True)
    try:
        if name == 'stored': bad, k = stored(a, b, upd, STORED, name)
        elif name == 'back': m = os.path.join(ROOT, 'mods/m9-plus/mod-menu140.json'); a.mod, a.cover = m, None; bad, k = stored(a, json.load(open(m)), modpath.upd(m), {'third': (W5 | 2 << 13, 0, IN5)}, name)
        else:
            with tempfile.TemporaryDirectory(prefix='m9rc-') as d:
                with Emu(upd, d, cover=a.cover and f'{a.cover}.{name}') as e: p, s = globals()['p_' + name](a, e); bad = p.bad + ['simulator log: ' + c for c in e.crashed()]; k = s.n
    except TestFail as x: bad, k = [str(x)], 0
    print(f'{name}: {k} openings, {time.time() - t:.0f} s, ' + ('OK' if not bad else f'{len(bad)} BAD: ' + '; '.join(bad[:8]))); return len(bad)


PARTS = ('again', 'power', 'choose', 'stored', 'back')


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a, a.only) else 0)
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in PARTS]; bad = sum(p.wait() != 0 for p in ps); print('all OK' if not bad else f'{bad} parts BAD'); sys.exit(int(bad > 0))


if __name__ == '__main__':
    main()
