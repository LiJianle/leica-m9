#!/usr/bin/env python3
"""Step 48 / 49 check in the GDB Blackfin simulator: small picture = JPG, pixel by pixel.

For every look x contrast x saturation x colour space x ISO x file format the real code of the built mod runs in the
order of a shot: acqrec_fill_proc_settings 0x37070 (writes the settings bytes for the image chip), thumbproc_compute_awb
0xb0004 (tone table, matrix), thumb_line_to_rgb 0xafa24 on lines 0 and 1. Nothing it computes is filled in by hand.
Stubs (RTS): the DMA fill of the flat shading tables 0x91070, the event flag 0x372d0.
The result must equal
  look on + JPG     the image chip's rule applied to the same settings bytes: pair of matrices, tone table (model below),
                    from step 49 on + the correction table (tools/lookfix.py model_thumb)
  otherwise         the same lines from the base build (mod-menu47, look off)
Also: registers, stack, shading and tone table untouched.

    python3 tools/thumbpairtest.py [mod.json]
"""
import json, os, struct, subprocess, sys, tempfile
import numpy as np
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from awbtest import SIM, OBJCOPY, FIS, PROM
from pixopts import built_image, ROOT
from infocells import call_target
import filmlook as fl
import lookfix as lf

LO, HI, HARN = 0x20000, 0xa00000, 0x30000
REC, TP, OBJ, BUF, PARAM, SETT, TBL, CAP, OUT, STACK = 0x400000, 0x410000, 0x420000, 0x430000, 0x438000, 0x439000, 0x500000, 0x4f1000, 0x600000, 0x4fe000
KEEP = ['R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5']; MARK = {r: 0x5a5a0000 + i for i, r in enumerate(KEEP)}
W = 320; NB = 2 * W * 3; GRIDS, JOB = 0x5e0000, 0x4f0800


def run(mod, cases, src, shade, luts, SET, tone=None, rm=None):
    """rm (tools/remjpg112test.py): dict(on, rm_on address, grids, gains): 二次测光 set to `on`; case number i uses record slot i % 7, grid
    grids[case[6]], exposure compensation case[7]; at the end the settings go out as for a JPG job (the tail jump at 0x3a036)"""
    h1 = struct.unpack_from('<I', luts, 4)[0]
    img = bytearray(HI - LO); b = built_image(mod); img[:len(b)] = b
    put = lambda x, v: img.__setitem__(slice(x - LO, x - LO + len(v)), v)
    for x in (0x91070, 0x372d0): put(x, bytes.fromhex('1000'))
    put(0xc5540, bytes.fromhex('00601000'))                       # step 62: no memory = no halo (tools/look800test.py checks the halo)
    CASES = 0x5c0000; assert TBL + len(luts) <= CASES
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x40)
    a.li('P0', CAP); a.li('R0', CASES); a.st32('P0', 0, 'R0'); a.li('R0', len(cases)); a.st32('P0', 4, 'R0'); a.li('R0', OUT); a.st32('P0', 8, 'R0')
    a.li('P0', 0xe2fb8); a.li('R0', OBJ); a.st32('P0', 0, 'R0')
    a.label('lp')
    a.li('P0', CAP); a.ld32('P5', 'P0', 0); a.li('P4', REC)
    a.ld32('R0', 'P5', 0); a.li('P0', SET); a.st32('P0', 0, 'R0')
    for i, off in ((1, 0x440), (2, 0x44c), (3, 0x448), (4, 0x40), (5, 0xc)):
        a.ld32('R0', 'P5', 4 * i); a.st32('P4', off, 'R0')
    a.li('R0', REC); a.li('R1', PARAM); a.call(0x37070)
    for r in KEEP: a.li(r, MARK[r])
    if rm:
        import remeter91 as RR
        put(0x6d0a0, bytes.fromhex('1000')); put(0x37288, bytes.fromhex('00601000'))                       # sending; waiting for the gains: R0 = 0
        put(rm['rm_on'], struct.pack('<I', rm['on']))
        put(TP + 0x50e8, struct.pack('<H', 0x4000) * 1800)                                # lens shading of the metering cells: none
        for i, g in enumerate(rm['grids']): put(GRIDS + 3600 * i, np.repeat(np.asarray(g, '<u2'), 3).tobytes())
        a.li('P0', CAP); a.ld32('P5', 'P0', 0); a.ld32('R0', 'P0', 4); a.li('R1', 7); a.call(0xb4a4c)                # slot = cases left % 7
        a.li('R1', 7); a.mul('R0', 'R1'); a.li('P0', CAP); a.ld32('R1', 'P0', 4); a.sub('R0', 'R1', 'R0'); a.li('P4', REC); a.st32('P4', 0x35c, 'R0')
        a.li('R1', RR.GRID_STEP); a.mul('R0', 'R1'); a.ld32('R1', 'P5', 24); a.li('R2', 3600); a.mul('R1', 'R2'); a.sub('R1', 'R1', 'R0'); a.li('R2', GRIDS - RR.GRID_OFF); a.add('R1', 'R1', 'R2')
        a.li('P0', RR.GRIDP); a.st32('P0', 0, 'R1')
        a.ld32('R0', 'P5', 28); a.st32('P4', 0x3fc, 'R0'); a.li('R0', 0); a.stw('P4', 0x4c, 'R0'); a.li('R0', -500); a.st32('P4', 0x494, 'R0'); a.li('R0', 1000); a.st32('P4', 0x498, 'R0')
        for off, g in zip((0x40c, 0x414, 0x41c), rm['gains']): a.li('R0', g); a.st32('P4', off, 'R0')
        for r in KEEP: a.li(r, MARK[r])
    a.li('R0', TP); a.li('R1', 0); a.li('R2', 0); a.call(0xb0004)
    # two lines of raw values
    a.li('P0', BUF); a.li('P1', SETT); a.li('P2', NB // 2 * 2)
    a.label('cp'); a.ldw('R0', 'P1', 0); a.stw('P0', 0, 'R0'); a.add7('P0', 2); a.add7('P1', 2); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc('cp', neg=True)
    for line in (0, 1):
        a.li('R0', TP); a.li('R1', line); a.call(0xafa24)
    for r in KEEP:
        a.mov('R0', r); a.li('R1', MARK[r]); a.cmp('R0', '==', 'R1'); a.if_cc('k' + r); a.li('P0', CAP); a.ld32('R1', 'P0', 12); a.add7('R1', 1); a.st32('P0', 12, 'R1'); a.label('k' + r)
    a.mov('R0', 'SP'); a.li('R1', STACK - 0x40); a.cmp('R0', '==', 'R1'); a.if_cc('ks'); a.li('P0', CAP); a.st32('P0', 16, 'R1'); a.label('ks')
    if rm:                                                        # a JPG job's settings go out: Leica's fsf_job_fill_fileinfo 0x39f74, R1 = job (record, type 4 = JPG)
        a.li('P4', JOB); a.li('R0', REC); a.st32('P4', 0, 'R0'); a.li('R0', 4); a.st32('P4', 4, 'R0')
        a.li('R0', 0x11); a.li('R1', JOB); a.call(0x39f74)
        a.li('P4', REC); a.ld32('R0', 'P4', 0x494); a.stb('P4', 0x12c + 0x26, 'R0'); a.lsr('R0', 8); a.stb('P4', 0x12c + 0x27, 'R0')   # numerator of the DNG's BaselineExposure, low 16 bits
    # out: 2 x 960 bytes picture, 40 bytes settings
    a.li('P0', CAP); a.ld32('P1', 'P0', 8)
    for base, n in ((BUF, W * 3 // 2), (BUF + 1920, W * 3 // 2), (REC + 0x12c, 20)):
        lab = f'o{base:x}'
        a.li('P0', base); a.li('P2', n); a.label(lab); a.ldw('R0', 'P0', 0); a.stw('P1', 0, 'R0'); a.add7('P0', 2); a.add7('P1', 2); a.add7('P2', -1); a.cmp('P2', '==', 0); a.if_cc(lab, neg=True)
    a.li('P0', CAP); a.st32('P0', 8, 'P1')
    a.ld32('R0', 'P0', 0); a.add7('R0', 32); a.st32('P0', 0, 'R0'); a.ld32('R0', 'P0', 4); a.add7('R0', -1); a.st32('P0', 4, 'R0'); a.cmp('R0', '==', 0); a.if_far('lp', neg=True)
    a.li('R0', 0x600d); a.st32('P0', 20, 'R0'); a.label('halt'); a.jump_s('halt')
    c = a.assemble(); a.verify(); put(HARN, c)
    put(TBL, luts); put(OBJ + 0x5d7d, b'\1')
    put(OBJ + 0x5f2c, b''.join(struct.pack('<I', TBL + h1 + 2048 * i) for i in range(20)))
    h2 = struct.unpack_from('<I', luts, 8)[0]
    put(OBJ + 0x5da0, b''.join(struct.pack('<9i', *struct.unpack_from('<9h', luts, h2 + 36 * i)) for i in range(11)))     # as ccdproc_load_luts does: first matrix of a pair
    put(TP + 0x4200, struct.pack('<I', REC)); put(TP + 0x4208, struct.pack('<I', BUF)); put(BUF + 0x2580, shade.tobytes()); put(SETT, src.astype('<u2').tobytes())
    put(CASES, b''.join(struct.pack('<8i', *(tuple(x) + (0, 0))[:8]) for x in cases))
    if tone is not None: put(0x27e00, struct.pack('<I', tone))                     # 暗部高光细节 (tools/autotone.py TONE)
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, f) for f in ('i.bin', 'i.elf', 'd.bin')); open(raw, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='900000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM, M9_BODY=tmp + '/b', M9_NVRAM=tmp + '/n', M9_RTC=tmp + '/r')
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf], capture_output=True, timeout=600, env=env)
        D = open(dump, 'rb').read()
    c = struct.unpack_from('<6I', D, CAP); assert c[5] == 0x600d, ('not finished', c, r.stderr[-300:]); assert c[3] == 0 and c[4] == 0, ('registers / stack', c)
    assert D[BUF + 0x2580:BUF + 0x2580 + W * 3] == shade.tobytes()
    n = 2 * W * 3 + 40
    gains = struct.unpack_from('<3i', D, TP + 0x42b0)
    run.last = (np.array(struct.unpack_from('<9i', D, TP + 0x42cc)).reshape(3, 3), np.frombuffer(D, np.uint8, 2048, BUF + 0x2940))   # matrix and tone table of the last case
    return [(np.frombuffer(D, np.uint8, 2 * W * 3, OUT + n * i).reshape(2, W, 3), D[OUT + n * i + 2 * W * 3:OUT + n * (i + 1)]) for i in range(len(cases))], gains


def chip(x16, s, luts):
    """the image chip: settings bytes 0xa contrast, 0xb saturation, 0xe colour space, 9 ISO -> tone table, pair of matrices"""
    h1, h2 = struct.unpack_from('<II', luts, 4); sb = lambda i: struct.unpack_from('b', s, i)[0]
    cs = sb(0xe); t = np.frombuffer(luts, np.uint8, 2048, h1 + 2048 * (10 * (sb(9) == 1) + 5 * cs + sb(0xa)))
    m = np.array(struct.unpack_from('<18h', luts, h2 + 36 * (5 * cs + sb(0xb)))).reshape(2, 3, 3)
    v = np.where((x16[..., 1] > x16[..., 0])[..., None], x16 @ m[1].T, x16 @ m[0].T) >> 18
    return t[np.clip(v, 0, 2047)]


def fixed(p, s, luts):
    i = struct.unpack_from('b', s, 0xb)[0] - fl.LOOK_M
    return lf.model_thumb(p, lf.fix_table(i)) if len(luts) > 551104 else p


def main():
    d = os.path.join(ROOT, 'mods', 'm9-plus')
    mod = json.load(open(sys.argv[1] if len(sys.argv) > 1 else os.path.join(d, 'mod-menu49.json'))); base = json.load(open(os.path.join(d, 'mod-menu47.json')))
    if '第 78 步' in mod['name']:                                   # step 78: gentler highlight fold
        import hlrec; hlrec.set_knee(hlrec.KNEE78)
    rd = lambda m_: open(os.path.join(d, m_['replace']['LUTS/PROCESS/LUTS']), 'rb').read(); luts, luts0 = rd(mod), rd(base); NL = 6 if len(luts) > len(luts0) else 5
    if mod['replace']['LUTS/PROCESS/LUTS'] not in ('LUTS-t46', 'LUTS-t49'): luts0 = luts          # step 50 on: new tone tables, the base build reads the same file
    b = built_image(base); site = call_target(b, 0x370a6)          # lk_con starts with P0 = look
    w = struct.unpack_from('<4H', b, site - LO); assert w[0] == 0xe108 and w[2] == 0xe148 or w[0] == 0xe148, [hex(v) for v in w]
    SET = w[1] | w[3] << 16 if w[0] == 0xe108 else w[3] | w[1] << 16
    rng = np.random.default_rng(48)
    src = rng.integers(0, 7000, (2, W, 3)); src[0, :80] = rng.integers(0, 600, (80, 3)); src[0, 80:100] = rng.integers(0, 65536, (20, 3)); src[1, :3] = [[0] * 3, [65535] * 3, [16383] * 3]
    src[1, 3:60, 1] = src[1, 3:60, 0]
    shade = rng.integers(64, 256, (W, 3)).astype(np.uint8)
    cases = [(lk, con, sat, cs, iso, jpg) for lk in range(NL) for con in (0, 2, 4) for sat in range(7) for cs in (0, 1) for iso in (1, 7) for jpg in (0, 1)]
    # step 51 on: with 暗部高光细节 on, JPG shots get the highlight reconstruction (checked by tools/hlrectest.py), so
    # this test runs with the switch off
    tone = 0 if any('第 51 步' in p_.get('note', '') for p_ in mod['patches']) else None
    new, gains = run(mod, cases, src, shade, luts, SET, tone); old, g2 = run(base, cases, src, shade, luts0, SET, tone); assert gains == g2
    x = np.minimum(((src * np.array(gains)) >> 14) * shade[None].astype(np.int64) >> 6, 0xffff)
    if any('第 62 步' in p_.get('note', '') for p_ in mod['patches']):
        import look800; look800.activate()
        if '第 81 步' in mod['name']: import look81; look81.activate()
    elif any('第 60 步' in p_.get('note', '') for p_ in mod['patches']): import look500; look500.activate()
    if any('第 59 步' in p_.get('note', '') for p_ in mod['patches']):     # step 59: looks with the highlight reconstruction
        import hlrec
        assert gains[1] == 0x4000 and 0x4000 not in (gains[0], gains[2]); x = hlrec.thumb(src, shade[None], gains[0], gains[2])
    plain = {c[1:]: o[0] for c, o in zip(cases, old) if c[0] == 0}; bad = 0; ne = 0; was = []
    for c, (p, s), (q, s2) in zip(cases, new, old):
        on = c[0] and c[5] and c[2] not in (5, 6); want = fixed(chip(x, s, luts), s, luts) if on else plain[c[1:]]
        if on: was.append(np.abs(q.astype(int) - want).max())
        if NL == 6 and c[0] and c[2] not in (5, 6):                # step 49: 5 pairs of matrices per colour space
            assert struct.unpack_from('b', s, 0xb)[0] == lf.sat_byte(c[0], c[3]); s = s[:0xb] + s2[0xb:0xc] + s[0xc:]
        if s != s2 or not np.array_equal(p, want):
            bad += 1
            if bad < 8: print('MISMATCH', c, s == s2, np.abs(p.astype(int) - want).max())
        ne += on
    print(f'{len(cases)} cases, {ne} with a look: {bad} mismatches; build 47 against the chip: off by up to {max(was)} of 255')
    return bad


if __name__ == '__main__':
    sys.exit(1 if main() else 0)
