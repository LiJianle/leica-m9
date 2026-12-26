#!/usr/bin/env python3
"""Step 137 in the simulator: 曝光矫正 (was 二次测光) in 画质设置, in the DELETE panel and on an INFO card is one and the same switch.

  same   switched in the menu, the panel and the card in turn: the word in memory (rm_on) follows, the other two show it, no other setting changes; kept when switched off and on.
         Build 136 and earlier have 分辨率 at that place: the word does not follow, so this must fail there
  names  no simulator: the names in every language, 分辨率 / 二次测光 / Re-metering nowhere in our texts, no pointer of our tables to the old item

    python3 tools/expfix137test.py mods/m9-plus/mod-menu137.json [--only PART] [--cover FILE]
"""
import argparse, os, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ckeeptest as K
import modpath
import panel117test as W
import quick100 as q
from emudrive import Emu, TestFail
from pixopts import ROOT, built_image
from uitest import Part

ITEM, EV, METER = 4, 2, 0x4a9ac


def same(a, b):
    img = built_image(b.m); st = K.Settings(img); out = os.path.join(ROOT, 'work', 'tests', 'expfix'); os.makedirs(out, exist_ok=True); bad = []; M = METER
    with tempfile.TemporaryDirectory(prefix='m9ef-') as t:
        c = K.Cam(st, modpath.upd(a.mod), t); ok = lambda x, w: (print(('  ok    ' if x else '  WRONG ') + w, flush=True), x or bad.append(w)); on = lambda e: c.peek(e, [M])[M]
        with Emu(None, t, cover=a.cover and f'{a.cover}.same') as e:
            p = Part(e, 'same', out); e.on(); p.ready(); W.chinese(p); s0 = c.now(e); ok(on(e) == 0, 'off at the start')
            page = lambda: (p.main_row(-4), e.tap('set'), e.wheel(-1))[2]
            p.shot('menu', page()); p.shot('menu-on', e.tap('set')); p.leave(); ok(on(e) == 1, 'switched on in 画质设置')
            w = W.Walk(b, p, q.ORDER); w.val = {}; f = w.open(ITEM, EV, 10); g = e.frame()
            for _ in range(3):                                                        # to the function
                if w.ring[w.at] == ITEM: break
                g = w.right()
            w.cur[ITEM] = 1; w.check(g, 'panel: on'); f = e.wheel(-1, change=900); w.cur[ITEM] = 0; w.check(f, 'panel: off'); ok(on(e) == 0, 'switched off in the panel, by the wheel')
            f = e.tap('up'); w.cur[ITEM] = 1; w.check(f, 'panel: on again'); ok(on(e) == 1, 'up in the panel: on'); e.up('key_x'); p.wait_dark('released')
            p.quick(); e.tap('set'); p.shot('layout0', e.frame()); p.shot('layout', e.wheel(-1)); e.tap('set'); p.leave(); e.tap('info'); p.shot('card', e.tap('right')); f = e.tap('down'); p.shot('card-off', f); ok(on(e) == 0, 'down on the INFO card: off')
            p.shot('card-on', e.tap('up')); ok(on(e) == 1, 'up on the INFO card: on'); e.tap('info'); p.close(); f = p.shot('menu-again', page()); p.leave()
            s1 = c.now(e); r = [k for k in s0 if s0[k] != s1[k] and k != 'meter']; ok(not r, f'no other setting changed {r}'); e.off(); e.on(); p.ready(); ok(on(e) == 1, 'off and on: still on')
            bad += p.bad + ['simulator log: ' + x for x in e.crashed()]
    return bad


def names(a, b):
    bad = []; img = bytes(built_image(b.m)); old = ('分辨率', '二次测光', '二次測光', 'Re-metering')
    for lang, D in {**b.m['text_add'], **{k + ' (changed)': v for k, v in b.m['text'].items()}}.items(): bad += [f'{lang}: {k} -> {v}' for k, v in D.items() if any(o in k + v for o in old)]
    if b'Re-metering' in img: bad.append('Re-metering in the program')
    w = struct.unpack_from('<4I', img, q.ITEMS + 16 * ITEM - q.BASE); t = img[w[0] - q.BASE:img.index(b'\0', w[0] - q.BASE)].decode()
    if (t, *w[1:]) != ('Exp. fix', 0x10fe, q.OFFON, 0): bad.append(f'item {ITEM}: {t} {[hex(x) for x in w[1:]]}')
    if (b.name[ITEM], b.opts[ITEM]) != ('曝光矫正', ['关闭', '开启']): bad.append(f'{b.name[ITEM]} {b.opts[ITEM]}')
    return bad


PARTS = dict(same=same, names=names)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=PARTS); ap.add_argument('--cover'); a = ap.parse_args(); bad = 0
    for n in [a.only] if a.only else PARTS:
        t = time.time()
        try: r = PARTS[n](a, W.Build(a.mod))
        except TestFail as x: r = [str(x)]
        bad += bool(r); print(f'{n}: {time.time() - t:.0f} s, ' + (f'{len(r)} BAD: ' + '; '.join(r[:8]) if r else 'OK'))
    sys.exit(bad)


if __name__ == '__main__': main()
