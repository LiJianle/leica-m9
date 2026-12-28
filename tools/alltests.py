#!/usr/bin/env python3
"""Every test of a build, in parallel, one line per test. Run it on every build, before it goes on a card.

    python3 tools/alltests.py N [--base N-1] [--quick] [--only NAME ...] [--jobs 7]

Needs mods/m9-plus/mod-menuN.json and build/m9-plus-menuN/M9-1_216.UPD. --quick leaves out the update tests (for work in
between; the build that goes on a card gets the full run). Logs: work/tests/<N>/, UI pictures: work/uitest/<sha>/.

  code       codecheck                                                registers, stack, branches of the new code
  colours    lookfix, jpegenc, thumbpair, filmmenu, dualout, playcolor     pictures against the models
  red halo   halo<width>: the JPG of 800T against the model, five picture sizes
             lamp-<part>: the halo map and the small picture; more halo around lamps in dark scenes only (step 124)
  small      exiflens (from step 94 on), wbshift, jpegq99: EXIF lens names, white balance shift, quantisation tables of 高画质
  metering   remeter: 二次测光 against its model, whole white-balance function (from step 101 on)
  AWB        awbday: the whole auto white balance on real metering grids (from step 102 on)
  DR level   drlevel: the level 动态范围优化 picks (from step 103 on)
  DR lift    local: 增强 lifts dark regions, small picture and JPG against the model (from step 104 on)
  BF561      hlrec, hlfast (from step 99 on), nrall: noise reduction and sharpening of every 锐度 x ISO (from step 121 on)
  speed      speed110: the faster JPEG encoder writes the same bytes as build 109 (from step 110 on)
  UI         tools/uitest.py, all parts; pictures compared with the base build
  C 档       ckeep: every setting at S and C in every order of events (from step 114 on)
  card       safe: defect table and C profile keep over card changes and failing writes, C 档 after 速写 (from step 115 on)
  profiles   sw: C 档 / 自拍档 with a profile of their own (from step 118 on)
  menus      menu: rows that switch at once, quick turns of the wheel, words in five languages (from step 119 on)
  pictures   shot: the simulator takes pictures (DNG, JPG, small picture, 二次测光) (from step 113 on)
  update     67 -> N and N -> stock, every flash partition compared
  coverage   which new code no test ran (last, from what all the others recorded)

A test is OK only when it ends with code 0. The coverage and changed.png lines ask for a look by a person."""
import argparse
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OLDEST = 'build/m9-plus-menu67/M9-1_216.UPD'
STOCK = 'firmware/stock/m9-1_216.upd'


def pool(T, out, jobs, **extra):
    """run the tests T = [(name, [script, arguments], records coverage)], at most `jobs` at a time; -> the names of those that failed"""
    run, bad = {}, []; todo = list(T)
    try:
        while todo or run:
            while todo and len(run) < jobs:
                name, c, cov = todo.pop(0); env = dict(os.environ, **extra); env.pop('M9_COVER', None)
                if cov: env['M9_COVER'] = f'{out}/{name}.cover'
                p = subprocess.Popen([sys.executable, 'tools/' + c[0], *c[1:]], env=env, stdout=open(f'{out}/{name}.log', 'w'), stderr=subprocess.STDOUT)
                run[name] = p, time.time()
            time.sleep(0.2)
            for name, (p, t) in list(run.items()):
                if p.poll() is None: continue
                del run[name]; l = [x for x in open(f'{out}/{name}.log').read().split('\n') if x.strip()]
                if p.returncode: bad.append(name)
                print(f'{"ok " if not p.returncode else "BAD"} {name:12} {time.time() - t:4.0f} s  {l[-1][:130] if l else ""}', flush=True)
                if p.returncode: print('\n'.join('      ' + x[:300] for x in l[-6:-1]))
    finally:
        for p, _ in run.values(): p.terminate()
    return bad


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('n', type=int); ap.add_argument('--base', type=int); ap.add_argument('--quick', action='store_true')
    ap.add_argument('--only', nargs='*'); ap.add_argument('--jobs', type=int, default=7); a = ap.parse_args(); os.chdir(ROOT)
    n, base = a.n, a.base or a.n - 1; mod = f'mods/m9-plus/mod-menu{n}.json'; bmod = f'mods/m9-plus/mod-menu{base}.json'
    upd, bupd = (f'build/m9-plus-menu{k}/M9-1_216.UPD' for k in (n, base))
    for f in (mod, bmod, upd, bupd, OLDEST, STOCK): assert os.path.exists(f), f'missing: {f}'
    m = json.load(open(mod)); luts = 'mods/m9-plus/' + m['replace']['LUTS/PROCESS/LUTS']; out = f'work/tests/{n}'; os.makedirs(out, exist_ok=True)
    sys.path.insert(0, os.path.join(ROOT, 'tools')); import uitest
    U = lambda p: ['uitest.py', upd, '--only', p, '--cover', f'{out}/ui.cover']
    # name, command, records coverage; the longest first
    T = [] if a.quick else [('update-in', ['upgradetest.py', OLDEST, upd], 0), ('update-back', ['upgradetest.py', upd, STOCK, '--name', 'M9-1_216.UPD'], 0)]
    T += [(f'lookfix{k + 1}', ['lookfixtest.py', mod, '--part', f'{k}/4'], 1) for k in range(4)] + [(f'jpegenc{k + 1}', ['jpegencodetest.py', mod, '--part', f'{k}/3'], 1) for k in range(3)]
    T += [('ui-' + p, U(p), 0) for p in reversed(list(uitest.PARTS))]
    T += [('hlrec', ['hlrectest.py'], 0)] + ([('hlfast', ['hlfast99test.py'], 0)] if '第 99 步' in m['name'] or n >= 99 else [])
    T += ([('exiflens', ['exiflenstest.py', mod], 0)] if n >= 94 else []) + [('wbshift', ['wbshifttest.py', mod], 0), ('jpegq99', ['jpegq99test.py', mod], 0)]
    T += [('playcolor', ['playcolortest.py', luts], 0), ('thumbpair', ['thumbpairtest.py', mod], 1), ('dualout', ['dualouttest.py', luts], 0), ('codecheck', ['codecheck.py', mod], 0), *([('remeter', ['remeter91test.py', mod], 1)] if n >= 101 else []), *([('awbday', ['awbday102test.py', mod], 1)] if n >= 102 else []), *([('drlevel', ['tone82test.py', mod], 1)] if n >= 103 else []), *([(f'local{k + 1}', ['local104test.py', mod, '--part', f'{k}/3'], 1) for k in range(3)] if n >= 104 else []), ('filmmenu', ['filmmenutest.py', mod], 1)]
    T += [(f'halo{w}', ['look800test.py', mod, '--jpeg', '--size', str(w)], 1) for w in (5216, 3840, 2592, 1728, 1280)]
    if n >= 110: T += [(f'speed{k + 1}', ['speed110test.py', 'mods/m9-plus/mod-menu109.json', mod, '--part', f'{k}/2'], 1) for k in range(2)]
    if n >= 112: T += [('remjpgchip', ['remjpg112test.py', mod, 'chip'], 0), ('remjpgshot', ['remjpg112test.py', mod, 'pieces', 'shot'], 1)]
    if n >= 113: T += [(f'shot-{k}', ['captest.py', upd, '--only', k, '--cover', f'{out}/shot.cover'], 0) for k in ('dark', 'jpg', 'comp', 'normal', 'dng') + (('backlit',) if n >= 136 else ())]
    if n >= 114: T += [(f'ckeep-{k}', ['ckeeptest.py', mod, '--only', k, '--cover', f'{out}/ckeep.cover'], 0) for k in ('keep', 'flip', 'reset')]
    if n >= 115: T += [(f'safe-{k}', ['safe115test.py', mod, '--only', k, '--cover', f'{out}/safe.cover'], 0) for k in ('detect', 'detect2', 'swap', 'snap', 'csave', 'csave2')]
    if n >= 122: T += [(f'auto-{k}', ['autoshot122test.py', mod, '--only', k, '--cover', f'{out}/auto.cover'], 0) for k in ('good', 'busy', 'moved', 'hints', 'cancel', 'refuse') + (('used',) if n >= 123 else ()) + (('on',) if n >= 125 else ())]
    if n >= 117: T += [(f'panel-{k}', ['panel117test.py', mod, '--only', k, '--cover', f'{out}/panel.cover'], 0) for k in ('gray', 'items', 'rest', 'ev', 'iso', 'wb', 'snap') + (('lens',) if n >= 126 else ()) + (('info',) if n >= 131 else ())]
    if n >= 127: T += [(f'panel-stay{k}', ['panelstay127test.py', mod, '--only', k, '--cover', f'{out}/panel.cover'], 0) for k in ('open', 'count', 'half')]
    if n >= 128: T += [(f'quick-{k}', ['quickgroup128test.py', mod, '--only', k, '--cover', f'{out}/quick.cover'], 0) for k in ('look', 'tell', 'fail')]
    if 129 <= n < 132: T += [(f'three-{k}', ['panel3test.py', mod, '--only', k, '--cover', f'{out}/three.cover'], 0) for k in ('page', 'menu', 'use', 'none', 'old', 'new')]
    if n >= 132: T += [(f'pick-{k}', ['pick132test.py', mod, '--only', k, '--cover', f'{out}/pick.cover'], 0) for k in ('page', 'choose', 'panel', 'panel2', 'use', 'names', 'none', 'old', 'three', 'six', 'empty', 'new')]
    if n >= 118: T += [(f'sw-{k}', ['swproftest.py', mod, '--only', k, '--cover', f'{out}/sw.cover'], 0) for k in ('prof', 'off', 'card', 'flow', 'boot', 'empty', 'power', 'reset', 'page', 'names', 'fail', 'panel')]
    if n >= 121: T += [('nrall', ['nrall121test.py', mod], 0)]
    if n >= 124: T += [(f'lamp-{k}', ['haloadapt124test.py', mod, '--only', k], 1) for k in ('lamps', 'surface', 'fade', 'day', 'bright', 'other')]
    if n >= 136: T += [(f'backlit-{k}', ['backlit136test.py', mod, '--only', k], 1) for k in ('choose', 'small')]
    if n >= 137: T += [(f'fix-{k}', ['expfix137test.py', mod, '--only', k, '--cover', f'{out}/fix.cover'], 0) for k in ('same', 'names')]
    if n >= 139: T += [(f'one-{k}', ['oneshot139test.py', mod, '--only', k, '--cover', f'{out}/one.cover'], 0) for k in ('hold', 'quick', 'stock', 's', 'lost', 'bracket', 'soft')]
    if n >= 140: T += [(f'pinfo-{k}', ['pinfofit140test.py', mod, '--only', k, '--cover', f'{out}/pinfo.cover'], 0) for k in 'abc']
    if n >= 141: T += [(f'recall-{k}', ['recall141test.py', mod, '--only', k, '--cover', f'{out}/recall.cover'], 0) for k in ('again', 'power', 'choose', 'stored', 'back')]
    if n >= 142: T += [(f'mail-{k}', ['mailbox142test.py', mod, '--only', k, '--cover', f'{out}/mail.cover'], 0) for k in ('panel', 'info', 'power', 'switch', 'late', 'full')]
    if n >= 143: T += [(f'hold-{k}', ['hold143test.py', mod, '--only', k, '--cover', f'{out}/hold.cover'], 0) for k in ('dark', 'panel', 'panel2', 'info', 'menu', 'set', 'iso', 'play', 'quick', 'shot', 'shot2', 'shot3')]
    if n >= 119: T += [(f'menu-{k}', ['menu119test.py', mod, '--only', k, '--cover', f'{out}/menu.cover'], 0) for k in ('wheel', 'lang', 'keep', 'titles')]
    if a.only:
        none = [o for o in a.only if not any(t[0].startswith(o) for t in T)]
        if none: ap.error(f'no such test: {" ".join(none)}; there are: ' + ' '.join(t[0] for t in T))
        T = [t for t in T if any(t[0].startswith(o) for o in a.only)]
    else:
        for f in os.listdir(out):                                     # what an earlier run recorded must not count for this one
            if '.cover' in f: os.remove(f'{out}/{f}')
    for t in T:
        for f in ([f'{out}/{t[0]}.cover'] if t[2] else [f'{out}/{t[0].replace("-", ".cover.")}'] if t[0].split('-')[0] in ('ui', 'shot', 'ckeep', 'safe', 'auto', 'panel', 'quick', 'three', 'pick', 'sw', 'menu', 'fix') else []):
            if os.path.exists(f): os.remove(f)
    t0 = time.time(); bad = pool(T, out, a.jobs, HL_MOD=str(n))
    if not a.only:
        cov = [f'{out}/{f}' for f in sorted(os.listdir(out)) if f.endswith('.cover') or '.cover.' in f]
        for name, c in (('changed', ['uitest.py', upd, '--base', bupd, '--compare']), ('coverage', ['covercheck.py', mod, bmod, *cov])):
            r = subprocess.run([sys.executable, 'tools/' + c[0], *c[1:]], capture_output=True, text=True); print(f'--- {name}\n' + (r.stdout + r.stderr).strip()); open(f'{out}/{name}.log', 'w').write(r.stdout + r.stderr)
            if r.returncode: bad.append(name)
    print(f'{len(T)} tests in {time.time() - t0:.0f} s: ' + ('ALL OK' if not bad else 'BAD: ' + ', '.join(bad)) + (' (quick: no update test)' if a.quick else '')); sys.exit(int(bool(bad)))


if __name__ == '__main__':
    main()
