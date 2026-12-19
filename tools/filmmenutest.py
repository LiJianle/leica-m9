#!/usr/bin/env python3
"""Step 45 / 49 check in the GDB Blackfin simulator, on the real built image (mod-menu49.json):
- lk_con / lk_sat: every look x 暗部高光细节 x contrast x saturation x colour space x ISO (PULL 80 / other):
  off and monochrome give step 44's bytes, a look gives the byte that makes the image chip read its table;
- lk_cap / lk_mat: the small picture gets the same tone table and the matching matrix; DNG only or monochrome: the
  same small picture as with 仿色 off;
- fm_pack / fm_unpack: random settings give the same settings back; a word of older firmware (0x5a) reads as
  look / grain / date off, the rest as before; another word changes nothing;
- fm_scale: card-space estimate x 1.625 for fine pictures with grain or JPEG 高画质;
- registers R4-R7, P3-P5 and SP kept.

    python3 tools/filmmenutest.py
"""
import itertools, json, os, random, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from awbtest import SIM, OBJCOPY, FIS, PROM
from pixopts import built_image
import filmlook as fl
import lookfix as lf
import filmmenu as fm
import jpegest
import profiles as P

ROOT = fm.ROOT
LO, HI, HARN, SUBR = 0x20000, 0x900000, 0x30000, 0x32000          # harness in stock code the test never runs
REC, TP, OBJ, TBL, OUT, CAP, CASES, STACK = 0x400000, 0x410000, 0x420000, 0x500000, 0x4f0000, 0x4f1000, 0x600000, 0x4fe000
SAVED = ['R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5']
MARK = {r: 0x5a5a0000 + i for i, r in enumerate(SAVED)}
NW = 32                                                            # words per case


def main():
    d = os.path.join(ROOT, 'mods', 'm9-plus')
    m = json.load(open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(d, 'mod-menu49.json')))
    if '第 62 步' in m['name']: import look800; look800.activate()
    if '第 81 步' in m['name']: import look81; look81.activate()
    m44 = json.load(open(os.path.join(d, 'mod-menu44.json')))
    img44 = built_image(m44); full = built_image(m); new = '第 49 步' in m['name']
    NL, con_byte, sat_byte, mats = (lf.NLOOK, lf.con_byte, lf.sat_byte, lf.matrices()) if new else (4, fl.con_byte, fl.sat_byte, fl.matrices())
    X = fm.externals(img44, open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(), d)
    X.update(look=0x100000, grain=0x100004, date=0x100008); fm.assemble(X); G = fm.RAsm.G           # as in filmmenu.build
    X.update(look=G['fm_set'], grain=G['fm_set'] + 4, date=G['fm_set'] + 8); out = fm.assemble(X); G = fm.RAsm.G
    for lo, hi, r, code, cs in out:
        have = bytearray(full[lo - 0x20000:lo - 0x20000 + len(code)]); o = G['fx_start'] - lo
        if 0 <= o < len(code):
            have[o:o + 6] = code[o:o + 6]                              # step 47 replaces these 6 bytes (tools/playjpg.py)
        for lab, n in (('fm_tr', 24),):                             # step 48 renames a look (tools/thumbpair.py)
            o = G[lab] - lo
            if 0 <= o < len(code): have[o:o + n] = code[o:o + n]
        w = struct.pack('<I', G['t_l1']); o = code.find(w)             # ... and its place in the option table
        if o >= 0: have[o:o + 4] = w
        assert new or have == code, 'the mod is not built from this source'          # step 49: tools/lookfix.py checks the bytes it changes
    luts = open(os.path.join(d, m['replace']['LUTS/PROCESS/LUTS']), 'rb').read()
    h1, h2 = struct.unpack_from('<II', luts, 4)
    img = bytearray(HI - LO); img[:len(full)] = full
    SET = G['fm_set']
    glob = [a for a, _ in P.FLAGS if a != P.TONE]

    look_cases = [(lk, tone, con, sat, cs, iso, jpg) for lk in range(NL + 1) for tone in (0, 1, 2) for con in range(5)
                  for sat in range(7) for cs in (0, 1) for iso in (1, 7) for jpg in (1, 0)]
    rng = random.Random(45)
    packs = [([rng.randint(0, 1) for _ in glob], rng.randint(0, 2), rng.randint(-9, 9), rng.randint(-9, 9), rng.randint(0, NL), rng.randint(0, 3), rng.randint(0, 4))
             for _ in range(300)]

    s = Asm(SUBR)                                                  # case(P4): kept registers are checked in here
    s.label('begin')
    s.li('P0', CAP); s.mov('R0', 'SP'); s.st32('P0', 0x40, 'R0')
    s.rts()
    sc = s.assemble()

    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x40)
    a.li('R0', CASES); a.li('P0', CAP); a.st32('P0', 0, 'R0')
    a.li('R0', len(look_cases)); a.st32('P0', 4, 'R0')

    def cur(p='P0'):
        a.li(p, CAP); a.ld32(p, p, 0)

    def marks(keep):
        for r in SAVED:
            if r not in keep:
                a.li(r, MARK[r])

    seq = itertools.count()

    def check(slot, keep):
        """R0 -> case[slot]; kept registers and SP -> error counter"""
        a.mov('P1', 'R0')
        cur('P0'); a.st32('P0', 4 * slot, 'P1')
        for r in SAVED:
            lab = f'c{slot}_{r}_{next(seq)}'
            a.mov('R0', r); a.li('R1', keep.get(r, MARK[r])); a.cmp('R0', '==', 'R1'); a.if_cc(lab)
            a.li('P1', CAP); a.ld32('R1', 'P1', 8); a.add7('R1', 1); a.st32('P1', 8, 'R1')
            a.label(lab)
        lab = f'c{slot}_sp_{next(seq)}'
        a.mov('R0', 'SP'); a.li('R1', STACK - 0x40); a.cmp('R0', '==', 'R1'); a.if_cc(lab)
        a.li('P1', CAP); a.ld32('R1', 'P1', 8); a.add7('R1', 1); a.st32('P1', 8, 'R1')
        a.label(lab)

    a.label('lk')
    cur('P5'); a.li('P4', REC)
    a.ld32('R0', 'P5', 0); a.li('P0', SET); a.st32('P0', 0, 'R0')
    a.ld32('R0', 'P5', 4); a.li('P0', P.TONE); a.st32('P0', 0, 'R0')
    for i, off, b in ((2, 0x440, 0), (3, 0x44c, 0), (4, 0x448, 0), (5, 0x40, 1)):
        a.ld32('R0', 'P5', 4 * i); a.st32('P4', off, 'R0')
    a.ld32('R0', 'P5', 24); a.st32('P4', 0xc, 'R0')
    a.ld32('R0', 'P5', 20); a.stb('P4', 0x135, 'R0')
    a.ld32('R0', 'P5', 16); a.stb('P4', 0x13a, 'R0')
    marks(('P5',)); a.li('P5', REC)
    a.call(G['lk_con']); check(7, {'P5': REC}); a.li('P0', CAP); a.ld32('P1', 'P0', 0); a.ld32('R0', 'P1', 28); a.li('P0', REC); a.stb('P0', 0x136, 'R0')
    a.call(G['lk_sat']); check(8, {'P5': REC}); a.li('P0', CAP); a.ld32('P1', 'P0', 0); a.ld32('R0', 'P1', 32); a.li('P0', REC); a.stb('P0', 0x137, 'R0')
    # the two calls of thumbproc_compute_awb
    a.li('P3', TP); a.li('P0', REC); a.ld32('R0', 'P0', 0x40); a.st32('SP', 0xc, 'R0')
    a.ld32('R1', 'P0', 0x448); a.ld32('R2', 'P0', 0x440); a.li('R0', OBJ); a.call(G['lk_cap']); check(9, {'P5': REC, 'P3': TP})
    a.li('R0', OUT); a.st32('SP', 0xc, 'R0')
    a.li('P0', REC); a.ld32('R1', 'P0', 0x448); a.ld32('R2', 'P0', 0x44c); a.li('R0', OBJ); a.call(G['lk_mat']); check(10, {'P5': REC, 'P3': TP})
    cur('P0'); a.li('P1', OUT)
    for i in range(9):
        a.ld32('R0', 'P1', 4 * i); a.st32('P0', 44 + 4 * i, 'R0')
    a.li('P0', CAP); a.ld32('R0', 'P0', 0); a.li('R1', 4 * NW); a.add('R0', 'R0', 'R1'); a.st32('P0', 0, 'R0')
    a.ld32('R0', 'P0', 4); a.add7('R0', -1); a.st32('P0', 4, 'R0'); a.cmp('R0', '==', 0); a.if_far('lk', neg=True)

    # pack: globals in words 0..n, results: 12 pack word, 13.. after 0x5b, 22.. after 0x5a, 31 = changed by a foreign word
    gl = glob + [P.TONE, P.WBS, P.WBS + 4, SET, SET + 4, SET + 8]
    assert len(gl) == 9, len(gl)
    a.li('R0', len(packs)); a.li('P0', CAP); a.st32('P0', 4, 'R0')
    a.label('pk')
    cur('P5')
    for i, g in enumerate(gl):
        a.ld32('R0', 'P5', 4 * i); a.li('P0', g); a.st32('P0', 0, 'R0')
    marks(())
    a.call(G['fm_pack']); check(12, {})
    for k, slot in ((0, 13), (1, 22), (2, 31)):
        for g in gl:
            a.li('P0', g); a.li('R0', 3); a.st32('P0', 0, 'R0')
        cur('P0'); a.ld32('R0', 'P0', 48)
        a.li('R1', 0xffffff); a.and_('R0', 'R0', 'R1'); a.li('R1', [fm.MAGIC2, P.MAGIC, 0x5c][k] << 24); a.or_('R0', 'R0', 'R1')
        a.call(G['fm_unpack']); a.li('R0', 0); check(9, {}); cur('P0')
        if k < 2:
            for i, g in enumerate(gl):
                a.li('P1', g); a.ld32('R0', 'P1', 0); a.st32('P0', 4 * (slot + i), 'R0')
        else:
            a.li('R2', 0)
            for g in gl:
                a.li('P1', g); a.ld32('R0', 'P1', 0); a.add('R2', 'R2', 'R0')
            a.st32('P0', 4 * slot, 'R2')
    a.li('P0', CAP); a.ld32('R0', 'P0', 0); a.li('R1', 4 * NW); a.add('R0', 'R0', 'R1'); a.st32('P0', 0, 'R0')
    a.ld32('R0', 'P0', 4); a.add7('R0', -1); a.st32('P0', 4, 'R0'); a.cmp('R0', '==', 0); a.if_far('pk', neg=True)
    # card-space estimate
    sc_cases = [(g, q, k) for g in (0, 1, 3) for q in (0, 1) for k in (0, 1)]
    for i, (g, q, k) in enumerate(sc_cases):
        a.li('P0', SET); a.li('R0', g); a.st32('P0', 4, 'R0'); a.li('P0', jpegest.SWITCH); a.li('R0', q); a.st32('P0', 0, 'R0')
        a.li('P2', CAP + 0x50); a.li('R0', 8000); a.st32('P2', 0, 'R0'); a.li('R2', k); a.call(G['fm_scale']); a.li('P0', CAP + 0x60); a.st32('P0', 4 * i, 'R0')
    a.li('P0', CAP); a.li('R0', 0x600d); a.st32('P0', 12, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify(); assert HARN + len(code) < SUBR

    def put(addr, b):
        img[addr - LO:addr - LO + len(b)] = b
    put(HARN, code); put(SUBR, sc)
    put(TBL, luts[h1:])
    img[OBJ + 0x5d7d - LO] = 1
    # the two getters' pointer tables (20 tone tables, then the matrices) as luts_load fills them
    put(OBJ + 0x5f2c, b''.join(struct.pack('<I', TBL + 2048 * i) for i in range(20)))
    put(TP + 0x4200, struct.pack('<I', REC))
    for i, c in enumerate(look_cases):
        put(CASES + 4 * NW * i, struct.pack('<7i', *c))
    base2 = CASES + 4 * NW * len(look_cases)
    for i, (f, tone, wa, wg, lk, gr, dt) in enumerate(packs):
        put(base2 + 4 * NW * i, struct.pack('<9i', *f, tone, wa, wg, lk, gr, dt))
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='600000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                           capture_output=True, timeout=600, env=env)
        D = open(dump, 'rb').read()
    left, regbad, done = struct.unpack_from('<3I', D, CAP + 4)
    assert done == 0x600d, (f'harness did not finish, {left} cases left', r.stderr[-300:])
    bad = 0
    def fail(*x):
        nonlocal bad
        bad += 1
        if bad < 12 or os.environ.get("FM_ALL"):
            print('MISMATCH', *x)
    plain = {}; looks = lf.LOOKS
    if any('第 59 步' in p_.get('note', '') for p_ in m['patches']):          # step 59: the looks' tables made again (tools/looklat.py)
        import looklat
        looks = [dict(l, t=looklat.curve(l['t']).tolist()) for l in looks]
    import look72
    for step, lk_, stops in (('第 72 步', 1, -.5), ('第 76 步', 5, .5)):     # 5207+ half a stop darker, 5207 half a stop brighter
        if step in m['name']:
            looks[lk_ - 1] = dict(looks[lk_ - 1], t=list(look72.shift(bytes(looks[lk_ - 1]['t']), stops)))
    if '第 78 步' in m['name']:                                         # step 78: look tables made again for the gentler fold
        import hlknee78
        looks = [dict(l, t=list(hlknee78.remap(bytes(l['t'])))) for l in looks]
    if '第 79 步' in m['name']:                                         # step 79: 5207 0.2 EV darker, in the step-78 fold
        import look79
        looks[4] = dict(looks[4], t=list(look79.shift(bytes(looks[4]['t']), look79.STOPS[68])))
        if '第 81 步' not in m['name']:                                  # step 81: 800T data replaced, made without step 79's shift
            looks[1] = dict(looks[1], t=list(look79.shift(bytes(looks[1]['t']), look79.STOPS[62])))
    tone_c = {0: None, 1: 22, 2: 42} if '第 75 步' in m['name'] else {0: None, 1: 1, 2: 40}    # step 75: 标准 / 增强 codes for tt_cap
    for i, c in enumerate(look_cases):
        lk, tone, con, sat, cs, iso, jpg = c
        w = struct.unpack_from(f'<{NW}i', D, CASES + 4 * NW * i)
        on = lk and sat not in (5, 6)
        wcon = con_byte(lk, cs, iso) if on else (tone_c[tone] or con) if con == 2 else con
        wsat = sat_byte(lk, cs) if on else sat
        if (w[7], w[8]) != (wcon, wsat):
            fail('bytes', c, w[7:9], (wcon, wsat))
        if on:
            # what the image chip will read
            T = h1 + 2048 * (10 * (iso == 1) + 5 * cs + w[7]); M = h2 + 36 * (5 * cs + w[8])
            if iso != 1 and luts[T:T + 2048] != bytes(looks[lk - 1]['t']):
                fail('tone table', c)
            if list(struct.unpack_from('<18h', luts, M)) != [v for q in mats[lk - 1 + NL * cs] for r_ in q for v in r_]:
                fail('matrix', c)
        if on and jpg:
            t = w[9] & 0xffffffff
            if t != TBL + T - h1:
                fail('thumb table', c, hex(t), hex(TBL + T - h1))
            if list(w[11:20]) != [(x + y) // 2 for ra, rb in zip(*mats[lk - 1 + NL * cs]) for x, y in zip(ra, rb)]:
                fail('thumb matrix', c, w[11:20])
        else:
            # no look, monochrome or DNG only: the small picture must be what it is with 仿色 off
            small = (w[9], *w[11:20])
            if lk == 0:
                plain[c[1:]] = small
            elif small != plain[c[1:]]:
                fail('small picture is not the one without a look', c, small, plain[c[1:]])
    for i, (f, tone, wa, wg, lk, gr, dt) in enumerate(packs):
        w = struct.unpack_from(f'<{NW}i', D, base2 + 4 * NW * i)
        lk_r = 2 if lk == 4 and '第 67 步' in m['name'] else 5 if lk == 3 and '第 73 步' in m['name'] else 5 if lk == 1 and '第 80 步' in m['name'] else lk
        want = (*f, tone, wa, wg, lk_r, gr, dt)          # step 67: a stored 500T is read as 800T; step 73: STV MCY as 5207
        if w[13:22] != want:
            fail('pack', want, hex(w[12] & 0xffffffff), w[13:22])
        if w[22:31] != want[:6] + (0, 0, 0):
            fail('old word', want, w[22:31])
        if w[31] != 27:
            fail('foreign word', w[31])
    est = struct.unpack_from(f'<{len(sc_cases)}i', D, CAP + 0x60)
    for c, e in zip(sc_cases, est):
        if e != (13000 if (c[0] or (c[1] and c[2] == 0)) else 8000):
            fail('estimate', c, e)
    if regbad:
        fail('registers or stack changed', regbad)
    print(f'{len(look_cases)} look cases, {len(packs)} settings words, {len(sc_cases)} estimates: {bad} mismatches')
    return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
