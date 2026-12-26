#!/usr/bin/env python3
"""Drive the emulator from a test: its own copy of the flash, an empty card, a free port, keys, pictures.

    from emudrive import Emu
    with Emu(upd, workdir, cover=path) as e:
        e.on(); e.down('key_x'); im = e.settle(); e.up('key_x')

Nothing here touches another emulator (own folder, own M9_FLASH, port chosen by the system). Every wait is in the camera's
own (simulated) time, so a busy computer only makes a test slower, and the simulator may run faster than real time."""
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import urllib.request

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CRASH = ('double fault', 'EXCEPTION 0x', '_cec_raise', 'illegal instruction', 'program stopped with signal',
         'cyg_hal_dcache_miss at', 'cyg_hal_icache_miss at')               # the firmware's own report of an address it has no business at (build 118's first try: button texts written to 0x28ba07ff)


class TestFail(Exception):
    pass


def make_flash(upd, d):
    os.makedirs(d, exist_ok=True)
    subprocess.run([sys.executable, os.path.join(ROOT, 'emu', 'mkflash.py'), upd, '--out', d, '--force'], check=True, stdout=subprocess.DEVNULL)


class Emu:
    def __init__(self, upd, d, cover=None, card=True, speed=4):
        self.d = os.path.abspath(d); self.cover = cover; self.speed = speed; self.p = None
        if upd: make_flash(upd, self.d)
        self.sd = os.path.join(self.d, 'sd.img') if card else ''
        with open(os.path.join(self.d, 'flash.bin'), 'rb') as f: b = f.read()
        self.menu119 = b'Hold DELETE\0' in b                              # 二次测光 is in 画质设置, no longer the last row of MENU
        self.group128 = bool(re.search(b'\xf7\x10\0\0.{12}\xe0\x10\0\0', b, re.S))      # 快捷操作: the rows INFO 页布局, DELETE 快调面板 follow each other
        self.three = b'SET: change\0' in b or b'Functions\0' in b                               # step 129: three functions in the DELETE panel, its page with three places
        self.pick = b'Functions\0' in b                              # step 132: its page is a switch and twelve functions, one to five of them in the panel
        self.two = b'Self-timer saved\n' in b                        # step 130: C 档 and 自拍档 have one row each, their lists begin 关闭, 使用当前配置
        r = re.search(b'\x02\xe1\xff\x1f\x42\xe1\xff\0\x51\x54\x08\xe1(..)\x48\xe1(..)', b, re.S)      # recall141.ps_add, which has the address in it
        self.recall = int.from_bytes(r[1] + r[2], 'little') if r else 0      # step 141: the DELETE panel opens where it was left; here is its position (its "on" 16 bytes before)
        if card and not os.path.exists(self.sd):
            subprocess.run([sys.executable, os.path.join(ROOT, 'emu', 'mksd.py'), self.sd], check=True, stdout=subprocess.DEVNULL)

    def __enter__(self):
        signal.signal(signal.SIGTERM, lambda *_: sys.exit(1))       # a stopped test also stops its simulator
        # the clock says 2026-01-15 10:00 at every start, so that pictures of two builds can be compared
        off = int(time.mktime((2026, 1, 15, 10, 0, 0, 0, 0, -1)) - time.time()); open(os.path.join(self.d, 'rtc.txt'), 'w').write(f'{off}\n')
        with socket.socket() as s: s.bind(('127.0.0.1', 0)); port = s.getsockname()[1]
        env = dict(os.environ, M9_FLASH=os.path.join(self.d, 'flash.bin')); env.pop('M9_COVER', None); env.pop('M9_STOP_AT_HALT', None)
        if self.cover: env['M9_COVER'] = self.cover
        self.u = f'http://127.0.0.1:{port}'
        self.p = subprocess.Popen([sys.executable, '-u', os.path.join(ROOT, 'emu', 'live.py'), '--port', str(port), '--sd', self.sd, '--state', self.d, '--speed', str(self.speed)],
                                  env=env, stdout=open(os.path.join(self.d, 'live.out'), 'ab'), stderr=subprocess.STDOUT)
        for _ in range(100):
            try: self.state(); return self
            except OSError: time.sleep(0.2)
        self.close(); raise TestFail('emulator did not start')

    def __exit__(self, *a):
        self.close()
        if a[0] is None and self.crashed(): raise RuntimeError('simulator log: ' + ', '.join(self.crashed()) + ' (' + self.d + '/sim.log)')

    def close(self):
        if self.p and self.p.poll() is None:
            self.p.send_signal(signal.SIGINT)                       # live.py switches the camera off and stops the simulator
            try: self.p.wait(120)
            except subprocess.TimeoutExpired: subprocess.run(['pkill', '-KILL', '-P', str(self.p.pid)]); self.p.kill(); self.p.wait()      # the simulator too, or it writes into a folder that is being removed

    def end(self, n):
        """a row of MENU counted from its end as it was until build 118 (-1 二次测光, -2 坏点屏蔽, -3 快捷操作 ...) -> wheel steps in this build"""
        return n + 1 if self.menu119 and n < -1 else n

    def qk(self, row):
        """a row of the page 快捷操作 -> wheel steps from its first one (C 档, 存 C 档, 自拍档, 存自拍档, DELETE 快调面板)"""
        if self.two: return dict(delete=1, C=2, saveC=2, T=3, saveT=3)[row]
        return (dict(delete=1, C=2, saveC=3, T=4, saveT=5) if self.group128 else dict(delete=-1, C=1, saveC=2, T=3, saveT=4))[row]

    def step(self, now, want):
        """wheel steps in the list of C 档 / 自拍档, from one choice to another: 0 关闭, 1-4 the profiles, 5 its own one"""
        o = (0, 2, 3, 4, 5, 1) if self.two else range(6); return o[want] - o[now]

    def own(self, now):
        """at the row that saves (before step 130), or at the row C 档 / 自拍档 with the choice `now`: the active settings become its own set -> the notice"""
        if self.two: self.tap('set'); n = self.step(now, 5); self.wheel(n) if n else None
        self.tap('set', change=300, quiet=50); self.sleep(500); return self.settle()

    def pull(self):
        """battery out: the simulator stops at once, nothing is stored any more"""
        subprocess.run(['pkill', '-KILL', '-P', str(self.p.pid)]); self.p.kill(); self.p.wait(); self.p = None

    def ctl(self, **c):
        urllib.request.urlopen(urllib.request.Request(self.u + '/ctl', json.dumps(c).encode(), {'Content-Type': 'application/json'}), timeout=30).read()

    def state(self): return json.loads(urllib.request.urlopen(self.u + '/state', timeout=30).read())

    def frame(self):
        d = np.frombuffer(urllib.request.urlopen(self.u + '/frame', timeout=30).read(), np.uint8).reshape(-1, 320, 3)
        return d[..., [0, 2, 1]]                                    # sent as R, B, G

    def on(self, pos='S'): self.ctl(op='switch', pos=pos)
    def switch(self, pos): self.ctl(op='switch', pos=pos)          # S, C, T (self-timer)

    def off(self, timeout=180):
        self.ctl(op='switch', pos='OFF'); t = time.time()
        while self.state()['power'] != 'off':
            if time.time() - t > timeout: raise TestFail('does not switch off')
            time.sleep(0.5)

    def down(self, k): self.ctl(op='key', name=k, down=True)
    def up(self, k): self.ctl(op='key', name=k, down=False)

    def ms(self): return self.state()['ms']

    def sleep(self, ms, limit=120):
        """let the camera run for `ms` simulated ms; fails when its clock does not move for `limit` seconds (a busy computer only makes it slow)"""
        a = last = self.ms(); t = time.time()
        while (n := self.ms()) - a < ms:
            if n != last: last, t = n, time.time()
            if time.time() - t > limit or self.state()['power'] == 'off': raise TestFail(f'the camera stands still ({n - a} of {ms} ms)')
            time.sleep(0.01)

    def settle(self, before=None, change=2500, quiet=400, timeout=20000):
        """wait until the picture differs from `before` (at most `change` ms), then until it stays the same for `quiet` ms"""
        t0 = last = self.ms(); wall = time.time()
        while before is not None and (n := self.ms()) - t0 < change and np.array_equal(self.frame(), before):
            if n != last: last, wall = n, time.time()
            if time.time() - wall > 120: raise TestFail('the camera stands still')
            time.sleep(0.01)
        f = self.frame(); t = t1 = self.ms()
        while (now := self.ms()) - t < quiet and now - t1 < timeout:
            if now != last: last, wall = now, time.time()
            if time.time() - wall > 180: raise TestFail('the camera stands still')
            time.sleep(0.015); g = self.frame()
            if not np.array_equal(f, g): f, t = g, self.ms()
        return f

    def tap(self, k, change=2500, quiet=400):
        b = self.frame(); self.down(k); self.sleep(160); self.up(k); return self.settle(b, change, quiet)

    def half(self):                                                 # half-press of the shutter button: closes any page
        self.ctl(op='release', stage='half', down=True); self.sleep(300); self.ctl(op='release', stage='half', down=False)
        return self.settle(None, quiet=600)

    def wheel(self, n, change=1500, quiet=250):
        for _ in range(abs(n)):
            b = self.frame(); self.ctl(op='wheel', steps=1 if n > 0 else -1); f = self.settle(b, change, quiet)
        return f

    def peek(self, *addrs):
        """words of the running camera"""
        get = lambda: re.findall(r'\[m9\] peek (?:0x)?([0-9a-f]+) = (?:0x)?([0-9a-f]+)', self.log()); n = len(get())
        for x in addrs: self.ctl(op='peek', addr=f'{x:x}')
        t = time.time()
        while len(g := get()) < n + len(addrs):
            if time.time() - t > 30: raise TestFail('peek does not answer')
            time.sleep(.05)
        return [int(v, 16) for _, v in g[n:n + len(addrs)]]

    def log(self): return open(os.path.join(self.d, 'sim.log'), errors='replace').read()

    def crashed(self):
        s = self.log(); return [c for c in CRASH if c in s]
