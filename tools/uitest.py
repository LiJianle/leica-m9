#!/usr/bin/env python3
"""UI test in the emulator, no pictures to look at by hand. Written after steps 95 and 98 both "fixed" the stock INFO page
showing through the DELETE panel: the hand test always opened the INFO page first, which hides the fault.

Parts (each its own emulator with factory settings, started at the same time):
  first    the first key after switching on is DELETE, on the dark shooting screen; every function; wheel
  menu     DELETE from the dark screen after MENU / SET / 快捷操作 closed with the half-press
  info     INFO, DELETE on it, back to the same INFO page
  off      快捷操作: panel off -> DELETE does nothing on the dark screen and on INFO, also after a power cycle; on again
  hide     all panel items hidden -> DELETE does nothing (from build 129 on, which has no such switches: three other functions are kept when switched off)
  cswitch  C 档 follows the main switch: lit, dark, half press, switched on at C;  csave  存为 C 档 and its notice, no card, sensor cleaning
  cformat  formatting the card keeps the C profile
  chinese  language 简体中文: DELETE panel, INFO, SET, main MENU
  main1/2  every row of the main MENU (first 18 / last 17): SET, one wheel step, MENU back to the same list
  quick    the same for the 快捷操作 page;  picture  the same for 胶片模拟, 画质 and the SET page
A panel picture is good when it is black outside the places the panel draws at, has the card (until step 116) or the name, the
value and one red dot in the bottom row (from step 117), and has none of the stock INFO page's green bars / long red lines.
What it shows is compared with a drawing by tools/panel117test.py. No part may leave a crash in the simulator's log.

Pictures go to work/uitest/<sha of the UPD>/. With --base UPD (tested before) the same pictures are compared and the
changed ones put next to each other in changed.png: look at that one, everything in it should be intended.
--cover FILE: which program addresses ran (tools/covercheck.py).

    python3 tools/uitest.py build/m9-plus-menuN/M9-1_216.UPD [--base UPD] [--cover FILE] [--only PART]
"""
import argparse
import hashlib
import os
import re
import subprocess
import sys
import tempfile
import time

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emudrive import ROOT, Emu, TestFail

RING = 12


def sha(p): return hashlib.sha256(open(p, 'rb').read()).hexdigest()[:12]


def panel_faults(f, one=False, three=False, pick=False):
    """what is wrong with a DELETE panel picture (empty list: good)"""
    a = f.astype(int); r, g, b = a[..., 0], a[..., 1], a[..., 2]; out = []
    if not f.any(): return ['screen is dark']
    n = int(((g > 200) & (r < 80) & (b < 80)).sum())
    if n: out.append(f'{n} green pixels (stock battery bar)')
    n = int(((r > 200) & (g < 60) & (b < 60)).sum(1).max())
    if n > 20: out.append(f'red line of {n} pixels (stock frame)')
    rest = f.any(2); card = all(f[y, x].any() for y, x in ((30, 100), (120, 100), (210, 100), (30, 220), (210, 220)))
    if card: rest[14:226, 95:225] = False; rest[88:140] = False                                   # look of steps 92-116: a grey card
    elif rest[8:34, 130:190].any():                                                               # step 126: the name in the middle, a dot per function (none when there is only one)
        red = (r > 150) & (g < 80) & (b < 80); y, x = np.nonzero(red)
        if (one or three) and len(y): out.append(f'{len(y)} red pixels, no dots expected')
        if three and rest[216:].any(): out.append('something below the values')
        if not (one or three) and (not 20 <= len(y) <= 60 or np.ptp(y) > 9 or np.ptp(x) > 9 or y.min() < 218): out.append(f'{len(y)} red pixels, not one dot in the bottom row')
        if rest[6:34, :60].any(): out.append('something at the old place of the name')
        if pick and rest[:38, 262:].any(): out.append('something at the top right')
        if not rest[116:154, 80:240].any(): out.append('no value')
        for y0, y1, x0, x1 in ((6, 42, 64, 312), (48, 76, 80, 240), (76, 104, 80, 240), (104, 168, 0, 320), (166, 192, 80, 240), (192, 217, 80, 240), (218, 234, 54, 266)): rest[y0:y1, x0:x1] = False
    else:                                                                                         # step 117: dots on black
        red = (r > 150) & (g < 80) & (b < 80); y, x = np.nonzero(red)
        if not 20 <= len(y) <= 60 or np.ptp(y) > 9 or np.ptp(x) > 9 or y.min() < 216: out.append(f'{len(y)} red pixels, not one dot in the bottom row')
        if not rest[6:28, 10:100].any(): out.append('no name')
        if not rest[104:142, 80:240].any(): out.append('no value')
        for y0, y1, x0, x1 in ((6, 30, 10, 312), (34, 62, 80, 240), (62, 92, 80, 240), (90, 166, 0, 320), (158, 184, 80, 240), (184, 214, 80, 240), (216, 232, 54, 266)): rest[y0:y1, x0:x1] = False
    if rest.any(): out.append(f'{int(rest.sum())} lit pixels outside the panel')
    return out


class Part:
    def __init__(self, e, name, out): self.e, self.name, self.out, self.k, self.bad, self.note = e, name, out, 0, [], []

    def shot(self, what, f):
        self.k += 1; Image.fromarray(f).save(os.path.join(self.out, f'{self.name}-{self.k:02d}-{what}.png')); return f

    def check(self, ok, what):
        if not ok: self.bad.append(what)

    def panel(self, what, f, one=False, many=False):         # many: more than three functions, a dot for each
        for x in panel_faults(self.shot(what, f), one, self.e.three and not many, self.e.pick): self.bad.append(f'{what}: {x}')

    def wait_dark(self, what, ms=8000):
        """the screen must go dark by itself and stay dark"""
        t0 = self.e.ms(); wall = time.time()
        while self.e.frame().any():
            if self.e.ms() - t0 > ms or time.time() - wall > 90: self.shot('not-dark', self.e.frame()); self.bad.append(f'{what}: screen does not go dark'); return
            time.sleep(0.02)

    def first_light(self, key='key_x', ms=60000):
        """from switching on: press only `key` until the screen lights, keep it down; -> picture"""
        e = self.e
        while e.state()['power'] != 'on': time.sleep(0.05)
        while e.ms() < ms:
            e.down(key); e.sleep(500)
            if e.frame().any(): return e.settle()
            e.up(key); e.sleep(500)
            if e.frame().any(): e.down(key); e.sleep(200); return e.settle()
        raise TestFail(f'nothing on the screen {ms} ms after switching on')

    def close(self):
        """half-press (closes any page), until the screen is dark and stays dark: keys pressed while the camera was
        starting may still be waiting and open MENU again"""
        for _ in range(6):
            f = self.e.half()
            if not f.any():
                self.e.sleep(1200)
                if not self.e.frame().any(): return
        self.shot('not-dark', self.e.frame()); raise TestFail('half-press does not close the page')

    def ready(self):                                   # camera takes keys, dark screen, without DELETE or INFO
        self.row = 0                                   # row of the main MENU it opens at, from the first one (it keeps its place)
        self.first_light('menu'); self.e.up('menu'); self.e.sleep(1500); self.close()

    def leave(self):                                   # MENU until the screen is dark: the half-press would keep the open sub-page
        for _ in range(5):
            if not self.e.frame().any(): return
            self.e.tap('menu')
        self.bad.append('MENU does not leave the menu')

    def open_panel(self, first=True):
        """hold DELETE; first: go to the first function (from build 141 on the panel opens where it was left)"""
        b = self.e.frame(); self.e.down('key_x'); f = self.e.settle(b)
        if first and self.e.recall:
            on, at = self.e.peek(self.e.recall - 16, self.e.recall)
            for _ in range(at if on else 0): f = self.e.tap('left')
        return f

    def quick(self, key='set'):
        """MENU -> 快捷操作 (row 3 from the end) -> its first row"""
        self.main_row(-3); return self.e.tap(key)

    def main_row(self, n, exact=False):
        """n: see emudrive end(); exact: the row counted in this build itself"""
        n = n if exact else self.e.end(n); self.e.tap('menu'); d, self.row = n - self.row, n
        return self.e.wheel(d) if d else self.e.frame()

    def delete_page(self):
        """MENU -> 快捷操作 -> DELETE 快调面板 -> its first row"""
        self.quick(); self.e.wheel(self.e.qk('delete')); return self.e.tap('set')

    def places(self, *want):
        """build 129 on: these functions (numbers of quick100.ITEMS) in the places left, middle, right; ends on the page"""
        from quick100 import ORDER
        if self.e.pick: return self.pick(*want)
        e = self.e; self.delete_page(); now = self.__dict__.setdefault('three', [1, 0, 9])       # places in ORDER; factory: 白平衡, 曝光补偿, 胶片风格
        for k, n in enumerate(ORDER.index(x) for x in want):
            if k: e.wheel(1)
            if now[k] == n: continue
            e.tap('set'); e.wheel((n - now[k] + 6) % 12 - 6); f = e.tap('set')
            if n in now: now[now.index(n)] = now[k]
            now[k] = n
        return e.settle()


    def pick(self, *want):
        """build 132 on: exactly these functions in the panel; ends on the page"""
        from quick100 import ORDER
        e = self.e; f = self.delete_page(); now = self.__dict__.setdefault('chosen', {0, 1, 9}); want = {ORDER.index(x) for x in want}; at = 0; assert 1 <= len(want) <= 5
        while now != want:                                                                          # in while there is room, out while one is left
            k = min(want - now) if want - now and len(now) < 5 else min(now - want); f = e.wheel(k + 1 - at); at = k + 1; f = e.tap('set'); now ^= {k}
        return f


def p_first(p):
    e = p.e; e.on(); f = p.first_light(); p.panel('first-press', f)
    g = e.tap('left'); p.panel('left-end', g); g = e.tap('right'); p.check(np.array_equal(f, g), 'left, then right: not back at the first function')
    first = f
    for i in range(3 if e.three else RING):
        g = e.tap('right'); p.check(not np.array_equal(f, g), f'right {i + 1}: nothing changed'); p.panel(f'right{i + 1}', g); f = g
    if e.three: p.check(np.array_equal(f, first), 'three times right: not round')
    f = e.tap('left'); p.panel('left', f)
    g = e.wheel(1); p.panel('wheel', g); p.check(not np.array_equal(f, g), 'wheel: value did not change')
    e.up('key_x'); p.wait_dark('released')
    f = p.open_panel(); p.panel('again', f); e.up('key_x'); p.wait_dark('released again')
    if e.three: p.check(np.array_equal(f, first), f'opened again: not the {"first function" if e.pick else "function in the middle"}')


def p_menu(p):
    e = p.e; e.on(); p.ready()
    for what in ('menu', 'set', 'quick'):              # leave a page with the half-press, then DELETE from the dark screen
        g = p.quick() if what == 'quick' else e.tap(what); p.check(g.any(), what + ' did not open'); p.close()
        f = p.open_panel(); p.panel('after-' + what, f); e.up('key_x'); p.wait_dark('released after ' + what)


def p_info(p):
    e = p.e; e.on(); p.ready(); i0 = p.shot('info', e.tap('info')); p.check(i0.any(), 'INFO page did not open')
    f = p.open_panel(); p.panel('on-info', f); e.up('key_x'); t0 = e.ms(); same = False
    while e.ms() - t0 < 8000 and not same: same = np.array_equal(e.frame(), i0); time.sleep(0.02)
    p.check(same, 'INFO page is not back as it was')
    for k in ('right', 'down', 'right', 'right', 'set'): p.shot('edit-' + k, e.tap(k, change=800))
    e.tap('info'); p.close(); f = p.open_panel(); p.panel('after-info', f); e.up('key_x'); p.wait_dark('released')


def p_off(p):
    e = p.e; e.on(); p.ready()
    def switch():
        q = p.delete_page(); q = p.shot('page', e.tap('down') if e.three and not e.pick else q); g = p.shot('switched', e.tap('set'))
        p.check(not np.array_equal(q, g), 'switch: page did not change'); p.close()
    def nothing(what):
        b = e.frame(); e.down('key_x'); e.sleep(1200); f = e.frame(); e.up('key_x'); e.sleep(600)
        if not (np.array_equal(f, b) and np.array_equal(e.frame(), b)): p.shot('not-off', f); p.bad.append(f'{what}: DELETE does something with the panel off')
    switch(); nothing('dark screen'); e.tap('info'); nothing('INFO'); e.tap('info'); p.close()
    e.off(); e.on(); p.ready(); nothing('after a power cycle')
    switch(); f = p.open_panel(); p.panel('on-again', f); e.up('key_x'); p.wait_dark('released')


def p_hide(p):
    """every panel item set to 隐藏 -> DELETE does nothing, on the dark screen and on INFO; one shown again -> it is back"""
    e = p.e; e.on(); p.ready()
    if e.three:
        p.shot('page', p.places(5, 13, 0)); p.close(); f = p.open_panel(); p.panel('three', f); e.up('key_x'); p.wait_dark('released'); e.off(); e.on(); p.ready()
        g = p.open_panel(); p.panel('after a power cycle', g); p.check(np.array_equal(f, g), 'the functions are not kept'); e.up('key_x'); p.wait_dark('released again'); return
    f = p.delete_page()
    for i in range(10): e.wheel(1); g = e.tap('set' if i % 2 else 'right', change=900); p.check(not np.array_equal(f, g), f'item {i + 1}: nothing changed'); f = g
    p.shot('all-hidden', f)                                        # the last two (镜头, 个人设定) are hidden from the start
    p.close(); b = e.frame()
    for what in ('dark screen', 'INFO'):
        if what == 'INFO': b = e.tap('info')
        e.down('key_x'); e.sleep(1200); f = e.frame(); e.up('key_x'); e.sleep(600)
        if not np.array_equal(f, b): p.shot('not-hidden', f); p.bad.append(f'{what}: DELETE does something with nothing to show')
    p.close(); e.off(); e.on(); p.ready(); p.delete_page(); e.wheel(1); p.shot('one-back', e.tap('set')); p.close()
    f = p.open_panel(); p.panel('one-item', f, True); e.up('key_x'); p.wait_dark('released')


def c_tools(p):
    """asks(): how often the camera read the switch; page(name): the SET page, closed again; is_(picture, wanted, fault)"""
    e = p.e
    def page(what): f = p.shot(what, e.tap('set')); p.close(); return f
    def cut(f): f = f.copy(); f[204:236, 165:310] = 0; return f              # SET page, value of its last row: 个人设定5 at C since step 118 (looked at in swproftest names)
    def is_(f, want, what): p.check(np.array_equal(cut(f), cut(want)), what)
    return (lambda: e.state()['asks']), page, is_


def c_save(p, page, look=None):
    """EV +2/3 -> 存为 C 档 -> EV 0; returns the SET page of the normal and of the C settings"""
    e = p.e; a = page('S'); p.open_panel(); e.wheel(2); e.up('key_x'); p.wait_dark('panel')
    c = page('S-plus'); p.check(not np.array_equal(a, c), 'EV did not change')
    p.quick(); f = e.wheel(e.qk('saveC'))
    n = p.shot('notice', e.own(0))
    if look: look(f, n)
    else: e.sleep(2500)
    p.leave(); p.open_panel(); e.wheel(-2); e.up('key_x'); p.wait_dark('panel'); p.check(np.array_equal(page('S-again'), a), 'EV is not back')
    return a, c, n


def p_cswitch(p):
    """C 档 follows the main switch (steps 89-111). The switch lines come from the controller's program: S = bit 1, C = bit 2,
    self-timer = bit 0 low. Builds 96-110 fail here: they came on at the self-timer position."""
    e = p.e; e.on(); p.ready(); asks, page, is_ = c_tools(p); a, c, _ = c_save(p, page)
    # dark screen: asks nothing by itself; the page a key opens is right at once
    k = asks(); e.switch('C'); e.sleep(3000); p.check(asks() == k, 'dark screen: asks by itself')
    is_(p.shot('C-first', e.tap('set', quiet=100)), c, 'C, then SET: not the C settings at once')
    # lit screen: follows the switch without a key
    for pos, want in (('T', a), ('C', c), ('S', a), ('C', c)):
        e.switch(pos); e.sleep(1500); is_(p.shot('lit-' + pos, e.settle()), want, f'page open, switch to {pos}: wrong settings')
    p.close()
    # dark screen: the half press asks
    e.switch('S'); k = asks(); e.half(); p.check(asks() > k, 'half press does not ask'); is_(page('half-S'), a, 'S after a half press: wrong settings')
    # switched off and on at C; the normal settings are kept
    e.switch('C'); e.half(); e.off(); e.on('C'); p.ready(); is_(page('on-at-C'), c, 'switched on at C: not the C settings')
    e.switch('S'); e.half(); is_(page('back-to-S'), a, 'S after switching on at C: normal settings lost')
    # the 固件 page: no reading of the switch any more (builds 96-112 had one), and the switch works while it is open
    p.main_row(-6); f = p.shot('about-S', e.tap('set')); e.switch('C'); e.sleep(1500); p.check(np.array_equal(f, p.shot('about-C', e.settle())), '固件 page: changes with the switch'); p.leave()
    is_(page('after-about'), c, 'switched to C with the 固件 page open: not the C settings')


def p_csave(p):
    """存为 C 档: the notice, the row's value, no card; the panel names the C profile; C 档 关闭; sensor cleaning"""
    e = p.e; e.on(); p.ready(); asks, page, is_ = c_tools(p)
    def look(f, n):
        is_(e.frame(), n, 'notice went away at once'); t = e.ms()
        while np.array_equal(e.frame(), n) and e.ms() - t < 6000: time.sleep(0.02)
        g = p.shot('saved', e.settle(quiet=50)); p.check(not np.array_equal(n, g), 'notice does not go away'); p.check(not np.array_equal(f, g), 'C 档 row still says 关闭')
        def again(): e.tap('set', change=300, quiet=50); e.sleep(300); return e.settle(quiet=50)
        if e.two:                                      # step 130: SET opens the list, at 使用当前配置
            h = p.shot('list', again()); p.check(not np.array_equal(h, n) and not np.array_equal(h, g), 'SET after the notice: no list'); is_(e.tap('menu'), g, 'MENU does not close the list')
            is_(e.own(5), n, 'second time: no notice'); is_(again(), g, 'notice: SET does not close it'); is_(again(), h, 'SET after closing it: no list'); is_(e.tap('menu'), g, 'list: MENU does not close it')
            is_(e.own(5), n, 'third time: no notice'); is_(e.tap('menu'), g, 'notice: MENU does not close it'); e.sleep(4500); is_(e.settle(), g, 'something appears later'); return
        is_(again(), g, 'SET just after the notice went away by itself: saved a second time')      # builds 111, 112 (the owner, 2026-12-22)
        e.sleep(3500); is_(again(), n, 'second time: no notice'); is_(again(), g, 'notice: SET does not close it'); is_(again(), g, 'SET again after closing it: saved a second time')
        e.sleep(4500); is_(again(), n, 'third time: no notice'); is_(e.tap('menu'), g, 'notice: MENU does not close it'); e.sleep(4500)
    a, c, n = c_save(p, page, look)
    if e.three: p.places(13, 2, 8)
    else: p.delete_page(); e.wheel(-1); e.tap('set')
    p.leave(); p.open_panel(); f = p.shot('panel-S', e.tap('left')); e.switch('C'); e.sleep(1500); g = p.shot('panel-C', e.settle())
    p.check(not np.array_equal(f, g), 'panel: 个人设定 does not say C 档'); e.up('key_x'); p.wait_dark('released'); is_(page('C-on'), c, 'C: not the C settings')
    p.quick(); e.wheel(e.qk('C')); e.tap('set'); p.shot('off', e.wheel(e.step(5, 0) if e.two else 1)); e.tap('set'); p.leave(); is_(page('C-off'), a, 'C 档 关闭: still the C settings')      # the list goes round: 关闭 is the first of 2 or 6
    e.ctl(op='card', **{'in': False}); e.sleep(1500); p.quick(); e.wheel(e.qk('saveC')); f = p.shot('no-card', e.own(0))
    p.check(not np.array_equal(f, n), 'no card: says it is saved'); e.sleep(2500); p.leave(); e.ctl(op='card', **{'in': True}); e.sleep(1500)
    # sensor cleaning: the controller's program waits for the release; stock sends nothing meanwhile (builds 96-110 kept asking)
    p.main_row(-13); e.tap('set'); e.wheel(1); p.shot('clean', e.tap('set')); e.sleep(1000); k = asks(); e.sleep(4000); p.check(asks() == k, f'sensor cleaning: {asks() - k} questions to the controller')


def p_cformat(p):
    """formatting the card in the camera keeps the C profile: the file is written again (until step 110 it was gone)"""
    e = p.e; e.on(); p.ready(); asks, page, is_ = c_tools(p); a, c, _ = c_save(p, page)
    def entry():                                                   # the directory entry of CMODE.BIN, with its time
        with open(e.sd, 'rb') as f: b = f.read(64 << 20)
        i = b.find(b'CMODE   BIN'); return b[i:i + 32] if i >= 0 else None
    t = entry(); p.check(t, 'no CMODE.BIN on the card'); e.sleep(3000)
    p.main_row(-7); e.tap('set'); p.shot('format', e.wheel(1)); e.tap('set'); e.sleep(6000); p.shot('done', e.settle()); p.leave()
    u = entry(); p.check(u, 'formatted: CMODE.BIN is gone'); p.check(u is None or u != t, 'the card was not formatted')
    e.switch('C'); e.half(); is_(page('C'), c, 'formatted: C is not the C settings'); e.switch('S'); e.half(); is_(page('S-after'), a, 'formatted: normal settings lost')


def broken_names(f, top, n, page=None):
    """rows of a menu page whose name broke into two lines: text right at the upper edge of the 34 px row (build 113)"""
    b = f[:, 9:150].max(2) > 110; y = page or [top + 34 * k for k in range(n)]      # page: tops of the rows of 快捷操作 from build 128 on
    return [k + 1 for k, t in enumerate(y) if b[t + 1:t + 6].any()]


def quick_rows(e): return [32, 66, 108, 140] if e.two else [32, 66, 108, 140, 172, 204] if e.group128 else None


def p_chinese(p):
    """the pages and the DELETE panel in Simplified Chinese (the owner's language; other texts and widths than English)"""
    e = p.e; e.on(); p.ready(); e.tap('menu'); e.wheel(e.end(-9)); f = p.shot('language', e.tap('set')); e.wheel(-2); p.shot('chosen', e.frame())
    e.tap('set', change=4000); p.shot('main', e.settle(quiet=1000)); p.close()
    f = p.open_panel(); p.panel('panel', f)
    for i in range(3 if e.three else RING): p.panel(f'panel{i + 1}', e.tap('right'))
    e.up('key_x'); p.wait_dark('released'); p.shot('info', e.tap('info')); p.close()
    p.shot('set', e.tap('set')); p.close()
    e.tap('menu'); e.wheel(6); f = p.shot('quick', e.tap('set')); p.leave(); r = broken_names(f, 34, 6, quick_rows(e)); p.check(not r, f'快捷操作: name of row {r} is too long')
    e.tap('menu'); f = e.wheel(-5); first = f
    for k in range(40):
        if k % 6 == 0: p.shot(f'menu{k:02d}', f); r = broken_names(f, 1, 7); p.check(not r, f'menu{k:02d}: name of row {r} is too long')
        f = e.wheel(1)
        if np.array_equal(f, first): break
    e.tap('menu'); p.wait_dark('MENU left')
    p.e.tap('menu')


def rows(p, name, first, step=1, n=99, k0=0):
    """from the page `first`: every row opened with SET, one wheel step, cancelled with MENU; stops back at the first row"""
    e = p.e; f = first; opened = 0; k = k0; n += k0; flips = []
    while k < n:
        p.shot(f'{name}{k:02d}', f); g = e.tap('set', change=900); y, x = (np.flatnonzero((f != g).any(ax)) for ax in ((1, 2), (0, 2)))
        if len(y) and y[-1] - y[0] < 34 and x[0] > 160 and e.menu119:                    # only this row's value changed: an on / off row, switched at once
            flips.append(k); p.shot(f'{name}{k:02d}-flip', g); p.check(np.array_equal(e.tap('set', change=900), f), f'{name}{k:02d}: SET again is not as before')
            p.check(np.array_equal(e.tap('right', change=900), g), f'{name}{k:02d}: right does not switch as SET does'); e.tap('right', change=900); opened += 1
        elif len(y):
            opened += 1; p.shot(f'{name}{k:02d}-open', g); h = e.wheel(1, change=700)
            if not np.array_equal(g, h): p.shot(f'{name}{k:02d}-turn', h)
            for _ in range(3):
                if np.array_equal(e.frame(), f): break
                e.tap('menu', change=900)
            if not np.array_equal(e.frame(), f): p.bad.append(f'{name}{k:02d}: MENU does not go back to the list'); p.shot(f'{name}{k:02d}-lost', e.frame()); return opened, k
        f = e.wheel(step); k += 1
        if np.array_equal(f, first): break
    p.flips = flips; return opened, k - k0


def p_main1(p):
    p.e.on(); p.ready(); o, k = rows(p, 'row', p.e.tap('menu'), 1, 18); p.check(k == 18 and o >= 12, f'{o} of {k} rows open')


def p_main2(p):
    p.e.on(); p.ready(); m = p.e.menu119; f = p.e.tap('menu'); p.shot('end00', f) if m else None      # the pictures keep the numbers they had
    n = 17 - m; f = p.e.wheel(-1) if m else f; o, k = rows(p, 'end', f, -1, n, int(m)); p.check(k == n and o >= 12 - m, f'{o} of {k} rows open')


def sub(p, name, back, least):
    p.e.tap('menu'); p.e.wheel(-back); o, k = rows(p, name, p.e.tap('set')); p.check(k == least, f'{name}: {k} rows, expected {least}')
    p.e.tap('menu'); p.e.tap('menu'); p.wait_dark(name + ' left')     # by MENU: after a half-press the next MENU opens the same page again


def p_quick(p):
    p.e.on(); p.ready(); m = p.shot('main', (p.e.tap('menu'), p.e.wheel(p.e.end(-3)))[1]); f = p.e.tap('set')
    p.check(np.array_equal(p.e.tap('menu'), m), 'MENU does not go back'); p.check(np.array_equal(p.e.tap('right'), f), 'right key opens something else than SET')
    p.check(np.array_equal(p.e.tap('left'), m), 'left does not go back'); p.e.tap('right')
    p.shot('page0', f); g = p.e.tap('set'); p.shot('info-layout', g); p.e.tap('menu'); p.check(np.array_equal(p.e.frame(), f), 'INFO layout: MENU does not go back')
    p.e.wheel(p.e.qk('C')); g = p.shot('c-row', p.e.tap('right')); p.e.tap('menu')
    if p.e.two: r = g[32:, 174:284].max(2).max(1) > 100; d = np.flatnonzero(np.diff(np.r_[0, r.astype(int), 0])).reshape(-1, 2); h = [int(b - a) for a, b in d if b - a > 4]; p.check(len(h) == 6 and max(h) < 20, f'list of C 档: a text does not fit its line (heights {h})')
    if not p.e.two: g = p.e.wheel(1); p.check(np.array_equal(p.e.tap('right', change=800), g), 'right on 存为 C 档 does something')
    q = p.e.wheel(p.e.qk('delete') - p.e.qk('saveC')); f = d = p.shot('delete0', p.e.tap('right')); p.check(not np.array_equal(q, d), 'DELETE page did not open'); n = 0
    if p.e.pick:                                       # the switch and twelve functions: tools/pick132test.py looks closer
        for n in range(13):
            g = p.e.tap('set', change=900); p.check(not np.array_equal(f, g), f'DELETE page place {n}: SET does nothing'); p.check(np.array_equal(p.e.tap('set', change=900), f), f'DELETE page place {n}: SET again does not change it back')
            g = p.shot(f'delete{n + 1:02d}', p.e.wheel(1)); p.check(np.array_equal(f, g) == (n == 12), f'DELETE page, wheel at place {n}'); f = g
        n = 13
    elif p.e.three:                                    # three places and a row: tools/panel3test.py looks closer
        for n in range(1, 5): f = p.shot(f'delete{n}', p.e.wheel(1)); p.check(np.array_equal(f, d) == (n == 4), f'DELETE page, wheel {n}')
        g = p.shot('delete-menu', p.e.tap('set')); p.check(not np.array_equal(f, g), 'no small menu'); p.check(np.array_equal(p.e.tap('menu'), f), 'small menu: MENU does not close it'); f = p.e.tap('down')
        g = p.shot('delete-off', p.e.tap('set')); p.check(not np.array_equal(f, g), 'the row does not switch'); p.check(np.array_equal(p.e.tap('right'), f), 'right does not switch it back'); n = 13
    while n < 13 or not p.e.three and n < 20:                                      # every row: SET changes it at once, right changes it back
        g = p.e.tap('set', change=900); p.check(not np.array_equal(f, g), f'DELETE page row {n}: SET does nothing'); p.check(np.array_equal(p.e.tap('right', change=900), f), f'DELETE page row {n}: right does not change it back')
        n += 1; f = p.e.wheel(1)
        if np.array_equal(f, d): break
        p.shot(f'delete{n:02d}', f)
    p.check(n == 13, f'DELETE page: {n} rows, expected 13')
    p.check(np.array_equal(p.e.tap('menu'), q), 'DELETE page: MENU does not go back'); p.e.tap('set'); p.e.tap('down') if p.e.three and not p.e.pick else None; p.check(np.array_equal(p.e.tap('left'), q), 'DELETE page: left does not go back')
    p.e.tap('menu'); p.check(np.array_equal(p.e.frame(), m), 'not back at the main list'); p.e.tap('menu'); p.wait_dark('MENU left')
    p.e.tap('menu'); f = p.shot('second-time', p.e.tap('set')); p.check(f.any(), 'second time: page did not open'); p.close()


def p_picture(p):
    p.e.on(); p.ready(); m = p.e.menu119
    sub(p, 'film', 5 - m, 3); p.check(not p.flips, f'film: rows {p.flips} switch at once'); sub(p, 'image', -1, 5 + m)      # the main MENU remembers its row
    p.check(p.flips == ([0, 3, 4, 5] if m else []), f'image: rows {p.flips} switch at once')
    o, k = rows(p, 'set', p.e.tap('set'), 1, 6); p.check(o >= 4, f'SET page: {o} of {k} rows open')


PARTS = dict(first=p_first, menu=p_menu, info=p_info, off=p_off, hide=p_hide, cswitch=p_cswitch, csave=p_csave, cformat=p_cformat, chinese=p_chinese, main1=p_main1, main2=p_main2, quick=p_quick, picture=p_picture)


def run_part(a, name):
    out = os.path.join(ROOT, 'work', 'uitest', sha(a.upd)); os.makedirs(out, exist_ok=True); t = time.time()
    for x in os.listdir(out):
        if x.startswith(name + '-'): os.remove(os.path.join(out, x))
    with tempfile.TemporaryDirectory(prefix='m9ui-') as d:
        with Emu(a.upd, d, cover=a.cover and f'{a.cover}.{name}') as e:
            p = Part(e, name, out)
            try: PARTS[name](p)
            except TestFail as x: p.bad.append(str(x))
            except Exception as x: p.bad.append(f'{type(x).__name__}: {x}')
            p.check(e.state()['power'] == 'on', 'camera is no longer on')
        p.bad += ['simulator log: ' + c for c in e.crashed()]
        open(os.path.join(out, name + '.log'), 'w').write(e.log())
    print(f'{name}: {p.k} pictures, {time.time() - t:.0f} s, ' + ('OK' if not p.bad else f'{len(p.bad)} BAD: ' + '; '.join(p.bad[:6])))
    return len(p.bad)


def compare(a, new):
    n = [sum(x.endswith('.png') and '-' in x for x in os.listdir(d)) if os.path.isdir(d) else 0 for d in (os.path.join(ROOT, 'work', 'uitest', sha(a.base)), new)]
    if os.path.exists(os.path.join(new, 'changed.png')): os.remove(os.path.join(new, 'changed.png'))
    if n[0] < 0.6 * n[1] or not n[1]: print(f'NOT COMPARED: the base build has {n[0]} pictures, this one {n[1]}; run tools/uitest.py on the base once, or give alltests another --base'); return 1
    old = os.path.join(ROOT, 'work', 'uitest', sha(a.base)); rows = []
    def pics(d):                                           # {part, name, how often it came before: file}: without the running number, which shifts when a step has more or fewer pictures
        o = {}
        for x in sorted(y for y in os.listdir(d) if y.endswith('.png') and '-' in y):
            k = re.sub(r'^([a-z0-9]+)-\d+-', r'\1-', x); o[k, sum(z[0] == k for z in o)] = x
        return o
    was, now = pics(old), pics(new); gone = [was[k] for k in was if k not in now]
    if gone: print(f'{len(gone)} pictures of the base build are missing here: ' + ', '.join(x[:-4] for x in gone[:12]))
    for k, x in now.items():
        q = Image.open(os.path.join(old, was[k])).convert('RGB') if k in was else None; n = Image.open(os.path.join(new, x)).convert('RGB')
        if not q or q.tobytes() != n.tobytes(): rows.append((x, q, n))
    print(f'{len(rows)} pictures differ from the base build' + (': ' + ', '.join(r[0][:-4] for r in rows[:12]) + (' …' if len(rows) > 12 else '') if rows else ''))
    if rows:
        c = 3; im = Image.new('RGB', (c * 660, (len(rows) + c - 1) // c * 250), (90, 90, 90))
        for i, (x, o, n) in enumerate(rows):
            at = (i % c * 660, i // c * 250)
            if o: im.paste(o, (at[0] + 5, at[1] + 5))
            im.paste(n, (at[0] + 330, at[1] + 5))
        im.save(os.path.join(new, 'changed.png')); print('left = base, right = new:', os.path.relpath(os.path.join(new, 'changed.png'), ROOT))
    return 0


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('upd'); ap.add_argument('--base'); ap.add_argument('--cover'); ap.add_argument('--only', choices=[*PARTS])
    ap.add_argument('--compare', action='store_true', help='only compare the pictures of the two builds'); a = ap.parse_args()
    if a.only: sys.exit(1 if run_part(a, a.only) else 0)
    bad = 0
    if not a.compare:
        ps = [subprocess.Popen([sys.executable, os.path.abspath(__file__), a.upd, '--only', n] + (['--cover', a.cover] if a.cover else [])) for n in PARTS]
        bad = sum(p.wait() != 0 for p in ps)
    if a.base: bad += compare(a, os.path.join(ROOT, 'work', 'uitest', sha(a.upd)))
    print('all OK' if not bad else f'{bad} parts BAD'); sys.exit(int(bad > 0))


if __name__ == '__main__':
    main()
