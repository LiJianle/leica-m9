#!/usr/bin/env python3
"""Step 88: write standard EXIF LensMake (0xA433) and LensModel (0xA434) into JPEG and DNG ExifIFD.

Stock 1.216 only writes the packed code byte (6-bit << 2 | frame bits) into Leica MakerNote tag 0x3405
(LensType, read from [info + 0x104] = [rec + 0x464]). Both exif_fill_jpeg_tags (0x65654) and
dng_write_exif_tags (0x679c4) end by writing tag 0xA420 (ImageUniqueID) via ifd_add_ascii (0x8c584),
with P5 = info and R0 = ExifIFD ifd_writer*.

Replacing those two final CALL 0x8c584 sites (0x658f4, 0x67bdc) with CALL exif_add_lens:
1. Calls 0x8c584 as before so 0xA420 is written unchanged.
2. Reads code = [P5 + 0x104]. If code is 0 or not among the 63 known coded/manual entries (e.g. uncoded
   lens 0x00..0x03 or lens detection Off), returns immediately without adding lens tags.
3. Unpacks the 16-bit descriptor for that lens onto a 48-byte stack buffer as "<Series>[-M] 1:<Ap>/<Foc>[ Suffix]"
   (modern Leica body LensModel format, without "Leica " prefix) and appends:
     - 0xA433 LensMake  = "Leica"
     - 0xA434 LensModel = formatted model string
   Because 0xA420 < 0xA433 < 0xA434, ExifIFD remains strictly sorted and fits well within ifd_writer's
   50-entry table (JPEG uses 34 -> 36 entries; DNG uses 21 -> 23 entries).

    python3 tools/exiflens.py mods/m9-plus/mod-menu87.json mods/m9-plus/mod-menu88.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
import lensadd

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW_BF547 = os.path.join(ROOT, 'work', 'unpacked', 'BF547')
BASE = 0x20000

IFD_ADD_ASCII = 0x8c584
SITE_JPEG = 0x658f4         # tail CALL 0x8c584 (0xA420) in exif_fill_jpeg_tags (0x65654)
SITE_DNG  = 0x67bdc         # tail CALL 0x8c584 (0xA420) in dng_write_exif_tags (0x679c4)

# Verified named dead-code regions (tools/deadcode.py, non-overlapping with mod-menu87.json).
# 0x8375c was rejected after boot testing: shell_tty_thread is started by 0x343d8 (its entry pointer
# lives in vtable 0xfe7fc and the name table has a duplicate boundary at 0x8375a, which fooled
# deadcode.py).  Both regions below have no reference anywhere in the image or L1 code and were
# never executed/read during a full boot + INFO/MENU UI run.
B_CODE  = (0x038e04, 0x038eb8)   # 180 B: cardstate_ctor_dup (unused duplicate constructor)
B_FMT   = (0x08b7c0, 0x08b878)   # 184 B: tiff_read_type8_b / tiff_read_type8_c (duplicate readers, unused)
B_STEMS = (0x0904d8, 0x090580)   # 168 B: tail of dead block 0x90450-0x90580
B_DESC  = (0x0cca78, 0x0ccb20)   # 168 B: tail of dead block 0xcc88c-0xccb20
B_CODES = (0x0a8340, 0x0a83e4)   # 164 B: tail of dead block 0xa82d8-0xa83e4
B_FOCS  = (0x0d40d4, 0x0d4178)   # 164 B: tail of dead block 0xd40a4-0xd4178

STEP_NAME = '第 88 步：JPEG 与 DNG 写入标准 EXIF 镜头制造商（Leica）与镜头型号（0xA433 / 0xA434）'

MAKE_STR = 'Leica'

# (table_index 1..63, code_byte, modern Leica EXIF LensModel)
LENSES = [
    (1,  0x05, 'Elmarit-M 1:2.8/21'),
    (2,  0x0d, 'Elmarit-M 1:2.8/28'),
    (3,  0x11, 'Tele-Elmarit-M 1:2.8/90'),
    (4,  0x17, 'Summilux-M 1:1.4/50'),
    (5,  0x18, 'Summilux-M 1:1.4/35'),
    (6,  0x1a, 'Summicron-M 1:2/35'),
    (7,  0x1d, 'Summicron-M 1:2/90'),
    (8,  0x25, 'Elmarit-M 1:2.8/135'),
    (9,  0x2d, 'Summaron-M 1:5.6/28'),
    (10, 0x31, 'Thambar-M 1:2.2/90'),
    (11, 0x40, 'Tri-Elmar-M 1:4/16-18-21 ASPH.'),
    (12, 0x41, 'Tri-Elmar-M 1:4/16-18-21 ASPH.'),
    (13, 0x42, 'Tri-Elmar-M 1:4/16-18-21 ASPH.'),
    (14, 0x43, 'Tri-Elmar-M 1:4/16-18-21 ASPH.'),
    (15, 0x46, 'Summarit-M 1:2.4/35 ASPH.'),
    (16, 0x4b, 'Summarit-M 1:2.4/50 ASPH.'),
    (17, 0x4f, 'Summarit-M 1:2.4/75 ASPH.'),
    (18, 0x51, 'Summarit-M 1:2.4/90 ASPH.'),
    (19, 0x5f, 'Summicron-M 1:2/50'),
    (20, 0x61, 'Elmarit-M 1:2.8/21 ASPH.'),
    (21, 0x66, 'Elmarit-M 1:2.8/24 ASPH.'),
    (22, 0x69, 'Summicron-M 1:2/28 ASPH.'),
    (23, 0x6d, 'Elmarit-M 1:2.8/28'),
    (24, 0x71, 'Elmarit-M 1:2.8/28 ASPH.'),
    (25, 0x74, 'Summilux-M 1:1.4/35 ASPHERICAL'),
    (26, 0x76, 'Summilux-M 1:1.4/35 ASPH.'),
    (27, 0x7a, 'Summicron-M 1:2/35 ASPH.'),
    (28, 0x7c, 'Noctilux 1:1.2/50'),
    (29, 0x7f, 'Noctilux-M 1:1/50'),
    (30, 0x83, 'Summilux-M 1:1.4/50 ASPH.'),
    (31, 0x87, 'Summicron-M 1:2/50'),
    (32, 0x8b, 'Elmar-M 1:2.8/50'),
    (33, 0x8f, 'Summilux-M 1:1.4/75'),
    (34, 0x93, 'APO-Summicron-M 1:2/75 ASPH.'),
    (35, 0x95, 'APO-Summicron-M 1:2/90 ASPH.'),
    (36, 0x99, 'Elmarit-M 1:2.8/90'),
    (37, 0x9c, 'Tele-Elmar-M 1:4/135'),
    (38, 0x9d, 'Macro-Elmar-M 1:4/90'),
    (39, 0xa1, 'Macro-Elmar-M 1:4/90'),
    (40, 0xa7, 'APO-Summicron-M 1:2/50 ASPH.'),
    (41, 0xa9, 'Tri-Elmar-M 1:4/28-35-50 ASPH.'),
    (42, 0xaa, 'Tri-Elmar-M 1:4/28-35-50 ASPH.'),
    (43, 0xab, 'Tri-Elmar-M 1:4/28-35-50 ASPH.'),
    (44, 0xae, 'Summarit-M 1:2.5/35'),
    (45, 0xb3, 'Summarit-M 1:2.5/50'),
    (46, 0xb7, 'Summarit-M 1:2.5/75'),
    (47, 0xb9, 'Summarit-M 1:2.5/90'),
    (48, 0xbd, 'Summilux-M 1:1.4/21 ASPH.'),
    (49, 0xc2, 'Summilux-M 1:1.4/24 ASPH.'),
    (50, 0xc7, 'Noctilux-M 1:0.95/50 ASPH.'),
    (51, 0xca, 'Elmar-M 1:3.8/24 ASPH.'),
    (52, 0xcd, 'Super-Elmar-M 1:3.4/21 ASPH.'),
    (53, 0xce, 'Super-Elmar-M 1:3.8/14 ASPH.'),
    (54, 0xd3, 'Super-Elmar-M 1:3.8/18 ASPH.'),
    (55, 0xd6, 'APO-Telyt-M 1:3.4/135'),
    (56, 0xd9, 'Summilux-M 1:1.4/28 ASPH.'),
    (57, 0xeb, 'Noctilux-M 1:1.25/75 ASPH.'),
    (58, 0xed, 'Summilux-M 1:1.5/90 ASPH.'),
    (59, 0x36, 'APO-Summicron-M 1:2/35 ASPH.'),
    (60, 0x3b, 'Noctilux-M 1:1.2/50 ASPH.'),
    (61, 0x32, 'Summilux-M 1:1.4/35'),
    (62, 0xf0, 'Noctilux-M 1:1.2/35 ASPH.'),
    (63, 0xf4, 'Summicron-M 1:2/66'),
]

MIDS = [' 1:', '-M 1:']
SUFS = ['', ' ASPH.', ' ASPHERICAL']


def pack_tables(stock_img):
    """Verify codes against stock 0xe4184 + lensadd.NEW, and build packed pools."""
    assert len(LENSES) == 63
    for idx, code, _ in LENSES:
        if idx < 59:
            e0 = stock_img[lensadd.TAB - BASE + 64 * idx]
            assert e0 == code, f'index {idx}: {e0:#x} != {code:#x}'
        else:
            e0 = lensadd.NEW[idx - 59][0]
            assert e0 == code, f'new index {idx}: {e0:#x} != {code:#x}'

    parsed = []
    for _, code, model in LENSES:
        ser, rest = model.split(' 1:', 1)
        has_m = 1 if ser.endswith('-M') else 0
        stem = ser[:-2] if has_m else ser
        ap, foc_rest = rest.split('/', 1)
        suf_id = next(i for i in (2, 1, 0) if foc_rest.endswith(SUFS[i]))
        foc = foc_rest[:len(foc_rest) - len(SUFS[suf_id])]
        parsed.append((code, stem, has_m, ap, foc, suf_id, model))

    stems = sorted({p[1] for p in parsed})
    aps = sorted({p[3] for p in parsed})
    focs = sorted({p[4] for p in parsed})
    assert len(stems) <= 16 and len(aps) <= 16 and len(focs) <= 16

    codes_b = bytearray()
    descs_b = bytearray()
    for code, stem, has_m, ap, foc, suf_id, model in parsed:
        assert code not in codes_b and code >= 4
        st_i, ap_i, fo_i = stems.index(stem), aps.index(ap), focs.index(foc)
        desc = st_i | (has_m << 4) | (ap_i << 5) | (fo_i << 9) | (suf_id << 13)
        assert 0 <= desc < 0x8000
        # Bit-accurate round-trip check matching the Blackfin assembly shifts
        rebuilt = (stems[desc & 0xf] + MIDS[(desc >> 4) & 1] +
                   aps[(desc >> 5) & 0xf] + '/' +
                   focs[(desc >> 9) & 0xf] + SUFS[(desc >> 13) & 3])
        assert rebuilt == model and len(rebuilt) + 1 <= 44, rebuilt
        codes_b.append(code)
        descs_b += struct.pack('<H', desc)
    codes_b.append(0)  # 0-terminated (64 bytes total)

    pool = lambda seq: b'\0'.join(s.encode('ascii') for s in seq) + b'\0'
    b_stems = pool(stems)
    b_mids = pool(MIDS)
    b_aps = pool(aps)
    b_focs = pool(focs)
    b_sufs = pool(SUFS)
    b_make = MAKE_STR.encode('ascii') + b'\0'

    # Pack into the 4 verified dead-code data regions
    blob_stems = b_stems
    blob_desc = bytes(descs_b) + b_mids + b_make
    addr_mids = B_DESC[0] + len(descs_b)
    addr_make = addr_mids + len(b_mids)

    blob_codes = bytes(codes_b) + b_aps
    addr_aps = B_CODES[0] + len(codes_b)

    blob_focs = b_focs + b_sufs
    addr_sufs = B_FOCS[0] + len(b_focs)

    for (lo, hi), blob in ((B_STEMS, blob_stems), (B_DESC, blob_desc),
                           (B_CODES, blob_codes), (B_FOCS, blob_focs)):
        assert lo + len(blob) <= hi, f'{lo:#x}: {len(blob)} B > {hi - lo} B'

    addrs = {
        'codes': B_CODES[0],
        'desc': B_DESC[0],
        'stems': B_STEMS[0],
        'mids': addr_mids,
        'aps': addr_aps,
        'focs': B_FOCS[0],
        'sufs': addr_sufs,
        'make': addr_make,
    }
    blobs = [
        (B_STEMS[0], blob_stems, f'EXIF 镜头系列词根表（{len(blob_stems)} 字节，没人调用的原厂代码 {B_STEMS[0]:#x}–{B_STEMS[1]:#x}）'),
        (B_DESC[0],  blob_desc,  f'EXIF 镜头 16 位描述符表 + 制造商常量（{len(blob_desc)} 字节，没人调用的原厂代码 {B_DESC[0]:#x}–{B_DESC[1]:#x}）'),
        (B_CODES[0], blob_codes, f'EXIF 镜头编码表 + 光圈表（{len(blob_codes)} 字节，没人调用的原厂代码 {B_CODES[0]:#x}–{B_CODES[1]:#x}）'),
        (B_FOCS[0],  blob_focs,  f'EXIF 镜头焦距表 + 后缀表（{len(blob_focs)} 字节，没人调用的原厂代码 {B_FOCS[0]:#x}–{B_FOCS[1]:#x}）'),
    ]
    return addrs, blobs


def build_code(addrs):
    # Entry (called from 0x658f4 / 0x67bdc): R0 = ExifIFD writer*, R1 = 0xa420, R2 = ImageUniqueID buf, P5 = info*
    a = Asm(B_CODE[0])
    a.label('exif_add_lens')
    a.push(4, 3)
    a.link(0x48)
    a.mov('P3', 'R0')
    a.mov('P4', 'P5')
    a.call(IFD_ADD_ASCII)                       # stock 0xA420 ImageUniqueID

    a.ldb('R4', 'P4', 0x104)                    # MakerNote 0x3405 LensType (code byte, zero-extended)
    a.cmp('R4', '==', 0)
    a.if_cc('done')

    a.li('P2', addrs['codes'])
    a.li('R2', 0)
    a.label('scan')
    a.ldb('R0', 'P2', 0)
    a.cmp('R0', '==', 0)
    a.if_cc('done')
    a.cmp('R0', '==', 'R4')
    a.if_cc('found')
    a.add7('P2', 1)
    a.add7('R2', 2)
    a.jump_s('scan')

    a.label('found')
    a.li('P2', addrs['desc'])
    a.mov('P0', 'R2')
    a.add('P2', 'P2', 'P0')
    a.ldw('R5', 'P2', 0)                        # R5 = 15-bit packed lens descriptor

    a.mov('R0', 'FP')
    a.add7('R0', -0x30)
    a.mov('P1', 'R0')                           # P1 = stack write cursor (FP - 0x30)
    a.call(B_FMT[0])                            # format "<series>[-M] 1:<ap>/<foc><suffix>"

    # Tag 0xA433 LensMake = "Leica"
    a.mov('R0', 'P3')
    a.li('R1', 0xa433)
    a.li('R2', addrs['make'])
    a.call(IFD_ADD_ASCII)

    # Tag 0xA434 LensModel = stack buffer (FP - 0x30)
    a.mov('R0', 'P3')
    a.li('R1', 0xa434)
    a.mov('R2', 'FP')
    a.add7('R2', -0x30)
    a.call(IFD_ADD_ASCII)

    a.label('done')
    a.li('R0', 0)
    a.unlink()
    a.pop(4, 3)
    a.rts()
    code = a.assemble()
    a.verify()
    assert len(code) <= B_CODE[1] - B_CODE[0], f'code {len(code)} B > {B_CODE[1] - B_CODE[0]} B'

    # Formatting helper: R5 = packed descriptor, P1 = destination cursor.  Uses only scratch
    # registers (R0-R2, P0, P2), so it needs no stack frame of its own.
    f = Asm(B_FMT[0])
    f.label('fmt_lens')
    f.link(0)                                    # save RETS/FP: cp_nth CALLs overwrite RETS
    f.li('P0', addrs['stems'])
    f.li('R1', 0xf)
    f.and_('R0', 'R5', 'R1')
    f.call('cp_nth')

    f.li('P0', addrs['mids'])
    f.lsr('R5', 4)
    f.li('R1', 1)
    f.and_('R0', 'R5', 'R1')
    f.call('cp_nth')

    f.li('P0', addrs['aps'])
    f.lsr('R5', 1)
    f.li('R1', 0xf)
    f.and_('R0', 'R5', 'R1')
    f.call('cp_nth')

    f.li('R0', ord('/'))
    f.stb('P1', 0, 'R0')
    f.add7('P1', 1)

    # focs and sufs share the B_FOCS blob; keep its base in P2 to save 2 bytes.
    suf_off = addrs['sufs'] - addrs['focs']
    assert -64 <= suf_off < 64, suf_off
    f.li('P2', addrs['focs'])
    f.mov('P0', 'P2')
    f.lsr('R5', 4)
    f.li('R1', 0xf)
    f.and_('R0', 'R5', 'R1')
    f.call('cp_nth')

    f.mov('P0', 'P2')
    f.add7('P0', suf_off)
    f.lsr('R5', 4)
    f.li('R1', 3)
    f.and_('R0', 'R5', 'R1')
    f.call('cp_nth')
    f.unlink()
    f.rts()

    # cp_nth: P0 = NUL-separated string pool, R0 = index, P1 = dst cursor (updated to trailing NUL)
    f.label('cp_nth')
    f.cmp('R0', '==', 0)
    f.if_cc('cp_copy')
    f.label('cp_skip')
    f.ldb('R1', 'P0', 0)
    f.add7('P0', 1)
    f.cmp('R1', '==', 0)
    f.if_cc('cp_skip', neg=True)
    f.add7('R0', -1)
    f.cmp('R0', '==', 0)
    f.if_cc('cp_skip', neg=True)
    f.label('cp_copy')
    f.ldb('R1', 'P0', 0)
    f.stb('P1', 0, 'R1')
    f.cmp('R1', '==', 0)
    f.if_cc('cp_ret')
    f.add7('P0', 1)
    f.add7('P1', 1)
    f.jump_s('cp_copy')
    f.label('cp_ret')
    f.rts()
    fmt = f.assemble()
    f.verify()
    assert len(fmt) <= B_FMT[1] - B_FMT[0], f'fmt {len(fmt)} B > {B_FMT[1] - B_FMT[0]} B'
    return code, fmt, a.labels['exif_add_lens']


def call_patch(img, site_addr, old_target, new_target, note):
    c_old = Asm(site_addr); c_old.call(old_target); old_b = c_old.assemble()
    assert img[site_addr - BASE:site_addr - BASE + 4] == old_b, f'unexpected bytes at {site_addr:#x}'
    c_new = Asm(site_addr); c_new.call(new_target); new_b = c_new.assemble(); c_new.verify()
    assert len(new_b) == 4
    return {'file': 'BF547', 'addr': hex(site_addr), 'orig': old_b.hex(), 'new': new_b.hex(), 'note': note}


def build(base_mod, out_mod):
    img = open(FW_BF547, 'rb').read()
    addrs, blobs = pack_tables(img)
    code, fmt, entry = build_code(addrs)

    new_patches = [
        {
            'file': 'BF547',
            'addr': hex(B_CODE[0]),
            'orig': img[B_CODE[0] - BASE:B_CODE[0] - BASE + len(code)].hex(),
            'new': code.hex(),
            'note': f'EXIF 镜头信息组装与写入函数 exif_add_lens（{len(code)} 字节，放在没人调用的原厂代码 {B_CODE[0]:#x}–{B_CODE[1]:#x}，tools/deadcode.py）',
        },
        {
            'file': 'BF547',
            'addr': hex(B_FMT[0]),
            'orig': img[B_FMT[0] - BASE:B_FMT[0] - BASE + len(fmt)].hex(),
            'new': fmt.hex(),
            'note': f'EXIF 镜头型号字符串拼装 fmt_lens（{len(fmt)} 字节，放在没人调用的原厂代码 {B_FMT[0]:#x}–{B_FMT[1]:#x}，tools/deadcode.py）',
        }
    ]
    for addr, blob, note in blobs:
        orig = img[addr - BASE:addr - BASE + len(blob)]
        assert orig != bytes(len(blob))
        new_patches.append({'file': 'BF547', 'addr': hex(addr), 'orig': orig.hex(), 'new': blob.hex(), 'note': note})

    new_patches.append(call_patch(
        img, SITE_JPEG, IFD_ADD_ASCII, entry,
        f'exif_fill_jpeg_tags：写完 0xA420 后追加写入 0xA433 LensMake 与 0xA434 LensModel（改回 CALL {IFD_ADD_ASCII:#x} 即原厂）'
    ))
    new_patches.append(call_patch(
        img, SITE_DNG, IFD_ADD_ASCII, entry,
        f'dng_write_exif_tags：写完 0xA420 后追加写入 0xA433 LensMake 与 0xA434 LensModel（改回 CALL {IFD_ADD_ASCII:#x} 即原厂）'
    ))

    m = json.load(open(base_mod))
    taken = set()
    for p in m['patches']:
        if p.get('file') == 'BF547' and 'addr' in p:
            a0 = int(p['addr'], 16)
            taken.update(range(a0, a0 + len(p['new']) // 2))
    for p in new_patches:
        a0 = int(p['addr'], 16)
        span = set(range(a0, a0 + len(p['new']) // 2))
        assert not (taken & span), f'overlap at {p["addr"]}'
        taken.update(span)

    m['patches'] += new_patches
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'exif_add_lens {entry:#x} ({len(code)}/{B_CODE[1] - B_CODE[0]} B), '
          f'fmt_lens {B_FMT[0]:#x} ({len(fmt)}/{B_FMT[1] - B_FMT[0]} B), '
          f'data {sum(len(b) for _, b, _ in blobs)} B; wrote {out_mod} ({len(m["patches"])} patches)')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])