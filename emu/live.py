#!/usr/bin/env python3
"""Interactive M9 emulator: the real firmware (BF547 program) in the simulator, shown in a browser
page with the camera's buttons, thumbwheel, main switch, shutter speed dial, shutter release, lens,
battery, bottom plate and SD card.

    python3 emu/live.py [--port 8770] [--sd emu/work/sd.img] [--speed 1] [--state emu/work/live]

then open http://127.0.0.1:8770/ . The page and this server only talk to each other on this
computer (127.0.0.1).

A second emulator needs its own --state folder and --port; its flash (flash.bin) and card (sd.img) are then in that folder too,
unless M9_FLASH / --sd say otherwise. Two emulators on one flash are refused. M9_SCENE=photo.dng: the shutter takes pictures of
that scene (emu/capture.py).

The simulator (emu/run.sh) runs in live mode (see m9_tick in emu/m9hle.c): it reads one command
per line from a pipe and writes the framebuffer and its talk with the top-cover controller to
another. This server plays the top-cover controller's part for the controls on the top of the
camera, by sending the messages the real controller sends:

    main switch   OFF -> S/C/self-timer   starts the simulator (power on)
                  -> OFF                  a0 (the camera saves its settings and switches off)
    shutter speed dial                    c3 lo hi flags (speed shown on the INFO screen)
    release       half press / let go     90 01 00 00 / 90 00 00 00
                  full press / let go     90 03 00 00 / 90 08 00 00
                  self-timer              90 02 n 00, 90 04 n-1 00 ... every second, then release;
                                          90 05 (2 bytes) closes the countdown window
    lens          6-bit code              c0 code (the camera answers with the lens data)
    battery       percent                 c1 n

Files kept between runs in emu/work/live/: nvram.bin (the controller's memory, where the camera
keeps its settings), rtc.txt (the clock offset if the date is set in the menu), sim.log.
"""
import argparse
import fcntl
import json
import math
import os
import signal
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PAGE = os.path.join(ROOT, "emu", "live", "index.html")
STATE_DIR = os.path.join(ROOT, "emu", "work", "live")


def set_state_dir(path):
    global STATE_DIR
    STATE_DIR = os.path.abspath(path)
def flash_path():
    """the flash image this emulator works on (emu/run.sh: M9_FLASH, or the default one)"""
    return os.path.abspath(os.environ.get("M9_FLASH") or os.path.join(ROOT, "emu", "work", "flash.bin"))


FW_STOCK = os.path.join(ROOT, "work", "unpacked", "BF547")
W, H = 320, 240

# The shutter speed dial, in order around the dial. (label, c3 value, unit)
#   unit 0: "<v>s", 1: "<v/10>.<v%10>s", 3: "1/<v>s"
DIAL = [("A", None, None), ("1/4000", 4000, 3), ("1/2000", 2000, 3), ("1/1000", 1000, 3),
        ("1/500", 500, 3), ("1/250", 250, 3), ("⚡ 1/180", 180, 3), ("1/125", 125, 3),
        ("1/60", 60, 3), ("1/30", 30, 3), ("1/15", 15, 3), ("1/8", 8, 3), ("1/4", 4, 3),
        ("1/2", 2, 3), ("1s", 1, 0), ("2s", 2, 0), ("4s", 4, 0), ("8s", 8, 0), ("B", None, None)]
# what the camera's meter "measures" in A (the controller computes it on the real camera)
METERED = [d for d in DIAL if d[1]] + [("16s", 16, 0), ("32s", 32, 0)]
SWITCH = ["OFF", "S", "C", "T"]          # T: self-timer


def lenses():
    """The lens table (64-byte entries at 0xe4180): code, name, full name."""
    out = [{"code": 0, "name": "Uncoded", "full": "no 6-bit code"}]
    tab = b""
    # the program the emulator runs: emu/run.sh copies it out of the flash "app" partition
    for path in (os.path.join(os.path.dirname(flash_path()), "app.bin"), FW_STOCK):
        try:
            with open(path, "rb") as f:
                f.seek(0xE4180 - 0x20000)
                tab = f.read(64 * 64)
            break
        except OSError:
            pass
    if len(tab) < 64 * 64:
        return out
    if tab[0x13:0x1A] != b"Uncoded":
        return out                       # another firmware version: only "Uncoded"
    for k in range(1, 64):
        e = tab[k * 64:(k + 1) * 64]
        name = e[0x13:0x23].split(b"\0")[0].decode("latin-1")
        if not name:
            break
        full = e[0x23:0x40].split(b"\0")[0].decode("latin-1")
        out.append({"code": e[4], "name": name, "full": full})
    return out


def speed_bytes(value, unit, mode):
    """c3 message: mode 0 A, 1 M, 2 Bulb."""
    flags = mode | (unit << 6)
    return bytes((0xC3, value & 0xFF, value >> 8, flags))


class Camera:
    def __init__(self, args):
        self.args = args
        self.lock = threading.RLock()
        self.cond = threading.Condition(self.lock)
        self.proc = None
        self.cmd_w = None
        self.frame = bytes(W * H * 3)
        self.seq = 0
        self.power = "off"               # off, booting, on, stopping
        self.switch = "OFF"
        self.dial = 0
        self.metered = [m[0] for m in METERED].index("1/125")
        self.lens = 0
        self.battery = 100
        self.plate = True
        self.card = bool(args.sd)
        self.timer_secs = 12
        self.half = False
        self.full = False
        self.countdown = 0
        self.gen = 0                     # cancels pending self-timer / continuous steps
        self.key_t = {}                  # when each held button went down
        self.state_sent = False          # the controls' state went to the camera after power-on
        self.log = []; self.asks = 0                       # asks: how often the switch port was read (tools/uitest.py cmode)
        self.lens_list = lenses()
        self.panel = None                # LCD panel [brightness, contrast] registers
        self.sim_ms = 0                  # the simulator's clock (starts at 0 with every switching on)
        self.sound = []                  # beeper changes [n, simulated ms, Hz or 0, loud]
        self.sound_n = 0

    # -- simulator process ------------------------------------------------------------------
    def note(self, text):
        with self.lock:
            self.log.append(time.strftime("%H:%M:%S ") + text)
            del self.log[:-80]; self.asks += '32 e0 03' in text

    def start(self):
        with self.lock:
            if self.proc:
                return
            os.makedirs(STATE_DIR, exist_ok=True)
            cmd_r, cmd_w = os.pipe()
            out_r, out_w = os.pipe()
            env = dict(os.environ)
            env.update(M9_LIVE_IN=str(cmd_r), M9_LIVE_OUT=str(out_w), M9_LIVE_SPEED=str(self.args.speed),
                       M9_QUIET_SLOTS="1", M9_QUIET_MMR="1",
                       M9_NVRAM=os.path.join(STATE_DIR, "nvram.bin"),
                       M9_RTC=os.path.join(STATE_DIR, "rtc.txt"))
            env.pop("M9_MAX_INSNS", None)
            if self.args.sd:
                env["M9_SD"] = self.args.sd
            gpio = []
            if not self.plate:
                gpio.append("A15=0")
            if gpio:
                env["M9_GPIO"] = ",".join(gpio)
            log = open(os.path.join(STATE_DIR, "sim.log"), "ab")
            log.write(f"\n==== start {time.ctime()}\n".encode())
            log.flush()
            self.proc = subprocess.Popen(["sh", os.path.join(ROOT, "emu", "run.sh")], env=env,
                                         stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                         pass_fds=(cmd_r, out_w), cwd=ROOT,
                                         start_new_session=True)     # Ctrl-C is for this server: it switches the camera off properly
            log.close()
            os.close(cmd_r)
            os.close(out_w)
            self.cmd_w = os.fdopen(cmd_w, "w", buffering=1)
            self.power = "booting"
            self.sim_ms = 0
            self.state_sent = False
            self.half = self.full = False
            self.countdown = 0
            self.gen += 1
            self.note("power on: simulator started")
            threading.Thread(target=self.reader, args=(out_r, self.proc), daemon=True).start()
            if not self.card:
                self.send("c 0")
            threading.Timer(8.0, self.send_state, args=(self.proc,)).start()

    def reader(self, fd, proc):
        f = os.fdopen(fd, "rb")
        while True:
            h = f.read(5)
            if len(h) < 5:
                break
            n = int.from_bytes(h[1:5], "little")
            data = f.read(n)
            kind = h[:1]
            if kind == b"F" and len(data) == W * H * 3:
                with self.cond:
                    self.frame = data
                    self.seq += 1
                    if self.power == "booting":
                        self.power = "on"
                    self.cond.notify_all()
            elif kind == b"C":
                self.on_command(data, proc)
            elif kind == b"N":
                self.sim_ms = int(data)
            elif kind == b"T" and data == b"off":
                self.note("the camera switched itself off")
            elif kind == b"P":
                with self.lock:
                    self.panel = [int(v) for v in data.split()]
            elif kind == b"B":
                t, hz, loud = data.split()
                with self.cond:
                    self.sound_n += 1
                    self.sound.append([self.sound_n, float(t), int(hz), int(loud)])
                    del self.sound[:-64]
                    self.cond.notify_all()
        proc.wait()
        with self.cond:
            if self.proc is proc:
                was = self.power
                self.proc = None
                self.cmd_w = None
                self.power = "off"
                self.panel = None
                self.frame = bytes(W * H * 3)
                self.seq += 1
                self.cond.notify_all()
                if self.switch != "OFF" and was == "stopping":
                    self.start()         # switched back on while it was shutting down
                elif self.switch != "OFF":
                    # auto power-off: on the real camera a touch of the release wakes it up
                    self.note("simulator stopped (press the release to switch on again)")

    def on_command(self, data, proc):
        text = data.hex(" ")
        if data[:1] in (b"\x29", b"\x28"):
            return                       # memory reads/writes: too many to show
        self.note("camera → controller: " + text)
        if data[:2] == b"\x13\x00":      # the camera is up: tell it what the controls are set to
            self.send_state(proc)

    def send(self, line):
        with self.lock:
            if not self.cmd_w:
                return False
            try:
                self.cmd_w.write(line + "\n")
                return True
            except (BrokenPipeError, ValueError):
                return False

    def message(self, b, what=""):
        self.note("controller → camera: " + b.hex(" ") + (f"  ({what})" if what else ""))
        return self.send("m " + b.hex())

    def send_state(self, proc=None):
        with self.lock:
            if not self.proc or (proc is not None and proc is not self.proc) or self.state_sent:
                return
            self.state_sent = True
            self.send_switch()
            self.message(bytes((0xC1, self.battery)), f"battery {self.battery}%")
            self.message(bytes((0xC0, self.lens_list[self.lens]["code"])), "lens " + self.lens_list[self.lens]["name"])
            self.send_dial()

    def send_dial(self):
        """message c3 for the display, and what the camera finds when it reads the dial in the controller's memory (command 32, step 122)"""
        label, v, unit = DIAL[self.dial]
        tv = 0 if not v else round(2 * math.log2(v if unit == 3 else 1 / v)) * 128
        self.send(f"d {dict(A=0, B=2).get(label, 1)} {tv & 0xffff}")
        if label == "A":
            ml, mv, mu = METERED[self.metered]
            self.message(speed_bytes(mv, mu, 0), "A " + ml)
        elif label == "B":
            self.message(speed_bytes(0, 0, 2), "B")
        else:
            self.message(speed_bytes(v, unit, 1), "M " + label)

    def stop(self, wait=90.0):
        with self.lock:
            proc = self.proc
            if not proc:
                return
            self.power = "stopping"
            self.gen += 1
            self.message(b"\xa0", "main switch OFF")
        try:
            proc.wait(3)
            return
        except subprocess.TimeoutExpired:
            pass
        # After a release without a scene (M9_SCENE) the capture task waits for a picture that never
        # comes and does not answer the shutdown, so the power manager retries every 2 s for about two
        # minutes before it switches off anyway. Run the simulator flat out until then, so the
        # camera still saves its settings.
        self.note("the camera is waiting for its capture task (a release without a scene): fast-forwarding the shutdown")
        self.send("s 0")
        try:
            proc.wait(wait)
        except subprocess.TimeoutExpired:
            self.note("the camera did not switch off in time: stopping the simulator")
            proc.send_signal(signal.SIGTERM)
            try:
                proc.wait(3)
            except subprocess.TimeoutExpired:
                proc.kill()

    # -- controls ---------------------------------------------------------------------------
    def after(self, delay, fn, gen):
        def run():
            with self.lock:
                if gen == self.gen:
                    fn()
        t = threading.Timer(delay, run)
        t.daemon = True
        t.start()

    def send_switch(self):
        """the controller's port P0 lines of the main switch (read by the camera with command 32, step 96): bit 1 low = S,
        bit 2 low = C, bit 0 low = self-timer. Until 2026-12-22 C and self-timer were the wrong way round here and in the
        firmware's step 96, so every test passed and the C profile never came on in the real camera."""
        self.send("b %02x" % {"S": 0xfd, "C": 0xfb, "T": 0xfe}.get(self.switch, 0xff))

    def set_switch(self, pos):
        if pos not in SWITCH:
            return
        old, self.switch = self.switch, pos
        self.note(f"main switch {old} → {pos}")
        self.send_switch()
        if pos == "OFF":
            threading.Thread(target=self.stop, daemon=True).start()
        elif not self.proc:
            self.start()

    def release(self, stage, down):
        with self.lock:
            if self.switch == "OFF":
                return
            if not self.proc:
                if down:
                    self.start()       # wakes the camera after auto power-off
                return
            if stage == "half":
                if down and not self.half:
                    self.half = True
                    self.message(b"\x90\x01\x00\x00", "half press")
                elif not down and self.half and not self.full:
                    self.half = False
                    self.message(b"\x90\x00\x00\x00", "half press let go")
                return
            # full press
            if down:
                if self.countdown:     # a second press stops the self-timer
                    self.gen += 1
                    self.countdown = 0
                    self.message(b"\x90\x05", "self-timer stopped")
                    self.message(b"\x90\x00\x00\x00", "release let go")
                    return
                if not self.half:
                    self.half = True
                    self.message(b"\x90\x01\x00\x00", "half press")
                self.full = True
                if self.switch == "T":
                    self.self_timer()
                else:
                    self.message(b"\x90\x03\x00\x00", "release")
                    if self.switch == "C":
                        self.after(0.5, self.continuous, self.gen)
            else:
                if not self.full:
                    return
                self.full = False
                if self.switch == "T" and self.countdown:
                    return             # the countdown goes on by itself
                self.gen += 1
                self.message(b"\x90\x08\x00\x00", "release let go")
                self.half = False
                self.message(b"\x90\x00\x00\x00", "half press let go")

    def continuous(self):
        if not self.full or self.switch != "C":
            return
        self.message(b"\x90\x08\x00\x00", "next frame")
        self.message(b"\x90\x03\x00\x00", "release")
        self.after(0.5, self.continuous, self.gen)

    def self_timer(self):
        n = self.timer_secs
        self.countdown = n
        self.message(bytes((0x90, 0x02, n, 0)), f"self-timer {n} s")
        gen = self.gen

        def tick():
            self.countdown -= 1
            if self.countdown > 0:
                self.message(bytes((0x90, 0x04, self.countdown, 0)), f"self-timer {self.countdown} s")
                self.after(1.0, tick, gen)
            else:
                self.message(b"\x90\x03\x00\x00", "self-timer: release")
                self.after(0.3, end, gen)

        def end():
            self.message(b"\x90\x08\x00\x00", "release let go")
            self.half = self.full = False
            self.message(b"\x90\x00\x00\x00", "half press let go")
            # on the camera the countdown window goes when the picture is taken; without a scene
            # nothing is taken here, so close it the way a cancelled self-timer does
            self.message(b"\x90\x05", "close the countdown")

        self.after(1.0, tick, gen)

    def control(self, c):
        op = c.get("op")
        with self.lock:
            if op == "key":
                # the keypad driver scans some time after the pin interrupt: a click of a few
                # milliseconds would be over before it looks, so hold every press >= 150 ms
                name = "".join(ch for ch in str(c["name"]) if ch.isalnum() or ch == "_")[:16]
                if c.get("down"):
                    self.key_t[name] = time.monotonic()
                    self.send(f"k {name} 1")
                else:
                    left = 0.15 - (time.monotonic() - self.key_t.pop(name, 0))
                    if left > 0:
                        threading.Timer(left, self.send, args=(f"k {name} 0",)).start()
                    else:
                        self.send(f"k {name} 0")
            elif op == "wheel":
                self.send(f"w {int(c.get('steps', 1))}")
            elif op == "switch":
                self.set_switch(c.get("pos"))
            elif op == "release":
                self.release(c.get("stage", "full"), bool(c.get("down")))
            elif op == "dial":
                self.dial = max(0, min(len(DIAL) - 1, int(c["pos"])))
                if self.proc:
                    self.send_dial()
            elif op == "finger":            # the release as the controller's program treats it: 0 off, 1 half, 2 down, 9 the next "let go" gets lost
                self.send(f"h {int(c.get('level', 0))}")
            elif op == "norelease":         # the controller refuses the camera's release request, as with a low battery
                self.send(f"x {int(bool(c.get('on')))}")
            elif op == "metered":
                self.metered = max(0, min(len(METERED) - 1, int(c["pos"])))
                if self.proc and DIAL[self.dial][0] == "A":
                    self.send_dial()
            elif op == "lens":
                self.lens = max(0, min(len(self.lens_list) - 1, int(c["pos"])))
                if self.proc:
                    L = self.lens_list[self.lens]
                    self.message(bytes((0xC0, L["code"])), "lens " + L["name"])
            elif op == "battery":
                self.battery = max(0, min(100, int(c["pct"])))
                if self.proc:
                    self.message(bytes((0xC1, self.battery)), f"battery {self.battery}%")
            elif op == "plate":
                self.plate = bool(c.get("on"))
                self.send(f"p A15 {1 if self.plate else 0}")
                self.note("bottom plate " + ("on" if self.plate else "off"))
            elif op == "card":
                if self.args.sd:
                    self.card = bool(c["in"])
                    self.send(f"c {1 if self.card else 0}")
                    self.note("SD card " + ("in" if self.card else "out"))
            elif op == "peek":         # debugging: the simulator prints the word at addr in sim.log
                h = "".join(ch for ch in str(c.get("addr", "")) if ch in "0123456789abcdefABCDEF")[:8]
                if h:
                    self.send("r " + h)
            elif op == "timer":
                self.timer_secs = 2 if int(c.get("secs", 12)) == 2 else 12
            elif op == "raw":
                h = "".join(ch for ch in str(c.get("hex", "")) if ch in "0123456789abcdefABCDEF")
                if 2 <= len(h) <= 128 and len(h) % 2 == 0:
                    self.message(bytes.fromhex(h), "typed")
            elif op == "save":         # keep the current screen as <state>/shots/<name>.rgb
                name = "".join(ch for ch in str(c.get("name", "")) if ch.isalnum() or ch in "-_")[:40]
                if name:
                    d = os.path.join(STATE_DIR, "shots")
                    os.makedirs(d, exist_ok=True)
                    with open(os.path.join(d, name + ".rgb"), "wb") as f:
                        f.write(self.frame)

    def state(self):
        with self.lock:
            return {"power": self.power, "switch": self.switch, "dial": self.dial, "metered": self.metered,
                    "lens": self.lens, "battery": self.battery, "plate": self.plate, "card": self.card,
                    "hasCard": bool(self.args.sd), "timer": self.timer_secs, "countdown": self.countdown,
                    "half": self.half, "full": self.full, "seq": self.seq, "panel": self.panel,
                    "ms": self.sim_ms,
                    "log": self.log[-40:], "asks": self.asks}

    def sounds(self, after):
        """Beeper changes after number `after` (waits up to 2 s); after < 0 gives the current number."""
        with self.cond:
            if after >= 0 and self.sound_n <= after:
                self.cond.wait_for(lambda: self.sound_n > after, 2.0)
            return {"n": self.sound_n, "ev": [e for e in self.sound if e[0] > after] if after >= 0 else []}

    def setup(self):
        return {"dial": [d[0] for d in DIAL], "metered": [d[0] for d in METERED], "switch": SWITCH,
                "lenses": self.lens_list}


def make_handler(cam):
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def reply(self, code, body=b"", ctype="application/json", headers=()):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in headers:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            u = urlparse(self.path)
            if u.path in ("/", "/index.html"):
                with open(PAGE, "rb") as f:
                    self.reply(200, f.read(), "text/html; charset=utf-8")
            elif u.path == "/frame":
                after = int(parse_qs(u.query).get("after", ["-1"])[0])
                with cam.cond:
                    if cam.seq <= after:
                        cam.cond.wait(2.0)
                    if cam.seq <= after:
                        return self.reply(204)
                    data, seq = cam.frame, cam.seq
                self.reply(200, data, "application/octet-stream", [("X-Seq", str(seq))])
            elif u.path == "/sound":
                after = int(parse_qs(u.query).get("after", ["-1"])[0])
                self.reply(200, json.dumps(cam.sounds(after)).encode())
            elif u.path == "/state":
                self.reply(200, json.dumps(cam.state()).encode())
            elif u.path == "/setup":
                self.reply(200, json.dumps(cam.setup()).encode())
            else:
                self.reply(404, b"not found", "text/plain")

        def do_POST(self):
            if urlparse(self.path).path != "/ctl":
                return self.reply(404, b"not found", "text/plain")
            if self.headers.get("Content-Type", "").split(";")[0] != "application/json":      # what another web site's form cannot send
                return self.reply(415, b"application/json only", "text/plain")
            n = int(self.headers.get("Content-Length", "0"))
            try:
                c = json.loads(self.rfile.read(n) or b"{}")
                cam.control(c)
            except (ValueError, KeyError, TypeError) as e:
                return self.reply(400, json.dumps({"error": str(e)}).encode())
            self.reply(200, b"{}")

    return H


def main():
    signal.signal(signal.SIGINT, signal.default_int_handler)      # a shell's background jobs ignore Ctrl-C otherwise
    ap = argparse.ArgumentParser(description="interactive M9 emulator in the browser")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--sd", help="SD card image (emu/mksd.py makes one; default emu/work/sd.img, or sd.img in --state); '' for no card")
    ap.add_argument("--speed", type=float, default=1.0, help="simulated seconds per real second")
    ap.add_argument("--state", default=STATE_DIR,
                    help="folder for nvram.bin, rtc.txt and sim.log (a second instance needs its own)")
    args = ap.parse_args()
    set_state_dir(args.state)
    own = os.path.realpath(args.state) != os.path.realpath(os.path.join(ROOT, "emu", "work", "live"))       # a second emulator
    if own:
        os.environ.setdefault("M9_FLASH", os.path.join(STATE_DIR, "flash.bin"))
    if args.sd is None:
        args.sd = os.path.join(STATE_DIR if own else os.path.join(ROOT, "emu", "work"), "sd.img")
    for k in ("M9_FLASH", "M9_SCENE"):       # the simulator runs in the project folder: paths from here would point elsewhere
        if os.environ.get(k):
            os.environ[k] = os.path.abspath(os.environ[k])
    args.sd = args.sd and os.path.abspath(args.sd)
    os.makedirs(os.path.dirname(flash_path()), exist_ok=True)
    lock = open(flash_path() + ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)       # goes with this process
    except OSError:
        raise SystemExit(f"another emulator already uses {flash_path()}: give this one its own --state folder")
    if args.sd and not os.path.exists(args.sd):
        print(f"no SD card image {args.sd} (make one with: python3 emu/mksd.py {args.sd}); running without a card")
        args.sd = ""
    cam = Camera(args)
    srv = ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(cam))
    srv.daemon_threads = True
    print(f"M9 emulator: http://127.0.0.1:{args.port}/  (Ctrl-C to quit)", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        cam.switch = "OFF"             # else the reader thread takes this for "switched on again while shutting down" and starts the simulator once more
        if cam.proc:
            cam.stop(10)


if __name__ == "__main__":
    main()
