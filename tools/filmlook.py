#!/usr/bin/env python3
"""Step 45, part 1: 仿色 (film looks) for the JPEG, as data for the image chip's own colour stage.

A look = the colour stage's two 3x3 matrices (G <= R / G > R, Q13) + one tone table u8[2048]
(tools/filmlooks.json: Vision 250D, Negative, STV MCY, 500T; fitted on the neutral DNG rendering).
No BF561 code changes: the BF561 picks
    tone table  hdr[1] + 2048 (10 family + 5 colour space + contrast byte)      (family 1 = PULL 80 only)
    matrices    hdr[2] + 36 (5 colour space + saturation byte)                  (bytes 5 / 6 = monochrome)
and both bytes are signed and used nowhere else, so the BF547 can point them at any table it likes:
    contrast   = T - 5 cs - 10 family,  T = LOOK_T + 2 (look - 1) + family
    saturation = LOOK_M + (look - 1) + 4 cs - 5 cs

LUTS layout (step 44's LUTS-t44 -> LUTS-t46):
- matrices: LOOK_M = 13 -> hdr[2] + 468 = 0xd18.., inside the old place of the 20 tone tables (0xcf8, unused
  since step 44 moved them). 4 looks x 2 colour spaces. Adobe RGB: the sRGB matrix followed by linear
  sRGB -> Adobe RGB.
- weight table (hdr[12], 0x648a4, 15932 bytes): moves unchanged to WEIGHT2 = 0x1000, also inside the old place of
  the tone tables. It MUST stay intact: the BF547 (0x62598) copies 0x4000 bytes from LUTS + hdr[12] for the
  dual-output correction of the right half of the CCD. Build 45 had overwritten it: the right half of every
  picture was noise. tools/dualouttest.py checks this with Leica's own code.
- tone tables: the block moves from the end of the file to TABS = 0x648c0, over the old place of the weight table.
  That gives 15.9 KB; the 8 new tables need 16 KB. The PROCESS archive must stay <= 4 MiB (tools/autotone.py).
- PULL 80 table of a look: look[v'] with v' = the standard ISO level that gives the same stock output.

With a look on, 暗部高光细节, contrast and saturation do not apply (the looks were chosen without them);
saturation = monochrome wins over a look. DNG files never go through the colour stage.

BF547 code (emit): lk_con / lk_sat (settings for the image chip), lk_cap / lk_mat (the small review picture,
EXIF thumbnail: same table and matrix; only when the shot has a JPEG).
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LOOKS = json.load(open(os.path.join(ROOT, 'tools', 'filmlooks.json')))
TABS, NTAB44, LOOK_T, LOOK_M = 0x648c0, 60, 60, 13
WEIGHT, WEIGHT_LEN, WEIGHT2, WEIGHT_COPY = 0x648a4, 15932, 0x1000, 0x4000
NLOOK = len(LOOKS)
LUTS_IN, LUTS_OUT = 'LUTS-t44', 'LUTS-t46'
ARCHIVE44 = 4055604 + 122880                    # PROCESS archive of step 44 (tools/autotone.py ROOM)
GET, GETM = 0x73640, 0x7372c
TOADOBE = [[.7152, .2848, 0], [0, 1, 0], [0, .0412, .9588]]


def adobe(m):
    return [[round(sum(TOADOBE[i][k] * m[k][j] for k in range(3))) for j in range(3)] for i in range(3)]


def matrices():
    """-> list index 0..7 = look + 4 * colour space, each [m0, m1]"""
    out = [l['m'] for l in LOOKS] + [[adobe(m) for m in l['m']] for l in LOOKS]
    for p in out:
        for m in p:
            for r in m:
                assert all(abs(v) < 32768 for v in r) and sum(v for v in r if v > 0) < 32768
    return out


def pull(look, t0, t1):
    """PULL 80 table: t0 / t1 = the stock standard tables of family 0 / 1 (u8[2048])"""
    import numpy as np
    def smooth(t):
        # level -> centre of its plateau, then straight lines: undoes the 8-bit steps
        t = np.maximum.accumulate(np.frombuffer(bytes(t), np.uint8).astype(float)); v = np.arange(2048.)
        lv = np.unique(t); c = np.array([v[t == l].mean() for l in lv]); c[0] = 0; c[-1] = v[t == lv[-1]].min()
        return c, lv
    c0, l0 = smooth(t0); c1, l1 = smooth(t1)
    lev = np.interp(np.arange(2048.), c1, l1)
    veq = np.interp(lev, l0, c0)
    return bytes(np.clip(np.rint(np.interp(veq, np.arange(2048.), np.array(look, float))), 0, 255).astype(np.uint8))


def make_luts(src):
    """step-44 LUTS -> LUTS with the film looks"""
    h1, h2 = struct.unpack_from('<II', src, 4)
    assert h2 == 0xb44 and len(src) == h1 + 2048 * NTAB44 and h1 == 427744
    assert struct.unpack_from('<I', src, 0x30)[0] == WEIGHT and h1 - WEIGHT == WEIGHT_LEN and TABS % 32 == 0
    tabs = [src[h1 + 2048 * i:h1 + 2048 * (i + 1)] for i in range(NTAB44)]
    for l in LOOKS:
        assert len(l['t']) == 2048 and all(b >= a for a, b in zip(l['t'], l['t'][1:]))
        tabs += [bytes(l['t']), pull(l['t'], tabs[2], tabs[12])]
    out = bytearray(src[:TABS]) + b''.join(tabs)
    struct.pack_into('<I', out, 4, TABS)
    out[WEIGHT2:WEIGHT2 + WEIGHT_LEN] = src[WEIGHT:WEIGHT + WEIGHT_LEN]
    struct.pack_into('<I', out, 0x30, WEIGHT2)
    for i, pair in enumerate(matrices()):
        o = h2 + 36 * (LOOK_M + i)
        assert 0xcf8 <= o and o + 36 <= WEIGHT2 and WEIGHT2 + WEIGHT_COPY <= 0xacf8
        struct.pack_into('<18h', out, o, *[v for m in pair for r in m for v in r])
    assert ARCHIVE44 + len(out) - len(src) <= 0x400000, 'PROCESS archive would exceed the 4 MiB buffer'
    return bytes(out)


def con_byte(look, cs, iso):
    f = int(iso == 1)
    return LOOK_T + 2 * (look - 1) + f - 5 * cs - 10 * f


def sat_byte(look, cs):
    return LOOK_M + look - 1 + 4 * cs - 5 * cs


def thumb_matrix(i):
    """the small picture has one matrix: the mean of the pair"""
    a, b = matrices()[i]
    return [(x + y) // 2 for ra, rb in zip(a, b) for x, y in zip(ra, rb)]


# ------------------------------------------------------------------ BF547 code
def emit_set(a, X):
    """CALLs inside the settings builder (0x370a6 / 0x370b2), P5 = record. Keep R1-R7, P1-P5 as the callers need."""
    a.label('lk_con')
    a.li('P0', X['look']); a.ld32('R0', 'P0', 0); a.cmp('R0', '==', 0); a.if_cc('lc_old')
    a.ldb('R1', 'P5', 0x44c, signed=True)
    a.add7('R1', -5); a.cmp('R1', '<u', 2); a.if_cc('lc_old')          # monochrome
    a.shl('R0', 1); a.add7('R0', LOOK_T - 2)
    a.ldb('R1', 'P5', 0x40, signed=True); a.cmp('R1', '==', 1); a.if_cc('lc_f0', neg=True); a.add7('R0', 1 - 10)
    a.label('lc_f0')
    a.ldb('R1', 'P5', 0x448, signed=True); a.sub('R0', 'R0', 'R1'); a.shl('R1', 2); a.sub('R0', 'R0', 'R1')
    a.rts()
    a.label('lc_old'); a.jump_l(X['pf_tone'])

    a.label('lk_sat')
    a.ldb('R0', 'P5', 0x44c, signed=True)
    a.mov('R1', 'R0'); a.add7('R1', -5); a.cmp('R1', '<u', 2); a.if_cc('ls_r')
    a.li('P0', X['look']); a.ld32('R1', 'P0', 0); a.cmp('R1', '==', 0); a.if_cc('ls_r')
    a.ldb('R0', 'P5', 0x448, signed=True); a.sub('R0', 'R1', 'R0'); a.add7('R0', LOOK_M - 1)
    a.label('ls_r')
    a.rts()


def emit_thumb(a, X):
    """thumbproc_compute_awb, P3 = thumbproc object"""
    # lk_is -> CC-style R3 = 1 when this shot's JPEG has a look; P0 = record, R0-R2 kept
    a.label('lk_is')
    a.ld32('P0', 'P3', 0x4200)
    a.ldb('R3', 'P0', 0x136, signed=True); a.add7('R3', -(LOOK_T - 15)); a.cmp('R3', '<', 0); a.if_cc('li_no')
    a.ld32('R3', 'P0', 0xc); a.cmp('R3', '==', 0); a.if_cc('li_no')
    a.li('R3', 1); a.rts()
    a.label('li_no'); a.li('R3', 0); a.rts()

    # CALL at 0xb003e: the tone table (R0 obj, R1 cs, R2 contrast, caller [SP+0xc] flag)
    a.label('lk_cap')
    a.link(0x14); a.call('lk_is'); a.cmp('R3', '==', 0); a.if_cc('lp_old')
    a.st32('FP', -4, 'P0')
    a.li('R1', 0); a.li('R2', 0); a.li('R3', 0); a.st32('SP', 0xc, 'R3'); a.call(GET)
    a.cmp('R0', '==', 0); a.if_cc('lp_r')
    a.ld32('P0', 'FP', -4)
    a.ldb('R1', 'P0', 0x136, signed=True)
    a.ldb('R2', 'P0', 0x13a, signed=True); a.add('R1', 'R1', 'R2'); a.shl('R2', 2); a.add('R1', 'R1', 'R2')
    a.ldb('R2', 'P0', 0x135, signed=True); a.cmp('R2', '==', 1); a.if_cc('lp_f0', neg=True); a.add7('R1', 10)
    a.label('lp_f0')
    a.shl('R1', 11); a.add('R0', 'R0', 'R1')
    a.label('lp_r'); a.unlink(); a.rts()
    a.label('lp_old'); a.unlink(); a.jump_l(X['tt_cap'])

    # CALL at 0xb00a8: the matrix (R0 obj, R1 cs, R2 saturation, caller [SP+0xc] = 9 x s32)
    a.label('lk_mat')
    a.link(0x10); a.call('lk_is'); a.cmp('R3', '==', 0); a.if_cc('lm_old')
    a.ldb('R1', 'P0', 0x137, signed=True); a.ldb('R2', 'P0', 0x13a, signed=True)
    a.shl('R2', 2); a.add('R1', 'R1', 'R2'); a.ldb('R2', 'P0', 0x13a, signed=True); a.add('R1', 'R1', 'R2')
    a.add7('R1', -LOOK_M); a.li('R2', 2 * NLOOK); a.cmp('R1', '<u', 'R2'); a.if_cc('lm_old2', neg=True)
    a.li('R2', 18); a.mul('R1', 'R2'); a.la('P1', 'lk_mats'); a.mov('P0', 'R1'); a.add('P0', 'P0', 'P1')
    a.ld32('P1', 'FP', 0x14)
    a.li('R2', 9)
    a.label('lm_l')
    a.ldw('R0', 'P0', 0, signed=True); a.add7('P0', 2); a.st32('P1', 0, 'R0'); a.add7('P1', 4)
    a.add7('R2', -1); a.cmp('R2', '==', 0); a.if_cc('lm_l', neg=True)
    a.li('R0', 0); a.unlink(); a.rts()
    a.label('lm_old2')
    a.li('R1', 0); a.li('R2', 2)                # not reached with our own bytes: the standard matrix
    a.label('lm_old'); a.unlink(); a.jump_l(GETM)
    a.align(4)
    a.label('lk_mats')
    a.data(b''.join(struct.pack('<9h', *thumb_matrix(i)) for i in range(2 * NLOOK)))


if __name__ == '__main__':
    d = os.path.join(ROOT, 'mods', 'm9-plus')
    out = make_luts(open(os.path.join(d, LUTS_IN), 'rb').read())
    open(os.path.join(d, LUTS_OUT), 'wb').write(out)
    print(len(out), 'bytes; archive left', 0x400000 - (ARCHIVE44 + len(out) - 550624))
