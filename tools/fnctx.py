#!/usr/bin/env python3
"""Print what is known about BF547 functions, for naming them.

  python3 tools/fnctx.py 7b4fc [7b064 ...]      header + disassembly of each function
  python3 tools/fnctx.py --brief 30000 40000    one line per function in [lo, hi)

Uses work/bf547/functions.tsv (tools/bf547map.py) and work/BF547.dis. Known names come from
docs/bf547-functions.tsv and docs/bf547-names/*.tsv (addr<TAB>name<TAB>subsystem<TAB>purpose...).
Calls to named functions are annotated with the name; addresses of strings are shown as text.
"""
import glob, os, re, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FN = os.path.join(ROOT, 'work', 'bf547', 'functions.tsv')
DIS = os.path.join(ROOT, 'work', 'BF547.dis')
BIN = os.path.join(ROOT, 'work', 'unpacked', 'BF547')


def load_names():
    names = {}
    for p in [os.path.join(ROOT, 'docs', 'bf547-functions.tsv')] + sorted(glob.glob(os.path.join(ROOT, 'docs', 'bf547-names', '*.tsv'))):
        if not os.path.exists(p):
            continue
        for line in open(p, encoding='utf-8'):
            if line.startswith('#') or not line.strip() or line.startswith('addr\t'):
                continue
            q = line.rstrip('\n').split('\t')
            try:
                names[int(q[0], 16)] = q[1:]
            except ValueError:
                pass
    return names


def main():
    args = sys.argv[1:]
    rows = [l.rstrip('\n').split('\t') for l in open(FN, encoding='utf-8').read().splitlines()[1:]]
    F = {int(r[0], 16): r for r in rows}
    names = load_names()
    blob = open(BIN, 'rb').read()

    def nm(a):
        return names.get(a, [''])[0]

    def string(a):
        o = a - 0x20000
        if not 0 <= o < len(blob):
            return None
        e = o
        while e < len(blob) and e - o < 80 and (32 <= blob[e] < 127 or blob[e] in (9, 10)):
            e += 1
        return blob[o:e].decode('latin1') if e - o >= 3 and blob[e] == 0 else None

    if args and args[0] == '--brief':
        lo, hi = int(args[1], 16), int(args[2], 16)
        for a in sorted(F):
            if lo <= a < hi:
                r = F[a]
                print('%s n=%s ran=%s in=%s out=%s %s %s%s' % (r[0], r[2], r[3], r[4], r[5], nm(a) or '?',
                      ('mmr=' + r[6] + ' ') if r[6] else '', ('"' + r[9] + '"') if r[9] else ''))
        return
    callers = {}
    for a, r in F.items():
        pass
    lines = open(DIS).read().splitlines()
    index = {}
    for i, l in enumerate(lines):
        m = re.match(r'\s*([0-9a-f]+):', l)
        if m:
            index.setdefault(int(m.group(1), 16), i)
    # callers: scan once for CALL targets of the requested functions
    want = [int(x, 16) for x in args]
    import bisect
    starts = sorted(F)
    for i, l in enumerate(lines):
        m = re.search(r'(CALL|JUMP\.L) 0x0x([0-9a-f]+);', l)
        if m and int(m.group(2), 16) in want:
            src = int(re.match(r'\s*([0-9a-f]+):', l).group(1), 16)
            j = bisect.bisect_right(starts, src) - 1
            callers.setdefault(int(m.group(2), 16), set()).add(starts[j] if j >= 0 else src)
    for a in want:
        r = F.get(a)
        if not r:
            print('%x: not a function start' % a); continue
        print('=== %s-%s  %s insns, %s ran in emulator  name: %s' % (r[0], r[1], r[2], r[3], ' | '.join(names.get(a, ['?']))))
        print('callers:', ', '.join('%x%s' % (c, ('(' + nm(c) + ')') if nm(c) else '') for c in sorted(callers.get(a, ()))) or '-')
        if r[6]:
            print('mmr:', r[6])
        end = int(r[1], 16)
        i = index[a]
        out = 0
        while i < len(lines) and out < 400:
            l = lines[i]
            m = re.match(r'\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)\s*\t?(.*)$', l)
            if m:
                if int(m.group(1), 16) >= end:
                    break
                txt = re.sub(r'\t+/\*.*?\*/', '', m.group(3))
                c = re.search(r'(CALL|JUMP\.L) 0x0x([0-9a-f]+);', txt)
                note = ''
                if c and nm(int(c.group(2), 16)):
                    note = '  ; ' + nm(int(c.group(2), 16))
                v = re.search(r'([RP]\d)=0x([0-9a-f]+)\(', l)
                if v and '.L =' in l:
                    s = string(int(v.group(2), 16))
                    if s:
                        note = '  ; "%s"' % s.replace('\n', '\\n')
                print('%s: %s%s' % (m.group(1), txt.strip(), note))
                out += 1
            i += 1
        if out >= 400:
            print('... (truncated)')


if __name__ == '__main__':
    main()
