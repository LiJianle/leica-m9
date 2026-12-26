#!/usr/bin/env python3
"""Free BF547 space for new m9-plus code: tools/deadcode.py runs minus every BF547 patch span of a mod.

    python3 tools/freespace.py MOD.json [--min 64]   -> free intervals, biggest first
Used by the newer steps to pick REGIONS (see docs/safety-checklist.md: only deadcode.py space, never overwrite).
"""
import argparse, json, os, re, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def free(mod, minimum=64):
    out = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'deadcode.py'), '--min', '16'],
                         capture_output=True, text=True, check=True).stdout
    runs = [(int(m.group(1), 16), int(m.group(2), 16)) for m in re.finditer(r'^0x([0-9a-f]+)-0x([0-9a-f]+)', out, re.M)]
    m = json.load(open(mod))
    used = sorted((int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547')
    res = []
    for lo, hi in runs:
        segs = [(lo, hi)]
        for a, b in used:
            nxt = []
            for s, e in segs:
                if b <= s or a >= e:
                    nxt.append((s, e))
                else:
                    if a > s: nxt.append((s, a))
                    if b < e: nxt.append((b, e))
            segs = nxt
        for s, e in segs:
            s = (s + 3) & ~3; e &= ~1
            if e - s >= minimum:
                res.append((s, e))
    return sorted(res, key=lambda t: -(t[1] - t[0]))


if __name__ == '__main__':
    ap = argparse.ArgumentParser(); ap.add_argument('mod'); ap.add_argument('--min', type=int, default=64)
    args = ap.parse_args()
    for s, e in free(args.mod, args.min):
        print(f'{s:#x}-{e:#x} {e - s}')
