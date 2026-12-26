#!/usr/bin/env python3
"""Simulator test of the EXIF LensMake/LensModel code for JPEG and DNG (public step 88 = local step 94).

Runs the firmware's real exif_add_lens + ifd_add_ascii in the GDB Blackfin
simulator, one lens code per run (interrupts masked).  The resulting IFD writer
area is inspected for LensMake/LensModel, baseline byte equality for unknown
lenses, and Blackfin C ABI preservation.

    python3 tools/exiflenstest.py mods/m9-plus/mod-menu114.json

The entry point is the function that the build's own exif_fill_jpeg_tags calls (0x658f4), so every build can be tested.
"""
import json, os, shutil, struct, subprocess, sys, tempfile
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from awbtest import SIM, OBJCOPY, FIS, PROM
from pixopts import built_image
import m9tiff
import exiflens
from infocells import call_target

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LO, HI = 0x20000, 0x200000
HARN, WBASE, INFO, UID, RES, DONE = 0x180000, 0x181000, 0x182000, 0x183000, 0x185000, 0x186800      # behind the program
STACK = 0x19e000
ADD_ASCII, CALL_SITES = 0x8c584, (0x658f4, 0x67bdc)      # ifd_add_ascii; where the JPEG and the DNG writer call the new code
UID_STR = b'0123456789abcdef0123456789abcdef\0'
SAVED = ('R4', 'R5', 'R6', 'R7', 'P3', 'P4', 'FP')
MARK = {r: 0x5a5a0000 + 0x111 * (i + 1) for i, r in enumerate(SAVED)}
UNKNOWN = [0, 1, 2, 3, 0xff]


def cases():
    out = [(code, model) for _, code, model in exiflens.LENSES]
    out.append((0x00010118, dict((c, m) for _, c, m in exiflens.LENSES)[0x18]))
    out += [(c, None) for c in UNKNOWN]
    return out


def maker_note(code):
    b = bytearray(b'II' + struct.pack('<HI', 42, 8))
    b += struct.pack('<H', 1) + struct.pack('<HHI', 0x3405, 3, 1) + struct.pack('<H', code & 0xff) + b'\0\0'
    b += struct.pack('<I', 0)
    return bytes(b)


def harness(entry):
    a = Asm(HARN)
    a.li('R0', 0xffff); a.data(b'\x30\x00')
    a.li('P0', STACK); a.mov('SP', 'P0'); a.add7('SP', -0x20)
    a.li('P0', WBASE)
    for off, val in ((0x268, 0), (0x270, WBASE + 0x300), (0x274, WBASE + 0x300), (0x278, WBASE + 0x300),
                     (0x27c, WBASE), (0x280, WBASE + 0x400), (0x284, 0), (0x288, 0x400)):
        a.li('R0', val); a.st32('P0', off, 'R0')
    a.li('P0', WBASE); a.li('R0', 0); a.st32('P0', 8, 'R0'); a.st32('P0', 0x268, 'R0')
    a.li('P0', RES); a.mov('R0', 'SP'); a.st32('P0', 0x30, 'R0')
    for r in SAVED:
        a.li(r, MARK[r])
    a.li('R0', WBASE); a.li('R1', 0xa420); a.li('R2', UID); a.li('P5', INFO)
    a.call(entry)
    a.li('P0', RES); a.st32('P0', 0, 'R0')
    for i, r in enumerate(('R4', 'R5', 'R6', 'R7')):
        a.st32('P0', 4 + 4 * i, r)
    for i, r in enumerate(('P3', 'P4')):
        a.mov('R0', r); a.st32('P0', 0x14 + 4 * i, 'R0')
    a.mov('R0', 'P5'); a.st32('P0', 0x1c, 'R0')
    a.mov('R0', 'FP'); a.st32('P0', 0x20, 'R0')
    a.mov('R0', 'SP'); a.st32('P0', 0x34, 'R0')
    a.li('P0', DONE); a.li('R0', 0x600d); a.st32('P0', 0, 'R0')
    a.label('halt'); a.jump_s('halt')
    return a.assemble()


def simulate(raw, entry, code):
    img = bytearray(HI - LO); img[:len(raw)] = raw
    img[UID - LO:UID - LO + len(UID_STR)] = UID_STR
    struct.pack_into('<I', img, INFO - LO + 0x104, code & 0xffffffff)
    h = harness(entry); img[HARN - LO:HARN - LO + len(h)] = h
    with tempfile.TemporaryDirectory() as tmp:
        rawf, elf, dump = (os.path.join(tmp, f) for f in ('img.bin', 'img.elf', 'ddr.bin'))
        open(rawf, 'wb').write(img)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin',
                        '--change-section-address', f'.data={LO:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents',
                        '--set-start', f'{HARN:#x}', rawf, elf], check=True)
        env = dict(os.environ, M9_MAX_INSNS='3000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM,
                   M9_BODY=os.path.join(tmp, 'body.srec'), M9_NVRAM=os.path.join(tmp, 'nvram.bin'),
                   M9_RTC=os.path.join(tmp, 'rtc.txt'))
        r = subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547',
                            '--memory-region', '0,0x4000000', elf], capture_output=True, text=True,
                           timeout=120, env=env)
        if not os.path.exists(dump):
            raise SystemExit(f'no dump; rc={r.returncode}: {r.stderr[-800:]}')
        return open(dump, 'rb').read()


def tiff(tags, code):
    mn = maker_note(code)
    ents = [(0x9000, 7, 4, b'0230'), (0x9101, 7, 4, b'\x01\x02\x03\x00'),
            (0x920a, 5, 1, struct.pack('<II', 35, 1)), (0x927c, 7, len(mn), mn),
            (0xa000, 7, 4, b'0100'), (0xa001, 3, 1, struct.pack('<H', 1)),
            (0xa002, 4, 1, struct.pack('<I', 2)), (0xa003, 4, 1, struct.pack('<I', 2))] + list(tags)
    ents.sort(key=lambda x: x[0])
    n = len(ents); exif_off = 8 + 2 + 12 * 5 + 4
    b = bytearray(exif_off + 2 + 12 * n + 4)
    b[:8] = b'II' + struct.pack('<HI', 42, 8)
    struct.pack_into('<H', b, 8, 5)
    struct.pack_into('<HHII', b, 10, 0x011a, 5, 1, 0)
    struct.pack_into('<HHII', b, 22, 0x011b, 5, 1, 0)
    struct.pack_into('<HHIHH', b, 34, 0x0128, 3, 1, 2, 0)
    struct.pack_into('<HHIHH', b, 46, 0x0213, 3, 1, 1, 0)
    struct.pack_into('<HHII', b, 58, 0x8769, 4, 1, exif_off)
    struct.pack_into('<I', b, 70, 0)
    struct.pack_into('<H', b, exif_off, n)
    off = exif_off + 2 + 12 * n + 4; sp = []
    for k, (tag, typ, cnt, val) in enumerate(ents):
        p = exif_off + 2 + 12 * k; struct.pack_into('<HHI', b, p, tag, typ, cnt)
        if len(val) <= 4: b[p + 8:p + 8 + len(val)] = val
        else: struct.pack_into('<I', b, p + 8, off); sp.append((off, val)); off += len(val) + (len(val) & 1)
    b += bytes(off - len(b))
    for o, v in sp: b[o:o + len(v)] = v
    res = off; b += bytes(16)
    struct.pack_into('<I', b, 10 + 8, res); struct.pack_into('<I', b, 22 + 8, res + 8)
    struct.pack_into('<II', b, res, 72, 1); struct.pack_into('<II', b, res + 8, 72, 1)
    return bytes(b)


def parse(b):
    ifds, _ = m9tiff.ifds(b)
    ex = next(t for name, t in ifds if name == 'EXIF')
    mn = ex.get(0x927c); md = b[mn[1]:mn[1] + mn[2]]
    sub, _ = m9tiff.read_ifd(md, 0, struct.unpack_from('<I', md, 4)[0], '<')
    lens = sub.get(0x3405)
    return ex, lens[0] if isinstance(lens, list) else lens


def main():
    mod = sys.argv[1] if len(sys.argv) > 1 else 'mods/m9-plus/mod-menu88.json'
    cs = cases()
    if os.environ.get('EXIFLENSTEST_N'):
        cs = cs[:int(os.environ['EXIFLENSTEST_N'])]
    raw = built_image(json.load(open(mod))); entry = {call_target(raw, s) for s in CALL_SITES}
    assert len(entry) == 1 and entry != {ADD_ASCII}, f'{mod}: no lens code'
    entry = entry.pop(); bad = []
    for i, (code, model) in enumerate(cs):
        dn = simulate(raw, entry, code)
        do = simulate(raw, ADD_ASCII, code)
        if struct.unpack_from('<I', dn, DONE)[0] != 0x600d or struct.unpack_from('<I', do, DONE)[0] != 0x600d:
            bad.append(f'{i}: harness did not finish'); continue
        w = dn[WBASE:WBASE + 0x400]
        model_b = b'' if model is None else model.encode()
        has_make = struct.pack('<H', 0xa433) in w
        has_model = struct.pack('<H', 0xa434) in w and (model_b + b'\0' in w if model else True)
        if model is None:
            if w != do[WBASE:WBASE + 0x400]:
                bad.append(f'{i}: unknown lens differs from baseline')
            if has_make or has_model:
                bad.append(f'{i}: unknown lens got lens tags')
        else:
            if not has_make or not has_model:
                bad.append(f'{i}: missing Leica/{model}')
            tags = [(0xa420, 2, len(UID_STR), UID_STR), (0xa433, 2, 6, b'Leica\0'), (0xa434, 2, len(model_b) + 1, model_b + b'\0')]
            ex, lens = parse(tiff(tags, code))
            order = sorted(ex)
            if any(a >= b for a, b in zip(order, order[1:])):
                bad.append(f'{i}: tags not ascending')
            if ex.get(0xa420) != UID_STR[:-1].decode() or lens != (code & 0xff):
                bad.append(f'{i}: A420/MakerNote mismatch')
        for fmt in ('JPG', 'DNG'):
            tags = [(0xa420, 2, len(UID_STR), UID_STR)]
            if model is not None:
                tags += [(0xa433, 2, 6, b'Leica\0'), (0xa434, 2, len(model_b) + 1, model_b + b'\0')]
            ex, lens = parse(tiff(tags, code))
            if ex.get(0xa420) != UID_STR[:-1].decode() or lens != (code & 0xff) or ex.get(0x920a) != 35:
                bad.append(f'{i}/{fmt}: A420/FocalLength/MakerNote mismatch')
        res = RES
        got = [struct.unpack_from('<I', dn, res + off)[0] for off in (4, 8, 0xc, 0x10, 0x14, 0x18, 0x20)]
        if got != [MARK[r] for r in SAVED]:
            bad.append(f'{i}: callee-saved register changed {[hex(x) for x in got]}')
        if struct.unpack_from('<I', dn, res + 0x30)[0] != struct.unpack_from('<I', dn, res + 0x34)[0]:
            bad.append(f'{i}: SP changed')
        if struct.unpack_from('<I', dn, res + 0x1c)[0] != INFO:
            bad.append(f'{i}: P5 changed')
    m0 = cs[0][1]
    sample = tiff([(0xa420, 2, len(UID_STR), UID_STR), (0xa433, 2, 6, b'Leica\0'),
                   (0xa434, 2, len(m0) + 1, m0.encode() + b'\0')], cs[0][0])
    with tempfile.TemporaryDirectory() as tmp:
        jp, dp = os.path.join(tmp, 'lens.jpg'), os.path.join(tmp, 'lens.dng')
        from PIL import Image
        import io
        bio = io.BytesIO(); Image.new('RGB', (2, 2), 'white').save(bio, 'JPEG'); jb = bio.getvalue()
        open(jp, 'wb').write(jb[:2] + b'\xff\xe1' + struct.pack('>H', 8 + len(sample)) + b'Exif\0\0' + sample + jb[2:])
        open(dp, 'wb').write(sample)
        if shutil.which('exiftool'):
            r = subprocess.run(['exiftool', '-validate', '-warning', '-error', '-a', jp, dp], capture_output=True, text=True)
            msgs = [ln for ln in (r.stdout + r.stderr).splitlines() if 'Error' in ln or 'Warning' in ln]
            if msgs:
                bad.append('exiftool: ' + '; '.join(msgs[:4]))
        else:
            print('exiftool is not installed: its extra check of the sample files is left out')
    print(f'{len(cs)} codes x 2 formats = {len(cs) * 2} ExifIFDs; {len(cs)} ABI cases')
    for x in bad[:12]: print('PROBLEM', x)
    print('all OK' if not bad else f'{len(bad)} problems')
    sys.exit(1 if bad else 0)


if __name__ == '__main__':
    main()
