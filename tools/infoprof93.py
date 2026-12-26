#!/usr/bin/env python3
"""Step 93: 个人设定 as an INFO card item (the owner, 2026-12-20: 「用户配置切换也加入到 info 页」).

The stock SET row 「设定用户个人设定」 is option id 0x400b, option table 0x10293c (20-byte entries, as every INFO
item uses): 速写个人设定 (value 1), then the four user profiles (values 2..5) whose labels point at the live
profile names (0x102910 + 11 * k, what the owner typed in 「保存用户个人设定」). The active slot is the value;
0 = changed since the last save (the SET row shows "-", the card shows "---").

- item row 13 (step 69's 高 ISO 降噪, no longer read since step 83) becomes {title key "Profile", 0x400b,
  pf_opts, kind 0}; pf_opts is our copy of the stock table (in free space): the same values 1..5 and the same
  live name pointers for Profile 1..4, but 速写个人设定 gets the short key "Snapshot" (速写 / 速寫) because the stock
  name is wider than a card. The stock table is not changed (the SET popup keeps its full name); step 69's three item-count tests 13 -> 14. A layout saved by builds 69-82 that named item 13
  now shows 个人设定 there (harmless);
- the title key "Profile" is written over step 69's "ISO NR" / "JPEG+" keys at 0x6120c (13 bytes, both unused);
  个人设定 / 個人設定;
- values change through ic_apply = uiroot vt+0x0c (id, value, 1), what the SET popup does: the stock dispatch
  (0x42a2a) selects the profile, step 32's pf_sel loads our switches for it, and the stock settings_apply_profile
  posts the change notices that repaint the other cards.
- ic_opt's first instruction (step 67's JUMP.L ro_opt) now goes to pf_opt first; for this item:
  - unsaved (value 0, "---"): the generic stepper (step 83's ro_opt) finds no entry; ↓ now gives Profile 1, ↑ nothing;
  - 速写 is shown but never entered or left from the card: in 速写 the card does not change (leave it with SET as
    always), and ↑ from Profile 1 stops. Tried in the emulator: entering 速写 through ic_apply closed the INFO page, and
    leaving it that way applied only part of the profile and left the camera on "-" (unsaved), while the SET popup
    switched cleanly; between Profile 1..4 the card switches exactly like the SET popup (row shows the profile,
    our per-profile switches such as 胶片风格 follow);
  - everything else goes on to ro_opt unchanged.

    python3 tools/infoprof93.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
TAB, ROW = 0xd2474, 13
KEY_AT, KEY_SPAN, KEY = 0x6120c, 13, 'Profile'
PROF_ID, PROF_OPTS = 0x400b, 0x10293c
LIMITS = ((0xcc9c6, 2, 0x0890), (0xcf73a, 3, 0x0998), (0xcf752, 2, 0x0993))   # step 69's item-count tests
N_OLD, N_NEW = 13, 14
NAMES = ('个人设定', '個人設定')
IC_OPT, IC_GETV = 0xcf778, 0xcf3fe
SNAP_KEY, SNAP = 'Snapshot', {'zh_s': '速写', 'zh': '速寫'}
STEP_NAME = '第 93 步：INFO 卡片加「个人设定」'


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = built_image(m)
    at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    # the SET row and its option table, as read above
    row = next(i + BASE for i in range(0x102000 - BASE, 0x103000 - BASE, 4)
               if struct.unpack_from('<2I', img, i)[1] == PROF_ID and struct.unpack_from('<6I', img, i)[5] == PROF_OPTS)
    assert row == 0x102e8c, hex(row)
    ents_stock = ents = [struct.unpack_from('<5I', img, PROF_OPTS - BASE + 20 * k) for k in range(5)]
    assert [e[1] for e in ents] == [1, 2, 3, 4, 5] and ents[1][0] == 0x102910 and ents[4][0] == 0x102931
    assert struct.unpack_from('<I', img, PROF_OPTS - BASE + 100)[0] == 0, 'table has more than 5 entries'

    old = at(TAB + 16 * ROW, 16)
    k, ident, opts, kind = struct.unpack('<4I', old)
    assert (k, ident, opts, kind) == (KEY_AT, 0x10f4, 0x27e04, 0), (hex(k), hex(ident))
    o = at(KEY_AT, KEY_SPAN); assert o == b'ISO NR\0JPEG+\0', o
    put(m, KEY_AT, o, KEY.encode().ljust(KEY_SPAN, b'\0'), STEP_NAME + '（卡片标题键）')
    for x, r, cmp in LIMITS:
        c = Asm(x); c.li(f'R{r}', N_OLD); d = Asm(x); d.li(f'R{r}', N_NEW); o = c.assemble()
        assert at(x, len(o)) == o and at(x + 2, 2) == cmp.to_bytes(2, 'little'), hex(x)
        put(m, x, o, d.assemble(), f'{STEP_NAME}：INFO 项目数 {N_OLD} → {N_NEW}')
    for code, name in zip(('zh_s', 'zh'), NAMES):
        t = m['text_add'][code]; assert KEY not in t and SNAP_KEY not in t; t[KEY] = name; t[SNAP_KEY] = SNAP[code]
    # pf_opt in free space, then ic_opt's jump -> pf_opt
    ro = call_target(img, IC_OPT); assert img[IC_OPT + 1 - BASE] == 0xe2 and ro == 0x44580, hex(ro)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()

    G = {'pf_opts': 0x100000}

    def pf_opt(a):
        # R0 item, R1 delta. Item 13 only: 速写 (1) is shown but never entered or left from the card
        # (the stock firmware enters / leaves Snapshot its own way); unsaved (0): down -> Profile 1, up -> nothing;
        # Profile 1 (2): up -> nothing. Everything else -> step 83's ro_opt.
        a.label('pf_opt')
        a.li('R2', ROW); a.cmp('R0', '==', 'R2'); a.if_cc('po_ro', neg=True)
        a.cmp('R1', '==', 0); a.if_cc('po_ro')
        a.link(0x14); a.st32('FP', -4, 'R0'); a.st32('FP', -8, 'R1')
        a.li('R0', PROF_ID); a.call(IC_GETV); a.ld32('R1', 'FP', -8)
        a.cmp('R0', '==', 1); a.if_cc('po_none')                          # in 速写: no change from the card
        a.cmp('R0', '==', 0); a.if_cc('po_n0', neg=True)
        a.cmp('R1', '<', 0); a.if_cc('po_none')                           # unsaved, up: nothing
        a.li('R0', G['pf_opts'] + 20); a.unlink(); a.rts()                 # unsaved, down: Profile 1
        a.label('po_n0')
        a.cmp('R0', '==', 2); a.if_cc('po_back', neg=True)
        a.cmp('R1', '<', 0); a.if_cc('po_none')                           # Profile 1, up: not into 速写
        a.label('po_back'); a.ld32('R0', 'FP', -4); a.ld32('R1', 'FP', -8); a.unlink()
        a.label('po_ro'); a.jump_l(ro)
        a.label('po_none'); a.li('R0', 0); a.unlink(); a.rts()
    def data(lo):
        key_at = lo + 20 * 6
        ents = [(key_at, 1, 0, 0x100, 0)] + [(e[0], e[1], e[2], e[3], e[4]) for e in ents_stock[1:]]
        return b''.join(struct.pack('<5I', *e) for e in ents) + bytes(20) + SNAP_KEY.encode() + b'\0' * 4
    regions = sorted(free(base_mod, 32), key=lambda r: r[1] - r[0])
    probe = Asm(0x100000); pf_opt(probe); n = len(probe.assemble())
    lo = next(r0 + (-r0) % 4 for r0, r1 in regions if r0 + (-r0) % 4 + n <= r1)
    a = Asm(lo); pf_opt(a); code = a.assemble(); a.verify(); assert len(code) == n
    dn = len(data(0))
    dlo = next(r0 + (-r0) % 4 for r0, r1 in regions if r0 + (-r0) % 4 + dn <= r1 and (r0 + (-r0) % 4 >= lo + n or r0 + (-r0) % 4 + dn <= lo))
    blob = data(dlo)
    for x, b, what in ((lo, code, 'pf_opt'), (dlo, blob, 'pf_opts 选项表 + "Snapshot"')):
        assert at(x, len(b)) == stock[x - BASE:x - BASE + len(b)]
        m['patches'].append({'file': 'BF547', 'addr': hex(x), 'orig': stock[x - BASE:x - BASE + len(b)].hex(), 'new': b.hex(),
                             'note': f'{STEP_NAME}：{what}（{len(b)} 字节，没人调用的原厂代码，tools/deadcode.py）'})
    if G['pf_opts'] != dlo:                        # pf_opt returns the table: assemble it again with the real address
        G['pf_opts'] = dlo; a = Asm(lo); pf_opt(a); code2 = a.assemble(); a.verify(); assert len(code2) == n
        p = next(p for p in m['patches'] if p.get('addr') == hex(lo) and p.get('file') == 'BF547'); p['new'] = code2.hex()
    put(m, TAB + 16 * ROW, old, struct.pack('<4I', KEY_AT, PROF_ID, dlo, 0), STEP_NAME + '（第 13 项）')
    c = Asm(IC_OPT); c.jump_l(lo); nb = c.assemble(); c.verify()
    put(m, IC_OPT, at(IC_OPT, 4), nb, STEP_NAME + '：ic_opt 先经过 pf_opt（未保存时 ↓ 到第一项）')
    print('pf_opt', hex(lo), n, 'bytes; pf_opts', hex(dlo), dn, 'bytes')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod)


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
