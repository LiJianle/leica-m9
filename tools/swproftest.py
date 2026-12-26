#!/usr/bin/env python3
"""C 档 and 自拍档 with a profile of their own choice (step 118). Fails on build 117.

    python3 tools/swproftest.py MOD.json [--only flow|empty|prof|off|card|boot|power|reset|page|names]

  flow   a \\CMODE.BIN of an older build still is the C profile; 当前配置存自拍档; S, C, self-timer in every order, C <-> self-timer directly
  empty  choosing 个人设定6 while it is empty saves the active settings there; a change made at that position is not kept
  prof   C uses the camera's own profile 2, without any file: slot, settings, m9-plus settings; a change there is not kept, profile 2 is not
         changed; self-timer uses profile 3; off and on with the switch at C
  off    自拍档 back to 原厂自拍 and on again while the switch is there; off and on there
  card   a new card, a card with an older file and a card with a broken file put in while the camera is on
  boot   on at the self-timer position with profile 6; on with an empty card
  power  stored by itself at the self-timer position, battery out: S as before
  reset  MENU 重设 with the switch at the self-timer position
  page   the page in Chinese: rows, both lists, the notices, SET twice, one row after the other
  names  the notice that there is no countdown; the SET row 设定用户个人设定 names 个人设定5 / 6 while in use

Settings are read from the running camera (ckeeptest); the seconds of the self-timer are parameter 9 of the controller (M9_MCU_LOG):
0 while 自拍档 is on, else those of the active settings."""
import argparse, json, os, re, struct, subprocess, sys, tempfile, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ['M9_MCU_LOG'] = '1'
import numpy as np

import ckeeptest as K
import safe115test as F
from emudrive import Emu
from pixopts import ROOT, built_image
from uitest import Part, broken_names, quick_rows

REC, CS_IN = 184, 0x38e0c
WORD_P = 0x5b000000 | 1 | 2 | 0x40 | 5 << 8 | 7 << 16                                   # m9-plus word of profile 2: AWB on, DR 2, shift 5 / 7
SECONDS = {0: 0, 1: 12, 2: 2}


class Settings(K.Settings):
    """as ckeeptest, and the profiles 2 and 3 (slots 3, 4) with values of their own, profile 2 with a m9-plus word"""
    def __init__(self, img, at=lambda a: a):
        super().__init__(img, at); self.P = {3: dict(self.B), 4: dict(self.A)}
        for s, o, v in ((3, 0x58, 600), (3, 0xc, 1), (3, 0x50, 1), (4, 0x58, 120), (4, 0xc, 2), (4, 0x50, 4)): self.P[s][o] = v

    def store(self, f, word=0xa5000002):
        r = []
        for i in range(K.N):
            if i in K.OFF: r += [(s << 12 | self.tag[i], struct.pack('<I', (self.A if s == 0 else self.P.get(s, self.ok))[K.OFF[i]])) for s in range(6)]
            elif self.tag[i] in K.FIXED: r.append((self.tag[i], K.FIXED[self.tag[i]]))
        if getattr(self, 'quick', 0): r.append((0xf904, struct.pack('<I', self.quick)))
        r += [(0xf902, bytes.fromhex('070605c5')), (0xf901, struct.pack('<I', word)), (0xf903, struct.pack('<7I', 0, 0, 0, WORD_P, 0, 0, 0x7c000001))]
        b = b''.join(struct.pack('<HH', t, len(v)) + v + bytes(-len(v) % 4) for t, v in r); n = 16 + len(b); h = struct.pack('<III', n, 0x23000, len(r)) + b
        d = struct.pack('<I', K.crc((h + bytes(4))[:n])) + h + bytes(4); assert len(d) <= 0x900, len(d); open(f, 'wb').write(d.ljust(0x900, b'\0'))


class Cam(F.Cam):
    at = None                                                                           # choice of C and of the self-timer: 0 stock, 1-4, 5 its own

    def timer(self, e, want, what):
        t = re.findall(r'mcu command 23 09 ([0-9a-f]{2})', e.log()); self.ok(t and int(t[-1], 16) == want, f'{what}: self-timer {int(t[-1], 16) if t else None} s' + ('' if t and int(t[-1], 16) == want else f', expected {want}'))

    def to(self, e, pos, want, what, slot=None):
        e.switch(pos); e.half(); self.same(self.now(e), want, what)
        if slot is not None: a = self.active(e)[1]; self.ok(a == slot, f'{what}: slot {a}')

    def save(self, e, p, row, what, taken=True):
        p.quick(); e.wheel(e.qk(row)); f = p.shot(what, e.own(self.at[row[-1]])); e.sleep(3500); p.leave(); self.at[row[-1]] = 5 if taken else self.at[row[-1]]; return f

    def choose(self, e, p, row, steps, what):                                           # steps in the order 关闭, 1-4, its own one
        now = self.at[row]; self.at[row] = (now + steps) % 6; n = e.step(now, self.at[row]) if e.two else steps
        p.quick(); e.wheel(e.qk(row)); e.tap('set'); p.shot(what, e.wheel(n)); e.tap('set'); f = p.shot(what + '-row', e.settle()); p.leave(); return f

    def recs(self, C, T, what):
        g = self.file('CMODE.BIN'); w = (C or bytes(REC)) + (T or bytes(REC)); self.ok(g == w, f'{what}: the file' + ('' if g == w else ' is missing' if g is None else f' is wrong ({len(g)} bytes; C {g[:REC] == w[:REC]}, self-timer {g[REC:] == w[REC:]})'))


def change(c, e, p):                                                                     # 自动回放 one step back, as a change of a setting
    c.review(p); return {0x50: c.now(e)[0x50]}


def flow(c, P):
    B = c.st.B
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); c.same(a, c.st.A, 'S at start'); p.close(); c.timer(e, 12, '自拍档 off')
        c.to(e, 'C', B, 'C: the profile of the older file', 0); c.to(e, 'T', a, 'self-timer, never set: as S', 0); c.timer(e, 12, 'self-timer, never set'); c.to(e, 'S', a, 'S')
        d = change(c, e, p); t = {**a, **d}; c.save(e, p, 'saveT', 'saved'); c.timer(e, 0, '自拍档 on, switch at S'); f = c.file('CMODE.BIN'); c.ok(f and len(f) == 2 * REC and f[:REC] == F.profile(c.st), 'the file: the C record as before, a second one')
        e.tap('menu'); p.leave(); c.review(p); s = c.now(e); c.ok(s[0x50] != t[0x50], 'S changed after saving')
        for x, w in (('T', t), ('C', B), ('S', s), ('C', B), ('T', t), ('S', s)): c.to(e, x, w, f'-> {x}', 0)
        e.off()
    c.store = c.st.stored(c.nv)[0]; c.ok(all(c.store[o] == s[o] for o in c.st.A), 'stored: the S settings')


def empty(c, P):
    B = c.st.B
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); p.close(); c.choose(e, p, 'T', -1, 'empty'); e.sleep(4000); f = c.file('CMODE.BIN'); c.ok(f and len(f) == 2 * REC and f[:REC] == F.profile(c.st) and f[REC:REC + 4] == f[:4], '个人设定6 chosen while empty: saved')
        c.timer(e, 0, 'chosen'); d = change(c, e, p); s = {**a, **d}; c.to(e, 'T', a, 'self-timer: the settings of that moment', 0)
        x = change(c, e, p); c.ok(x[0x50] != a[0x50], 'a change at the self-timer position'); c.to(e, 'C', B, 'C after it', 0); c.to(e, 'T', a, 'self-timer again: the saved one', 0); c.to(e, 'S', s, 'S: with its own change', 0)


def prof(c, P):
    st = c.st; PW = dict(awb=1, dr=2, wbs_a=5, wbs_g=7)
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); c.same(a, st.A, 'S at start'); p.close(); o = c.active(e)[0]; c.file_is('CMODE.BIN', None, 'no file on the card')
        c.choose(e, p, 'C', 2, 'c2'); c.choose(e, p, 'T', 3, 't3'); e.sleep(3500); c.timer(e, 0, '自拍档 on')
        c.to(e, 'C', {**st.P[3], **PW}, 'C: profile 2', 3); f = p.shot('info-C', e.tap('info')); p.close()
        d = change(c, e, p); c.ok(c.active(e)[1] == 0 and d[0x50] != st.P[3][0x50], 'a change at C leaves the profile'); g = c.peek(e, [o + 3 * 0xac + x for x in st.A]); c.ok(all(g[o + 3 * 0xac + x] == v for x, v in st.P[3].items()), 'profile 2 itself is not changed')
        c.to(e, 'T', st.P[4], 'self-timer: profile 3', 4); c.to(e, 'C', {**st.P[3], **PW}, 'C again: profile 2 as it was', 3); c.to(e, 'S', a, 'S as before', 0); g = p.shot('info-S', e.tap('info')); c.ok(not np.array_equal(f, g), 'the INFO page names the profile'); p.close()
        e.switch('C'); e.half(); e.off()
    c.store_is('switched off at C: the S settings are stored'); c.file_is('CMODE.BIN', None, 'nothing was written to the card')
    with Emu(None, c.d) as e:
        p = P(e); e.on('C'); p.ready(); e.half(); c.same(c.now(e), {**st.P[3], **PW}, 'on at C: profile 2'); c.timer(e, 0, 'on'); c.to(e, 'S', a, 'S', 0)


def off(c, P):
    st = c.st
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); p.close(); c.choose(e, p, 'T', 3, 't3'); e.sleep(3500); c.to(e, 'T', st.P[4], 'self-timer: profile 3', 4)
        c.choose(e, p, 'T', -3, 'off'); c.same(c.now(e), a, '原厂自拍 while there: S'); c.timer(e, 12, '原厂自拍'); c.choose(e, p, 'T', 3, 't3b'); e.sleep(3500); c.same(c.now(e), st.P[4], 'chosen again there'); c.timer(e, 0, 'chosen again'); e.off()
    c.store_is('switched off at the self-timer position: the S settings are stored')
    with Emu(None, c.d) as e: p = P(e); e.on('T'); p.ready(); e.half(); c.same(c.now(e), st.P[4], 'on at the self-timer position: profile 3'); c.timer(e, 0, 'on'); c.to(e, 'S', a, 'S', 0)


def card(c, P):
    st = c.st; B = F.profile(st); B2 = B[:12] + struct.pack('<43I', *(st.P[4].get(4 * i, 0) for i in range(43)))
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); p.close(); c.save(e, p, 'saveT', 'saved'); f = c.file('CMODE.BIN'); T = f[REC:]; c.recs(B, T, 'saved'); c.ok(T[:4] == B[:4], 'the self-timer record')
        c.change(e, {}); c.recs(B, T, 'new card: both written'); c.change(e, {'CMODE.BIN': B2}); c.recs(B2, T, 'card with an older file: its C record, ours for the self-timer')
        c.to(e, 'C', st.P[4], 'C: from that card'); c.to(e, 'T', a, 'self-timer: kept'); c.to(e, 'S', a, 'S')
        c.change(e, {'CMODE.BIN': B[:100]}); c.recs(B2, T, 'card with a broken file: written anew'); e.off()


def boot(c, P):
    st = c.st; B2 = F.profile(st)[:12] + struct.pack('<43I', *(st.P[4].get(4 * i, 0) for i in range(43)))
    with Emu(None, c.d, cover=c.cover) as e: p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); p.close(); c.save(e, p, 'saveT', 'saved'); T = c.file('CMODE.BIN')[REC:]; c.change(e, {'CMODE.BIN': B2 + T}); e.off()
    with Emu(None, c.d) as e: p = P(e); e.on('T'); p.ready(); e.half(); c.same(c.now(e), a, 'on at the self-timer position'); c.timer(e, 0, 'on, the file is read'); c.to(e, 'C', st.P[4], 'C'); e.switch('S'); e.half(); e.off()
    c.swap({})
    with Emu(None, c.d) as e:
        p = P(e); e.on(); p.ready(); c.file_is('CMODE.BIN', None, 'on with an empty card: nothing to write'); c.timer(e, 12, 'nothing for the self-timer position'); c.to(e, 'C', a, 'C: as S'); c.to(e, 'T', a, 'self-timer: as S'); e.switch('S'); e.half()
        c.change(e, {'CMODE.BIN': B2 + T}); c.timer(e, 0, 'the card again'); c.to(e, 'C', st.P[4], 'the card again: C')


def power(c, P):                                                                        # K.WAIT patched: the camera stores its settings by itself soon
    st = c.st
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); p.close(); c.choose(e, p, 'T', 2, 't2'); e.switch('T'); e.sleep(1500); e.half(); b = c.now(e); c.same(b, st.P[3], 'self-timer: profile 2'); t = time.time(); c.review(p)
        e.sleep(12000); c.ok(os.stat(c.nv).st_mtime > t, 'the camera has stored its settings by itself'); c.store_is('stored at the self-timer position: the S settings'); c.ok(c.now(e)[0x50] != b[0x50], 'goes on with the change'); e.pull()
    with Emu(None, c.d) as e: p = P(e); e.on(); p.ready(); c.same(c.now(e), a, 'battery out at the self-timer position, on at S'); c.to(e, 'T', st.P[3], 'self-timer: profile 2', 3)


def reset(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); p.close(); c.save(e, p, 'saveT', 'saved'); e.switch('T'); e.half(); p.main_row(-14); p.shot('ask', e.tap('set')); e.tap('left'); p.shot('done', e.tap('set')); e.sleep(2500); e.settle(); p.close()
        c.to(e, 'S', K.FACTORY, '重设 at the self-timer position, then S: factory values'); c.to(e, 'T', a, 'self-timer: the saved profile'); c.to(e, 'C', c.st.B, 'C: the saved profile')


def chinese(e, p): e.on(); p.ready(); e.tap('menu'); e.wheel(e.end(-9)); e.tap('set'); e.wheel(-2); e.tap('set', change=4000); e.settle(quiet=1000); p.row = e.end(-9); p.close()


def page130(c, e, p, f):
    """step 130: both rows; 关闭, 使用当前配置, 1-4; the same settings saved again and again, every time with the notice"""
    def press(k): e.tap(k, change=300, quiet=50); e.sleep(500); return e.settle(quiet=50)
    note = lambda g: g[:30, 200:310].max() < 100; q = {}
    for k, n in enumerate('CT'):
        g = e.wheel(e.qk('C') if k == 0 else 1); L = [p.shot(f'list-{n}', e.tap('set'))] + [p.shot(f'list-{n}{i}', e.wheel(1)) for i in range(1, 6)]
        c.ok(len({x.tobytes() for x in L}) == 6 and np.array_equal(e.wheel(1), L[0]), f'{n}: six lines, then round'); c.ok(not L[0][236:, 165:].max() > 60, f'{n}: the list ends above the edge of the screen'); c.ok(np.array_equal(press('menu'), g), f'{n}: MENU closes the list, nothing changed')
        a = p.shot(f'saved-{n}', e.own(0)); c.ok(note(a), f'{n}: the notice'); q[n] = p.shot(f'row-{n}', press('set')); c.ok(not note(q[n]) and not np.array_equal(q[n], g), f'{n}: SET closes the notice, nothing else')
        h = p.shot(f'again-{n}', press('set')); c.ok(not np.array_equal(h, q[n]) and not note(h), f'{n}: SET at once: the list opens'); b = press('set'); c.ok(np.array_equal(a, b), f'{n}: SET again: saved again, the notice'); e.sleep(4000); c.ok(np.array_equal(e.settle(), q[n]), f'{n}: the notice goes away by itself')
        q[n + 'n'] = a
    c.ok(not np.array_equal(q['Cn'], q['Tn']), 'each with its own notice'); v = lambda y: q['T'][y + 4:y + 30, 165:310]; A, B = (v(y).max(2) > 110 for y in (108, 140)); c.ok(A.sum() > 200 and (A != B).sum() < 0.1 * A.sum(), 'both rows say the same: 已存配置')      # another ground: a few soft edges differ


def page(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); chinese(e, p); f = p.shot('page', p.quick()); r = broken_names(f, 34, 6, quick_rows(e)); c.ok(not r, f'names of the rows fit {r}'); c.ok((f[208:234, 10:150].max() > 110) != e.two, 'two rows' if e.two else 'six rows')
        if e.two: return page130(c, e, p, f)
        for k, n in ((1, 'C'), (2, 'T')):
            e.wheel(e.qk('C') if k == 1 else 2); g = p.shot(f'list-{n}', e.tap('set')); h = p.shot(f'list-{n}-last', e.wheel(-1)); c.ok(not h[236:, 165:].max() > 60, f'{n}: the list ends above the edge of the screen')
            if k == 1: e.tap('menu')
        def set_(): e.tap('set', change=300, quiet=50); e.sleep(500); return e.settle(quiet=50)
        if e.group128: q = p.shot('T-on', set_()); c.ok(q[:30, 200:310].max() > 100, 'the empty one chosen: no notice'); n = None                        # step 128
        else: n = p.shot('empty-saved', set_()); q = p.shot('T-on', set_()); c.ok(not np.array_equal(n, q) and q[:30, 200:310].max() > 100, 'SET closes the notice, nothing else')
        g = p.shot('list-again', set_()); c.ok(not np.array_equal(g, q), 'SET at once: the list opens'); e.tap('menu'); c.ok(np.array_equal(e.settle(), q), 'MENU closes it'); e.wheel(1); a = p.shot('saved-T', set_()); c.ok(a[:30, 200:310].max() < 100 if n is None else np.array_equal(a, n), 'the notice from the row that saves'); g = set_(); p.shot('T-saved', g); c.ok(np.array_equal(set_(), g), 'SET again at once: not saved a second time')
        e.wheel(-2); b = p.shot('saved-C', set_()); c.ok(not np.array_equal(a, b) and not np.array_equal(b, g), 'the other row right after it: saved, with its own notice'); e.sleep(4000); h = p.shot('both', e.settle()); c.ok(not np.array_equal(b, h), 'the notice goes away by itself')


def names(c, P):
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); chinese(e, p); val = lambda f: f[204:236, 165:310]; p.quick(); e.wheel(e.qk('T')); e.tap('set'); e.wheel(e.step(0, 1)); e.tap('set', change=300, quiet=50); e.sleep(500); a = p.shot('direct', e.settle(quiet=50)); e.sleep(3500); b = p.shot('T-1', e.settle()); c.ok(np.array_equal(a, b) if e.group128 else not np.array_equal(a, b), 'the first profile at 自拍档: ' + ('no notice' if e.group128 else 'a notice'))
        e.tap('set'); e.wheel(1); g = e.tap('set'); e.sleep(500); c.ok(np.array_equal(g, p.shot('T-2', e.settle())), 'another one: none'); e.tap('set'); e.two and e.wheel(-1); e.wheel(-1); e.wheel(-1); e.two or e.wheel(-1); p.leave(); c.at['T'] = 2
        c.save(e, p, 'saveT', 'saved'); s = val(p.shot('set-S', e.tap('set'))); p.close(); e.switch('T'); e.half(); t = val(p.shot('set-T', e.tap('set'))); e.wheel(-1); p.shot('set-T-list', e.tap('set')); p.close(); e.switch('C'); e.half(); w = val(p.shot('set-C', e.tap('set'))); p.close()
        W = [int(np.ptp(np.where(x.max(2).max(0) > 110)[0])) for x in (s, t, w)]; c.ok(W[0] < 20 and W[1] > 40 and W[2] > (20 if e.two else 60) and not np.array_equal(t, w), f'SET, last row: - at S, 个人设定6 / 5 at the other two (widths {W})')
        e.switch('S'); e.half(); x = val(e.tap('set')); c.ok(np.ptp(np.where(x.max(2).max(0) > 110)[0]) < 20, 'S again: -'); p.close()


def fail(c, P):                                                                          # a card with a self-timer record only; the write of a new one fails
    T = F.profile(c.st)
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); e.on(); p.ready(); e.tap('set'); a = c.now(e); p.close(); e.two or c.choose(e, p, 'T', -1, 'own'); c.to(e, 'T', c.st.B, 'self-timer: the profile on the card'); c.to(e, 'S', a, 'S'); f = c.save(e, p, 'saveT', 'failed'); c.ok(c.peek(e, [c.left])[c.left] == 0, 'the write failed'); c.recs(None, T, 'on the card: the old one')
        c.to(e, 'T', c.st.B, 'self-timer: the old profile'); c.to(e, 'S', a, 'S'); g = c.save(e, p, 'saveT', 'saved'); c.ok(not np.array_equal(f, g), 'the notice of the failed one is another one'); c.to(e, 'T', a, 'saved without a fault: the settings of S'); x = c.file('CMODE.BIN'); c.ok(x[:REC] == bytes(REC) and x[REC:] != T and x[REC:REC + 8] == T[:8], 'the new one is on the card')


def panel(c, P):                                                                         # 个人设定 shown in the DELETE panel: the left neighbour of 曝光补偿
    with Emu(None, c.d, cover=c.cover) as e:
        p = P(e); chinese(e, p); c.save(e, p, 'saveT', 'saved-T'); c.save(e, p, 'saveC', 'saved-C'); p.places(1, 13, 0) if e.three else (p.delete_page(), e.wheel(-1), e.tap('set')); p.close(); G = {}
        for x in 'STC': e.switch(x); e.half(); f = p.open_panel(); f = p.shot(f'panel-{x}', e.tap('left') if e.pick else f); e.up('key_x'); e.sleep(800); p.close(); G[x] = (f[112:156, 90:230] if e.three else f[128:165, :90]).max(2) > 100
        W = [int(np.ptp(np.where(G[x].any(0))[0])) for x in 'STC']; c.ok((not np.array_equal(G['S'], G['T']) and not np.array_equal(G['S'], G['C']) if e.two else W[0] < (80 if e.three else 30) < min(W[1:])) and not np.array_equal(G['T'], G['C']), f'the panel names the profile: - at S, 个人设定6 / 5 (widths {W})')


CASES = dict(prof=prof, off=off, card=card, flow=flow, boot=boot, empty=empty, power=power, reset=reset, page=page, names=names, fail=fail, panel=panel)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--only', choices=CASES); ap.add_argument('--cover'); a = ap.parse_args()
    if not a.only:
        from concurrent.futures import ThreadPoolExecutor
        run = lambda k: subprocess.run([sys.executable, __file__, a.mod, '--only', k] + (['--cover', a.cover] if a.cover else []), stdout=subprocess.PIPE, text=True)
        with ThreadPoolExecutor(6) as x: P = list(x.map(run, CASES))
        for p in P: print(p.stdout, end='')
        n = sum(p.returncode != 0 for p in P); print('swproftest:', f'{n} BAD' if n else 'OK'); sys.exit(n)
    m = json.load(open(a.mod)); st = Settings(built_image(m)); t = time.time(); out = os.path.join(ROOT, 'work', 'tests', 'swprof', os.path.basename(a.mod)[:-5]); os.makedirs(out, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='m9sw-') as d:
        if a.only == 'power': m['patches'].append(dict(file='BF547', addr=hex(st.wait), orig=K.WAIT[1].hex(), new=K.WAIT[2].hex(), note='EMULATOR ONLY'))
        left = F.failing(m, a.mod, bytes(4), 1, st.at(F.FWRITE)) if a.only == 'fail' else None
        if a.only == 'fail' and '第 130 步' in m['name']: st.quick = 0xa7700fff      # the self-timer position has its own set already
        c = Cam(st, K.emu_build(a.mod, m, d), os.path.join(d, 'cam'), {'CMODE.BIN': bytes(REC) + F.profile(st)} if a.only == 'fail' else {'CMODE.BIN': F.profile(st)} if a.only in ('flow', 'empty', 'card', 'boot', 'reset', 'names') else {}); c.left = left; c.cover = a.cover and f'{a.cover}.{a.only}'
        c.at = dict(C=5 if a.only in ('flow', 'empty', 'card', 'boot', 'reset', 'names') else 0, T=5 if getattr(st, 'quick', 0) else 0)
        try: CASES[a.only](c, lambda e: Part(e, a.only, out))
        except Exception as x: c.ok(False, f'{type(x).__name__}: {x}')
    print(f'{a.only}: ' + (f'{len(c.bad)} WRONG' if c.bad else 'OK') + f' ({time.time() - t:.0f} s)'); sys.exit(1 if c.bad else 0)


if __name__ == '__main__': main()
