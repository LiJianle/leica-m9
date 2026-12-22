#!/usr/bin/env python3
"""Step 94: MENU 收纳成三组（拍摄 / 滤镜 / 系统），原 34 行一条不丢。

MENU 第一层只剩三行：拍摄（11 行）/ 滤镜（6 行）/ 系统（17 行）。SET（或 →）进组，
MENU 返回第一层，选中停在刚进的那一组。组里的行就是原来那 34 行的字节原样重排
（id、选项表、值格式都不动），胶片模拟 / 画质设置两个子页照旧从组里进、退回组里。

做法（和我本地 RC8 那版一样，那版已刷机用过；上游只换了组表的位置，见下）：
- 三张组表接在原 MENU 行表的位置上（0x2aec8 起，11+1 / 6+1 / 17+1 行，含结束行），
  组名和返回时的选中位置存在行表尾巴的 32 字节里（0x2b368）。
- 第一层的三行表放在 0x3f4bc（body_ctor_dup，第二份 body 构造器，deadcode.py 名单里，
  162 字节；本地版把这张表放在旧胶片子页表的位置，上游那张表还在用，所以换这里）。
  fm_tabs[0]（0x42338）改指这张表；进组时改指组表，返回时改回来。
- 按键钩子在 fp_key（第 45 步）判断 SET 的地方 0xd20f0：只在 fm_mode == 0 时管
  进组 / 返回，其余（子页里、组里按 SET）原样走老路。返回走 fp_key 自己的尾巴
  0xd2132（恢复选中 / 滚动 + 重建菜单），进组走 0xd211e。
- 两处按物理行扫描的地方跟着改：0x42628 那个找文件夹管理 / 格式化行的扫描，
  行数 31 改 36（格式化行重排后在物理第 31 行）；0x42f20 的可见性扫描原来只扫
  主表和 SET 表，加扫滤镜 / 系统两张组表（拍摄组就是主表的位置，不用加）。
- 子页行的小三角原来固定在行高 +12 处，第一层三行被原厂排版拉得很高，
  改成按行高中点算（0xa55d6，34 像素的子页行算出来还是 +12，不变）。
- 新代码两段放没人调用的原厂函数里：0x6a430 fb_set_contrast + fb_get_display_state
  （132 字节）、0xa84fc fs_set_mem_access_callback + fs_clean（84 字节），
  都在 deadcode.py 名单里，无调用、无指针指向。

    python3 tools/menugroup94.py mods/m9-plus/mod-menu93.json mods/m9-plus/mod-menu94.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import ROOT, built_image, put

BASE = 0x20000
STEP_NAME = '第 94 步：MENU 收纳成拍摄 / 滤镜 / 系统三组（原 34 行全保留，SET 进组、MENU 返回）'

TABLE = 0x2aec8          # MENU 行表（第 45 步）；三张组表就接在这里
ROW = 32
NROWS = 34
# 原行号 -> 组内顺序。拍摄 / 滤镜 / 系统
GROUPS = [[0, 2, 3, 4, 11, 9, 10, 17, 18, 20, 31],
          [30, 5, 6, 7, 8, 19],
          [1, 15, 13, 12, 32, 16, 25, 26, 23, 24, 27, 14, 28, 33, 22, 21, 29]]
NAMES = [('Shooting', '拍摄', '拍攝'), ('Filters', '滤镜', '濾鏡'), ('System', '系统', '系統')]
TABS = [TABLE, TABLE + 12 * ROW, TABLE + 19 * ROW]     # 拍摄 / 滤镜 / 系统组表
MEM = TABLE + 37 * ROW   # 组名（24 字节）+ 返回选中 / 滚动（+24 / +28）
ROOT_TAB = 0x3f4bc       # 第一层三行表：body_ctor_dup（deadcode 0x3f4ba-0x3f55c）
CODE, CODE_CAP = 0x6a430, 132
EXTRA, EXTRA_CAP = 0xa84fc, 84
FM_TABS = 0x42338        # 第 45 步 fm_tabs[0..2]：主表 / 胶片子页 / 画质子页
OPTS, FMT = 0xd5110, 0x60e0a    # 和胶片模拟 / 画质设置行一样的选项表与空值格式
END_ROW = struct.pack('<8I', 0, 0, 1, 0, 0, 0, 0, 0)


def key_code():
    """fp_key 里 SET 判断前的钩子。进来时 P1 = fm_mode 地址，P5 = MENU 列表，
    R5 = 按键，R6 = uiroot。只管 fm_mode == 0 的进组 / 返回。"""
    a = Asm(CODE)
    a.ld32('R0', 'P1'); a.cmp('R0', '==', 0); a.if_cc('old', neg=True)   # 子页里：老路
    a.li('P0', FM_TABS); a.ld32('R0', 'P0'); a.li('R1', ROOT_TAB); a.cmp('R0', '==', 'R1'); a.if_cc('root')
    # 在组里：SET 老路（选行），MENU 返回第一层
    a.li('R0', 57); a.add7('R0', 58); a.cmp('R5', '==', 'R0'); a.if_cc('old')   # R0 = 115 = 's'
    a.st32('P0', 0, 'R1'); a.li('P1', MEM + 20); a.jump_l(0xd2132)       # fp_key 返回尾巴
    a.label('root')
    a.li('R0', 57); a.add7('R0', 58); a.cmp('R5', '==', 'R0'); a.if_cc('old', neg=True)
    a.ld32('R2', 'P5', 0x232c); a.cmp('R2', '<u', 3); a.if_cc('old', neg=True)  # 选中行
    a.li('P1', MEM + 20); a.st32('P1', 4, 'R2')                          # 返回时停在这组
    for i, tab in enumerate(TABS):
        a.li('R0', tab)
        if i < 2:
            a.cmp('R2', '==', i); a.if_cc('go')
    a.label('go'); a.st32('P0', 0, 'R0'); a.jump_l(0xd211e)              # fp_key 进页尾巴
    a.label('old'); a.li('R0', 57); a.add7('R0', 58); a.jump_l(0xd20f8)   # R0 = 115
    return a


def extra_code():
    """可见性扫描多扫两张组表（0x42f50 钩子）+ 小三角按行高中点（0xa55d6 钩子）。"""
    a = Asm(EXTRA)
    for off, tab in ((-16, TABS[1]), (-12, TABS[2])):
        a.li('R0', tab); a.st32('FP', off, 'R0')
    a.mov('P1', 'FP'); a.add7('P1', -16); a.jump_l(0x42f54)
    a.label('arrow')
    a.ld32('R6', 'P5', 0x18); a.ld32('R7', 'P5', 0x20); a.add('R6', 'R6', 'R7')
    a.asr('R6', 1); a.add7('R6', -5); a.jump_l(0xa55da)
    return a


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda a, n: img[a - BASE:a - BASE + n]
    word = lambda a: struct.unpack_from('<I', img, a - BASE)[0]

    assert sorted(sum(GROUPS, [])) == list(range(NROWS))
    assert word(FM_TABS) == TABLE and word(FM_TABS + 4) == 0x5af8c and word(FM_TABS + 8) == 0x42344
    rows = [at(TABLE + ROW * i, ROW) for i in range(NROWS)]
    assert at(TABLE + ROW * NROWS, 4 * ROW) == END_ROW * 4
    # 格式化行（0x1021）重排后的物理位置，扫描行数要够得到它
    phys = [i for g in GROUPS for i in g + [-1]]
    assert struct.unpack_from('<I', rows[28], 4)[0] == 0x1021 and phys.index(28) == 31
    assert struct.unpack_from('<I', rows[14], 4)[0] == 0x1026 and phys.index(14) == 30

    # 三张组表 + 组名，盖在原行表上（原表 34 行 + 4 结束行 = 38 行，这里用 37 行 + 32 字节）
    tables = b''.join(b''.join(rows[i] for i in g) + END_ROW for g in GROUPS)
    names = b''.join(n[0].encode() + b'\0' for n in NAMES)
    assert len(tables) == 37 * ROW and len(names) == 24
    put(m, TABLE, at(TABLE, len(tables) + ROW), tables + names.ljust(ROW, b'\0'),
        '第 94 步：MENU 三组行表（拍摄 11 / 滤镜 6 / 系统 17，原行字节重排）+ 组名')
    # 第一层三行
    root = b''.join(struct.pack('<8I', MEM + sum(len(n[0]) + 1 for n in NAMES[:j]),
                                 0x10fe + j, 0, 7, 0, OPTS, 0, FMT) for j in range(3)) + END_ROW
    assert at(ROOT_TAB, len(root)) == stock[ROOT_TAB - BASE:ROOT_TAB - BASE + len(root)]
    m['patches'].append({'file': 'BF547', 'addr': hex(ROOT_TAB),
                         'orig': stock[ROOT_TAB - BASE:ROOT_TAB - BASE + len(root)].hex(),
                         'new': root.hex(), 'note': '第 94 步：MENU 第一层三行表（拍摄 / 滤镜 / 系统，body_ctor_dup 死代码区）'})
    put(m, FM_TABS, struct.pack('<I', TABLE), struct.pack('<I', ROOT_TAB),
        '第 94 步：fm_tabs[0] 先指第一层三行表')

    # 新代码两段（死代码区，原厂字节未被前面的步动过）
    for asm, cap, note in ((key_code(), CODE_CAP, 'MENU 进组 / 返回（fp_key 钩子）'),
                           (extra_code(), EXTRA_CAP, '可见性扫描加两张组表 + 小三角居中')):
        code = asm.assemble(); asm.verify()
        assert len(code) <= cap, (hex(asm.org), len(code), cap)
        assert at(asm.org, len(code)) == stock[asm.org - BASE:asm.org - BASE + len(code)]
        m['patches'].append({'file': 'BF547', 'addr': hex(asm.org),
                             'orig': stock[asm.org - BASE:asm.org - BASE + len(code)].hex(),
                             'new': code.hex(), 'note': f'第 94 步：{note}（{len(code)} 字节）'})
        print(f'{asm.org:#x} {len(code)}/{cap} bytes')

    def site(addr, old, emit, note):
        a = Asm(addr); emit(a); new = a.assemble(); a.verify()
        assert len(new) == len(old) and at(addr, len(old)) == old, hex(addr)
        try:
            put(m, addr, old, new, '第 94 步：' + note)
        except SystemExit:
            assert old == stock[addr - BASE:addr - BASE + len(old)], hex(addr)
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(),
                                 'new': new.hex(), 'note': '第 94 步：' + note})

    li115 = Asm(0xd20f0); li115.li('R0', 115)
    site(0xd20f0, li115.assemble(), lambda a: (a.jump_l(CODE), a.nop(), a.nop()),
         'fp_key 的 SET 判断先经过进组 / 返回钩子')
    site(0x4264a, bytes.fromhex('f968'), lambda a: a.li7('P1', 36),
         '文件夹 / 格式化行扫描 31 行改 36 行（重排后格式化在物理第 31 行）')
    site(0x42f50, bytes.fromhex('4f32c16f'), lambda a: a.jump_l(EXTRA),
         '可见性扫描从滤镜组表开始扫（多扫滤镜 / 系统两张）')
    arrow = extra_code(); arrow.assemble()
    site(0xa55d6, bytes.fromhex('aea16664'), lambda a: a.jump_l(arrow.labels['arrow']),
         '子页小三角按行高中点画')

    for code, col in (('zh_s', 1), ('zh', 2)):
        for n in NAMES:
            assert n[0] not in m['text_add'][code], n[0]
            m['text_add'][code][n[0]] = n[col]
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod} patches={len(m["patches"])}')


if __name__ == '__main__':
    assert len(sys.argv) == 3
    build(sys.argv[1], sys.argv[2])
