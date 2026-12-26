#!/usr/bin/env python3
"""Which code that is new in a build did no test run? (step 98 passed its test because the faulty case was never tried)

    python3 tools/covercheck.py NEW-mod.json BASE-mod.json COVER-FILE...

COVER-FILE: written by the simulator (M9_COVER, tools/uitest.py --cover, tools/alltests.py). Compared are the BF547 bytes
that differ between the two builds. Branches that did not run are listed with their address; each needs a test, or a line
"N 0xADDR reason" or, for a table, "N 0xFROM-0xTO reason" in tools/cover-known.txt (N: number of the build, the address of the
listed branch). Changes in the BF561 are only named: the
emulator does not run that chip, tools/hlrectest.py and tools/hlfast99test.py do. Exit code 1: something is left."""
import json
import os
import re
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from awbtest import OBJCOPY
from pixopts import BASE, ROOT, built_image

OBJDUMP = OBJCOPY.replace('objcopy', 'objdump')
KNOWN = os.path.join(ROOT, 'tools', 'cover-known.txt')


def disasm(b, a):
    with tempfile.NamedTemporaryFile(suffix='.bin') as f:
        f.write(b); f.flush()
        t = subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'bfin', f'--adjust-vma={a:#x}', f.name], capture_output=True, text=True, check=True).stdout
    out = []
    for m in re.finditer(r'^\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)\s*\t?(.*)$', t, re.M):
        if m[3].strip(): out.append((int(m[1], 16), m[3].strip()))
    return out


def main():
    new, base = (json.load(open(f)) for f in sys.argv[1:3]); cov = bytearray((0x200000 + 0x20000) // 16)
    for f in sys.argv[3:]:
        for i, x in enumerate(open(f, 'rb').read()[:len(cov)]): cov[i] |= x
    bit = lambda a: cov[a >> 4] >> (a >> 1 & 7) & 1
    ran = lambda a: bit(a) or (0x20008 <= a < 0x2733c and bit(0x200000 + a - 0x20008))   # that part is copied to L1 (0xffa00000) and runs there
    A, B = built_image(new), built_image(base); known = {}; num = ''.join(re.findall(r'mod-menu(\d+)', sys.argv[1]))
    if os.path.exists(KNOWN):
        for l in open(KNOWN):
            w = l.strip().split(' ', 2)
            if len(w) == 3 and w[0] == num:
                lo, _, hi = w[1].partition('-'); known.update(dict.fromkeys(range(int(lo, 16), int(hi, 16) if hi else int(lo, 16) + 1), w[2]))   # one address, or a table from-to
    diff = lambda a: A[a - BASE:a - BASE + 2] != B[a - BASE:a - BASE + 2]
    done = part = left = 0; data = []; todo = []
    for p in new['patches']:
        if p['file'] != 'BF547' or 'addr' not in p: continue
        a = int(p['addr'], 16); n = len(p['new']) // 2; ch = [x for x in range(a, a + n, 2) if diff(x)]
        if not ch: continue
        if n < 6: continue                                          # one redirected instruction or a pointer: its target is checked
        name = re.findall(r'第 \d+ 步：[^；]*', p['note'])[-1:] or [p['note'][:60]]
        ins = disasm(A[a - BASE:a - BASE + n], a); new_i = [(x, t) for x, t in ins if diff(x)]
        if not any(ran(x) for x in range(a, a + n, 2)):
            code = any(t.startswith(('RTS', 'JUMP.L', 'CALL')) for _, t in ins) and not any('ILLEGAL' in t for _, t in ins)
            if not code: data.append(f'{a:#x} {name[0][:40]}'); continue
        run = []; k = 0
        for x, t in new_i + [(None, '')]:
            if x is not None and not ran(x) and not t.startswith(('NOP', 'ILLEGAL')): run.append((x, t)); continue
            if run: todo.append((run[0][0], len(run), name[0], run[0][1]))
            run = []
        done += sum(ran(x) for x, _ in new_i); part += 1
    b1 = sum(p['file'].startswith('BF561') for p in new['patches'] if (p['file'], p.get('addr'), p.get('offset'), p['new']) not in
             {(q['file'], q.get('addr'), q.get('offset'), q['new']) for q in base['patches']})
    print(f'{part} pieces of new BF547 code, {done} instructions ran; {len(data)} pieces are texts or tables (never run, look like data):')
    for x in data: print('  data   ', x)
    for x, n, nm, t in todo:
        why = known.get(x); left += why is None
        print(f'  {"known " if why else "NOT RUN"} {x:#x} {n} instructions from "{t}" in {nm[:60]}' + (f': {why}' if why else ''))
    if b1: print(f'  {b1} BF561 pieces changed: not visible here, tools/hlrectest.py / hlfast99test.py check them')
    print('all OK' if not left else f'{left} branches never ran: test them, or write the reason into tools/cover-known.txt'); return left


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
