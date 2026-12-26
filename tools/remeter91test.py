#!/usr/bin/env python3
"""Run step 91's code (tools/remeter91.py) in the GDB Blackfin simulator on the whole built BF547 image and compare with
tools/remeter91model.py:
- rm_calc: c8 for grids from the owner's shots (work/refset/fpga459.npz, if present) and random grids, random black levels;
- rm_end: switch off -> BaselineExposure untouched; on -> numerator + (c8 * den) >> 8, rm_last = c8; hl_end reached with
  R0 = record and P3 = thumbproc object;
- the switch plumbing (rm_get / rm_disp / rm_pack / rm_unpack / rm_live / rm_des / rm_reset) with the functions they chain to
  replaced by stubs, so only our wrappers are tested;
- every case: callee-saved registers and SP as before, grid unchanged;
- `--expect108` on build 107 or older must fail (counter-example for step 108)
- from step 101 on (tools/remeter101.py): the new constants, rm_meas instead of rm_end, and the whole
  thumbproc_compute_awb (0xb0004, its sub-functions stubbed) with automatic and manual white balance, lens-shading gains and
  black level: the correction must be the model's on the grid with black and shading
  corrected once, in both white balance modes. Step 100 fails this one
  (--whole runs only this part, on any build).

    python3 tools/remeter91test.py [MOD.json] [--whole] [N]
"""
import json
import os
import random
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from awbtest import SIM, OBJCOPY, FIS, PROM
from pixopts import ROOT, built_image
from infocells import call_target
import remeter91 as R
import remeter91model as RM

LO, HI = 0x20000, 0x300000
HARN, CAP, STACK = 0x1f0000, 0x1f8000, 0x1fe000
TP, REC, GRID, SLOT = 0x200000, 0x220000, 0x2c0000, 3
SAVED = ['R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'P5']
MARK = {r: 0x5a5a0000 + i for i, r in enumerate(SAVED)}
MARK['P3'] = TP


def stub(addr, emit):
    a = Asm(addr); emit(a); c = a.assemble(); a.verify(); return addr, c


def harness(entry, regs):
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x20)
    for r in SAVED:
        a.li(r, MARK[r])
    for r, v in regs.items():
        a.li(r, v)
    a.call(entry)
    a.li('P0', CAP); a.st32('P0', 0, 'R0'); a.mov('R0', 'SP'); a.st32('P0', 8, 'R0')
    for i, r in enumerate(SAVED):
        a.mov('R0', r); a.st32('P0', 0x10 + 4 * i, 'R0')
    a.li('R0', 0x600d); a.st32('P0', 0x40, 'R0')
    a.label('halt'); a.jump_s('halt')
    return a.assemble()


class Sim:
    def __init__(self, img, G, tmp):
        self.base, self.G, self.tmp = bytes(img), G, tmp

    def run(self, entry, regs, mem, stubs=()):
        img = bytearray(HI - LO); img[:len(self.base)] = self.base
        for addr, b in list(mem.items()) + list(stubs):
            img[addr - LO:addr - LO + len(b)] = b
        h = harness(entry, regs); img[HARN - LO:HARN - LO + len(h)] = h
        raw, elf, dump = (os.path.join(self.tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(raw, 'wb').write(img)
        if os.path.exists(dump):
            os.remove(dump)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address', f'.data={LO:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents', '--set-start', f'{HARN:#x}', raw, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(self.tmp, 'body.srec'), M9_NVRAM=os.path.join(self.tmp, 'nvram.bin'), M9_RTC=os.path.join(self.tmp, 'rtc.txt'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547', '--memory-region', '0,0x4000000', elf],
                           capture_output=True, timeout=120, env=env)
        d = open(dump, 'rb').read()
        ret, _, sp = struct.unpack_from('<3I', d, CAP)
        regs_after = struct.unpack_from('<7I', d, CAP + 0x10)
        assert struct.unpack_from('<I', d, CAP + 0x40)[0] == 0x600d, f'harness did not finish rc {r.returncode} {r.stderr[-300:]!r}'
        assert regs_after == tuple(MARK[r] for r in SAVED), [hex(v) for v in regs_after]
        assert sp == STACK - 0x20, hex(sp)
        return ret, d


def grid_mem(G, black):
    return {R.GRIDP: struct.pack('<I', (GRID - R.GRID_OFF - R.GRID_STEP * SLOT) & 0xffffffff),
            GRID: b''.join(struct.pack('<3H', 0x1111, g, 0x2222) for g in G),
            REC + 0x35c: struct.pack('<I', SLOT), REC + 0x4c: struct.pack('<H', black)}


def whole(sim, G, grids, rng, n=24):
    """thumbproc_compute_awb from its entry to its return -> list of (white balance, black, got, want)"""
    rts = lambda x: stub(x, lambda a: (a.li('R0', 0), a.rts()))
    st = [rts(x) for x in (0x5ae54, 0xbf61c, 0xaff60, 0x7372c, 0x3d344, 0x279e2, 0x473d4, 0xb4a4c)]
    out = []
    for i in range(n):
        manual, black = i % 2, rng.choice([44, 85, 133, 205])
        cells = rng.choice(grids) if grids else [rng.randint(40, 6000) for _ in range(600)]
        cells = [min(65535, int(g * 2 ** rng.uniform(-.2, .2)) + black) for g in cells]
        corner = rng.uniform(0, 1)
        shade = [int(0x4000 * (1 + corner * (((k % 30 - 14.5) / 15) ** 2 + ((k // 30 - 9.5) / 10) ** 2) / 2)) for k in range(600)]
        mem = grid_mem(cells, black)
        mem.update({TP + 0x4200: struct.pack('<I', REC), TP + 0x42bc: b'\1', TP + 0x50e8: b''.join(struct.pack('<3H', v, v, v) for v in shade),
                    REC + 0x12c + 0x19: bytes([2 if manual else 0]), REC + 0x358: bytes(4), REC + 0x494: struct.pack('<iI', -500, 1000),
                    G['rm_on']: struct.pack('<I', 1), G['rm_last']: bytes(4)})
        ret, d = sim.run(0xb0004, {'R0': TP, 'R1': 0, 'R2': 0}, mem, st)
        c8 = RM.model101(cells, black, shade, R.T8); num = struct.unpack_from('<i', d, REC + 0x494)[0]
        out.append((manual, black, num, RM.dng_num(-500, 1000, c8)))
        g1 = struct.unpack_from('<H', d, GRID + 2)[0]
        assert (g1 == cells[0]) == bool(manual), 'the stock loop did not run as expected'
    return out


def main():
    mod = sys.argv[1] if len(sys.argv) > 1 and sys.argv[1].endswith('.json') else os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu91.json')
    n = int(sys.argv[-1]) if sys.argv[-1].isdigit() else 60
    m = json.load(open(mod)); img = built_image(m)
    # labels: rebuild the placement from the base mod named in the step chain
    base = os.path.join(ROOT, 'mods', 'm9-plus', 'mod-menu90.json')
    _, G = R.place({'hl_end': 0x473d4, 'fm_pack': 0xc1668, 'fm_unpack': 0xc171a, 'fm_live': 0x2dab0, 'prev_des': 0x2dad6,
                    'prev_reset': 0x2db10, 'prev_get': 0x3aba0, 'prev_disp': 0x3ab3c}, __import__('freespace').free(base, 32))
    assert img[G['rm_calc'] - LO:G['rm_calc'] - LO + 4] != bytes(4)
    rng = random.Random(91)
    new = '第 101 步' in m['name']
    flat = lambda k: [0x4000] * 600 if k % 4 == 0 else [rng.randint(0x3000, 0x7fff) for _ in range(600)]
    table = lambda sh: b''.join(struct.pack('<3H', 0x3333, v, 0x4444) for v in sh)
    if new:
        R.T8 = RM.tune112() if '第 112 步' in m['name'] else RM.tune108() if '第 108 步' in m['name'] or '--expect108' in sys.argv else RM.tune101(); G['rm_meas'] = call_target(img, 0xb00c8); G['rm_calc'] = __import__('remjpg112test').labels(m)['rm_calc'] if '第 112 步' in m['name'] else call_target(img, G['rm_meas'] + 34)
    grids = []
    npz = os.path.join(ROOT, 'work', 'refset', 'fpga459.npz')        # the camera's own grids, from the maker notes (private)
    if os.path.exists(npz):
        import numpy as np
        grids = np.load(npz)['W'][..., 1].reshape(-1, 600).astype(int).tolist()
    with tempfile.TemporaryDirectory() as tmp:
        sim = Sim(img, G, tmp)
        if new or '--whole' in sys.argv:
            r = whole(sim, G, grids, rng); bad = [x for x in r if x[2] != x[3]]
            err = max(abs(x[2] - x[3]) for x in r) / 1000
            print(f'thumbproc_compute_awb: {len(r) - len(bad)} of {len(r)} OK, largest error {err:.2f} EV')
            assert not bad, bad[:4]
            if '--whole' in sys.argv: return
        ok = 0
        # ---- rm_calc
        for i in range(n):
            black = rng.choice([0, 0, rng.randint(0, 700)])
            if grids and i % 3:
                G0 = rng.choice(grids); s = 2 ** rng.uniform(-2, 2)
                cells = [max(0, min(65535, int(g * s) + black)) for g in G0]
            elif i % 3 == 0 and i < 9:
                cells = [[0] * 600, [65535] * 600, [black + 1000] * 600][i // 3]
            else:
                lo, hi = sorted((rng.randint(0, 20000), rng.randint(0, 65535)))
                cells = [rng.randint(lo, hi) for _ in range(600)]
            sh = flat(i); mem = grid_mem(cells, black)
            if new:
                mem[TP + 0x50e8] = table(sh)
            want = RM.model101(cells, black, sh, R.T8) if new else RM.model(cells, black, R.T8)
            ret, d = sim.run(G['rm_calc'], {'R0': REC}, mem)
            got = struct.unpack('<i', struct.pack('<I', ret))[0]
            assert got == want, (i, black, got, want)
            assert d[GRID:GRID + 3600] == b''.join(struct.pack('<3H', 0x1111, g, 0x2222) for g in cells)
            ok += 1
        print('rm_calc', ok, 'cases OK')
        # ---- rm_end, with hl_end replaced by a stub that records R0 / P3
        HL = stub(0x473d4, lambda a: (a.li('P0', CAP + 0x80), a.st32('P0', 0, 'R0'), a.mov('R1', 'P3'), a.st32('P0', 4, 'R1'),
                                       a.li('R0', 0x77), a.rts()))
        LT_ = stub(0x3d344, lambda a: (a.li('P0', CAP + 0x80), a.st32('P0', 0, 'R0'), a.st32('P0', 4, 'R1'), a.st32('P0', 8, 'R2'), a.mov('R1', 'P3'),
                                       a.st32('P0', 12, 'R1'), a.ld32('R1', 'SP', 0xc), a.st32('P0', 16, 'R1'), a.li('R0', 0x77), a.rts()))
        for i in range(12):
            on = i % 4 != 0
            black = rng.randint(0, 300)
            cells = rng.choice(grids) if grids else [rng.randint(100, 9000) for _ in range(600)]
            cells = [min(65535, int(g * 2 ** rng.uniform(-2, 2)) + black) for g in cells]
            num, den = rng.choice([(-500, 1000), (-500, 1000), (0, 1), (-1, 2), (250, 100)])
            mem = grid_mem(cells, black)
            mem[REC + 0x494] = struct.pack('<iI', num, den); mem[G['rm_on']] = struct.pack('<I', on); mem[G['rm_last']] = struct.pack('<I', 0xdead)
            if new:
                sh = flat(i + 1); mem[TP + 0x50e8] = table(sh); mem[TP + 0x4200] = struct.pack('<I', REC); mem[STACK - 0x20 + 0xc] = struct.pack('<I', 0xa4)
                ret, d = sim.run(G['rm_meas'], {'R0': 0xa1, 'R1': 0xa2, 'R2': 0xa3, 'P3': TP}, mem, [LT_])
            else:
                ret, d = sim.run(G['rm_end'], {'R0': REC, 'P3': TP}, mem, [HL])
            c8 = RM.model101(cells, black, sh, R.T8) if new else RM.model(cells, black, R.T8)
            n2, d2 = struct.unpack_from('<iI', d, REC + 0x494)
            assert d2 == den and n2 == (RM.dng_num(num, den, c8) if on else num), (on, num, den, c8, n2)
            assert (struct.unpack_from('<5I', d, CAP + 0x80) == (0xa1, 0xa2, 0xa3, TP, 0xa4) if new else struct.unpack_from('<2I', d, CAP + 0x80) == (REC, TP)) and ret == 0x77
            assert struct.unpack_from('<I', d, G['rm_last'])[0] == (c8 & 0xffffffff if on else 0xdead)
        print('rm_meas' if new else 'rm_end', '12 cases OK')
        # ---- switch plumbing with stubs
        def after(n):                                                                                             # where n hands on what is not its own (C 档, moved by step 118): its first JUMP.L out
            return next(t for t in (call_target(img, x) for x in range(G[n], G[n] + 0x60, 2) if img[x + 1 - 0x20000] == 0xe2) if t and not G[n] <= t < G[n] + 0x60)
        st = [stub(0xc1668, lambda a: (a.li('R0', 0x5b001234), a.rts())),                                        # fm_pack
              stub(0xc171a, lambda a: (a.li('P0', CAP + 0x90), a.st32('P0', 0, 'R0'), a.li('R0', 0x31), a.rts())),  # fm_unpack
              stub(0x2dab0, lambda a: (a.li('R0', 0x123), a.rts())),                                             # fm_live
              stub(0x2dad6, lambda a: (a.li('R0', 0x44), a.rts())),                                              # previous des chain
              stub(0x2db10, lambda a: (a.li('R0', 0), a.rts())),                                                 # previous reset chain
              *(stub(after(n), lambda a, v=v: (a.li('R0', v), a.rts())) for n, v in (('rm_get', 0x51), ('rm_disp', 0x52)))]
        rm_on = lambda d: struct.unpack_from('<I', d, G['rm_on'])[0]
        for on in (0, 1):
            ret, d = sim.run(G['rm_pack'], {}, {G['rm_on']: struct.pack('<I', on)}, st)
            assert ret == 0x5b001234 | (0x80 if on else 0), hex(ret)
            ret, d = sim.run(G['rm_live'], {}, {G['rm_on']: struct.pack('<I', on)}, st)
            assert ret == 0x123 | (1 << 20 if on else 0), hex(ret)
            ret, d = sim.run(G['rm_get'], {'R1': R.ID, 'R2': CAP + 0xa0}, {G['rm_on']: struct.pack('<I', on)}, st)
            assert ret == 0 and struct.unpack_from('<I', d, CAP + 0xa0)[0] == on
            ret, d = sim.run(G['rm_get'], {'R1': R.ID - 1, 'R2': CAP + 0xa0}, {G['rm_on']: struct.pack('<I', on)}, st)
            assert ret == 0x51
            ret, d = sim.run(G['rm_disp'], {'R1': R.ID, 'R2': on * 3}, {G['rm_on']: struct.pack('<I', 1 - on)}, st)
            assert ret == 0 and rm_on(d) == on
            ret, d = sim.run(G['rm_disp'], {'R1': R.ID + 1, 'R2': 1}, {G['rm_on']: struct.pack('<I', on)}, st)
            assert ret == 0x52 and rm_on(d) == on
            ret, d = sim.run(G['rm_reset'], {}, {G['rm_on']: struct.pack('<I', 1)}, st)
            assert rm_on(d) == 0
        for w, before, after in ((0x5b000080, 0, 1), (0x5b000000, 1, 0), (0x5a000080, 0, 0), (0x5a000080, 1, 1), (0x5bffff7f, 1, 0)):
            ret, d = sim.run(G['rm_unpack'], {'R0': w}, {G['rm_on']: struct.pack('<I', before)}, st)
            assert ret == 0x31 and rm_on(d) == after and struct.unpack_from('<I', d, CAP + 0x90)[0] == w, (hex(w), before, rm_on(d))
        # rm_des reads R7 (the caller's stock result): run it from a tiny caller that sets R7 and restores the mark
        for live, r7, before, after in ((0x7c100000, 0, 0, 1), (0x7c000000, 0, 1, 0), (0x7b100000, 0, 0, 0), (0x7c100000, -7, 0, 0),
                                        (0x7cefffff, 5, 1, 0)):
            wrap = stub(0x1f4000, lambda a: (a.push(7), a.link(0), a.li('R7', r7), a.call(G['rm_des']), a.unlink(), a.pop(7), a.rts()))
            ret, d = sim.run(0x1f4000, {}, {G['rm_on']: struct.pack('<I', before), R.PF_LIVE: struct.pack('<I', live)}, st + [wrap])
            assert rm_on(d) == after, (hex(live), r7, before, rm_on(d))
        print('switch plumbing OK')


if __name__ == '__main__':
    main()
