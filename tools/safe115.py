#!/usr/bin/env python3
"""Step 115 (project audit of 2026-12-23, the owner: 「修好」): four faults around the files \\PIXMAP.BIN and \\CMODE.BIN.

1. A card without a defect table switched 坏点屏蔽 off, for good: po_labels (step 24) cleared the switch, and that was stored. Now
   - the table belongs to the camera: when the card has no \\PIXMAP.BIN (another card, or just formatted) and a table is in
     memory, the camera goes on using it and writes it to this card, as step 111 does with the C profile (sv_keep);
   - the switch is never touched. Without any table (switched on with such a card) the row shows 关闭 as before (sv_get), the image
     chips skip an empty list by themselves (pix_wrap), and the setting is there again as soon as there is a table.
2. Switch to C while 速写 is the active profile: cs_apply does nothing then (step 89), but the position counted as handled, so leaving
   速写 did not bring the C profile. Now it is forgotten (sv_again): the next look at the switch (every 0.5 s while lit, or the
   half press) tries again.
3. 存为 C 档 when the card cannot be written: the profile in memory was replaced and then thrown away, the file was cut to
   nothing by fopen("wb"). Now the old profile is put back in memory and on the card; the notice still says 保存失败 (it looks at
   sv_ok, no longer at the buffer). A card that has no \\CMODE.BIN and takes none (write protected) no longer clears the
   profile in memory.
4. 检测坏点 when the card cannot be written: the same with the old table (sv_tab).

Both files are written by sv_file: a file that was not written completely is removed, so the next mount finds no file and
writes the one in memory (1. and step 111's ms_open).

    python3 tools/safe115.py mods/m9-plus/mod-menu114.json mods/m9-plus/mod-menu115.json        test: tools/safe115test.py
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cfix111 as c1
import cmode89 as c0
import pixdetect as PD
from bfasm import Asm
from freespace import free
from infocells import call_target
from pixopts import ROOT, built_image, put

BASE = 0x20000
MEMCPY, FS_REMOVE = c0.MEMCPY, PD.FS_REMOVE
PIX_ON, PO = 0x2c008, 0x50d30                             # step 13's switch, step 24's po_labels (156 bytes); checked in build()
STEP_NAME = '第 115 步：换卡或格式化后坏点表不丢、坏点屏蔽不会自己关；写卡失败时保留原来的坏点表和 C 档；速写退出后拨在 C 就切到 C 档'


def pieces(V):
    def sv_file(a, G):                                    # R0 path, R1 data, R2 bytes -> R0 1 written / 0 (no broken file stays)
        a.label('sv_file')
        a.push(6, 5); a.link(0x14); a.mov('R7', 'R0'); a.mov('P5', 'R1'); a.mov('R6', 'R2')
        a.li('R1', V['s_wb']); a.call(c0.FOPEN); a.cmp('R0', '==', 0); a.if_cc('f_r')
        a.st32('FP', -4, 'R0'); a.mov('R1', 'P5'); a.mov('R2', 'R6'); a.call(c0.FWRITE); a.st32('FP', -8, 'R0')
        a.ld32('R0', 'FP', -4); a.call(c0.FCLOSE)
        a.ld32('R1', 'FP', -8); a.li('R0', 1); a.cmp('R1', '==', 'R6'); a.if_cc('f_r')
        a.mov('R0', 'R7'); a.call(FS_REMOVE); a.li('R0', 0)
        a.label('f_r'); a.unlink(); a.pop(6, 5); a.rts()

    def sv_fill(a, G):                                    # P5 buffer, copied to R0 first: the active settings become the C profile, on (changes P3)
        a.label('sv_fill')
        a.link(0xc); a.mov('R1', 'P5'); a.li('R2', c0.FILE); a.call(MEMCPY); a.call(V['cs_lock'])
        a.li('P0', c0.SETPTR); a.ld32('P3', 'P0', 0)
        a.ld32('R0', 'P3', c0.ACTIVE); a.li('R1', c0.SLOT); a.mul('R0', 'R1'); a.mov('R1', 'P3'); a.add('R1', 'R1', 'R0')
        a.mov('R0', 'P5'); a.add7('R0', 12); a.li('R2', c0.SLOT); a.call(MEMCPY)
        a.call(V['cs_unlock'])
        a.call(c0.PF_PACK); a.st32('P5', 8, 'R0')
        a.li('R0', c0.MAGIC); a.st32('P5', 0, 'R0'); a.li('R0', 1); a.st32('P5', 4, 'R0')
        a.unlink(); a.rts()

    def sv_again(a, G):                                   # end of cs_apply when 速写 is active: not handled, look at the switch again
        a.label('sv_again')
        a.link(0xc); a.call(V['cs_unlock']); a.li('P0', V['cs_last']); a.li('R0', -1); a.st32('P0', 0, 'R0'); a.unlink(); a.rts()

    def sv_tw(a, G):                                      # R1 list (magic, n, points) -> \PIXMAP.BIN, R0 1 / 0
        a.label('sv_tw')
        a.link(0xc); a.mov('P0', 'R1'); a.ld32('R2', 'P0', 4); a.shl('R2', 2); a.add7('R2', 8); a.li('R0', V['s_pixmap']); a.call(G['sv_file']); a.unlink(); a.rts()

    def sv_tab(a, G):                                     # detection: P4 new list, P3 the one in use -> R0 1 / 0 (then the file is the old one)
        a.label('sv_tab')
        a.link(0xc); a.mov('R1', 'P4'); a.call(G['sv_tw']); a.cmp('R0', '==', 0); a.if_cc('t_r', neg=True)
        a.ld32('R1', 'P3', 4); a.cmp('R1', '==', 0); a.if_cc('t_r')
        a.mov('R1', 'P3'); a.call(G['sv_tw']); a.li('R0', 0)
        a.label('t_r'); a.unlink(); a.rts()

    def sv_keep(a, G):                                    # card mount: fopen(R0 path, R1 mode); no file, but P3 has a table: write it, still "no file"
        a.label('sv_keep')
        a.link(0xc); a.call(PD.FS_FOPEN); a.cmp('R0', '==', 0); a.if_cc('k_r', neg=True)
        a.ld32('R1', 'P3', 4); a.cmp('R1', '==', 0); a.if_cc('k_r')
        a.mov('R1', 'P3'); a.call(G['sv_tw']); a.li('R0', 0)
        a.label('k_r'); a.unlink(); a.rts()

    def sv_get(a, G):                                     # value of the row 坏点屏蔽: 0 without a table; R2 -> out
        a.label('sv_get')
        a.li('R3', 0); a.li('P1', V['ut_ptr']); a.ld32('P1', 'P1', 0); a.cmp('P1', '==', 0); a.if_cc('g_st')
        a.ld32('R0', 'P1', 4); a.cmp('R0', '==', 0); a.if_cc('g_st')
        a.li('P0', PIX_ON); a.ld32('R3', 'P0', 0)
        a.label('g_st'); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3'); a.li('R0', 0); a.rts()
    return dict(sv_file=sv_file, sv_fill=sv_fill, sv_again=sv_again, sv_tw=sv_tw, sv_tab=sv_tab, sv_keep=sv_keep, sv_get=sv_get)


def in_place(V):
    def cs_write(a, G):                                   # R0 buffer -> R0 1 / 0
        a.label('cs_write'); a.link(0xc); a.mov('R1', 'R0'); a.li('R0', V['s_path']); a.li('R2', c0.FILE); a.call(G['sv_file']); a.unlink(); a.rts()

    def cs_save(a, G):                                    # 存为 C 档; sv_ok = 1 when it is on the card
        a.label('cs_save')
        a.push(7, 3); a.link(0xc + c0.FILE); a.li('R7', 0)
        a.call(V['cs_getbuf']); a.mov('P5', 'R0'); a.cmp('P5', '==', 0); a.if_cc('s_r')
        a.li('R0', -c0.FILE); a.mov('R1', 'FP'); a.add('R0', 'R0', 'R1'); a.call(G['sv_fill'])                          # the old one is on the stack now
        a.mov('R0', 'P5'); a.call(V['cs_write']); a.mov('R7', 'R0'); a.cmp('R0', '==', 0); a.if_cc('s_ok', neg=True)
        a.li('R1', -c0.FILE); a.mov('R0', 'FP'); a.add('R1', 'R1', 'R0'); a.mov('R0', 'P5'); a.li('R2', c0.FILE); a.call(MEMCPY)
        a.ld32('R0', 'P5', 0); a.li('R1', c0.MAGIC); a.cmp('R0', '==', 'R1'); a.if_cc('s_ok', neg=True)
        a.mov('R0', 'P5'); a.call(V['cs_write'])
        a.label('s_ok'); a.li('P0', V['cs_last']); a.ld32('R0', 'P0', 0); a.call(V['cs_apply'])
        a.label('s_r'); a.li('P0', G['sv_ok']); a.st32('P0', 0, 'R7'); a.li('R0', 0); a.unlink(); a.pop(7, 3); a.rts()
        a.align(4); a.label('sv_ok'); a.data(bytes(4))
    return dict(cs_write=cs_write, cs_save=cs_save)


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read(); img = built_image(m)
    at = lambda b, x, k: bytes(b[x - BASE:x - BASE + k])
    asm = lambda lo, *f: (lambda a: ([g(a) for g in f], a.assemble(), a.verify())[1])(Asm(lo))
    N = lambda n: c1.note_addr(m, 89, n)
    d = N('data')[0]; a = Asm(d); c0.chunks({'s_save': 0})[0][1](a); data = a.assemble(); lab = {k: a.addr(k) for k in a.labels if not k.startswith('__')}
    assert at(img, lab['s_path'], 11) == b'\\CMODE.BIN\0' and at(img, lab['s_wb'], 3) == b'wb\0' and at(stock, d, len(data)) != data
    V = {k: lab[k] for k in ('cs_last', 's_path', 's_wb')}; V.update({k: N(k)[0] for k in ('cs_lock', 'cs_unlock', 'cs_getbuf', 'cs_write', 'cs_save', 'cs_apply')})
    asms, _ = PD.build_regions(stock); B, C = asms['B'].labels, asms['C'].labels
    V.update(s_pixmap=C['s_pixmap'], ut_ptr=C['ut_ptr']); assert at(img, V['s_pixmap'], 12) == b'\\PIXMAP.BIN\0'
    # sites in the pieces of the older steps: the old bytes are what those steps wrote
    lo = V['cs_apply']; end = lo + len(N('cs_apply')[1]['new']) // 2
    again = [x for x in range(lo, end, 2) if at(img, x, 4) == asm(x, lambda a: a.call(V['cs_unlock']))]; assert len(again) == 2; again = again[1]
    assert at(img, again + 4, 10) == asm(again + 4, lambda a: (a.li('R0', 0), a.unlink(), a.pop(6, 3), a.rts()))                # the last thing it does
    # ------------------------------------------------ new pieces
    P, I = pieces(V), in_place(V); room = sorted(free(base_mod, 8), key=lambda r: r[1] - r[0]); G = dict.fromkeys([*P, 'sv_ok'], 0x100000); size = {}
    for n, f in P.items():
        a = Asm(0x100000); f(a, G); size[n] = len(a.assemble())
    for n in sorted(P, key=lambda n: -size[n]):
        i = next((i for i, r in enumerate(room) if r[1] - (r[0] + -r[0] % 4) >= size[n]), None); assert i is not None, f'{n}: {size[n]} bytes, largest free {room[-1]}'
        lo, _ = room.pop(i); G[n] = lo + -lo % 4
    a = Asm(V['cs_save']); I['cs_save'](a, G); a.assemble(); G['sv_ok'] = a.addr('sv_ok')
    for n, f in P.items():
        a = Asm(G[n]); f(a, G); code = a.assemble(); a.verify(); lo = G[n]; assert len(code) == size[n] and at(stock, lo, size[n]) == at(img, lo, size[n])
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(stock, lo, size[n]).hex(), 'new': code.hex(), 'note': f'第 115 步：{n}（{size[n]} 字节，没人调用的原厂代码，tools/freespace.py）'})
    for n, f in I.items():                                # shorter than before: the rest of the old piece back to stock
        lo, p = N(n); a = Asm(lo); f(a, G); code = a.assemble(); a.verify(); old = len(p['new']) // 2
        assert len(code) <= old, f'{n}: {len(code)} > {old}'; assert '；' not in p['note'] and p['orig'] == at(stock, lo, old).hex()
        p.update(new=code.hex(), orig=at(stock, lo, len(code)).hex(), note=f'第 89 步：{n}（{len(code)} 字节，没人调用的原厂代码，tools/deadcode.py）；第 115 步重写')

    def site(lo, old, new, note):
        assert at(img, lo, len(old)) == old, f'{lo:#x}: {at(img, lo, len(old)).hex()} is not {old.hex()}'; rest = len(old) - len(new); assert rest >= 0 and rest % 2 == 0
        if rest >= 8: a = Asm(lo + len(new)); a.jump_s('e'); a.data(bytes(rest - 2)); a.label('e'); new += a.assemble()          # over the hole; NOP = 0000
        put(m, lo, old, new + bytes(len(old) - len(new)), '第 115 步：' + note)
    call = lambda lo, t: asm(lo, lambda a: a.call(t))
    site(again, call(again, V['cs_unlock']), call(again, G['sv_again']), '速写时没切换 → 忘掉开关位置，下次再看')
    # cs_mount: no file -> the profile in memory stays
    lo, p = N('cs_mount'); end = lo + len(p['new']) // 2
    f = [x for x in range(lo, end, 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == c1.note_addr(m, 111, 'ms_open')[0]]; assert len(f) == 1; b = f[0] + 6
    ev = [x for x in range(b, end, 2) if at(img, x, 8) == asm(x, lambda a: a.li('P0', V['cs_last']))]; assert len(ev) == 1
    old = at(img, b, 2); assert old[1] == 0x18 and at(img, b - 2, 2) == asm(b - 2, lambda a: a.cmp('R0', '==', 0))         # IF CC JUMP m_bad
    bad = b + 2 * old[0]; assert at(img, bad, 6) == asm(bad, lambda a: (a.li('R0', 0), a.st32('P5', 0, 'R0')))
    site(b, old, bytes([(ev[0] - b) // 2, 0x18]), '插卡：没有 C 档文件也写不进去，内存里的 C 档照用')
    # qn_sav2: the notice looks at sv_ok
    lo, p = c1.note_addr(m, 113, 'qn_sav2'); end = lo + len(p['new']) // 2
    chk = lambda x: asm(x, lambda a: (a.li('P0', c1.CS_BUF), a.ld32('P0', 'P0', 0), a.cmp('P0', '==', 0), a.if_cc('v'), a.ld32('R0', 'P0', 0), a.li('R1', c0.MAGIC), a.cmp('R0', '==', 'R1'), a.if_cc('v', neg=True), a.li('R7', c1.ID_OK), a.label('v')))
    n = len(chk(lo)); s = [x for x in range(lo, end - n, 2) if at(img, x, n) == chk(x)]; assert len(s) == 1; s = s[0]
    site(s, chk(s), asm(s, lambda a: (a.li('P0', G['sv_ok']), a.ld32('R0', 'P0', 0), a.cmp('R0', '==', 0), a.if_cc('v'), a.li('R7', c1.ID_OK), a.label('v'))), '提示按有没有真的写进卡（sv_ok）')
    # ------------------------------------------------ the defect table
    load = B['ut_load']; f = [x for x in range(load, load + 80, 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == PD.FS_FOPEN]; assert len(f) == 1; f = f[0]
    z = asm(0, lambda a: (a.li('R0', 0), a.st32('P3', 4, 'R0'))); zs = [x for x in range(load, f, 2) if at(img, x, len(z)) == z]; assert len(zs) == 1
    site(zs[0], z, b'', '插卡：先不清空内存里的坏点表')
    site(f, call(f, PD.FS_FOPEN), call(f, G['sv_keep']), '卡上没有坏点表、内存里有 → 接着用，并写到这张卡上（sv_keep）')
    det = B['ut_detect']; f = [x for x in range(det, B['ut_action'], 2) if img[x + 1 - BASE] == 0xe3 and call_target(img, x) == PD.FS_FOPEN]; assert len(f) == 1; f = f[0]
    s = f - 16; w = lambda a: (a.li('R0', C['s_pixmap']), a.li('R1', C['s_wb']), a.call(PD.FS_FOPEN), a.cmp('R0', '==', 0), a.if_far(B['ud_write']), a.mov('R4', 'R0'), a.mov('R1', 'P4'),
        a.mov('R2', 'R5'), a.shl('R2', 2), a.add7('R2', 8), a.call(PD.FS_WRITE), a.mov('R3', 'R5'), a.shl('R3', 2), a.add7('R3', 8), a.sub('R7', 'R0', 'R3'), a.mov('R0', 'R4'), a.call(PD.FS_FCLOSE),
        a.cmp('R7', '==', 0), a.if_far(B['ud_write'], neg=True), a.label('ok'))
    old = asm(s, w); site(s, old, asm(s, lambda a: (a.call(G['sv_tab']), a.cmp('R0', '==', 0), a.if_far(B['ud_write']))), '检测坏点：写不进卡就把旧表写回去（sv_tab）')
    z = lambda x: asm(x, lambda a: (a.li('P1', PIX_ON), a.st32('P1', 0, 'R1'))); zs = [x for x in range(PO, PO + 156, 2) if at(img, x, 12) == z(x)]; assert len(zs) == 1
    site(zs[0], z(zs[0]), b'', '没有坏点表时不再关掉坏点屏蔽开关')
    g = lambda x: asm(x, lambda a: (a.li('P0', PIX_ON), a.ld32('R3', 'P0', 0), a.mov('P0', 'R2'), a.st32('P0', 0, 'R3'), a.li('R0', 0), a.rts()))
    gs = [x for x in range(0x2ae5c, 0x2c0a0, 2) if at(img, x, 22) == g(x)]; assert len(gs) == 1, gs
    site(gs[0], g(gs[0]), asm(gs[0], lambda a: a.jump_l(G['sv_get'])), '坏点屏蔽取值：没有坏点表时显示关闭（sv_get）')
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(', '.join(f'{n}@{G[n]:#x}/{size[n]}' for n in P), f'sv_ok {G["sv_ok"]:#x}')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
