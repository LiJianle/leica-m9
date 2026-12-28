#!/usr/bin/env python3
"""Static checks of the code a mod adds to BF547 (step 87 audit, 2026-12-19).

  python3 tools/codecheck.py mods/m9-plus/mod-menuNN.json

1. Registers: a function entered from stock code (a stock CALL site, a method-table slot, a JUMP.L that replaces the start
   of a stock function or a tail call, or a call from the L1 code) must push every callee-saved register (R4-R7, P3-P5)
   it writes. A JUMP.L in the middle of a stock function is an inline hook: which registers are free there cannot be seen
   here, so each one must be listed in INLINE after it was checked by hand.
2. Stack: on every path (both sides of each branch), RTS and jumps that leave our code must have popped what
   was pushed and undone LINK.
Known, checked exceptions are listed in OK below with the reason; anything else fails (exit 1).
"""
import json, os, re, struct, subprocess, sys, tempfile
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, 'tools'))
from pixopts import built_image, stock_path
OBJDUMP = os.environ.get('OBJDUMP', '/opt/homebrew/opt/binutils/bin/objdump')
OK = {
    0x2db8c: 'lt_fix (step 49): inline hook in the thumbnail pixel loop, R0-R7 / P2 are free there (tools/lookfix.py ch_thumb)',
    0x50b64: 'lens table code: the code after its RTS is a separate function reached by JUMP',
    0x5ae54: 'look_thumb (step 45): data tables follow the last RTS',
    0x477a0: 'ev_draw (step 67): inline in pop_draw (push R7:4/P5:3, LINK 0x28); leaves pop_draw itself (tools/setpage.py)',
    0xcb100: 'calls the stock function at 0x75280 past its replaced prologue (same push + R6.H)',
    0xcb8e4: 'calls the stock function at 0x755f8 past its replaced prologue (same push + LINK)',
    0x229a2: 'fused DCT entry (step 110, PR #5): pushes R7:4 like the stock transform 0x22998, falls into the stock DCT tail, which pops them',
    0xd665a: 'calls the stock function at 0x75584 past its replaced prologue (same push + LINK)',
}
# inline hooks: JUMP.L in the middle of a stock function -> what was checked by hand in the code around it
INLINE = {
    0x48ed0: 'au_rev (step 122): uses R0 and P2; P2 is loaded there anyway, R0 is set again at 0x48eda; its way out 0x48f72 (UNLINK, R0 = P4 ..) is the one of this very function',
    0x3df88: '0x50b8a, lens table (step 22): replaces the copy loop 0x3df88-0x3dfbe, writes what that loop wrote',
    0x8195a: '0xe1b80, mq_post (step 142): the last instruction of timer_msg_on_expire, its frame is undone already; R0, R1 are the arguments, everything else is free as at an RTS',
    0x408b0: '0x5f770, ka (step 85): writes R0 and R3; both are set again before they are read at 0x4083e and 0x408b6',
    0x88f30: '0x8683c, aa_char (step 58): R0, R1, R2, P0 are free there; the drawing part pushes R7:4, P5:3',
}
# places in stock functions our code jumps to with that function's frame already built: (words pushed, LINKs), why
FRAME = {0xafb2a: ((7, 1), 'rest of the small-picture line function 0xafa24 (step 45): pushes R7:4, P5:3 and LINK like it, its end undoes both')}
# helpers that return results in callee-saved registers on purpose (the caller reads them after the call)
OUTS = {
    0xd6680: ({'R6', 'R7'}, 'awb_edge (step 33): R6 / R7 in and out (tools/awbedge.py)'),
    0x3afec: ({'R6', 'R7'}, 'awb_day (step 102): R6 / R7 in and out (tools/awbday102.py)'),
    0x80ce0: ({'R6', 'R7'}, 'awb_day (step 107): R6 / R7 in and out (tools/awbwarm107.py)'),
    0x47278: ({'R6'}, 'd_cap (step 109): R6 = the ratio, in and out (tools/awbcap109.py)'),
    0xd22e4: ({'P5'}, 'lv_pr (step 104): P5 = next unit, in and out (tools/local104.py)'),
    0xd67c2: ({'R4', 'R5', 'R6', 'R7'}, 'ae_add (step 33): sums in R4-R6, count in R7'),
    0x7e8ee: ({'R4', 'R5', 'R6'}, 'small-picture highlight reconstruction (step 51): R, G, B in and out'),
    0xca6a6: ({'R7'}, 'ab_mar (step 67): returns the right end of the value in R7 (tools/setpage.py)'),
    0xc1c20: ({'R5'}, 'uz_ax (step 55): returns a coordinate in R5 (tools/unzoom.py)'),
    0x4a0f8: ({'P4'}, 'scan_row (step 14): P4 = candidate list write pointer, in and out (tools/pixdetect.py)'),
}


def listing(b):
    with tempfile.NamedTemporaryFile(suffix='.bin') as tmp:
        tmp.write(b); tmp.flush()
        return subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'bfin', '--adjust-vma=0x20000', tmp.name], capture_output=True, text=True, check=True).stdout


def l1_calls(b):
    """(site, target) of every CALL / JUMP.L in the code that runs from L1 (file 0x20008-0x2733c, there at 0xffa00000): relative ones, and
    CALL (Pn) with Pn loaded with a constant before"""
    out, half = [], {}
    for i in range(8, 0x733c, 2):
        h, v = struct.unpack_from('<HH', b, i)
        if h >> 8 in (0xe2, 0xe3): out.append((i + 0x20000, 0xffa00000 + i - 8 + 2 * (((h & 0xff) << 16 | v) - ((h & 0x80) << 17)) & 0xffffffff))
        if h >> 8 == 0xe1 and h & 0x38 == 8: half.setdefault(h & 7, {})[h >> 6 & 1] = v      # Pn.L / Pn.H = v
        if h & 0xfff8 == 0x60 and len(half.get(h & 7, {})) == 2: out.append((i + 0x20000, half[h & 7][1] << 16 | half[h & 7][0]))
    return out


def over_live(P, img):
    """pieces said to lie in unused factory code (tools/freespace.py) that do not (tools/deadcode.py): allowed only when all of the factory function that is
    left, right before the piece, is a jump of ours to somewhere else (step 143). A text of step 118 over a function in use froze v1.4"""
    o = subprocess.run([sys.executable, os.path.join(ROOT, 'tools', 'deadcode.py'), '--min', '2'], capture_output=True, text=True, check=True).stdout
    runs = [(int(a, 16), int(b, 16)) for a, b in re.findall(r'^0x([0-9a-f]+)-0x([0-9a-f]+)', o, re.M)]
    jump = lambda a: any(hi == a and hi - lo == 4 and img[lo - 0x20000 + 1] == 0xe2 for lo, hi, _ in P)
    return [f'{lo:#x}: {n[:40]}: lies over factory code that is in use' for lo, hi, n in P if '没人调用' in n and not any(a <= lo and hi <= b for a, b in runs) and not jump(lo)]


def main():
    m = json.load(open(sys.argv[1]))
    img = bytes(built_image(m)); st = open(stock_path(m), 'rb').read(); dis = listing(img)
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
    bad, inline, hooked = over_live(P, img), 0, []
    names = {0xe3: 'CALL', 0xe2: 'JUMP.L'}
    sdis = listing(st)
    starts = {int(x, 16) for x in re.findall(r'\b(?:CALL|JUMP\.L)\s+0x0x([0-9a-f]+)', sdis)} | {struct.unpack_from('<I', st, i)[0] for i in range(0, len(st) - 3, 4)}
    for line in dis.split('\n'):                               # JUMP.L from stock code into ours
        mm = re.match(r'^\s*([0-9a-f]+):.*\bJUMP\.L\s+0x0x([0-9a-f]+)', line)
        if not mm: continue
        s, t = int(mm.group(1), 16), int(mm.group(2), 16); o = st[s - 0x20000:s - 0x20000 + 4]
        if not inr(t) or inr(s) or img[s - 0x20000:s - 0x20000 + 4] == o: continue
        if s in starts or o[1] in names or o[2:] == b'\x10\x00': calls.add(t); stock.add(t); hooked.append(s)   # function start, call, or 'R0 = [P2]; RTS'
        else:
            inline += 1
            if s not in INLINE: bad.append(f'{s:#x}: inline hook into {t:#x}: check by hand which registers are free there, then list it in INLINE')
    for s, t in l1_calls(img):                                  # calls from the L1 code
        if inr(t): calls.add(t); stock.add(t)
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
    def replaced(t, d, lk):
        """a jump back to t, just behind the replaced start of a stock function, that has done that function's own push + LINK"""
        for s in hooked:
            if not 0 < t - s <= 12: continue
            a = s; q = l = 0
            while a < t:
                x, n = old.get(a, ('', 2)); a += n
                q += eff(x); l += x.startswith('LINK')
            if a == t and (q, l) == (d, lk): return True
        return False
    old = {int(q[1], 16): (q[3].split(';')[0].strip(), len(q[2].split())) for q in re.finditer(r'^\s*([0-9a-f]+):\t((?:[0-9a-f]{2} )+)\s*\t?(.*)$', sdis, re.M)}
    for e in sorted(calls):
        if e in OK: continue
        seen, work, found = set(), [(e, 0, 0, None)], None
        while work and not found and len(seen) < 5000:
            a, d, lk, fr = work.pop()                          # fr = (size of the last LINK, words pushed before it)
            if (a, d, lk, fr) in seen: continue
            seen.add((a, d, lk, fr))
            if a not in ins:
                if d or lk: found = f'{e:#x}: falls out of our code at {a:#x} with the stack not restored'
                continue
            t = ins[a]
            for part in [p.strip() for p in t.split('||')]:
                w = re.match(r'^[BW]?\[SP \+ 0x([0-9a-f]+)\]\s*=', part)      # 3. a store above the function's own frame hits the saved FP / RETS / registers
                if w and fr and int(w.group(1), 16) >= fr[0] + 4 * (d - fr[1]): found = f'{e:#x}: {part} at {a:#x} writes over the frame saved by LINK {fr[0]:#x}'
                d += eff(part); lk += part.startswith('LINK') - part.startswith('UNLINK')
                if part.startswith('LINK'): fr = (int(re.search(r'0x([0-9a-f]+)', part).group(1), 16), d)
                elif part.startswith('UNLINK'): fr = None
            if found: break
            if d < 0 or lk < 0: found = f'{e:#x}: pops more than it pushed at {a:#x}'; break
            if t.startswith('RTS'):
                if d or lk: found = f'{e:#x}: RTS at {a:#x} with the stack not restored'
                continue
            mm = re.match(r'^(IF !?CC )?JUMP(?:\.[SLX])?\s+0x0x([0-9a-f]+)', t)
            if mm:
                tg = int(mm.group(2), 16)
                if inr(tg): work.append((tg, d, lk, fr))
                elif (d or lk) and not replaced(tg, d, lk) and FRAME.get(tg, (0,))[0] != (d, lk): found = f'{e:#x}: jumps out to {tg:#x} at {a:#x} with the stack not restored'
                if not mm.group(1): continue
            if re.match(r'^JUMP\s*\(', t) or t.startswith(('RTI', 'ILLEGAL')): continue
            if a in nxt: work.append((nxt[a], d, lk, fr))
        if found: bad.append(found)
    print(f'{len(stock)} functions entered from stock code, {len(calls)} entries in all, {inline} inline hooks, {len(OK)} + {len(OUTS)} known exceptions')
    for b in bad: print('PROBLEM', b)
    print('all OK' if not bad else f'{len(bad)} problems')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
