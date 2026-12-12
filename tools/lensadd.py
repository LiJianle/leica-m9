#!/usr/bin/env python3
"""Step 22: newer Leica M lenses in the M9 lens table (6-bit auto detection + manual lens list).

The table (BF547 1.216): 59 entries of 64 bytes at 0xe4184; other data follows at 0xe5144, so it cannot grow
in place and no 4 KB of spare space exists. The 5 new entries go into a second table T2 in dead code
(0x50b64.., a never-called duplicate playback-screen constructor, tools/deadcode.py) and the three
functions that touch the table learn index 59..63 -> T2:
- lensdb_entry 0x3ddc0: 0x3ddd2 "R1 = R0 << 6; R0.H = 0xe" -> CALL lens_ent; JUMP.S 0x3dde0 (UNLINK; RTS).
- lensdb_clear 0x3df50: the 59-entry loop (0x3df88..0x3dfbc) -> JUMP.L lens_clear: the same map building
  (code byte -> index, manual position -> index) over 64 entries, then back to 0x3dfbe.
- lensdb_load 0x3dfd0: 0x3e002..0x3e013 (two "idx << 6 + 0xe4184") -> CALL lens_ent; P2 = R0; R0 += 0x1f;
  [P5] = R0; JUMP.S 0x3e014.
lens_ent: R0 = index -> R0 = entry address (index < 59: 0xe4184 + 64 i, else T2 + 64 (i - 59)); every other
register kept.

Entry layout (docs: lens table report): [0] code byte = 6-bit code << 2 | 2 bits (frame-line position:
01 28/90, 10 35/135, 11 50/75 for current lenses), [2..3] focal mm (EXIF FocalLength), [8] u32 metering
record type (0 = default record), [0xc..0xd] s16 max aperture Av * 256, [0xe] manual-list position
(0xff = not listed), [0xf] short name (16 B, INFO page), [0x1f] full name (33 B, manual list).

Image corrections (vignetting + colour shading) are chosen on the BF561 (and the BF547 preview shading) by
the code byte through LUTS/PROCESS/LENS: map 0x230[code] -> lens record, map 0x390[code] -> colour table;
0xff = the Uncoded record. The owner's rule (2026-12-12): borrow corrections only for optically identical
lenses; all others get none (name + focal length only).

    python3 tools/lensadd.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FW = os.path.join(ROOT, 'work', 'unpacked')
BASE = 0x20000
TAB, N_OLD, N = 0xe4184, 59, 64
REGION = (0x50b64, 0x51140)
LENS_SRC = os.path.join(FW, 'LUTS', 'PROCESS', 'LENS')
LENS_OUT = 'LENS-plus'                              # in mods/m9-plus/
MAP_REC, MAP_COL = 0x230, 0x390
STEP_NAME = '第 22 步：镜头表加 5 支新镜头（APO 35/2、Noctilux 50/1.2 复刻、Summilux 35 钢圈、Noctilux 35/1.2、Summicron 66/2）'

# code byte, focal, Av*256, short name, full name, donor code byte for corrections (None = no correction)
NEW = [
    (13 << 2 | 2, 35, 0x200, '35 f/2 APO', '35 f/2 APO ASPH. 11699', None),        # 2021, code 13 (Akara, FM)
    (14 << 2 | 3, 50, 0x87, '50 f/1.2', '50 f/1.2 ASPH. 11686', 0x7c),             # 2021 reissue = 11820 optics
    (12 << 2 | 2, 35, 0x100, '35 f/1.4', '35 f/1.4 Steel Rim 11301', 0x18),        # 2022 reissue = 11870 optics
    (60 << 2, 35, 0x87, '35 f/1.2', '35 f/1.2 ASPH. 11635', None),                 # 2026, code unknown: manual only
    (61 << 2, 66, 0x200, '66 f/2', '66 f/2 11099', None),                          # 2026, code unknown: manual only
]


def stock_entries(img):
    return [img[TAB - BASE + 64 * i:TAB - BASE + 64 * (i + 1)] for i in range(N_OLD)]


def new_entries(img):
    old = stock_entries(img)
    used = {e[0] for e in old}
    pos = max(e[0xe] for e in old if e[0xe] != 0xff) + 1
    assert pos == 36
    out = []
    for k, (code, focal, av, short, full, donor) in enumerate(NEW):
        assert code not in used, hex(code)
        used.add(code)
        if donor is not None:
            d = [e for e in old if e[0] == donor]
            assert len(d) == 1 and struct.unpack_from('<I', d[0], 8)[0] == 0      # donor uses the default record
            assert struct.unpack_from('<H', d[0], 2)[0] == focal and struct.unpack_from('<h', d[0], 0xc)[0] == av
        e = bytearray(64)
        e[0] = code
        struct.pack_into('<H', e, 2, focal)
        struct.pack_into('<I', e, 8, 0)
        struct.pack_into('<h', e, 0xc, av)
        e[0xe] = pos + k
        s, f = short.encode('ascii'), full.encode('ascii')
        assert len(s) < 16 and len(f) < 33
        e[0xf:0xf + len(s)] = s
        e[0x1f:0x1f + len(f)] = f
        out.append(bytes(e))
    return out


def lens_file():
    d = bytearray(open(LENS_SRC, 'rb').read())
    for code, _, _, _, _, donor in NEW:
        assert d[MAP_REC + code] == 0xff and d[MAP_COL + code] == 0, hex(code)
        if donor is not None:
            assert d[MAP_REC + donor] != 0xff
            d[MAP_REC + code] = d[MAP_REC + donor]
            d[MAP_COL + code] = d[MAP_COL + donor]
    return bytes(d)


def region_code(img):
    a = Asm(REGION[0])
    # R0 = index -> R0 = entry address; all other registers kept (CC changes)
    a.label('lens_ent')
    a.push(7)
    a.li('R7', N_OLD); a.cmp('R0', '<', 'R7'); a.if_cc('le_old')
    a.add7('R0', -N_OLD); a.shl('R0', 6); a.la('R7', 't2'); a.jump_s('le_add')
    a.label('le_old')
    a.shl('R0', 6); a.li('R7', TAB)
    a.label('le_add')
    a.add('R0', 'R0', 'R7')
    a.pop(7); a.rts()
    # lensdb_clear's map loop over N entries (P5 = lensdb; P1..P4, R0..R3 free: the function saved P5:3)
    a.label('lens_clear')
    a.li('R2', 0)
    a.label('lc_loop')
    a.mov('R0', 'R2'); a.call('lens_ent'); a.mov('P1', 'R0')
    a.ldb('R0', 'P1', 0); a.mov('P3', 'R0'); a.add('P2', 'P5', 'P3'); a.stb('P2', 0, 'R2')
    a.ldb('R0', 'P1', 0xe); a.li('R3', 0xff); a.cmp('R0', '==', 'R3'); a.if_cc('lc_next')
    a.mov('P3', 'R0'); a.add('P2', 'P3', 'P5'); a.stb('P2', 0x100, 'R2')
    a.label('lc_next')
    a.add7('R2', 1); a.li('R0', N); a.cmp('R2', '<', 'R0'); a.if_cc('lc_loop')
    a.jump_l(0x3dfbe)
    a.align(4)
    a.label('t2')
    for e in new_entries(img):
        a.data(e)
    code = a.assemble(); a.verify()
    assert REGION[0] + len(code) <= REGION[1]
    return code, a.labels


def site(img, addr, stock_hex, new_asm, note):
    old = bytes.fromhex(stock_hex)
    assert img[addr - BASE:addr - BASE + len(old)] == old, f'unexpected bytes at {addr:#x}'
    c = Asm(addr); new_asm(c)
    new = c.assemble(); c.verify()
    new += bytes.fromhex('0000') * ((len(old) - len(new)) // 2)
    assert len(new) == len(old)
    return {'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': new.hex(), 'note': note}


def build(base_mod, out_mod):
    img = open(os.path.join(FW, 'BF547'), 'rb').read()
    code, L = region_code(img)
    lo = REGION[0] - BASE
    assert img[lo:lo + len(code)] != bytes(len(code))
    m = json.load(open(base_mod))
    for p in m['patches']:
        if p['file'] == 'BF547':
            a = int(p['addr'], 16); n = len(p['new']) // 2
            for x, y in ((REGION[0], REGION[0] + len(code)), (0x3ddd2, 0x3ddda), (0x3df88, 0x3df8c), (0x3e002, 0x3e014)):
                assert a >= y or a + n <= x, f'overlap with {p["addr"]}'
    P = [
        {'file': 'BF547', 'addr': hex(REGION[0]), 'orig': img[lo:lo + len(code)].hex(), 'new': code.hex(),
         'note': f'镜头表第二段 + 查表代码（{len(code)} 字节，放在没人调用的重复回放页构造函数 0x50b64–0x51140，tools/deadcode.py）'},
        site(img, 0x3ddd2, '82c6308240e10e00', lambda c: (c.call(L['lens_ent']), c.jump_s(0x3dde0)),
             'lensdb_entry：编号 → 条目地址改走 lens_ent（59 以上去第二段；改回即原厂）'),
        site(img, 0x3df88, '49e10e00', lambda c: c.jump_l(L['lens_clear']),
             'lensdb_clear：建「编码 → 编号」「手动列表位置 → 编号」两张索引的循环改成 64 条（原厂 59 条）'),
        site(img, 0x3e002, '304f1050f864289388e40001304f10501032',
             lambda c: (c.call(L['lens_ent']), c.mov('P2', 'R0'), c.add7('R0', 0x1f), c.st32('P5', 0, 'R0'),
                        c.jump_s(0x3e014)),
             'lensdb_load：手动镜头列表取条目改走 lens_ent'),
    ]
    m['patches'] += P
    open(os.path.join(ROOT, 'mods', 'm9-plus', LENS_OUT), 'wb').write(lens_file())
    m['replace'] = dict(m['replace'], **{'LUTS/PROCESS/LENS': LENS_OUT})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'lens_ent {L["lens_ent"]:#x}, lens_clear {L["lens_clear"]:#x}, t2 {L["t2"]:#x}; code {len(code)} B; '
          f'wrote {out_mod} ({len(m["patches"])} patches) and mods/m9-plus/{LENS_OUT}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
