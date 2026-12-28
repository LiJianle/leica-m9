#!/usr/bin/env python3
"""Find dead BF547 code that can be reused as space for m9-plus code (read-only analysis).

A function counts as dead when ALL of these hold:
  1. no CALL / JUMP / LSETUP / branch from outside the function lands anywhere inside it;
  2. no 32-bit word anywhere in the image (any 2-byte alignment) holds an address inside it
     (method tables, function pointers, constructor lists);
  3. no Px/Rx immediate pair (the disassembler's "P2=0x..." annotations) builds an address inside it;
  4. the emulator never executed a single instruction inside it (coverage bitmap, emu/work/*/cover.bin);
  5. no CALL / JUMP.L and no Px/Rx constant in the L1 code (file 0x20008..0x2733c, copied to 0xffa00000 at boot) reaches it.
     L1 calls wrap around 32 bits into SDRAM and only show with the right base address; the JPEG codec lives there and
     its paths never run in the emulator (no shooting). Missing this check put step 86's code over jpeg_dma_methods
     0x84e04, which the L1 JPEG code calls on every shot (garbage on the screen after each shot).
  7. code in use does not run on into it: a name table may put a "function" a few bytes after the real entry (0x57714, in 26
     method tables, starts with a NOP; the table says 0x57716). Missing this check put a text of step 118 over it: the camera
     froze whenever an arrow key was held for ~0.7 s (v1.4, found 2026-12-28).
  6. it is not listed in LIVE below (code found to run although 1-5 do not see it).
Function boundaries: every direct CALL target, every named function in docs/bf547-names, every
pointer target, and every instruction after an RTS / JUMP that nothing jumps into.

  python3 tools/deadcode.py [--min 256]  -> table of dead runs (address, size, names)
"""
import argparse, glob, os, re, struct, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIS = os.path.join(ROOT, 'work', 'BF547.dis')
BIN = os.path.join(ROOT, 'work', 'unpacked', 'BF547')
BASE, END = 0x20000, 0x1056a8          # image in DDR; .bss starts at END
L1_SRC, L1_END, L1_DST = 0x20008, 0x2733c, 0xffa00000   # L1 instruction code: file range and where it runs
CODE_LO, CODE_HI = 0x2c0c0, 0xe3000      # SDRAM code (below: L1 copy source + our gap; above: data)
COV_DDR = 0x200000 >> 1

LINE = re.compile(r'^\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)\s*\t?(.*)$')
TARGET = re.compile(r'(?:CALL|JUMP(?:\.[SLX])?|JUMP|LSETUP)[^;]*?0x0x([0-9a-f]+)')
ANNOT = re.compile(r'[PR][0-7]=0x([0-9a-f]+)')


def load_dis():
    ins = {}          # addr -> (len, text)
    for line in open(DIS, errors='replace'):
        m = LINE.match(line)
        if not m:
            continue
        a = int(m.group(1), 16)
        if not (CODE_LO <= a < CODE_HI):
            continue
        n = len(m.group(2).split())
        if a in ins:                       # 2nd line of a 64-bit insn
            continue
        ins[a] = (n, m.group(3))
    # multi-line (8-byte) instructions: the continuation line has no text and is skipped above;
    # recompute lengths from the next address
    addrs = sorted(ins)
    for i, a in enumerate(addrs[:-1]):
        ins[a] = (addrs[i + 1] - a, ins[a][1])
    return ins


def l1_refs(img):
    """(L1 address, SDRAM target) for every long CALL / JUMP.L and every R/P constant pair in the L1 code"""
    out = []
    for i in range(L1_SRC - BASE, L1_END - BASE - 3, 2):
        h = struct.unpack_from('<H', img, i)[0]
        if h >> 8 in (0xe2, 0xe3):
            off = ((h & 0xff) << 16) | struct.unpack_from('<H', img, i + 2)[0]
            if off & 0x800000:
                off -= 1 << 24
            pc = L1_DST + i - (L1_SRC - BASE)
            out.append((pc, (pc + 2 * off) & 0xffffffff))
    half = {}                                 # register -> (high, low) halves seen so far
    for i in range(L1_SRC - BASE, L1_END - BASE - 3, 2):
        h = struct.unpack_from('<H', img, i)[0]
        if h >> 8 == 0xe1:
            v = struct.unpack_from('<H', img, i + 2)[0]
            reg = h & 0x3f; hi = (h >> 6) & 1
            hv, lv = half.get(reg, (None, None))
            half[reg] = (v, lv) if hi else (hv, v)
            hv, lv = half[reg]
            if hv is not None and lv is not None:
                out.append((L1_DST + i - (L1_SRC - BASE), (hv << 16) | lv))
    return [(f, t) for f, t in out if CODE_LO <= t < CODE_HI]


def coverage():
    cov = bytearray(COV_DDR // 8)
    for p in glob.glob(os.path.join(ROOT, 'emu', 'work', '*', 'cover.bin')):
        d = open(p, 'rb').read()[:len(cov)]
        for i, b in enumerate(d):
            cov[i] |= b
    return cov


def ran(cov, a, b):
    for h in range(a >> 1, b >> 1):
        if cov[h >> 3] >> (h & 7) & 1:
            return True
    return False


def names():
    out = {}
    for p in glob.glob(os.path.join(ROOT, 'docs', 'bf547-names', '*.tsv')) + [os.path.join(ROOT, 'docs', 'bf547-functions.tsv')]:
        for line in open(p):
            if line.startswith('#'):
                continue
            f = line.rstrip('\n').split('\t')
            try:
                out[int(f[0], 16)] = f[1]
            except (ValueError, IndexError):
                pass
    return out


# Code that runs although nothing above sees it. The shell thread: 0x343d8 calls its constructor 0x83714 at boot, the entry
# pointer is in vtable 0xfe7fc and the name tables disagree about its start; code put there = double fault at power-up (PR #4).
LIVE = [(0x83758, 0x83864, 'shell_tty_thread')]

# Spare space for m9-plus code, chosen from this tool's output (only named, well-understood dead code;
# unnamed runs may be switch-case bodies reached through relative jump tables, so they are not used).
SPARE = [
    (0x49bec, 0x4aa00, 'uiroot_ctor_dup: twin of uiroot_ctor 0x4acbc, never called (0x4aa00 is a number in data tables, stop before it)'),
    (0xd103c, 0xd1a00, 'eCos file-descriptor / fs info calls (cyg_fd_filesys_close, cyg_fd_close_all, cyg_fs_setinfo, cyg_fs_getinfo ...), unused'),
    (0xd299c, 0xd3300, 'eCos select / pselect, unused'),
    (0xd3676, 0xd3e14, 'eCos counter / clock-converter methods, unused'),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--min', type=int, default=256)
    ap.add_argument('--check', action='store_true', help='verify every SPARE range is still dead')
    args = ap.parse_args()
    img = open(BIN, 'rb').read()
    ins = load_dis()
    cov = coverage()
    nm = names()

    # references: (from, to)
    refs = []
    for a, (n, t) in ins.items():
        for m in TARGET.finditer(t):
            refs.append((a, int(m.group(1), 16)))
        for m in ANNOT.finditer(t):
            refs.append((a, int(m.group(1), 16)))
    ptrs = set()
    for off in range(0, len(img) - 3, 2):
        v = struct.unpack_from('<I', img, off)[0]
        if CODE_LO <= v < CODE_HI:
            ptrs.add(v)

    # function starts
    starts = {CODE_LO, CODE_HI}
    starts |= {t for f, t in refs if CODE_LO <= t < CODE_HI and 'CALL' in ins[f][1]}
    starts |= {a for a in nm if CODE_LO <= a < CODE_HI}
    starts |= {p for p in ptrs if p in ins}
    jumped = {t for f, t in refs}
    for a, (n, t) in ins.items():
        if t.startswith('RTS') or re.match(r'JUMP(\.[SL])? ', t) or t.startswith('RTI') or t.startswith('RTX'):
            nxt = a + n
            if nxt in ins and nxt not in jumped:
                starts.add(nxt)
    starts = sorted(s for s in starts if s in ins or s in (CODE_LO, CODE_HI))

    import bisect
    def func_of(x):
        i = bisect.bisect_right(starts, x) - 1
        return starts[i] if i >= 0 else None

    inbound = {}      # function start -> set of reasons
    for f, t in refs:
        if CODE_LO <= t < CODE_HI and func_of(t) != func_of(f):
            inbound.setdefault(func_of(t), set()).add(f'ref {f:#x}')
    for p in ptrs:
        inbound.setdefault(func_of(p), set()).add('ptr')
    for f, t in l1_refs(img):
        inbound.setdefault(func_of(t), set()).add(f'L1 {f:#x}')

    live = lambda s, e: s in inbound or ran(cov, s, e) or any(s < hi and e > lo for lo, hi, _ in LIVE)
    order = sorted(ins); on = False
    for s, e in zip(starts, starts[1:]):               # check 7, front to back: the state of the piece before decides
        if on and not live(s, e): inbound.setdefault(s, set()).add('runs on')
        on = live(s, e)
        if on:
            i = bisect.bisect_left(order, e) - 1; t = ins[order[i]][1] if i >= 0 and order[i] >= s else ''
            on = not re.match(r'(RTS|RTI|RTX|RTN|JUMP(\.[SLX])? )', t)      # after one of these nothing runs on

    dead = []
    for i, s in enumerate(starts[:-1]):
        e = starts[i + 1]
        if s in inbound or ran(cov, s, e) or any(s < hi and e > lo for lo, hi, _ in LIVE):
            continue
        # padding / zero runs between functions count too, as long as nothing references them
        dead.append((s, e))
    runs = []
    for s, e in dead:
        if runs and runs[-1][1] == s:
            runs[-1][1] = e
        else:
            runs.append([s, e])
    if args.check:
        ok = True
        for lo, hi, note in SPARE:
            good = any(r[0] <= lo and hi <= r[1] for r in runs)
            ok &= good
            print(f'{lo:#x}-{hi:#x} {hi - lo:5d} B  {"dead" if good else "NOT DEAD"}  {note}')
        print('total spare', sum(h - l for l, h, _ in SPARE), 'B', 'OK' if ok else 'FAIL')
        sys.exit(0 if ok else 1)
    runs = [r for r in runs if r[1] - r[0] >= args.min]
    tot = 0
    for s, e in sorted(runs, key=lambda r: r[0] - r[1]):
        inside = [f'{a:#x} {n}' for a, n in sorted(nm.items()) if s <= a < e]
        print(f'{s:#08x}-{e:#08x} {e - s:6d} B  ' + ('; '.join(inside[:4]) + (' …' if len(inside) > 4 else '')))
        tot += e - s
    print(f'total {tot} B in {len(runs)} runs >= {args.min} B')


if __name__ == '__main__':
    main()
