#!/usr/bin/env python3
"""Step 142 (tools/mailbox142.py): 个人设定 changed faster than the camera follows. Build 141 fails panel, info and power.

  panel   DELETE panel: bursts of steps at three speeds: no message block is lost, the mailbox of the camera thread never gets near full; afterwards the
          controller has every value of the profile that is shown
  info    the same on a card of the INFO page
  power   in the middle of fast steps, 240 of them before, the camera still switches off, on again, and opens its pages
  switch  C 档 with 个人设定2, the switch moved S - C again and again during such bursts: right settings at both, no block lost
  full    a build made for this test only, without the limit: the mailbox does get full, and still no block is lost

    python3 tools/mailbox142test.py mods/m9-plus/mod-menu142.json [--only PART] [--cover FILE]        screenshots: work/tests/mailbox/"""
import argparse, json, os, re, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); os.environ['M9_MCU_LOG'] = '1'
import numpy as np

import ckeeptest as K
import modpath
import panelpick132 as T
import quick100 as q
import safe115test as F
import swproftest as W
from emudrive import Emu, TestFail
from pixopts import ROOT, built_image
from uitest import Part

POOL, CAMERA, UI, MAX = 0x2aa8e4, 0xe2fd4, 0xe2f6c, 48


class See:
    def __init__(self, e, st):
        self.e, self.bad, self.n = e, [], 0; self.pool = st.at(POOL); self.box = [x + 0xb4 for x in e.peek(st.at(CAMERA), st.at(UI))]; self.act = st.at(0xe2fc8)
        self.free0 = self.free(); self.peak = 0; self.par = {}

    def ok(self, good, what): self.n += 1; good or self.bad.append(what)
    def free(self): a, b = self.e.peek(self.pool + 0x800, self.pool + 0x804); return b - a & 511
    def waiting(self): r = self.e.peek(*[x + o for x in self.box for o in (0x100, 0x104)]); n = r[1] - r[0] & 63; self.peak = max(self.peak, n); return n
    def slot(self): return self.e.peek(self.e.peek(self.act)[0] + 0x488)[0]
    def idle(self): self.e.sleep(2500); return self.free()
    def sent(self): return dict(re.findall(r'mcu command 23 ([0-9a-f]{2}) ([0-9a-f]{2} [0-9a-f]{2})', self.e.log()))      # what the controller has now

    def step(self, d): self.e.ctl(op='wheel', steps=d)

    def lost(self, what):
        for _ in range(5):                                                                                # a full mailbox takes some seconds
            n = self.idle()
            if n >= self.free0 - 2: break
        self.ok(n >= self.free0 - 2, f'{what}: {self.free0 - n} message blocks lost')      # one or two are under way: the timers

    def learn(self):
        """slowly through the four profiles: what the controller gets for each; ends on the first one"""
        for d in (1,) * 4 + (-1,) * 3: self.step(d); self.e.sleep(1200); self.par[self.slot()] = self.sent()
        self.ok(sorted(self.par) == [2, 3, 4, 5] and len({json.dumps(v) for v in self.par.values()}) == 4, f'slow steps: profiles {sorted(self.par)}, {len({json.dumps(v) for v in self.par.values()})} different')

    def burst(self, n, gap, look=True):
        for i in range(n):
            self.step(1 if i // 3 % 2 == 0 else -1); self.e.sleep(gap)
            if look and i % 3 == 2: self.waiting()

    def fast(self, what, limit=True):
        for gap in (10, 40, 120):
            self.burst(30, gap); self.lost(f'{what}, {gap} ms'); s = self.slot(); self.ok(not limit or self.sent() == self.par.get(s), f'{what}, {gap} ms: the controller has not the settings of profile {s - 1}')
        self.ok(self.peak < MAX if limit else self.peak > 55, f'{what}: {self.peak} messages waiting')


def camera(a, st, upd, t, name):
    st.quick = q.MAGIC << 24 | T.FLAG | T.NEW_BIT | 1 << q.ORDER.index(q.PROFILE) | (3 << 17 if name in ('switch', 'late') else 0)      # the panel with 个人设定 only; C 档 = 个人设定2
    c = F.Cam(st, upd, t, {}); b = open(c.nv, 'rb').read(); old, new = bytes.fromhex('070605c5'), bytes((13, 1, 5, 0xc5)); assert b.count(old) == 1
    if name == 'info': n = int.from_bytes(b[4:8], 'little'); b = b.replace(old, new); open(c.nv, 'wb').write(K.crc((b[4:n + 4] + bytes(4))[:n]).to_bytes(4, 'little') + b[4:])      # 个人设定 on the first card
    return c


def settings(mod, a):
    st = W.Settings(built_image(json.load(open(mod)))); st.P = {k: dict(st.A) for k in (2, 3, 4, 5)}
    for k, off, ev, iso in ((2, 600, 1, 1), (3, 120, 2, 4), (4, 120, 1, 2), (5, 600, 2, 3)): st.P[k].update({0x58: off, 0xc: ev, 0x50: iso})
    k = next(i for i in range(K.N) if i in K.OFF and i == 33); o = K.OFF[k]
    for i in st.P: st.P[i][o] = 3 * i                                                                     # exposure compensation, a value of its own in each
    return st


def turn(a, c, st, name):
    with Emu(None, c.d, cover=a.cover and f'{a.cover}.{name}') as e:
        p = Part(e, name, a.out); e.on(); p.ready(); s = See(e, st)
        if name == 'info': f = e.tap('info'); e.tap('left'); p.shot('info', f)                               # the first card
        else: p.shot('panel', p.open_panel())
        if name in ('panel', 'info'): s.learn(); s.fast(name)
        elif name == 'full':
            s.fast('no limit', False)
            for _ in range(3): s.burst(40, 5, False); s.waiting(); s.lost('no limit, 40 steps at once')      # fast enough to fill the mailbox every time
        elif name == 'power':
            for _ in range(10): s.burst(24, 20, False); e.sleep(1000)
            free = s.free(); s.burst(24, 20, False)                                                                       # and off in the middle of it
            try: e.off(40)
            except TestFail: raise TestFail(f'does not switch off, screen on: {bool(e.frame().any())}, free message blocks {free}')
            s.ok(free > 400, f'only {free} message blocks left before the last steps')                    # one in three times build 141 does not switch off then
            e.up('key_x'); s.ok(e.state()['power'] == 'off', 'does not switch off'); e.on(); p.ready(); s.ok(e.tap('menu').any(), 'no MENU after it'); p.close()
        else:
            for k in range(6): s.burst(12, 5, False); e.switch('CS'[k % 2]); s.burst(30, 20, False); s.waiting()
            s.lost('switch'); e.up('key_x'); p.wait_dark('released'); e.switch('C'); e.half(); e.sleep(1500); s.ok(s.slot() == 3, f'at C: slot {s.slot()}, expected 3'); e.switch('S'); e.half(); e.sleep(1500)
            h = s.slot(); e.switch('C'); e.half(); e.sleep(800); e.switch('S'); e.half(); e.sleep(800); s.ok(s.slot() == h, 'S is not kept'); s.lost('switch, end'); s.ok(s.peak < MAX, f'switch: {s.peak} messages waiting')
        p.shot('end', e.frame()); return s.bad + p.bad + [f'simulator log: {x}' for x in e.crashed()], s


# builds with another limit, only to reach what hardly ever happens: (WAIT, piece, branch in it): full = no limit, the mailbox overflows; late = always busy, C has to ask again
LIMIT = {'full': (99, 'mq_post', 0x50), 'late': (2, 'mq_cs', 0x1c)}


def run(a, name):
    t0 = time.time(); a.out = os.path.join(ROOT, 'work', 'tests', 'mailbox', re.search(r'menu(\d+)', a.mod)[1]); os.makedirs(a.out, exist_ok=True); s = None
    with tempfile.TemporaryDirectory(prefix='m9mb-') as t:
        try:
            mod, upd = a.mod, modpath.upd(a.mod)
            if name in LIMIT:
                import mailbox142 as M
                M.WAIT = LIMIT[name][0]; mod, upd = os.path.join(t, 'mod-menu142.json'), os.path.join(t, 'M9-1_216.UPD'); M.build(os.path.join(ROOT, 'mods/m9-plus/mod-menu141.json'), mod)
                m = json.load(open(mod)); m['base'] = os.path.join(ROOT, 'firmware/stock/m9-1_216.upd'); m['replace'] = {k: os.path.join(ROOT, 'mods/m9-plus', v) for k, v in m['replace'].items()}; json.dump(m, open(mod, 'w'))
                subprocess.run([sys.executable, os.path.join(ROOT, 'tools/m9fw.py'), 'build', mod, '-o', upd], check=True, stdout=subprocess.DEVNULL); a.cover = os.path.join(t, 'cover')
            st = settings(mod, a); d = os.path.join(t, 'cam'); os.makedirs(d); bad, s = turn(a, camera(a, st, upd, d, name), st, name)
            if name in LIMIT:                                                                              # the rare branch must have run
                x = next(int(q['addr'], 16) for q in m['patches'] if '第 142 步：' + LIMIT[name][1] in q['note']) + LIMIT[name][2]; b = open(f'{a.cover}.{name}', 'rb').read(); s.ok(b[x >> 4] >> (x >> 1 & 7) & 1, f'{LIMIT[name][1]}: the branch at {x:#x} did not run')
        except (TestFail, RuntimeError) as x: bad = [str(x)]
    print(f'{name}: {time.time() - t0:.0f} s, most waiting {s.peak if s else "-"}, ' + (f'{s.n} checks OK' if not bad else f'{len(bad)} BAD: ' + '; '.join(bad[:8]))); return len(bad)


PARTS = ('panel', 'info', 'power', 'switch', 'late', 'full')


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a, a.only) else 0)
    ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in PARTS]; bad = sum(p.wait() != 0 for p in ps); print('all OK' if not bad else f'{bad} parts BAD'); sys.exit(bad)


if __name__ == '__main__':
    main()
