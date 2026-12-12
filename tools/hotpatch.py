#!/usr/bin/env python3
"""Step 7: MENU switch 「每张修复热点」 on top of the menu restyle (tools/menupatch.py step 6).

What it does (docs/hot-pixel.md): the BF561 already has a hot-pixel search ("Blinker",
LMBlinkerSuche000 + PunktDefektKorrektur000) that replaces a pixel by the mean of its same-colour
neighbours when it is far brighter (or darker) than all 8 of them. Stock firmware runs it only when a
dark frame was taken (settings byte 8 != 0xff, long exposures). With the switch on it runs for every
photo, with the stock thresholds. Switch off = exactly stock.

How:
- BF547: the 37-byte settings block for the BF561 has byte 0xd ("noise"), which stock always sets to 2
  and the BF561 never reads. acqrec_fill_proc_settings sets it at 0x370c2 (R0 = 2; R1 = 0); that pair is
  replaced by CALL hot_hook, which gives R0 = 2 (switch off) or 4 (switch on) and R1 = 0.
- BF561 (bf0 and bf1, core A and core B copies, 8 sites): SetStructParameter computes the Blinker enable
  word L2+0x1dc as  dark frame ? 1 : (byte 0xd - 3)  -> stock byte 2 gives -1 (off) exactly as before;
  Set (DNG branch) takes the SetStructParameter value instead of a fixed -1 when there is no dark frame.
- MENU: the item 0x10f2 is added at the bottom (relocated copy of the m9-plus main menu table), with
  value hooks chained in front of the m9-plus get/dispatch hooks. RAM only, off at every power-up.

    python3 tools/hotpatch.py work/unpacked/BF547 --mod mods/m9-plus/mod.json --out mods/m9-plus/mod-menu7.json
"""
import argparse
import json
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm, OBJDUMP
import infopatch
import menupatch
from infopatch import BASE, GAP_END, ORG, GET_VALUE, DISPATCH, MENU_REFS, MENU_TABLE, ID_AWB, ID_TONE

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ID_HOT = 0x10f2
HOT_DEFAULT = 0                     # power-up state: off (= stock)
HOT_SITE = 0x370c2                  # acqrec_fill_proc_settings: R0 = 0x2 (X); R1 = 0x0 (X)
MENU_LABEL_HOT = '每张修复热点'
STEP_NAME = '每张修复热点开关 + SET 弹窗方案 C'
# stock loops over the main menu table that hold its address: (P.H site, P.L site, register, offset, what)
TABLE_LOOPS = [(0x4263e, 0x42642, 'P2', 8, '按卡状态启用 / 灰掉「文件夹管理」「格式化 SD 卡」'),
               (0x42acc, 0x42ad4, 'P5', 8, 'mainmenu_update_items：按模式显示 / 隐藏成对的行（包围曝光、色彩饱和度）'),
               (0x42bdc, 0x42be0, 'P5', 4, '主菜单行状态的第三个循环')]

# ---- BF561: (name, stock bytes, new bytes, objdump text of the new bytes) ------------------------------
SSP_OLD = bytes.fromhex('89e4080027e1ff00390809600b06c1b309600a0701e67700')
SSP_NEW = bytes.fromhex('89e50800390c8fe50d00ef67096039 0607e677000b06c1b3'.replace(' ', ''))
SSP_TXT = ['R1 = B[P1 + 0x8] (X);', 'CC = R1 == -0x1;', 'R7 = B[P1 + 0xd] (X);', 'R7 += -0x3;',
           'R1 = 0x1 (X);', 'IF !CC R7 = R1;', '[P0 + 0x1dc] = R7;', 'IF !CC R1 = R3;', '[P0 + 0x3c] = R1;']
SET_OLD = bytes.fromhex('e8a3000c0318100c031000600220f863')
SET_NEW = bytes.fromhex('29e47700e8a3080c0060010700000000')
SET_TXT = ['R1 = [P5 + 0x1dc];', 'R0 = [P5 + 0x3c];', 'CC = R0 == 0x1;', 'R0 = 0x0 (X);', 'IF CC R0 = R1;',
           'NOP;', 'NOP;']
BF561_SITES = [('SetStructParameter', SSP_OLD, SSP_NEW, SSP_TXT,
                '热点搜索开关字 L2+0x1dc：有暗帧 = 1；没有暗帧 = 设置字节 0xd − 3（原厂恒为 2 → −1 关闭，开关打开时 BF547 送 4 → 1 开启）'),
               ('Set', SET_OLD, SET_NEW, SET_TXT,
                'DNG 分支：没有暗帧时不再固定写 −1，改用 SetStructParameter 算出的值（原厂设置下仍是 −1）')]


def objdump_lines(code, org):
    with tempfile.NamedTemporaryFile(suffix='.bin', delete=False) as f:
        f.write(code)
    try:
        out = subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'bfin', f'--adjust-vma={org:#x}', '-z', f.name],
                             capture_output=True, text=True, check=True).stdout
    finally:
        os.unlink(f.name)
    rows = [l.split(':\t', 1)[1].split('\t') for l in out.splitlines() if ':\t' in l]
    return [r[1].split('/*')[0].strip() for r in rows if len(r) > 1 and r[1].strip()]


def bf561_patches(fw_dir):
    """the 8 BF561 sites: each pattern must occur exactly twice (core A and core B copy) in bf0 and bf1"""
    out = []
    for name, old, new, txt, note in BF561_SITES:
        assert len(old) == len(new)
        got = objdump_lines(new, 0)
        assert got == txt, (name, got)
        for core in ('bf0', 'bf1'):
            d = open(os.path.join(fw_dir, 'BF561', core), 'rb').read()
            hits = [i for i in range(len(d) - len(old)) if d[i:i + len(old)] == old]
            assert len(hits) == 2, (name, core, hits)
            for i, which in zip(hits, ('核 A', '核 B')):
                out.append({"file": f"BF561/{core}", "offset": hex(i), "orig": old.hex(), "new": new.hex(),
                            "note": f"{name}（{core} {which}）：{note}"})
    return out


def build(org, L0, menu_tab, extra=None, L6=None):
    """extra: an optional later step (e.g. tools/wbshift.py) with items(a) -> list of 32-byte menu entries
    inserted after ours, and emit(a, L0, L6) appending its code; None = exactly the step-7 bytes"""
    a = Asm(org)
    # menu_item_get_value entry (0x42530) jumps here first; other ids go on to the m9-plus hook
    a.label('get7')                          # R0 obj, R1 id, R2 -> u32 out
    a.li('R3', ID_HOT); a.cmp('R1', '==', 'R3'); a.if_cc('g7_hot')
    a.jump_l(L0['get_hook'])
    a.label('g7_hot')
    a.la('P0', 'hot_on'); a.ld32('R3', 'P0', 0); a.mov('P0', 'R2'); a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()

    # main_msg_dispatch entry (0x42854) jumps here first
    a.label('disp7')                         # R0 obj, R1 id, R2 value
    a.li('R3', ID_HOT); a.cmp('R1', '==', 'R3'); a.if_cc('d7_hot')
    a.jump_l(L0['disp_hook'])
    a.label('d7_hot')
    a.la('P0', 'hot_on')
    a.cmp('R2', '==', 0); a.li('R3', 0); a.if_cc('d7_store')
    a.li('R3', 1)
    a.label('d7_store')
    a.st32('P0', 0, 'R3')
    a.li('R0', 0); a.rts()

    # settings byte 0xd for the BF561: replaces "R0 = 0x2 (X); R1 = 0x0 (X)" at 0x370c2 (the function has
    # done LINK, so CALL is safe). R0 = 2 + 2 * switch (2 stock, 4 every photo), R1 = 0. CC untouched.
    a.label('hot_hook')
    a.push(None, 5)
    a.la('P5', 'hot_on'); a.ld32('R0', 'P5', 0)
    a.pop(None, 5)
    a.shl('R0', 1); a.add7('R0', 2)
    a.li('R1', 0)
    a.rts()

    a.align(4)
    a.label('hot_on'); a.data(struct.pack('<I', HOT_DEFAULT))
    # main MENU table: the m9-plus table (30 stock entries + 2 switches) + the new item + stock terminator
    a.label('menu7')
    a.data(menu_tab[:32 * 32])
    a.data(lambda: struct.pack('<8I', a.labels['s_m_hot'], ID_HOT, 0, 6, 0, L0['opts_onoff'], 0, 0), 32)
    for entry in (extra.items(a) if extra else ()):
        a.data(entry, 32)
    a.data(menu_tab[32 * 32:33 * 32])
    a.label('s_m_hot'); a.data(MENU_LABEL_HOT.encode() + b'\0')
    a.align(4)
    if extra:
        extra.emit(a, L0, L6)
        a.align(4)
    return a


def patches(img, fw_dir, extra=None):
    menupatch.SET_POPUP_C = True          # step 7: SET popups in the MENU look (方案 C)
    a6, org6, out, n6, nbase = menupatch.patches(img, 6)
    a0 = infopatch.build(img)
    code0 = a0.assemble()
    L0 = a0.labels
    off = L0['menu_main'] - ORG
    menu_tab = code0[off:off + 33 * 32]
    ids = [struct.unpack_from('<I', menu_tab, 32 * i + 4)[0] for i in range(33)]
    assert ids[30:32] == [ID_AWB, ID_TONE] and menu_tab[32 * 32:] == img[MENU_TABLE - BASE + 30 * 32:MENU_TABLE - BASE + 31 * 32]
    assert ID_HOT not in ids

    org = org6 + len(a6.assemble())
    org += (-org) % 4
    a = build(org, L0, menu_tab, extra, a6.labels)
    code = a.assemble(); n = a.verify()
    end = org + len(code)
    assert end <= GAP_END, f'code too large: ends {end:#x}'
    assert img[org - BASE:end - BASE] == bytes(len(code)), 'target range is not all zero'
    L = a.labels

    def repoint(addr, new_asm, note):
        hit = [p for p in out[:nbase] if p['addr'] == hex(addr)]
        assert len(hit) == 1, hex(addr)
        c = Asm(addr); new_asm(c); nb = c.assemble(); c.verify()
        assert len(nb) == len(bytes.fromhex(hit[0]['orig']))
        hit[0]['new'] = nb.hex(); hit[0]['note'] = note

    get_first, disp_first = (extra.chain(L) if extra else (L['get7'], L['disp7']))
    repoint(GET_VALUE, lambda c: c.jump_l(get_first), 'menu_item_get_value 入口 → 新开关取值（热点 → m9-plus 开关 → 原厂，依次接力）')
    repoint(DISPATCH, lambda c: (c.jump_l(disp_first), c.nop()), 'main_msg_dispatch 入口 → 新开关写入（热点 → m9-plus 开关 → 原厂，依次接力）')
    for addr, reg, half in MENU_REFS:
        nval = L['menu7'] >> 16 if half == 'hi' else L['menu7'] & 0xffff
        repoint(addr, lambda c, reg=reg, half=half, nval=nval: getattr(c, half)(reg, nval),
                f"主菜单表地址 0x1029b4 → {L['menu7']:#x}（原表 + 三个新项）")
    # The stock firmware has three more loops over the main menu table that the m9-plus relocation
    # missed (bug since v2): they write each row's state word (+8) into the OLD table, so the new table
    # never got it -> both "Bracketing setup" rows (and both "Color saturation" rows) were shown, and
    # "Format SD card" / "Folder managem." were never enabled. All three walk 31 rows from the base
    # they load, so pointing them at the relocated table is enough (our rows sit after the 30 stock ones).
    for hi_at, lo_at, reg, field, what in TABLE_LOOPS:
        for at, half, stock, new in ((hi_at, 'hi', (MENU_TABLE + field) >> 16, (L['menu7'] + field) >> 16),
                                     (lo_at, 'lo', (MENU_TABLE + field) & 0xffff, (L['menu7'] + field) & 0xffff)):
            out.append(infopatch.site_patch(img, at, lambda c, h=half, r=reg, v=stock: getattr(c, h)(r, v),
                                            lambda c, h=half, r=reg, v=new: getattr(c, h)(r, v),
                                            f"{what}：主菜单表 +{field} 的地址 → 新表（修复 v2 起漏改的地方）"))
    out.append({"file": "BF547", "addr": hex(org), "orig": bytes(len(code)).hex(), "new": code.hex(),
                "note": f"新代码：{STEP_NAME}（{len(code)} 字节，接在菜单代码后面）"})
    out.append(infopatch.site_patch(img, HOT_SITE, lambda c: (c.li('R0', 2), c.li('R1', 0)),
                                    lambda c: c.call(L['hot_hook']),
                                    '拍照参数字节 0xd（原厂恒为 2，BF561 不读）：开关打开时送 4'))
    out += bf561_patches(fw_dir)
    if extra:
        out = extra.finish(img, L, out)
    return a, org, out, n6 + n


def check_glyphs(fw_dir):
    from m9fw import font_has
    fonts = [open(os.path.join(fw_dir, 'GUI', f), 'rb').read() for f in ('FONT1', 'FONT2')]
    missing = [ch for ch in MENU_LABEL_HOT if not all(font_has(f, ord(ch)) for f in fonts)]
    assert not missing, f'no glyph for {missing}'


if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('bf547')
    ap.add_argument('--mod', help='m9-plus mod.json to extend')
    ap.add_argument('--out', help='write the extended mod json here')
    args = ap.parse_args()
    fw_dir = os.path.dirname(os.path.abspath(args.bf547))
    img = open(args.bf547, 'rb').read()
    check_glyphs(fw_dir)
    a, org, out, n = patches(img, fw_dir)
    print(f'{n} BF547 instructions verified with objdump; hot code {org:#x}..{org + len(a.code):#x} '
          f'({len(a.code)} bytes), {GAP_END - org - len(a.code)} bytes of the gap left')
    for k in ('get7', 'disp7', 'hot_hook', 'hot_on', 'menu7'):
        print(f'  {k:9s} {a.labels[k]:#x}')
    print(f'  BF561 sites: {sum(1 for p in out if p["file"].startswith("BF561"))}')
    if args.mod:
        mod = json.load(open(args.mod))
        assert [(p['addr'], p['new']) for p in mod['patches']] == [(p['addr'], p['new']) for p in infopatch.patches(img)[1]], \
            'mod.json patches differ from what infopatch builds now'
        mod['name'] = mod['name'] + '；' + menupatch.STEP_NAME[6] + '；' + STEP_NAME
        mod['patches'] = out
        json.dump(mod, open(args.out, 'w'), ensure_ascii=False, indent=1)
        print('wrote', args.out)
