#!/usr/bin/env python3
"""User pixel mapping (「像素映射」): fix the defects found in the owner's own photos (tools/pixmap.py) in
every picture, with the camera's own blemish correction. The factory defect list (CCD board flash) is
never touched; the user list lives in LUTS/PROCESS/GAINMAP, a PROCESS file the BF561 never reads.

BF561 (both DSPs, core A and core B: 4 copies), docs/m9-plus.md 「像素映射」:
- `Run` calls `CorrectionBlemishes(B, x_lo, x_hi, [SP+0xc] x_off, [SP+0x10] y_off)` twice: on the raw frame
  and on the black frame. B (the factory defect descriptor) = param + 0x10.
- Both CALLs go to `pix_wrap` instead. It calls the stock function unchanged, then, only if the settings
  byte 0x16 of this job is FLAG_ON (SetStructParameter copies that byte to param + 0x9bc; WRONG: byte 0x16
  is the lens code and GetVignettingData_T reads +0x9bc, so the switch killed lens shading - step 20,
  tools/pixflag.py, moves the flag to settings byte 0xd) and GAINMAP holds a valid list, calls it once more with a copy of B that has only points:
  nPoints = n, columns / rows / clusters = 0, data pointer = the GAINMAP point list. The walker fields
  (+0x18..+0x2a, set by LoadBlemishL1 for this stripe) are copied from B.
- `pix_wrap` lives in `Process_DualOutputCorrec` variant 0 (LINK 0x110, 1198 bytes), which is only called
  when param + 0x840 is 0 or 1; SetStructParameter sets it to 2 or -1 for every job, so it never runs in
  1.216. Its entry becomes RTS (if it were ever called it would return at once).
- GAINMAP is found through the PROCESS archive directory in SDRAM (archive 1 at 0x0b800000, entry 2,
  name checked).

GAINMAP format (20008 bytes, size unchanged): u32 MAGIC 'UPM1', u32 n, n x {u16 x, s16 y} in sensor
coordinates, zero padding. Sensor = DNG + (26, 22): the DNG is the centre 5216 x 3472 of the 5268 x 3516
sensor (GetImageDimension: outer stripes 1456 of 1482 columns, 3472 of 3516 rows, both centred).

    python3 tools/pixfix.py gainmap OUT        write the GAINMAP file from work/pixmap/defects.json
    python3 tools/pixfix.py test               run pix_wrap in the GDB Blackfin simulator
"""
import json
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import bf561
from bfasm import Asm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DNG_TO_SENSOR = (26, 22)
MAGIC = struct.unpack('<I', b'UPM1')[0]
GAINMAP_SIZE = 20008
MAX_POINTS = 4096
FLAG_ON = 0xa5                       # settings byte 0x16 when the switch is on
FLAG_OFF_B = 0x9ac                   # param + 0x9bc, relative to B = param + 0x10
ARCH1, DIR_GAINMAP = 0x0b800000, 0xc + 2 * 16
NAME_GAIN = struct.unpack('<I', b'GAIN')[0]
DESC = 0x2c                          # bytes of the descriptor CorrectionBlemishes reads (+0x00..+0x2b)

PAT_CB = bytes.fromhex('00e81500e305866e30bb39b938b93ab978a1c9ad')
PAT_RUN = bytes.fromhex('00e822000832e305866e00bb08b9')
PAT_VAR0 = bytes.fromhex('00e84400')
# the instructions in front of the two CALLs in Run (no PC-relative bytes): R0 = B (R4), R2 = x_hi, args
PRE1 = bytes.fromhex('0468' '82ce05c2fba00000' '34bd' '82ce04c0f3b00000' '22b8')
PRE2 = bytes.fromhex('82ce04c0f9a00000' '82ce05c2f1b00000' '34bd' '22b8')
CORES = ((0xffa00000, 0xffa14000, '核 A'), (0xff600000, 0xff614000, '核 B'))


# ---------------------------------------------------------------- data
def points():
    d = json.load(open(os.path.join(ROOT, 'work', 'pixmap', 'defects.json')))
    return sorted((p['x'] + DNG_TO_SENSOR[0], p['y'] + DNG_TO_SENSOR[1]) for p in d)


def gainmap(pts):
    assert 0 < len(pts) <= MAX_POINTS
    b = bytearray(GAINMAP_SIZE)
    struct.pack_into('<II', b, 0, MAGIC, len(pts))
    for i, (x, y) in enumerate(pts):
        assert 4 <= x < 5268 - 4 and 4 <= y < 3516 - 4, (x, y)
        struct.pack_into('<Hh', b, 8 + 4 * i, x, y)
    return bytes(b)


# ---------------------------------------------------------------- BF561 code
def wrapper(org, cb, arch=ARCH1, job=None):
    """bytes placed at the dead function's entry: RTS; NOP; pix_wrap.
    job=None: the switch is settings byte 0x16 == FLAG_ON (steps 13..19; wrong: byte 0x16 is the lens code,
    see tools/pixflag.py). job=address of the current job (g_CurrentProcessingSetti): the switch is bit 0
    of settings byte 0xd there (step 20)."""
    a = Asm(org)
    a.rts(); a.nop()
    a.label('wrap')
    a.link(0x34)                              # FP-0x34..FP-0x09: user descriptor, FP-4: stock result
    a.push(4, 3)                              # R7:4, P5:3
    a.add7('SP', -0x14)                       # outgoing argument area (args 4 and 5 at SP+0xc / SP+0x10)
    a.mov('P5', 'R0'); a.mov('R5', 'R1'); a.mov('R6', 'R2')
    a.ld32('R4', 'FP', 0x14); a.ld32('R7', 'FP', 0x18)
    a.st32('SP', 0xc, 'R4'); a.st32('SP', 0x10, 'R7')
    a.call(cb)                                # stock correction, unchanged
    a.st32('FP', -4, 'R0')
    if job is None:
        a.ldb('R0', 'P5', FLAG_OFF_B)         # settings byte 0x16 of this job
        a.li('R1', FLAG_ON); a.cmp('R0', '==', 'R1'); a.if_cc('done', neg=True)
    else:
        a.li('P4', job); a.ldb('R0', 'P4', 0xd)   # settings byte 0xd of the current job, bit 0
        a.btst('R0', 0); a.if_cc('done', neg=True)
    a.li('P3', arch)
    a.ld32('R0', 'P3', DIR_GAINMAP + 8); a.li('R1', NAME_GAIN); a.cmp('R0', '==', 'R1'); a.if_cc('done', neg=True)
    a.ld32('R0', 'P3', DIR_GAINMAP); a.ld32('R2', 'P3', DIR_GAINMAP + 4)
    a.mov('P4', 'R0'); a.add('P4', 'P3', 'P4')
    a.ld32('R0', 'P4', 0); a.li('R1', MAGIC); a.cmp('R0', '==', 'R1'); a.if_cc('done', neg=True)
    a.ld32('R3', 'P4', 4)
    a.cmp('R3', '<=', 0); a.if_cc('done')
    a.li('R1', MAX_POINTS); a.cmp('R1', '<', 'R3'); a.if_cc('done')
    a.mov('R1', 'R3'); a.shl('R1', 2); a.add7('R1', 8); a.cmp('R2', '<', 'R1'); a.if_cc('done')
    a.mov('P0', 'FP'); a.add7('P0', -0x34)
    for k in range(0, DESC, 4):
        a.ld32('R0', 'P5', k); a.st32('P0', k, 'R0')
    a.stw('P0', 0x8, 'R3')                    # points
    a.li('R0', 0)
    for off in (0xa, 0xc, 0xe, 0x10):         # columns A, clusters, columns B, rows
        a.stw('P0', off, 'R0')
    a.st32('P0', 0x14, 'R0')                  # cluster words
    a.mov('R0', 'P4'); a.add7('R0', 8); a.st32('P0', 0x20, 'R0')
    a.st32('SP', 0xc, 'R4'); a.st32('SP', 0x10, 'R7')
    a.mov('R0', 'P0'); a.mov('R1', 'R5'); a.mov('R2', 'R6')
    a.call(cb)
    a.label('done')
    a.ld32('R0', 'FP', -4)
    a.add7('SP', 0x14)
    a.pop(4, 3)
    a.unlink()
    a.rts()
    code = a.assemble()
    a.verify()
    return code, a.labels['wrap'], a


def _addr_to_off(blocks, addr, n):
    for o, ad, count, flags, data in blocks:
        if data is not None and not flags & 0x10 and ad <= addr and addr + n <= ad + count:
            return o + 10 + addr - ad
    raise SystemExit(f'{addr:#x}: not in a data block')


def _find(b, lo, pat, step=2):
    return [lo + i for i in range(0, len(b) - len(pat), step) if b[i:i + len(pat)] == pat]


def _call_enc(site, t):
    off = ((t - site) >> 1) & 0xffffff
    return struct.pack('<HH', 0xe300 | off >> 16, off & 0xffff)


def bf561_sites(fw_dir):
    """per DSP and core: CorrectionBlemishes, the dead variant, the two CALL sites (checked), file offsets"""
    out = []
    for name in ('bf0', 'bf1'):
        path = os.path.join(fw_dir, 'BF561', name)
        raw = open(path, 'rb').read()
        blk = []
        o = 4
        while o + 10 <= len(raw):
            ad, count, flags = struct.unpack_from('<IIH', raw, o)
            blk.append((o, ad, count, flags, None if flags & 1 else raw[o + 10:o + 10 + count]))
            o += 10 + (0 if flags & 1 else count)
        runs = [(ad, d if d is not None else bytes(c), f) for _, ad, c, f, d in blk if not f & 0x10]
        for lo, hi, core in CORES:
            b, _ = bf561.region_bytes(runs, lo, hi)
            cb, = _find(b, lo, PAT_CB)
            run, = _find(b, lo, PAT_RUN)
            var0, = _find(b, lo, PAT_VAR0, 4)
            sites = [s for s in range(lo, hi - 4, 2) if b[s - lo:s - lo + 4] == _call_enc(s, cb)]
            assert len(sites) == 2 and run < sites[0] < sites[1] < run + 3518, (name, core, sites)
            assert b[sites[0] - lo - len(PRE1):sites[0] - lo] == PRE1, (name, core, 'site 1')
            assert b[sites[1] - lo - len(PRE2):sites[1] - lo] == PRE2, (name, core, 'site 2')
            # R4 = [FP-0x74] + 0x10 with [FP-0x74] = param (Run entry: "R6 = R5 || [FP-0x74] = R0")
            assert bytes.fromhex('82ce05cc30ba0000') in b[run - lo:run - lo + 0x40], (name, core)
            assert bytes.fromhex('34b8f3b06ae5300084 64'.replace(' ', '')) in b[sites[0] - lo - 0x40:sites[0] - lo], (name, core, 'R4 = [FP-0x74]; R4 += 0x10')
            # no 32-bit word anywhere points into the variant
            for lo2, hi2, _ in CORES + ((0xfeb00000, 0xfeb20000, 'L2'),):
                bb, _ = bf561.region_bytes(runs, lo2, hi2)
                for k in range(0, len(bb) - 3, 2):
                    w = struct.unpack_from('<I', bb, k)[0]
                    assert not var0 <= w < var0 + 1198, (name, core, hex(lo2 + k))
            out.append({'dsp': name, 'core': core, 'cb': cb, 'run': run, 'var0': var0, 'sites': sites,
                        'off': lambda a, n, blk=blk: _addr_to_off(blk, a, n), 'bytes': b, 'lo': lo})
    return out


def bf561_patches(fw_dir):
    out = []
    for s in bf561_sites(fw_dir):
        code, wrap, _ = wrapper(s['var0'], s['cb'])
        assert len(code) < 1198
        old = s['bytes'][s['var0'] - s['lo']:s['var0'] - s['lo'] + len(code)]
        out.append({'file': f"BF561/{s['dsp']}", 'offset': hex(s['off'](s['var0'], len(code))), 'orig': old.hex(),
                    'new': code.hex(),
                    'note': f"Process_DualOutputCorrec 变体 0（{s['dsp']} {s['core']} {s['var0']:#x}，1.216 从不执行）："
                            f"入口改 RTS，后面放像素映射包装函数 pix_wrap（{len(code)} 字节）"})
        for i, site in enumerate(s['sites']):
            old = _call_enc(site, s['cb'])
            out.append({'file': f"BF561/{s['dsp']}", 'offset': hex(s['off'](site, 4)), 'orig': old.hex(),
                        'new': _call_enc(site, wrap).hex(),
                        'note': f"Run（{s['dsp']} {s['core']} {site:#x}）：{'原图' if i == 0 else '暗帧'}的 CALL CorrectionBlemishes"
                                f" → CALL pix_wrap（先照原厂修，开关开着再按用户表修一遍）"})
    return out


# ---------------------------------------------------------------- simulator test
STUB_LOG, HARN, CAP, STACK, DATA = 0x50000, 0x20000, 0x30000, 0x3f000, 0x100000


def _stub(org):
    """stand-in for CorrectionBlemishes: logs R0..R2, the two stack args and the descriptor, then clobbers
    the scratch registers and the caller's argument slots 0..2 like the real function"""
    a = Asm(org)
    a.li('P0', STUB_LOG); a.ld32('R3', 'P0', 0); a.add7('R3', 1); a.st32('P0', 0, 'R3')
    a.add7('R3', -1); a.shl('R3', 6); a.mov('P1', 'R3'); a.add('P0', 'P0', 'P1'); a.add7('P0', 4)
    a.st32('P0', 0, 'R0'); a.st32('P0', 4, 'R1'); a.st32('P0', 8, 'R2')
    a.ld32('R3', 'SP', 0xc); a.st32('P0', 12, 'R3'); a.ld32('R3', 'SP', 0x10); a.st32('P0', 16, 'R3')
    a.mov('P1', 'R0')
    for k in range(0, DESC, 4):
        a.ld32('R3', 'P1', k); a.st32('P0', 20 + k, 'R3')
    a.li('R3', -0x2152411); a.st32('SP', 0, 'R3'); a.st32('SP', 4, 'R3'); a.st32('SP', 8, 'R3')
    a.mov('R1', 'R3'); a.mov('R2', 'R3'); a.mov('P0', 'R3'); a.mov('P1', 'R3'); a.mov('P2', 'R3')
    a.li('R0', 0x1234)
    a.rts()
    code = a.assemble(); a.verify()
    return code


SENT = {'R4': 0x44444444, 'R5': 0x55555555, 'R6': 0x66666666, 'R7': 0x77777777,
        'P3': 0x33330000, 'P4': 0x44440000, 'P5': 0x55550000}


def _harness(wrap, args):
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x40)
    a.li('R3', args[3]); a.st32('SP', 0xc, 'R3'); a.li('R3', args[4]); a.st32('SP', 0x10, 'R3')
    for r, v in SENT.items():
        a.li(r, v)
    a.li('R0', args[0]); a.li('R1', args[1]); a.li('R2', args[2])
    a.li('P2', wrap); a.call_p('P2')
    a.li('P0', CAP)
    for i, r in enumerate(['R0'] + list(SENT) + ['SP', 'FP']):
        if r in ('SP', 'FP'):
            a.mov('R3', r); a.st32('P0', 8 + 4 * i, 'R3')
        elif r == 'P0':
            pass
        else:
            a.st32('P0', 8 + 4 * i, r)
    a.ld32('R3', 'SP', 0xc); a.st32('P0', 0x40, 'R3'); a.ld32('R3', 'SP', 0x10); a.st32('P0', 0x44, 'R3')
    a.li('R0', 0x600d); a.st32('P0', 4, 'R0')
    a.label('halt'); a.jump_s('halt')
    code = a.assemble(); a.verify()
    return code


def sim(sections, max_insns=200000):
    import nrsim
    with tempfile.TemporaryDirectory() as tmp:
        paths = []
        for i, (ad, b) in enumerate(sections):
            p = os.path.join(tmp, f's{i}.bin'); open(p, 'wb').write(b); paths.append(p)
        elf = os.path.join(tmp, 'img.elf')
        cmd = [nrsim.OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin', '--change-section-address',
               f'.data={sections[0][0]:#x}', '--rename-section', '.data=.text,alloc,load,code,contents',
               '--set-start', f'{sections[0][0]:#x}']
        for i, (ad, b) in enumerate(sections[1:], 1):
            cmd += ['--add-section', f'.s{i}={paths[i]}', '--set-section-flags', f'.s{i}=alloc,load,code,contents',
                    '--change-section-address', f'.s{i}={ad:#x}']
        subprocess.run(cmd + [paths[0], elf], check=True, capture_output=True)
        dump = os.path.join(tmp, 'ddr.bin')
        env = dict(os.environ, M9_MAX_INSNS=str(max_insns), M9_DUMP=dump, M9_FIS=nrsim.FIS, M9_PROM=nrsim.PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'),
                   M9_RTC=os.path.join(tmp, 'rtc.txt'), M9_QUIET_MMR='1', M9_QUIET_SLOTS='1')
        r = subprocess.run([nrsim.sim_path(), '--environment', 'operating', '--model', 'bf547',
                            '--memory-region', '0,0x4000000', elf], capture_output=True, env=env)
        if not os.path.exists(dump):
            raise RuntimeError(f'simulator failed: {r.stderr[-800:]!r}')
        return open(dump, 'rb').read()


def test():
    """pix_wrap at the bf0 core-A addresses, CorrectionBlemishes replaced by a logging stub, the PROCESS
    archive moved to DATA (the simulated memory ends at 64 MB): all switch / data cases"""
    arch = DATA + 0x100000
    s0 = [s for s in bf561_sites(os.path.join(ROOT, 'work', 'unpacked')) if s['dsp'] == 'bf0' and s['core'] == '核 A'][0]
    code, wrap, _ = wrapper(s0['var0'], s0['cb'], arch=arch)
    stub = _stub(s0['cb'])
    pts = points()
    gm = gainmap(pts)
    B = DATA
    desc = bytes(range(1, DESC + 1))                       # recognisable factory descriptor
    def archive(gmap, name=b'GAINMAP\0'):
        d = bytearray(0x40 + len(gmap))
        struct.pack_into('<4sII', d, 0, b'PWAD', 4, 12)
        struct.pack_into('<II8s', d, DIR_GAINMAP, 0x40, len(gmap), name)
        d[0x40:] = gmap
        return bytes(d)
    bad_magic = b'XXXX' + gm[4:]
    zero = struct.pack('<II', MAGIC, 0) + gm[8:]
    huge = struct.pack('<II', MAGIC, MAX_POINTS + 1) + gm[8:]
    short = gm[:8 + 4 * (len(pts) - 1)]                     # size field too small for n
    cases = [('开关开，表正常', FLAG_ON, archive(gm), 2), ('开关关（原厂值 0）', 0, archive(gm), 1),
             ('开关关（其他值 0xa4）', 0xa4, archive(gm), 1), ('魔数错', FLAG_ON, archive(bad_magic), 1),
             ('点数 0', FLAG_ON, archive(zero), 1), ('点数超上限', FLAG_ON, archive(huge), 1),
             ('文件比点数短', FLAG_ON, archive(short), 1), ('目录名不是 GAINMAP', FLAG_ON, archive(gm, b'WBPARAM\0'), 1)]
    args = (B, 1450, 2633, 0xfffffa56, 0)
    fails = 0
    for label, flag, arc, want in cases:
        secs = [(HARN, _harness(wrap, args)), (s0['var0'], code), (s0['cb'], stub), (B, desc),
                (B + FLAG_OFF_B, bytes([flag])), (arch, arc), (STUB_LOG, bytes(4))]
        m = sim(secs)
        ok_h = struct.unpack_from('<I', m, CAP + 4)[0] == 0x600d
        regs = struct.unpack_from('<10I', m, CAP + 8)
        n = struct.unpack_from('<I', m, STUB_LOG)[0]
        recs = [m[STUB_LOG + 4 + 64 * i:STUB_LOG + 4 + 64 * (i + 1)] for i in range(n)]
        errs = []
        if not ok_h: errs.append('没跑完')
        if regs[0] != 0x1234: errs.append(f'R0 {regs[0]:#x}')
        for (r, v), got in zip(SENT.items(), regs[1:8]):
            if got != v: errs.append(f'{r} {got:#x}')
        if regs[8] != STACK - 0x40: errs.append(f'SP {regs[8]:#x}')
        if regs[9] != STACK: errs.append(f'FP {regs[9]:#x}')
        if n != want: errs.append(f'调用 {n} 次（应 {want}）')
        for i, r in enumerate(recs):
            r0, r1, r2, a4, a5 = struct.unpack_from('<5I', r, 0)
            d = r[20:20 + DESC]
            if (r1, r2, a4, a5) != args[1:]: errs.append(f'第 {i + 1} 次参数 {(r1, r2, a4, a5)}')
            if i == 0 and (r0 != B or d != desc): errs.append('第 1 次不是原厂描述符')
            if i == 1:
                exp = bytearray(desc)
                struct.pack_into('<H', exp, 8, len(pts))
                for off in (0xa, 0xc, 0xe, 0x10): struct.pack_into('<H', exp, off, 0)
                struct.pack_into('<I', exp, 0x14, 0)
                struct.pack_into('<I', exp, 0x20, arch + 0x40 + 8)
                if d != bytes(exp): errs.append('用户描述符不对: ' + d.hex())
                if r0 == B: errs.append('第 2 次用了原厂描述符')
        print(f'  {label:16s} 调用 {n} 次  ' + ('OK' if not errs else '失败: ' + '; '.join(errs)))
        fails += bool(errs)
    pl = [struct.unpack_from('<Hh', gm, 8 + 4 * i) for i in range(len(pts))]
    assert pl == pts
    print(f'{len(cases)} 组，{fails} 组失败；pix_wrap {len(code)} 字节，用户点 {len(pts)} 个')
    return fails


# ---------------------------------------------------------------- BF547 (wraps step 10/11: tools/persist.py)
ID_PIX = 0x10f5
PIX_DEFAULT = 0                      # first start after flashing: off; then remembered (persist bit 4)
PIX_SITE = 0x370ec                   # acqrec_fill_proc_settings: R0 = B[P4 + 0x1c] (X) -> settings byte 0x16
MENU_LABEL = '像素映射'
STEP_NAME = '第 13 步：像素映射开关（按图库找到的坏点表每张修复；首次默认关闭，关机后保持）'
GAINMAP_FILE = 'GAINMAP-user'


def _persist():
    import persist
    if 'pix' not in persist.NAMES:
        persist.NAMES.append('pix')
    return persist


def items(a):
    return _persist().items(a) + [lambda: struct.pack('<8I', a.labels['pix_label'], ID_PIX, 0, 6, 0,
                                                       _L0['opts_onoff'], 0, 0)]


def chain(L):
    return L['get13'], L['disp13']


_L0 = {}


def emit(a, L0, L6):
    _L0.update(L0)
    _persist().emit(a, L0, L6)
    a.align(4)
    a.label('get13')                         # R0 obj, R1 id, R2 -> u32 out
    a.li('R3', ID_PIX); a.cmp('R1', '==', 'R3'); a.if_far('get9', neg=True)
    a.la('P0', 'pix_on'); a.ld32('R3', 'P0', 0); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()
    a.label('disp13')                        # R0 obj, R1 id, R2 value
    a.li('R3', ID_PIX); a.cmp('R1', '==', 'R3'); a.if_far('disp9', neg=True)
    a.la('P0', 'pix_on')
    a.cmp('R2', '==', 0); a.li('R3', 0); a.if_cc('d13_store')
    a.li('R3', 1)
    a.label('d13_store')
    a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()

    # CALL at 0x370ec (the function has done LINK). Out: R0 = the displaced B[P4 + 0x1c] (X), or FLAG_ON
    # when the switch is on. Switch off and the stock byte happens to be FLAG_ON -> FLAG_ON - 1 (the BF561
    # never reads this byte, so nothing else changes). R1 and the P registers are live in the caller;
    # CC is not read before 0x3711c.
    a.label('pix_hook')
    a.push(7, 3)
    a.la('P3', 'pix_on'); a.ld32('R7', 'P3', 0)
    a.ldb('R0', 'P4', 0x1c, signed=True)     # the displaced load
    a.cmp('R7', '==', 0); a.if_cc('pix_set', neg=True)
    a.li('R7', FLAG_ON - 0x100); a.cmp('R0', '==', 'R7'); a.if_cc('pix_done', neg=True)
    a.add7('R0', -1)
    a.jump_s('pix_done')
    a.label('pix_set')
    a.lo('R0', FLAG_ON); a.hi('R0', 0)
    a.label('pix_done')
    a.pop(7, 3); a.rts()

    a.align(4)
    a.label('pix_on'); a.data(struct.pack('<I', PIX_DEFAULT))
    a.label('pix_label'); a.data(MENU_LABEL.encode() + b'\0')


def finish(img, L, out):
    import infopatch
    out = _persist().finish(img, L, out)
    out.append(infopatch.site_patch(img, PIX_SITE, lambda c: c.ldb('R0', 'P4', 0x1c, signed=True),
                                    lambda c: c.call(L['pix_hook']),
                                    '拍照参数字节 0x16（BF561 只把它抄到参数区 +0x9bc，没有程序读）：像素映射开着时送 0xa5'))
    return out


def check_glyphs(fw_dir):
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    missing = sorted({ch for ch in MENU_LABEL if not all(font_has(f, ord(ch)) for f in fonts)})
    assert not missing, f'no glyph for {missing}'


def build_mod(base_mod, out_mod, fw_dir):
    import hotpatch, infopatch, menupatch, wbshift, nrmod
    img = open(os.path.join(fw_dir, 'BF547'), 'rb').read()
    hotpatch.check_glyphs(fw_dir); wbshift.check_glyphs(fw_dir); nrmod.check_glyphs(fw_dir); check_glyphs(fw_dir)
    a, org, out, n = hotpatch.patches(img, fw_dir, sys.modules[__name__])
    end = org + len(a.code)
    print(f'{n} BF547 instructions verified with objdump; m9-plus code {org:#x}..{end:#x} ({len(a.code)} bytes), '
          f'{infopatch.GAP_END - end} bytes of the gap left')
    for k in ('pix_hook', 'pix_on', 'get13', 'ser_hook', 'des_hook'):
        print(f'  {k:9s} {a.labels[k]:#x}')
    out += bf561_patches(fw_dir)
    m = json.load(open(base_mod))
    m['name'] += '；' + STEP_NAME
    m['patches'] = out
    m['replace'] = dict(m['replace'], **{'LUTS/PROCESS/GAINMAP': GAINMAP_FILE})
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod, len(out), 'patches')


if __name__ == '__main__':
    if sys.argv[1:2] == ['mod']:                # python3 tools/pixfix.py mod BASE.json OUT.json
        build_mod(sys.argv[2], sys.argv[3], os.path.join(ROOT, 'work', 'unpacked'))
    elif sys.argv[1:2] == ['gainmap']:
        g = gainmap(points())
        open(sys.argv[2], 'wb').write(g)
        print('wrote', sys.argv[2], len(points()), 'points')
    elif sys.argv[1:2] == ['test']:
        sys.exit(1 if test() else 0)
    elif sys.argv[1:2] == ['patches']:
        for p in bf561_patches(os.path.join(ROOT, 'work', 'unpacked')):
            print(p['file'], p['offset'], len(p['new']) // 2, p['note'])
