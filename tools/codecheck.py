import os
#!/usr/bin/env python3
"""Static checks of the code a mod adds to BF547 (step 87 audit, 2026-12-19).

  python3 tools/codecheck.py mods/m9-plus/mod-menuNN.json

1. Registers: a function entered from stock code (a stock CALL site or a method-table slot) must push every
   callee-saved register (R4-R7, P3-P5) it writes.
2. Stack: on every path (both sides of each branch), RTS and jumps that leave our code must have popped what
   was pushed and undone LINK.
Known, checked exceptions are listed in OK below with the reason; anything else fails (exit 1).
"""
import collections, json, os, re, struct, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from pixopts import built_image
OBJDUMP = os.environ.get('OBJDUMP', '/opt/homebrew/opt/binutils/bin/objdump')
OK = {
    0x2db8c: 'lt_fix (step 49): inline hook in the thumbnail pixel loop, R0-R7 / P2 are free there (tools/lookfix.py ch_thumb)',
    0x50b64: 'lens table code: the code after its RTS is a separate function reached by JUMP',
    0x5ae54: 'look_thumb (step 45): data tables follow the last RTS',
    0x477a0: 'ev_draw (step 67): inline in pop_draw (push R7:4/P5:3, LINK 0x28); leaves pop_draw itself (tools/setpage.py)',
    0xcb100: 'calls the stock function at 0x75280 past its replaced prologue (same push + R6.H)',
    0xcb8e4: 'calls the stock function at 0x755f8 past its replaced prologue (same push + LINK)',
    0x229a2: 'dctfast92 fused entry: pushes R7:4 like stock transform 0x22998, falls into stock DCT tail which pops them',
    0xd665a: 'calls the stock function at 0x75584 past its replaced prologue (same push + LINK)',
}
# helpers that return results in callee-saved registers on purpose (the caller reads them after the call)
OUTS = {
    0xd6680: ({'R6', 'R7'}, 'awb_edge (step 33): R6 / R7 in and out (tools/awbedge.py)'),
    0xd67c2: ({'R4', 'R5', 'R6', 'R7'}, 'ae_add (step 33): sums in R4-R6, count in R7'),
    0x7e8ee: ({'R4', 'R5', 'R6'}, 'small-picture highlight reconstruction (step 51): R, G, B in and out'),
    0xca6a6: ({'R7'}, 'ab_mar (step 67): returns the right end of the value in R7 (tools/setpage.py)'),
    0xc1c20: ({'R5'}, 'uz_ax (step 55): returns a coordinate in R5 (tools/unzoom.py)'),
    0x4a0f8: ({'P4'}, 'scan_row (step 14): P4 = candidate list write pointer, in and out (tools/pixdetect.py)'),
}


def main():
    m = json.load(open(sys.argv[1]))
    img = bytes(built_image(m)); st = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    tmp = tempfile.NamedTemporaryFile(suffix='.bin', delete=False); tmp.write(img); tmp.close()
    dis = subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'bfin', '--adjust-vma=0x20000', tmp.name],
                         capture_output=True, text=True).stdout
    os.unlink(tmp.name)
    P = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2, p.get('note', '')) for p in m['patches']
         if p.get('file') == 'BF547' and 'addr' in p]
    code = [(lo, hi, n) for lo, hi, n in P if hi - lo >= 24]
    inr = lambda a: any(lo <= a < hi for lo, hi, _ in code)
    blk = lambda a: next(((lo, hi) for lo, hi, _ in code if lo <= a < hi), (a, a))
    ins = {}
    for line in dis.split('\n'):
        mm = re.match(r'^\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)\s*\t?(.*)$', line)
        if mm:
            a = int(mm.group(1), 16)
            if inr(a) and a not in ins: ins[a] = mm.group(3).split(';')[0].strip()
    addrs = sorted(ins); nxt = {a: b for a, b in zip(addrs, addrs[1:])}
    calls, stock, jl = set(), set(), set()
    for line in dis.split('\n'):
        mm = re.match(r'^\s*([0-9a-f]+):.*\bJUMP\.L\s+0x0x([0-9a-f]+)', line)
        if mm and inr(int(mm.group(2), 16)): jl.add(int(mm.group(2), 16))
    for line in dis.split('\n'):
        mm = re.match(r'^\s*([0-9a-f]+):.*\bCALL\s+0x0x([0-9a-f]+)', line)
        if mm:
            t, s = int(mm.group(2), 16), int(mm.group(1), 16)
            if inr(t):
                calls.add(t)
                if not inr(s): stock.add(t)
    for i in range(0, len(st) - 3, 4):
        v = struct.unpack_from('<I', img, i)[0]
        if inr(v) and not inr(i + 0x20000) and v != struct.unpack_from('<I', st, i)[0]:
            calls.add(v); stock.add(v)
    bad = []
    # 1. registers
    SAVED = {'R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5'}
    def dests(t):
        out = set()
        for part in [p.strip() for p in t.split('||')]:
            if re.match(r'^\(?[RP]\d:\d', part) or part.startswith('['): continue
            mm = re.match(r'^(?:IF !?CC )?([RP][0-7])(?:\.[LH])?\s*(=|\+=|-=|\*=|<<=|>>=|>>>=|&=|\|=)', part)
            if mm: out.add(mm.group(1))
            mm = re.match(r'^(BITSET|BITCLR|BITTGL)\s*\(([RP][0-7])', part)
            if mm: out.add(mm.group(2))
        return out
    def regs(t):
        out = set()
        for g in re.findall(r'([RP])(\d):(\d)', t):
            out |= {f'{g[0]}{k}' for k in range(int(g[2]), int(g[1]) + 1)}
        mm = re.match(r'^\[--SP\]\s*=\s*([RP][0-7])$', t)
        if mm: out.add(mm.group(1))
        return out
    # per function: registers written, registers pushed, functions it calls (our own code only)
    info = {}
    for e in sorted(calls | jl):
        a, saved, wrote, far, callees = e, set(), {}, e, set()
        for _ in range(600):
            if a not in ins: break
            t = ins[a]
            mm = re.match(r'^(?:IF !?CC )?JUMP(?:\.[SL])?\s+0x0x([0-9a-f]+)', t)
            if mm and blk(e)[0] <= int(mm.group(1), 16) < blk(e)[1]: far = max(far, int(mm.group(1), 16))   # same block only
            mm = re.match(r'^(?:CALL|JUMP\.L)\s+0x0x([0-9a-f]+)', t)
            if mm and int(mm.group(1), 16) in (calls | jl): callees.add((int(mm.group(1), 16), a, t.startswith('CALL')))
            if t.startswith('[--SP]'): saved |= regs(t)
            for d in dests(t):
                if d in SAVED and d not in saved: wrote.setdefault(d, a)
            if a not in nxt or (nxt[a] in calls and nxt[a] != e): break
            if (t.startswith(('RTS', 'RTI')) or re.match(r'^JUMP(\.[SL])? ', t)) and far <= a: break
            a = nxt[a]
        info[e] = (saved, wrote, callees)
    # clobbers, through our own callees (a tail JUMP.L passes them on as well), until nothing changes
    clob = {e: set(info[e][1]) for e in info}
    for _ in range(50):
        changed = False
        for e, (saved, wrote, callees) in info.items():
            for c, site, iscall in callees:
                add = (clob.get(c, set()) - saved) if c not in OK else set()
                if not add <= clob[e]: clob[e] |= add; changed = True
        if not changed: break
    for e in sorted(stock):
        if clob.get(e) and e not in OK:
            bad.append(f'{e:#x} (entered from stock code): changes {sorted(clob[e])} without saving them')
    # our own calls: a register the callee changes must not be read after the call before it is written again
    def reads(t, r):
        if re.match(r'^\(.*\)\s*=\s*\[SP\+\+\]', t): return False          # a pop restores, it does not read
        for part in [p.strip() for p in t.split('||')]:
            mm = re.match(r'^(?:IF !?CC )?([RP][0-7])(?:\.[LH])?\s*=(?!=)(.*)$', part)
            rhs = mm.group(2) if mm and mm.group(1) == r else part
            if re.search(r'\b' + r + r'\b', rhs): return True
        return False
    for e, (saved, wrote, callees) in info.items():
        for c, site, iscall in callees:
            if not iscall or c in OK: continue
            # only registers the caller itself set before the call: those it may expect to keep
            before, a = set(), e
            while a is not None and a < site:
                if a in ins: before |= dests(ins[a])
                a = nxt.get(a)
            for r in sorted((clob.get(c, set()) & before) - OUTS.get(c, (set(),))[0]):
                a = nxt.get(site)
                for _ in range(80):
                    if a is None or a not in ins: break
                    t = ins[a]
                    if reads(t, r):
                        bad.append(f'{site:#x}: after CALL {c:#x} (changes {r}) {r} is still used at {a:#x}: {t}'); break
                    if r in dests(t) or t.startswith(('RTS', 'JUMP')) or re.match(r'^\(.*\)\s*=\s*\[SP\+\+\]', t): break
                    a = nxt.get(a)
    # 2. stack balance
    def eff(t):
        mm = re.match(r'^\[--SP\]\s*=\s*\((.*)\)$', t)
        if mm: return sum((8 if g[0] == 'R' else 6) - int(g[2]) for g in re.findall(r'([RP])(\d):(\d)', mm.group(1)))
        if re.match(r'^\[--SP\]\s*=', t): return 1
        mm = re.match(r'^\((.*)\)\s*=\s*\[SP\+\+\]$', t)
        if mm: return -sum((8 if g[0] == 'R' else 6) - int(g[2]) for g in re.findall(r'([RP])(\d):(\d)', mm.group(1)))
        if re.match(r'^[A-Z0-9_.]+\s*=\s*\[SP\+\+\]$', t): return -1
        return 0
    for e in sorted(calls):
        if e in OK: continue
        seen, work, found = set(), [(e, 0, 0)], None
        while work and not found and len(seen) < 5000:
            a, d, lk = work.pop()
            if (a, d, lk) in seen: continue
            seen.add((a, d, lk))
            if a not in ins:
                if d or lk: found = f'{e:#x}: falls out of our code at {a:#x} with the stack not restored'
                continue
            t = ins[a]
            for part in [p.strip() for p in t.split('||')]:
                d += eff(part); lk += part.startswith('LINK') - part.startswith('UNLINK')
            if d < 0 or lk < 0: found = f'{e:#x}: pops more than it pushed at {a:#x}'; break
            if t.startswith('RTS'):
                if d or lk: found = f'{e:#x}: RTS at {a:#x} with the stack not restored'
                continue
            mm = re.match(r'^(IF !?CC )?JUMP(?:\.[SLX])?\s+0x0x([0-9a-f]+)', t)
            if mm:
                tg = int(mm.group(2), 16)
                if inr(tg): work.append((tg, d, lk))
                elif d or lk: found = f'{e:#x}: jumps out to {tg:#x} at {a:#x} with the stack not restored'
                if not mm.group(1): continue
            if re.match(r'^JUMP\s*\(', t) or t.startswith(('RTI', 'ILLEGAL')): continue
            if a in nxt: work.append((nxt[a], d, lk))
        if found: bad.append(found)
    print(f'{len(stock)} functions entered from stock code, {len(calls)} entries in all, {len(OK)} + {len(OUTS)} known exceptions')
    for b in bad: print('PROBLEM', b)
    print('all OK' if not bad else f'{len(bad)} problems')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
