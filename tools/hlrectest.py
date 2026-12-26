#!/usr/bin/env python3
"""Step 51 check in the GDB Blackfin simulator: the new BF561 Process_WB (tools/hlrec.py) against Leica's.

1. Every gain set the stock code handles (green 1.0; red 1.0; blue 1.0; none 1.0 -> zeros; several 1.0),
   several black levels, borders and block sizes, random 14-bit data with many values near clipping:
   the whole buffer must be byte-identical to what the stock function leaves, and R4-R7, P3-P5, SP, RETS survive.
2. Green gain 0x4001: the buffer must equal the Python model (hlrec.quad) and nothing outside the block changes.
The code for 1 and 2 is made fresh by tools/hlrec.py: builds 51-98 hold it; later builds are tied to it by tools/hlfast99test.py
and tools/remjpg112test.py. The BF547 half (test_gain, test_thumb) runs on the build given in HL_MOD.

    python3 tools/hlrectest.py
"""
import json
import os
import struct
import subprocess
import sys
import tempfile

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import bf561
import hlrec
from awbtest import SIM, OBJCOPY, FIS, PROM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LO, HI = 0x20000, 0x100000
FN, GAINS, BUF, CAP, STACK = 0x30000, 0x38000, 0x40000, 0xe4000, 0xfe000
SAVED = (('R4', 0x44440001), ('R5', 0x55550002), ('R6', 0x66660003), ('R7', 0x77770004), ('P3', 0x33330005), ('P4', 0x44440006), ('P5', 0x55550007))


def run(img, tmp, dumps):
    raw, elf = os.path.join(tmp, 'img.bin'), os.path.join(tmp, 'img.elf')
    open(raw, 'wb').write(img)
    subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                    '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{LO:#x}', raw, elf], check=True)
    dump = os.path.join(tmp, 'ddr.bin')
    if os.path.exists(dump):
        os.remove(dump)
    env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM, M9_BODY=os.path.join(tmp, 'body.srec'),
               M9_NVRAM=os.path.join(tmp, 'nvram.bin'), M9_RTC=os.path.join(tmp, 'rtc.txt'))
    r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                       capture_output=True, timeout=300, env=env)
    if not os.path.exists(dump):
        raise SystemExit(f'no dump; rc {r.returncode}: {r.stderr[-600:]!r}')
    with open(dump, 'rb') as f:
        out = []
        for addr, n in dumps:
            f.seek(addr); out.append(f.read(n))
    return out


def image(fn, data, w, h, gains, border, blk):
    a = Asm(LO)
    a.li('P0', STACK); a.mov('SP', 'P0')
    for r, v in SAVED:
        a.li(r, v)
    a.li('R0', GAINS); a.st32('SP', 0xc, 'R0'); a.li('R0', border); a.st32('SP', 0x10, 'R0')
    a.li('R0', blk); a.st32('SP', 0x14, 'R0')
    a.li('R0', w); a.li('R1', h); a.li('R2', BUF)
    a.call(FN)
    a.li('P0', CAP)
    for i, (r, v) in enumerate(SAVED):
        if r != 'P0':
            a.mov('R0', r); a.st32('P0', 8 + 4 * i, 'R0')
    a.mov('R0', 'SP'); a.st32('P0', 4, 'R0')
    a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    img = bytearray(HI - LO)
    img[0:len(code)] = code
    img[FN - LO:FN - LO + len(fn)] = fn
    img[GAINS - LO:GAINS - LO + 12] = struct.pack('<3I', *gains)
    img[BUF - LO:BUF - LO + 2 * w * h] = data.astype('<u2').tobytes()
    return bytes(img)


def call(fn, data, w, h, gains, border, blk, tmp):
    buf, cap = run(image(fn, data, w, h, gains, border, blk), tmp, [(BUF - 64, 2 * w * h + 128), (CAP, 8 + 4 * len(SAVED))])
    v = struct.unpack(f'<{2 + len(SAVED)}I', cap)
    assert v[0] == 0x600d, 'did not finish'
    assert v[1] == STACK and list(v[2:]) == [x for _, x in SAVED], [hex(x) for x in v]
    assert buf[:64] == bytes(64) and buf[-64:] == bytes(64), 'wrote outside the buffer'
    return np.frombuffer(buf[64:-64], '<u2').reshape(h, w)


def model(data, w, h, gains, border, blk):
    o = data.astype(np.int64).copy()
    s = (slice(border, h - border - (h - 2 * border) % 2, 2), slice(border, w - border - (w - 2 * border) % 2, 2))
    s1 = (slice(border + 1, h - border, 2), slice(border + 1, w - border, 2))
    rows, cols = (h - 2 * border) // 2, (w - 2 * border) // 2
    r = o[border:border + 2 * rows:2, border:border + 2 * cols:2]; g1 = o[border:border + 2 * rows:2, border + 1:border + 2 * cols:2]
    g2 = o[border + 1:border + 2 * rows:2, border:border + 2 * cols:2]; b = o[border + 1:border + 2 * rows:2, border + 1:border + 2 * cols:2]
    R, G1, G2, B = hlrec.quad(r.copy(), g1.copy(), g2.copy(), b.copy(), gains[0], gains[2], blk)
    r[:], g1[:], g2[:], b[:] = R, G1, G2, B
    return o.astype(np.uint16)


def formula(data, w, h, gains, border, blk):
    """the stock function read from its disassembly: site * gain, clamp 0..0x3fff; a site whose gain is 1.0 is skipped;
    zeros when no gain is 1.0"""
    o = data.astype(np.int64).copy(); rows, cols = (h - 2 * border) // 2, (w - 2 * border) // 2
    for dy, dx, g in ((0, 0, gains[0]), (0, 1, gains[1]), (1, 0, gains[1]), (1, 1, gains[2])):
        v = o[border + dy:border + 2 * rows:2, border + dx:border + 2 * cols:2]
        v[:] = 0 if 0x4000 not in gains else np.clip(blk + (((v - blk) * g) >> 14), 0, 0x3fff)
    return o.astype(np.uint16)


def test_thumb():
    """BF547: who gets the reconstruction, the green gain in the JPEG settings, and the small picture against the model.
    Leica's code runs from the settings builder on (tools/thumbpairtest.py harness), one case per run."""
    import json
    import thumbpairtest as tt
    from pixopts import built_image
    from infocells import call_target
    d = os.path.join(tt.ROOT, 'mods', 'm9-plus')
    m51, m50 = (json.load(open(os.path.join(d, f'mod-menu{k}.json'))) for k in (os.environ.get('HL_MOD', '62'), 55))
    luts = open(os.path.join(d, m51['replace']['LUTS/PROCESS/LUTS']), 'rb').read()
    if '第 62 步' in m51['name']: import look800; look800.activate()
    if '第 81 步' in m51['name']: import look81; look81.activate()
    b = built_image(m50); site = call_target(b, 0x370a6); w = struct.unpack_from('<4H', b, site - tt.LO)
    SET = w[1] | w[3] << 16 if w[0] == 0xe108 else w[3] | w[1] << 16
    rng = np.random.default_rng(510); W = tt.W
    src = rng.integers(0, 65536, (2, W, 3)); src[0, :100] = rng.integers(0, 9000, (100, 3)); src[1, :120] = rng.integers(60000, 65536, (120, 3))
    src[1, 120:200, 1] = 65535; src[0, 100:103] = [[0] * 3, [65535] * 3, [16383] * 3]
    shade = rng.integers(64, 256, (W, 3)).astype(np.uint8); shade[:60] = 64
    n = act = 0
    for tone in (0, 1, 2):
        for lk, sat, cs, iso, jpg in ((0, 0, 0, 1, 1), (0, 0, 1, 7, 1), (0, 2, 0, 7, 1), (0, 0, 0, 1, 0), (1, 0, 0, 1, 1), (5, 0, 1, 7, 1), ):
            case = [(lk, 2, sat, cs, iso, jpg)]
            (new,), gains = tt.run(m51, case, src, shade, luts, SET, tone); M, T = tt.run.last
            (old,), g0 = tt.run(m50, case, src, shade, luts, SET, tone); assert gains == g0
            p, s = new; q, s0 = old
            gs = [g & 0xffff for g in gains]
            c = struct.unpack_from('b', s0, 0xa)[0]
            on = jpg == 1 and gs[1] == 0x4000 and gs[0] != 0x4000 and gs[2] != 0x4000 and (c == 1 or 20 <= c < 70)
            assert (c == 1 or 20 <= c < 70) == (tone != 0 or lk != 0 and sat not in (5, 6)), (tone, case, c)
            s75 = '第 75 步' in m51['name'] and tone != 0               # step 75: 标准 / 增强 codes 20..24 / 40..44, later tables differ
            if s75 and s != s0:
                c1 = struct.unpack_from('b', s, 0xa)[0]
                assert s[:0xa] == s0[:0xa] and s[0xb:] == s0[0xb:] and (20 <= c1 < 25 if tone == 1 else 40 <= c1 < 45), ('settings', tone, case, c1)
            else:
                assert s == s0, ('settings', tone, case)
            if on:
                x = hlrec.thumb(src, shade.reshape(1, W, 3), gains[0], gains[2])
                sm = (x @ M.T.astype(np.int64) + 2 ** 31) % 2 ** 32 - 2 ** 31           # 32-bit sums, as in the stock loop
                v = np.clip(np.maximum(sm, 0) >> 18, 0, 2047); want = T[v]
                if sat in (5, 6):
                    raise SystemExit('monochrome case needs the stock second pass in the model')
                if not lk: assert np.array_equal(p, want), ('small picture', tone, case, int(np.abs(p.astype(int) - want).max()))
                if lk: want = tt.fixed(tt.chip(x, s, luts), s, luts); assert np.array_equal(p, want), ('look', tone, case, int(np.abs(p.astype(int) - want).max()))
                assert not np.array_equal(p, q)
                act += 1
            elif not s75:                                             # tone shots of step 75 on: thumbpairtest checks them against the model
                assert np.array_equal(p, q), ('changed without the switch', tone, case)
            n += 1
    print(f'BF547: {n} cases, {act} with the reconstruction: small picture as the model, the others identical to build 55')


def test_gain():
    """hl_g: the green gain that goes to the image chip (fsf_job_fill_fileinfo), all registers kept"""
    import json
    from pixopts import built_image
    from infocells import call_target
    m = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'mods', 'm9-plus', f"mod-menu{os.environ.get('HL_MOD', '65')}.json")))
    b = built_image(m); hl_g = call_target(b, hlrec.G_SITE); REC = 0xe8000; n = 0
    with tempfile.TemporaryDirectory() as tmp:
        for gr, gg, gb, c in ((0x8ccc, 0x4000, 0x6000, 1), (0x8ccc, 0x4000, 0x6000, 2), (0x8ccc, 0x4000, 0x6000, 0), (0x8ccc, 0x4000, 0x6000, 20),
                              (0x8ccc, 0x4000, 0x6000, 44), (0x8ccc, 0x4000, 0x6000, 69), (0x8ccc, 0x4000, 0x6000, 70), (0x8ccc, 0x4000, 0x6000, 19), (0x8ccc, 0x4000, 0x6000, -1),
                              (0x4000, 0x4000, 0x6000, 1), (0x8ccc, 0x4000, 0x4000, 1), (0x8ccc, 0x5000, 0x4000, 1), (0x4000, 0x5000, 0x9000, 40), (0x8ccc, 0x4000, 0x6000, 64)):
            HARN = 0xf0000; a = Asm(HARN)
            a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x40)
            regs = (('R1', 0x11110001), ('R2', 0x22220002), ('R3', 0x33330003), ('R4', 0x44440004), ('R5', 0x55550005), ('R6', 0x66660006), ('R7', 0x77770007),
                    ('P0', 0x10000008), ('P1', 0x10000009), ('P4', 0x1000000a), ('P5', 0x1000000b))
            for r, v in regs:
                a.li(r, v)
            a.li('P3', REC); a.li('P2', REC + 0x360); a.call(hl_g)
            a.li('P2', CAP); a.st32('P2', 4, 'R0')
            for i, (r, v) in enumerate(regs):
                a.st32('P2', 12 + 4 * i, r)
            a.mov('R0', 'P3'); a.st32('P2', 8, 'R0')
            a.li('R0', 0x600d); a.st32('P2', 0, 'R0'); a.label('halt'); a.jump_s('halt')
            code = a.assemble(); a.verify()
            img = bytearray(HI - LO); img[:len(b)] = b[:HI - LO]; img[HARN - LO:HARN - LO + len(code)] = code
            for off, v in ((0x40c, gr), (0x414, gg), (0x41c, gb)):
                struct.pack_into('<H', img, REC + off - LO, v)
            struct.pack_into('b', img, REC + 0x136 - LO, c)
            raw, elf = os.path.join(tmp, 'img.bin'), os.path.join(tmp, 'img.elf'); open(raw, 'wb').write(img)
            subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                            '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
            dump = os.path.join(tmp, 'ddr.bin')
            env = dict(os.environ, M9_MAX_INSNS='100000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM, M9_BODY=tmp + '/b', M9_NVRAM=tmp + '/n', M9_RTC=tmp + '/r')
            subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf], capture_output=True, timeout=120, env=env)
            D = open(dump, 'rb').read(); v = struct.unpack_from(f'<{3 + len(regs)}I', D, CAP); os.remove(dump)
            assert v[0] == 0x600d and v[2] == REC and list(v[3:]) == [x for _, x in regs], [hex(x) for x in v]
            on = gg == 0x4000 and gr != 0x4000 and gb != 0x4000 and (c == 1 or 20 <= c < 70)
            assert v[1] == gg + on, (hex(v[1]), gr, gg, gb, c)
            n += 1
    print(f'hl_g: {n} cases, green gain 0x4001 exactly when the shot uses a 暗部高光细节 table and the gains allow it; registers kept')


def main():
    if os.environ.get('HL_MOD'):                              # step 78 on: the build's own knee
        m = json.load(open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'mods', 'm9-plus', f"mod-menu{os.environ['HL_MOD']}.json")))
        if '第 78 步' in m['name']:
            hlrec.set_knee(hlrec.KNEE78); print('knee: step 78', hlrec.KNEE78)
    stock = next(d[hlrec.WB_ADDR[0] - a:][:hlrec.WB_SIZE] for o, a, c, fl, d in bf561.blocks('bf0') if d is not None and a <= hlrec.WB_ADDR[0] < a + c)
    new, n, size = hlrec.wb_code(stock)
    rng = np.random.default_rng(51)

    def data(w, h, kind):
        d = rng.integers(0, 0x4000, (h, w))
        if kind == 1:
            d = np.where(rng.random((h, w)) < .5, rng.integers(0x3e00, 0x4000, (h, w)), d)
        if kind == 2:
            d = rng.integers(0, 800, (h, w))
        if kind == 3:                                         # a smooth bright ramp through clipping
            d = np.clip(np.add.outer(np.arange(h) * 180, np.arange(w) * 260) + rng.integers(0, 60, (h, w)), 0, 0x3fff)
        d[0, :4] = (0, 0x3fff, 0x3f00, 0x3eff)
        return d
    with tempfile.TemporaryDirectory() as tmp:
        n1 = n0 = 0
        G1 = [(0x8ccc, 0x4000, 0x6000), (0x4000, 0x5000, 0x9000), (0x7000, 0x5000, 0x4000), (0x7000, 0x5000, 0x6000),
              (0x4000, 0x4000, 0x6000), (0x9000, 0x4000, 0x4000), (0x4000, 0x4000, 0x4000), (0xffff, 0x4000, 0x4001),
              (0x4000, 0x4001, 0x6000), (0x6000, 0x4001, 0x4000), (0x4001, 0x4000, 0x4001), (0x3000, 0x4000, 0x2000)]
        for gi, gains in enumerate(G1):
            for w, h, border in ((64, 40, 0), (66, 38, 2), (38, 22, 3), (8, 6, 4), (6, 8, 3), (20, 4, 2)):
                blk = (44, 205, 624, 0)[(gi + w) % 4]
                d = data(w, h, (gi + border) % 4)
                b = call(new, d, w, h, gains, border, blk, tmp)
                f = formula(d, w, h, gains, border, blk)
                assert np.array_equal(b, f), ('formula differs', gains, w, h, border, blk, int((b != f).sum()))
                # Leica's code in the simulator: only where it has no "read and write the same register in one
                # parallel instruction" (green gain 1.0, or no gain 1.0). The simulator runs those two in sequence,
                # the chip reads first, so for red or blue gain 1.0 the simulator's stock result is not the camera's.
                if gains[1] == 0x4000 and gains[0] != 0x4000 or 0x4000 not in gains:
                    a = call(stock, d, w, h, gains, border, blk, tmp)
                    assert np.array_equal(a, b), ('stock differs', gains, w, h, border, blk, int((a != b).sum()))
                    n0 += 1
                n1 += 1
        print(f'stock paths: {n1} cases equal to the formula of the stock code, {n0} of them also byte-identical to Leica\'s function run in the simulator')
        n2 = 0
        for gains in ((0x8ccc, 0x4001, 0x6000), (0x5000, 0x4001, 0xa000), (0xffff, 0x4001, 0x4100), (0x4100, 0x4001, 0xffff), (0x9a00, 0x4001, 0x5800)):
            for w, h, border in ((64, 40, 0), (66, 38, 2), (38, 22, 3), (20, 4, 2)):
                for kind in range(4):
                    blk = (44, 205, 624, 85)[(n2 + kind) % 4]
                    d = data(w, h, kind)
                    b = call(new, d, w, h, gains, border, blk, tmp); m = model(d, w, h, gains, border, blk)
                    assert np.array_equal(b, m), ('model differs', gains, w, h, border, blk, kind, int((b != m).sum()))
                    n2 += 1
        print(f'reconstruction: {n2} cases, byte-identical to the model')
    test_gain()
    test_thumb()
    print('new function', size, 'bytes,', n, 'instructions; all OK')


if __name__ == '__main__':
    main()
