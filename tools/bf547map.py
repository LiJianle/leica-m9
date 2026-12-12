#!/usr/bin/env python3
"""Function inventory of the BF547 main program (firmware 1.216).

  python3 tools/bf547map.py [--cover emu/work/cover.bin ...]   writes work/bf547/functions.tsv

Reads work/BF547.dis (tools/bfdis.sh BF547 > work/BF547.dis). A function starts at
  - a direct CALL target, or
  - a code address stored as a 32-bit word in the data area or in code (function pointers:
    task entries, handler tables, vtables) when the instruction there is a prologue, or
  - a prologue (LINK / register push) right after an instruction that ends a function.
A function ends where the next one starts. For each function the TSV lists size, callers, callees,
strings it loads the address of, peripheral registers (0xffc0xxxx/0xffe0xxxx) it names, and, with
--cover, how many of its instructions ran in the emulator (M9_COVER bitmaps, OR-ed).
Names and descriptions live in docs/bf547-functions.tsv and are merged in when present.
"""
import os, re, struct, sys, collections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIS = os.path.join(ROOT, 'work', 'BF547.dis')
BIN = os.path.join(ROOT, 'work', 'unpacked', 'BF547')
NAMES = os.path.join(ROOT, "docs", "bf547-functions.tsv")
NAMES_DIR = os.path.join(ROOT, "docs", "bf547-names")
OUT = os.path.join(ROOT, 'work', 'bf547', 'functions.tsv')
BASE, CODE_END = 0x20000, 0xe3000
COV_DDR = 0x200000 >> 1

LINE = re.compile(r'^\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)\s*\t?(.*)$')
VAL = re.compile(r'([RP]\d|[IMLB]\d|SP|FP)\.L = 0x[0-9a-f]+;.*?\1=0x([0-9a-f]+)')
PROLOGUE = re.compile(r'^(LINK |\[--SP\] = )')
ENDS = re.compile(r'^(RTS|RTI|RTX|RTN|RTE|JUMP(\.L|\.S)? 0x|JUMP \(P\d\))')


def load_dis():
    insns = {}
    for line in open(DIS):
        m = LINE.match(line)
        if not m:
            continue
        a = int(m.group(1), 16)
        if a < BASE or a >= CODE_END:
            continue
        insns[a] = (len(m.group(2).split()), m.group(3).strip())
    return insns


def strings_at(blob):
    def get(addr):
        o = addr - BASE
        if not (0 <= o < len(blob)):
            return None
        e = o
        while e < len(blob) and e - o < 120 and (32 <= blob[e] < 127 or blob[e] in (9, 10)):
            e += 1
        if e - o >= 3 and (e == len(blob) or blob[e] == 0):
            return blob[o:e].decode('latin1')
        return None
    return get


def main():
    covers = []
    args = sys.argv[1:]
    while args:
        if args[0] == '--cover' and len(args) > 1:
            covers.append(args[1]); args = args[2:]
        else:
            raise SystemExit(__doc__)
    blob = open(BIN, 'rb').read()
    insns = load_dis()
    addrs = sorted(insns)
    starts = set()
    calls = collections.defaultdict(set)
    for a in addrs:
        m = re.match(r'CALL 0x0x([0-9a-f]+);', insns[a][1])
        if m:
            t = int(m.group(1), 16)
            if t in insns:
                starts.add(t)
    # function pointers anywhere in the image
    for o in range(0, len(blob) - 3, 2):
        v = struct.unpack_from('<I', blob, o)[0]
        if v in insns and PROLOGUE.match(insns[v][1]):
            starts.add(v)
    # prologues after a terminator (skipping NOP padding)
    prev_end = True
    for a in addrs:
        txt = insns[a][1]
        if txt.startswith('NOP'):
            continue
        if prev_end and PROLOGUE.match(txt):
            starts.add(a)
        prev_end = bool(ENDS.match(txt))
    starts = sorted(starts)
    idx = {s: i for i, s in enumerate(starts)}
    import bisect

    def owner(a):
        i = bisect.bisect_right(starts, a) - 1
        return starts[i] if i >= 0 else None

    cov = None
    for p in covers:
        b = open(p, 'rb').read()
        cov = bytearray(b) if cov is None else bytearray(x | y for x, y in zip(cov, b))

    def ran(a):
        return cov is not None and (cov[(a >> 1) >> 3] >> ((a >> 1) & 7)) & 1

    sget = strings_at(blob)
    info = {s: {'callees': set(), 'callers': set(), 'strings': [], 'mmr': set(), 'n': 0, 'ran': 0, 'end': s}
            for s in starts}
    for a in addrs:
        f = owner(a)
        if f is None:
            continue
        fi = info[f]
        n, txt = insns[a]
        fi['n'] += 1
        fi['end'] = a + (2 if n == 2 else 4 if n == 4 else 8)
        if ran(a):
            fi['ran'] += 1
        m = re.match(r'CALL 0x0x([0-9a-f]+);', txt)
        if m and int(m.group(1), 16) in info:
            t = int(m.group(1), 16)
            fi['callees'].add(t); info[t]['callers'].add(f)
        m = re.match(r'JUMP\.L 0x0x([0-9a-f]+);', txt)
        if m and int(m.group(1), 16) in info and int(m.group(1), 16) != f and owner(int(m.group(1), 16)) != f:
            t = int(m.group(1), 16)
            fi['callees'].add(t); info[t]['callers'].add(f)
        for vm in VAL.finditer(txt):
            v = int(vm.group(2), 16)
            if (v >> 16) in (0xffc0, 0xffc1, 0xffc2, 0xffc3, 0xffc4, 0xffe0):
                fi['mmr'].add(v)
            elif BASE <= v < BASE + len(blob):
                s = sget(v)
                if s and s not in fi['strings']:
                    fi['strings'].append(s)
    names = {}
    import glob
    for path in [NAMES] + sorted(glob.glob(os.path.join(NAMES_DIR, '*.tsv'))):
        if not os.path.exists(path):
            continue
        for line in open(path, encoding='utf-8'):
            if line.startswith('#') or not line.strip():
                continue
            p = line.rstrip('\n').split('\t')
            names[int(p[0], 16)] = p[1:]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as f:
        f.write('addr\tend\tinsns\tran\tcallers\tcallees\tmmr\tname\tsubsystem\tstrings\n')
        for s in starts:
            fi = info[s]
            nm = names.get(s, ['', ''])
            f.write('%x\t%x\t%d\t%d\t%d\t%d\t%s\t%s\t%s\t%s\n' % (
                s, fi['end'], fi['n'], fi['ran'], len(fi['callers']), len(fi['callees']),
                ','.join('%x' % m for m in sorted(fi['mmr'])), nm[0], nm[1] if len(nm) > 1 else '',
                ' | '.join(x.replace('\t', ' ').replace('\n', '\\n')[:60] for x in fi['strings'][:6])))
    total = len(starts)
    named = sum(1 for s in starts if names.get(s, [''])[0])
    run = sum(1 for s in starts if info[s]['ran'])
    insn_total = sum(info[s]['n'] for s in starts)
    insn_ran = sum(info[s]['ran'] for s in starts)
    print('functions %d, named %d (%.1f%%)' % (total, named, 100.0 * named / total))
    if cov is not None:
        print('ran in emulator: %d functions (%.1f%%), %d of %d instructions (%.1f%%)' % (
            run, 100.0 * run / total, insn_ran, insn_total, 100.0 * insn_ran / insn_total))
    print('wrote', OUT)


if __name__ == '__main__':
    main()
