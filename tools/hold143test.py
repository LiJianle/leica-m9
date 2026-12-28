#!/usr/bin/env python3
"""Step 143 (tools/stubs143.py): no key, held for more than a second, may freeze the camera, on any page. Until build 142 only taps were tried, and v1.4 froze.

    python3 tools/hold143test.py MOD.json [--only PART] [--cover FILE]        builds 118-142 must fail, 117 passes

One simulator for each part: a page is opened, a key is held for 1.3 s, then the camera must still open MENU. Part `shot`: keys held while pictures are taken and
the picture review is on the screen. Tested with every key of the back, the DELETE panel with left / right in between."""
import argparse, os, re, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import captest as C
import modpath
from emudrive import Emu, TestFail
from pixopts import ROOT
from uitest import Part

KEYS = ('up', 'down', 'left', 'right', 'set', 'menu', 'info', 'play', 'iso')
PARTS = ('dark', 'panel', 'panel2', 'info', 'menu', 'set', 'iso', 'play', 'quick', 'shot', 'shot2', 'shot3')      # a part of the keys each


def hold(e, k, ms=1300):
    e.down(k); e.sleep(ms); e.up(k); e.sleep(250)
    if e.crashed(): raise TestFail('freezes: ' + ', '.join(e.crashed()))


def alive(e, p, what):
    e.half(); f = e.tap('menu', 6000); p.check(f.any(), f'{what}: MENU does not open afterwards'); p.close(); e.half()


def run(a, name):
    t0 = time.time(); out = os.path.join(ROOT, 'work', 'tests', 'hold', re.sub(r'\W', '', os.path.basename(a.mod)[4:-5])); os.makedirs(out, exist_ok=True); bad, n, at = [], 0, ''
    with tempfile.TemporaryDirectory(prefix='m9hold-') as t:
        try:
            os.environ['M9_MCU_LOG'] = '1'                                    # for Cam.written()
            cov = a.cover and f'{a.cover}.{name}'; upd = modpath.upd(a.mod)
            with (C.Cam(upd, t, os.path.join(C.SEL, C.NORMAL), speed=2, cover=cov) if name[:4] == 'shot' else Emu(upd, t, cover=cov)) as e:
                p = Part(e, name, out); e.on(); p.ready(); p.row = 0
                keys = {'panel': KEYS[:4], 'panel2': KEYS[4:], 'shot': ('up', 'left'), 'shot2': ('down', 'right'), 'shot3': ('info', 'play')}.get(name, KEYS)
                for k in keys:
                    if name[:4] == 'shot':
                        at = f'{k} held after a picture'; m = len(e.log()); e.ctl(op='release', stage='half', down=True); e.sleep(300); e.ctl(op='release', stage='full', down=True); e.sleep(200); e.ctl(op='release', stage='full', down=False)
                        e.ctl(op='release', stage='half', down=False); e.sleep(600)
                        for _ in range(2): hold(e, k)
                        p.open_panel(); hold(e, 'up'); hold(e, 'down'); e.up('key_x'); e.written(m, time.time(), 200)
                    elif name[:5] == 'panel':
                        at = f'{k} held in the panel'; p.open_panel(); hold(e, k); e.tap('right'); hold(e, k); e.tap('right'); hold(e, k); e.up('key_x'); p.wait_dark('released')
                    else:
                        at = f'{k} held, page {name}'
                        if name == 'quick': p.quick()
                        elif name != 'dark': e.tap(name)
                        hold(e, k)
                    n += 1; alive(e, p, at)
                    if name == 'quick': p.row = 0
                bad += p.bad
        except (TestFail, RuntimeError) as x: bad.append(f'{at}: {str(x)[:150]}')
    print(f'{name}: {time.time() - t0:.0f} s, ' + (f'{n} keys held, OK' if not bad else f'{len(bad)} BAD: ' + '; '.join(bad[:4]))); return len(bad)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args()
    if a.only: sys.exit(1 if run(a, a.only) else 0)
    bad = 0
    for i in range(0, len(PARTS), 5):
        ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.mod, '--only', x] + (['--cover', a.cover] if a.cover else [])) for x in PARTS[i:i + 5]]; bad += sum(q.wait() != 0 for q in ps)
    print('all OK' if not bad else f'{bad} parts BAD'); sys.exit(bad)


if __name__ == '__main__':
    main()
