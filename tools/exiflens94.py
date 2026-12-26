#!/usr/bin/env python3
"""Step 94: EXIF LensMake (0xA433) and LensModel (0xA434) in JPEG and DNG, ported from PR #4 (RyanYuFish,
public step 88, tools/exiflens.py on top of v1.3 = build 87) onto the local builds 88-93.

The PR's code is not run here. This file writes the same two functions again with our assembler, from the
reviewed disassembly of mods/m9-plus/mod-menu88.json, and copies the PR's four read-only tables from that json
byte for byte (data only). Their addresses (0x38e04, 0x8b7c0, 0xcca78, 0xd40d4, ...) are taken by local
steps 89 / 90, so everything is placed again with tools/freespace.py.

- hooks: exif_fill_jpeg_tags 0x658f4 and dng_write_exif_tags 0x67bdc end with CALL ifd_add_ascii 0x8c584
  (tag 0xA420) followed by UNLINK; R0 = 0; return, so the call's result is not used. The call goes to
  exif_add_lens instead, which makes the same call first and then adds the two tags.
- exif_add_lens: lens code = byte [P5 + 0x104] of the caller's record (P5 = [P3 + 0x30] in both callers; the
  PR says this is the code the stock MakerNote tag 0x3405 writes); 0 = no coded lens -> nothing added. The code
  is looked up in the code table (0-terminated bytes); not found -> nothing added. Found at i -> descriptor
  W[desc + 2 i] -> fmt_lens builds e.g. "Summilux-M 1:1.4/50 ASPH." in a 48-byte stack buffer.
- fmt_lens: descriptor bits 0-3 family word, bit 4 " 1:" / "-M 1:", bits 5-8 aperture, '/', bits 9-12 focal
  length, bits 13-14 suffix. The longest result is 43 bytes with the end zero.

The function is assembled twice: at the PR's own addresses (must give the PR's bytes exactly: proves this is
the reviewed code) and at the new addresses.

    python3 tools/exiflens94.py BASE.json PR.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from freespace import free
from pixopts import ROOT, built_image

BASE = 0x20000
IFD_ADD_ASCII = 0x8c584
HOOKS = (0x658f4, 0x67bdc)
STEP_NAME = '第 94 步：EXIF 写入镜头制造商和型号（移植 PR #4，RyanYuFish）'
SHELL_TTY = (0x8375a, 0x83864)     # PR #4's finding: listed as dead by deadcode.py but started at boot
# the PR's layout: name -> (address in the PR, size); the code blobs are re-assembled, the tables copied
PR = {'add': 0x38e04, 'fmt': 0x8b7c0, 'words': 0x904d8, 'desc': 0xcca78, 'codes': 0xa8340, 'focal': 0xd40d4}
DESC_MSTR, DESC_LEICA = 0x7e, 0x88          # inside the desc blob: " 1:\0-M 1:\0" and "Leica\0"
CODES_APERT = 0x40                          # inside the codes blob: aperture strings after the 0-terminated codes
FOCAL_SUFFIX = 0x34                         # inside the focal blob: "", " ASPH.", " ASPHERICAL"


def exif_add_lens(a, A):
    a.push(4, 3); a.link(0x48)
    a.mov('P3', 'R0'); a.mov('P4', 'P5')
    a.call(IFD_ADD_ASCII)                                   # the stock 0xA420 tag, unchanged
    a.ldb('R4', 'P4', 0x104)
    a.cmp('R4', '==', 0); a.if_cc('done')
    a.li('P2', A['codes']); a.li('R2', 0)
    a.label('scan'); a.ldb('R0', 'P2', 0)
    a.cmp('R0', '==', 0); a.if_cc('done')
    a.cmp('R0', '==', 'R4'); a.if_cc('found')
    a.add7('P2', 1); a.add7('R2', 2); a.jump_s('scan')
    a.label('found')
    a.li('P2', A['desc']); a.mov('P0', 'R2'); a.add('P2', 'P2', 'P0'); a.ldw('R5', 'P2', 0)
    a.mov('R0', 'FP'); a.add7('R0', -0x30); a.mov('P1', 'R0')
    a.call(A['fmt'])
    a.mov('R0', 'P3'); a.li('R1', 0xa433); a.li('R2', A['desc'] + DESC_LEICA); a.call(IFD_ADD_ASCII)
    a.mov('R0', 'P3'); a.li('R1', 0xa434); a.mov('R2', 'FP'); a.add7('R2', -0x30); a.call(IFD_ADD_ASCII)
    a.label('done'); a.li('R0', 0); a.unlink(); a.pop(4, 3); a.rts()


def fmt_lens(a, A):
    a.link(0)
    a.li('P0', A['words']); a.li('R1', 0xf); a.and_('R0', 'R5', 'R1'); a.call('cp')
    a.li('P0', A['desc'] + DESC_MSTR); a.lsr('R5', 4); a.li('R1', 1); a.and_('R0', 'R5', 'R1'); a.call('cp')
    a.li('P0', A['codes'] + CODES_APERT); a.lsr('R5', 1); a.li('R1', 0xf); a.and_('R0', 'R5', 'R1'); a.call('cp')
    a.li('R0', 0x2f); a.stb('P1', 0, 'R0'); a.add7('P1', 1)
    a.li('P2', A['focal']); a.mov('P0', 'P2'); a.lsr('R5', 4); a.li('R1', 0xf); a.and_('R0', 'R5', 'R1'); a.call('cp')
    a.mov('P0', 'P2'); a.add7('P0', FOCAL_SUFFIX); a.lsr('R5', 4); a.li('R1', 3); a.and_('R0', 'R5', 'R1'); a.call('cp')
    a.unlink(); a.rts()
    a.label('cp')                                           # copy string number R0 of the list at P0 to P1
    a.cmp('R0', '==', 0); a.if_cc('copy')
    a.label('skip'); a.ldb('R1', 'P0', 0); a.add7('P0', 1); a.cmp('R1', '==', 0); a.if_cc('skip', neg=True)
    a.add7('R0', -1); a.cmp('R0', '==', 0); a.if_cc('skip', neg=True)
    a.label('copy'); a.ldb('R1', 'P0', 0); a.stb('P1', 0, 'R1')
    a.cmp('R1', '==', 0); a.if_cc('ret')
    a.add7('P0', 1); a.add7('P1', 1); a.jump_s('copy')
    a.label('ret'); a.rts()


def asm(fn, at, A):
    a = Asm(at); fn(a, A); b = a.assemble(); a.verify(); return b


def fmt_py(desc, words, mstr, apert, focal, suffix):
    """what fmt_lens writes, from the blobs (for the table check)"""
    def nth(blob, k): return blob.split(b'\0')[k]
    return (nth(words, desc & 0xf) + nth(mstr, (desc >> 4) & 1) + nth(apert, (desc >> 5) & 0xf) + b'/'
            + nth(focal, (desc >> 9) & 0xf) + nth(suffix, (desc >> 13) & 3))


def build(base_mod, pr_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    pr = json.load(open(pr_mod))
    prp = {int(p['addr'], 16): bytes.fromhex(p['new']) for p in pr['patches'] if p['file'] == 'BF547'}
    blobs = {k: prp[v] for k, v in PR.items()}

    # 1. our code at the PR's addresses must be the PR's code, byte for byte
    for k, fn in (('add', exif_add_lens), ('fmt', fmt_lens)):
        mine = asm(fn, PR[k], PR)
        assert mine == blobs[k], f'{k}: our assembly differs from the PR'
    for h in HOOKS:
        c = Asm(h); c.call(PR['add']); assert c.assemble() == prp[h], hex(h)
        c = Asm(h); c.call(IFD_ADD_ASCII); assert at(h, 4) == c.assemble() == stock[h - BASE:h - BASE + 4], hex(h)

    # 2. every lens in the table gives the same text as the PR's tables (they are copied, so this checks the
    #    inner offsets used above)
    codes = blobs['codes'][:blobs['codes'].index(b'\0')]
    assert len(codes) + 1 == CODES_APERT and len(codes) * 2 == DESC_MSTR
    assert blobs['desc'][DESC_LEICA:DESC_LEICA + 6] == b'Leica\0' and blobs['desc'][DESC_MSTR:DESC_MSTR + 4] == b' 1:\0'
    names = []
    for i, c in enumerate(codes):
        d = int.from_bytes(blobs['desc'][2 * i:2 * i + 2], 'little')
        s = fmt_py(d, blobs['words'], blobs['desc'][DESC_MSTR:], blobs['codes'][CODES_APERT:], blobs['focal'],
                   blobs['focal'][FOCAL_SUFFIX:])
        assert len(s) + 1 <= 0x30, s
        names.append((c, s.decode()))

    # 3. place the six pieces again in free space (never the shell thread)
    sizes = {k: len(v) for k, v in blobs.items()}
    regions = [r for r in sorted(free(base_mod, 32), key=lambda r: r[1] - r[0])
               if r[1] <= SHELL_TTY[0] or r[0] >= SHELL_TTY[1]]
    A = {}
    for k in sorted(sizes, key=lambda k: -sizes[k]):
        for j, (r0, r1) in enumerate(regions):
            s = r0 + (-r0) % 4
            if s + sizes[k] <= r1:
                A[k] = s; regions[j] = (s + sizes[k], r1); break
        else:
            raise SystemExit(f'no room for {k}')
    new = dict(blobs)
    new['add'] = asm(exif_add_lens, A['add'], A); new['fmt'] = asm(fmt_lens, A['fmt'], A)
    assert len(new['add']) == sizes['add'] and len(new['fmt']) == sizes['fmt']
    what = {'add': 'exif_add_lens', 'fmt': 'fmt_lens', 'words': '镜头系列名表', 'desc': '镜头描述表 + " 1:" / "-M 1:" / "Leica"',
            'codes': '镜头编码表 + 光圈表', 'focal': '焦距表 + 后缀表'}
    for k in ('add', 'fmt', 'words', 'desc', 'codes', 'focal'):
        x, b = A[k], new[k]
        assert at(x, len(b)) == stock[x - BASE:x - BASE + len(b)], k
        m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': stock[x - BASE:x - BASE + len(b)].hex(), 'new': b.hex(),
                             'note': f'{STEP_NAME}：{what[k]}（{len(b)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
    for h, w in zip(HOOKS, ('exif_fill_jpeg_tags', 'dng_write_exif_tags')):
        c = Asm(h); c.call(A['add']); nb = c.assemble(); c.verify()
        assert not any(p['file'] == 'BF547' and int(p['addr'], 16) < h + 4 and h < int(p['addr'], 16) + len(p['new']) // 2
                       for p in m['patches'])
        m['patches'].append({'file': 'BF547', 'addr': hex(h), 'orig': at(h, 4).hex(), 'new': nb.hex(),
                             'note': f'{STEP_NAME}：{w} 写完 0xA420 后加写 0xA433 / 0xA434（改回原字节即原厂）'})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(' '.join(f'{k} {A[k]:#x}' for k in A))
    print(len(names), 'lenses, e.g.', names[0], names[len(names) // 2], max(names, key=lambda t: len(t[1])))
    print('wrote', out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 4:
        raise SystemExit(__doc__)
    build(*sys.argv[1:])
