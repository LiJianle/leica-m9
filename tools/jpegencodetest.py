#!/usr/bin/env python3
"""End to end: Leica's own JPEG encoder (0x64020, L1 code included) from a built mod encodes a whole picture in the
GDB Blackfin simulator, with our grain / date hooks in place; the JPG file that comes out is decoded and compared with
the models. Written after step 45's date never showed on real photos: tools/filmfxtest.py filled in the encoder's
geometry by hand (blocks per line) and got it wrong, so nothing here is filled in by hand.

Stand-ins (nothing else): the image chip's 16-line strips come from a picture in memory, the two DMA wait functions
copy with the CPU, the file writer appends to memory, locks and the text output do nothing.

    python3 tools/jpegencodetest.py mods/m9-plus/mod-menu47.json [photo.jpg] [--full] [--save DIR] [--part k/n]
"""
import io
import json
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import filmfx as fx
from awbtest import SIM, OBJCOPY, FIS, PROM
from bfasm import Asm
from filmfxtest import to_mcu
from infocells import call_target
from pixopts import built_image

BASE, TOP = 0x20000, 0x3f00000
HARN, INFO, SRC, SVT, VAR, STACK = 0x300000, 0x310360, 0x320000, 0x320100, 0x320200, 0x33ff00
BUF0, BUF1, OUT, PIC, OBJ, RES = 0x340000, 0x380000, 0x500000, 0x1c00000, 0xffb00000, 0x320300
STAMP = '2026:12:17 14:32:05'


def copy_loop(a, n):
    """words: P0 -> P1, count P2"""
    a.label(n); a.ld32('R3', 'P0', 0); a.st32('P1', 0, 'R3'); a.add7('P0', 4); a.add7('P1', 4); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc(n, neg=True)


def stubs():
    out = []
    def at(addr, f):
        a = Asm(addr); f(a); c = a.assemble(); a.verify(); out.append((addr, c))
    ret = lambda v: lambda a: (a.li('R0', v), a.rts())
    for x in (0xbfa3c, 0xbfa24, 0xbccac, 0x90f50): at(x, ret(1))
    at(0x3b590, ret(0))
    def strip(a):                                            # (source, R1 buffer, R2 bytes): next strip of the picture
        a.li('P0', VAR); a.ld32('R0', 'P0', 0); a.add('R3', 'R0', 'R2'); a.st32('P0', 0, 'R3')
        a.mov('P0', 'R0'); a.mov('P1', 'R1'); a.lsr('R2', 2); a.mov('P2', 'R2'); copy_loop(a, 'l'); a.li('R0', 0); a.rts()
    at(0x3b6e4, strip)
    def regs(a):                                             # 0x63edc: DMA registers -> plain memory
        a.mov('P0', 'R0'); a.li('R1', VAR + 0x40); a.st32('P0', 0x104, 'R1'); a.st32('P0', 0x108, 'R1'); a.li('R0', 0); a.rts()
    at(0x63edc, regs)
    def wait(a, r):
        a.push(None, 5); a.mov('P5', 'R0'); a.ld32('R1', 'P5', 0xfc); a.cmp('R1', '==', 0); a.if_cc('d')
        a.ld32('P2', 'P5', 0x10c); a.ld32('P0', 'P2', 0); a.ldw('R2', 'P2', 6); a.ld32('P2', 'P5', 0x110); a.ld32('P1', 'P2', 0); a.mov('P2', 'R2')
        a.li('R0', 0); a.cmp('R1', '==', 1); a.if_cc('o', neg=True); a.stb('P5', 0x94, 'R0'); a.stb('P5', 0xa4, 'R0'); a.jump_s('c')
        a.label('o'); a.stb('P5', 0xcc, 'R0'); a.stb('P5', 0xd8, 'R0')
        a.label('c'); a.st32('P5', 0xfc, 'R0'); a.cmp('P2', '==', 0); a.if_cc('d'); copy_loop(a, 'l')
        a.label('d'); a.li('R0', 1); a.pop(None, 5); a.rts()
    w = Asm(HARN + 0x4000); wait(w, 0); c = w.assemble(); w.verify(); out.append((w.org, c))
    for x in (0x6396c, 0x639c0): at(x, lambda a: a.jump_l(HARN + 0x4000))
    def getbuf(a): a.li('P0', VAR); a.ld32('R0', 'P0', 4); a.mov('P1', 'R1'); a.st32('P1', 0, 'R0'); a.li('R0', 0); a.rts()
    def put(a): a.li('P0', VAR); a.ld32('R0', 'P0', 4); a.add('R0', 'R0', 'R2'); a.st32('P0', 4, 'R0'); a.li('R0', 0); a.rts()
    at(HARN + 0x4100, getbuf); at(HARN + 0x4180, put)
    return out


def harness(img, size):
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x40)
    a.li('R0', OBJ); a.call(0x640fc)
    for k, v in enumerate((BUF0, BUF1, size, 0xff900000, 0x4000)): a.li('R0', v); a.st32('SP', 0xc + 4 * k, 'R0')
    cyc = lambda: a._emit(2, lambda pc: [0x3186], 'R0 = CYCLES;')             # the simulator counts instructions here
    a.li('R0', 0x32); a._emit(2, lambda pc: [0x3e10], 'SYSCFG = R0;'); a.li('R0', 0); a._emit(2, lambda pc: [0x3c30], 'CYCLES = R0;')
    cyc(); a.li('P0', RES); a.st32('P0', 8, 'R0')
    a.li('R0', OBJ); a.li('R1', INFO); a.li('R2', SRC); a.call(call_target(img, 0x39a78))
    a.li('P0', RES); a.st32('P0', 4, 'R0'); cyc(); a.st32('P0', 12, 'R0'); a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt'); c = a.assemble(); a.verify(); return c


def encode(b, mset, Y, Cb, Cr, look=0, grain=0, date=0, q=95, mono=0, extra=()):
    H, W = Y.shape; img = bytearray(TOP - BASE)
    def put(x, d): img[x - BASE:x - BASE + len(d)] = d
    put(BASE, b)
    for x, c in stubs(): put(x, c)
    put(HARN, harness(b, W * 32)); mcu = to_mcu(Y, Cb, Cr).tobytes(); put(PIC, mcu); put(BUF0, mcu[:W * 32])      # the first strip is there at the start
    put(INFO + 4, struct.pack('<2I', W, H)); put(INFO + 0x1c, STAMP.encode() + b'\0'); put(INFO + 0x1dc, struct.pack('<I', q)); put(INFO + 0xec, bytes([5 if mono else 2]))
    put(SRC, struct.pack('<I', SVT)); put(SVT + 0x38, struct.pack('<2I', HARN + 0x4100, HARN + 0x4180)); put(VAR, struct.pack('<2I', PIC + W * 32, OUT))
    put(mset, struct.pack('<3I', look, grain, date))
    for x, c in extra: put(x, c)                             # tools/lookfixtest.py: tables, settings bytes of the shot
    with tempfile.TemporaryDirectory() as tmp:
        raw, l1f, elf, dump = (os.path.join(tmp, f) for f in ('i', 'l1', 'e', 'd'))
        open(raw, 'wb').write(img); open(l1f, 'wb').write(b[0x20008 - BASE:0x2733c - BASE])
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={BASE:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', '--add-section', f'.l1={l1f}',
                        '--set-section-flags', '.l1=alloc,load,code,contents', '--change-section-address', '.l1=0xffa00000', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS=str(60_000_000 + W * H * 400), M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM, M9_BODY=os.path.join(tmp, 'b'),
                   M9_NVRAM=os.path.join(tmp, 'n'), M9_RTC=os.path.join(tmp, 'r'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf], capture_output=True, timeout=1800, env=env)
        d = open(dump, 'rb').read()
    done, rc = struct.unpack_from('<Ii', d, RES); src, end = struct.unpack_from('<2I', d, VAR)
    assert done == 0x600d, ('encoder did not finish', hex(src), hex(end), r.stderr[-600:])
    assert src - PIC == W * H * 2 + W * 32, ('strips used', src - PIC, W * H * 2)
    c0, c1 = struct.unpack_from('<2I', d, RES + 8); encode.count = c1 - c0 & 0xffffffff
    return b'\xff\xd8' + d[OUT:end], rc              # the start marker and EXIF come from another function


def part(av):
    """take '--part k/n' (k from 0) out of the arguments: this run does every n-th case, starting with the k-th"""
    if '--part' not in av: return 0, 1
    i = av.index('--part'); k, n = map(int, av[i + 1].split('/')); del av[i:i + 2]; assert 0 <= k < n; return k, n


def main():
    k_, n_ = part(sys.argv)
    av = [x for x in sys.argv[1:] if not x.startswith('--')]; full = '--full' in sys.argv
    save = av.pop() if '--save' in sys.argv else None
    b = built_image(json.load(open(av[0])))
    grain_addr = fm_set(b)
    if '第 62 步' in json.load(open(av[0]))['name']: import look800; look800.activate()
    if '第 81 步' in json.load(open(av[0]))['name']: import look81; look81.activate()
    W, H = (5216, 3472) if full else (1728, 1152)
    if len(av) > 1: im = Image.open(av[1]).convert('RGB').resize((W, H), Image.LANCZOS)
    else:
        yy, xx = np.mgrid[0:H, 0:W]; im = Image.fromarray(np.stack([xx * 200 / W, yy * 150 / H, 90 + 0 * xx], -1).astype(np.uint8))
    Y, Cb, Cr = (np.asarray(p) for p in im.convert('YCbCr').split()); Cb, Cr = (((p[:, ::2].astype(int) + p[:, 1::2] + 1) >> 1).astype(np.uint8) for p in (Cb, Cr))
    bad = 0
    def dec(j): i = Image.open(io.BytesIO(j)); assert i.size == (W, H), i.size; return np.asarray(i.convert('RGB')).astype(int)
    base, _ = encode(b, grain_addr, Y, Cb, Cr); B = dec(base); print('both off:', len(base), 'bytes')
    e = np.abs(B - np.asarray(im).astype(int)).mean(); print(f'  against the picture: mean error {e:.2f}'); bad += e > 4
    for g, dt, mono in ((0, 1, 0), (0, 2, 0), (0, 3, 0), (0, 4, 0), (2, 0, 0), (3, 1, 0), (0, 1, 1))[:2 if '--quick' in sys.argv else 9][k_::n_]:
        if full and (g, dt) not in ((0, 1), (3, 1)): continue
        j, _ = encode(b, grain_addr, Y, Cb, Cr, grain=g, date=dt, mono=mono); D = dec(j)
        if save: open(os.path.join(save, f'g{g}d{dt}m{mono}.jpg'), 'wb').write(j)
        st = fx.model_stamp(W, H, fx.date_text(STAMP, dt)) if dt else None
        w = [Y, Cb, Cr]
        if dt: w = list(fx.model_date(*w, st, mono))
        if g: w = list(fx.model_grain(*w, g, fx.to_hash(STAMP, 1), None, mono))
        want, _ = encode(b, grain_addr, *w); same = j == want
        bad += not same
        msg = f'grain {g} date {dt} mono {mono}: {len(j)} bytes, file {"the same as" if same else "DIFFERS from"} the model'
        if dt:
            q = st[0]; box = np.s_[q['y0']:q['y0'] + q['rh'], q['x0']:q['x0'] + q['rw']]
            msg += f'; brighter at the date by {(D[box] - B[box])[..., 0].mean():.1f}'
        print(msg, flush=True)
    print('all OK' if not bad else f'{bad} BAD'); sys.exit(int(bad > 0))


def fm_set(b):
    """address of our settings (look, grain, date): the first LDW target of fx_open's grain test"""
    o = call_target(b, 0x39a78) - BASE; hits = []
    for x in range(o, o + 300, 2):
        h, l, h2, l2 = struct.unpack_from('<4H', b, x)
        if h == 0xe108 and h2 == 0xe148: hits.append(l | l2 << 16)          # P0.L / P0.H = imm
    assert hits, 'no address'; return hits[0] - 4


if __name__ == '__main__':
    main()
