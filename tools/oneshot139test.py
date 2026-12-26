#!/usr/bin/env python3
"""C 档 with a profile: one press, one picture (step 139). The simulator's controller follows the real one's program for a held release (emu/m9hle.c, "h").

    python3 tools/oneshot139test.py MOD.json [--only hold|stock|s|lost|bracket|soft] [--cover FILE]        build 138 fails "hold", "lost", "quick" and "soft"

  hold     at C with 个人设定2: held through the whole picture -> one picture, the camera says "ready" (13 00) only when the finger is lifted; pressed again -> one more
  quick    at C with 个人设定2: let go before the picture is read out -> "ready" at once, nothing waits
  stock    C 档 = 关闭: held -> Leica's continuous shooting, stops when let go
  s        at S, C 档 = 个人设定2: held -> one picture; from half pressed down again -> the next one, as ever
  lost     as hold, but the message "let go" gets lost: the next touch of the release frees the camera
  soft     as hold, with soft release: the half press takes the picture, held half pressed -> one picture
  bracket  exposure bracketing on: "ready" at once although the release is held (there the controller goes on by itself)"""
import argparse, json, os, re, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__))); os.environ.update(M9_MCU_LOG='1', M9_MSG_LOG='1')
from concurrent.futures import ThreadPoolExecutor

import captest as C
import ckeeptest as K
import swproftest as W
from pixopts import ROOT, built_image

KEYS = 'hold quick stock s lost bracket soft'.split(); SCENE = os.path.join(C.SEL, '07_L1004235.DNG')
OFF, OWN2 = 1, 3                                                        # choices of the row C 档 (step 118): 关闭, 个人设定2 = slot 3


class Finger:
    def __init__(self, e, ok): self.e, self.ok, self.n0 = e, ok, len(e.log())
    def log(self): return self.e.log()[self.n0:]
    def put(self, level, ms=0): self.e.ctl(op='finger', level=level); self.e.sleep(ms)
    def shots(self): return len(re.findall(r'finger: picture \d+', self.log()))
    def ready(self): return len(re.findall(r'mcu command 13 00', self.log()))
    def wait(self, what, f, limit=150):
        t = time.time()
        while not f():
            if self.e.crashed(): return self.ok(False, f'{what}: crash ' + ', '.join(self.e.crashed()))
            if time.time() - t > limit: raise C.TestFail(f'{what}: not within {limit} s, {self.shots()} picture(s) so far')         # nothing after this makes sense
            time.sleep(.1)
        return True
    def read(self, n): return self.wait(f'picture {n} read out', lambda: self.log().count('capture: readout finished') >= n)
    def written(self, n): self.wait(f'picture {n} written', lambda: self.log().count('capture: DNG lines sent') >= n and re.search(r'mcu command 13 0[19]', self.log().split('capture: DNG lines sent')[-1])); self.e.sleep(1500)


def case(k, e, ok):
    f = Finger(e, ok); e.switch('S' if k == 's' else 'C'); f.put(1, 0 if k == 'soft' else 700)
    if k != 'soft': f.put(2, 0)
    if k == 'quick':
        e.sleep(250); f.put(0); f.read(1); e.sleep(600); ok(f.ready() == 1, f'let go early: "ready" after the readout ({f.ready()})'); f.written(1); ok(f.shots() == 1, f'{f.shots()} picture'); return 1
    if k == 'stock':
        f.read(3); n = f.shots(); ok(n >= 3, f'C 档 = 关闭, held: {n} pictures'); f.put(0, 1500); n = f.shots(); f.written(n); e.sleep(2500); ok(f.shots() == n, f'let go: it stops ({n} pictures)'); return n
    if k == 'bracket':
        f.read(1); e.sleep(600); ok(f.ready() >= 1, 'bracketing on, held: "ready" is not kept back'); f.put(0, 1500); n = f.shots(); f.written(n); return n
    f.read(1); e.sleep(2500); n = f.shots(); ok(n == 1, f'held for 2.5 s after the readout: {n} picture(s)')
    if k == 's':
        ok(f.ready() == 1, 'S: "ready" at once, as in the stock camera'); f.put(1, 300); f.put(2, 300); f.read(2); ok(f.shots() == 2, f'from half pressed down again: {f.shots()} pictures'); f.put(0, 800); f.written(2); return 2
    ok(f.ready() == 0, 'the camera does not say "ready" while the finger is down')
    if k == 'lost': f.put(9); f.put(0, 1200); ok(f.ready() == 0 and '"let go" lost' in f.log(), 'the message "let go" is lost'); f.put(1, 500); ok(f.ready() == 1, 'the next touch frees the camera')
    else: f.put(0, 500); ok(f.ready() == 1, 'let go: "ready" at once')
    e.sleep(1500); ok(f.shots() == 1, 'letting go takes no picture'); f.put(1, 300); f.put(2, 200); f.put(0); f.read(2); ok(f.shots() == 2, f'pressed again: {f.shots()} pictures'); f.written(2); return 2


def part(mod, k, cover):
    bad = []; ok = lambda c, s: (print(('  ok    ' if c else '  WRONG ') + s, flush=True), c or bad.append(s))[0]
    m = json.load(open(mod)); st = W.Settings(built_image(m)); st.quick = 0xa7000fff | (OFF if k == 'stock' else OWN2) << 17 | OFF << 20
    for s in (st.A, st.P[3]): s[0x9c] = 3; s[0xa4] = int(k == 'bracket'); s[0x8] = int(k == 'soft')                                          # DNG; bracketing; soft release
    with tempfile.TemporaryDirectory(prefix='m9os-') as d:
        cam = os.path.join(d, 'cam'); os.makedirs(cam); st.store(os.path.join(cam, 'nvram.bin'))
        with C.Cam(K.emu_build(mod, m, d), cam, SCENE, speed=4, cover=cover and f'{cover}.{k}') as e:
            e.ready(); n = case(k, e, ok); e.sleep(1500); ok(not e.crashed(), 'no crash'); e.switch('S'); e.half(); e.off(); f = [os.path.basename(x) for x in C.card_files(e.sd) if x.endswith('.DNG')]
        ok(len(f) == n, f'files on the card: {", ".join(sorted(f)) or "none"}')
    return bad


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=KEYS); ap.add_argument('--cover'); ap.add_argument('--jobs', type=int, default=3); a = ap.parse_args(); t = time.time()
    if a.only:
        try: bad = part(a.mod, a.only, a.cover)
        except Exception as x: bad = [f'{type(x).__name__}: {x}']; print('  WRONG', bad[0])
        print(f'{a.only}: ' + (f'{len(bad)} WRONG' if bad else 'OK') + f' ({time.time() - t:.0f} s)'); sys.exit(bool(bad))
    run = lambda k: subprocess.run([sys.executable, __file__, a.mod, '--only', k] + (['--cover', a.cover] if a.cover else []), stdout=subprocess.PIPE, text=True)
    with ThreadPoolExecutor(a.jobs) as x: P = list(x.map(run, KEYS))
    for p in P: print(p.stdout, end='')
    n = sum(p.returncode != 0 for p in P); print('oneshot139test:', f'{n} BAD' if n else 'OK'); sys.exit(n)


if __name__ == '__main__': main()
