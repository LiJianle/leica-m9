#!/usr/bin/env python3
"""Step 94 check: MENU 三组的结构（静态）和进组 / 返回钩子（模拟器里跑真代码）。

- 静态：三组 11 / 6 / 17 行，原 34 行字节原样、一条不丢，每组有结束行；
  第一层三行（拍摄 / 滤镜 / 系统）、fm_tabs[0]、中文名、扫描行数 36。
- 模拟器：钩子代码 0x6a430 在假的 MENU 列表上跑，进组 / 返回 / 子页里 / 组里按 SET
  各走哪条尾巴、fm_tabs[0] 和返回选中位置对不对；可见性扫描的两个组表指针；
  小三角中点。fp_key 的三条尾巴在测试镜像里换成记录结果的桩。

    python3 tools/menugrouptest.py [mods/m9-plus/mod-menu94.json]
"""
import json
import os
import struct
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from awbtest import SIM, OBJCOPY, FIS, PROM
from bfasm import Asm
from pixopts import ROOT, built_image
import menugroup94 as mg

BASE = 0x20000
HARN, CASE, OUT, LIST, STACK = 0x30000, 0x400000, 0x410000, 0x420000, 0x4fe000
FM_MODE = 0xc0a78
TAILS = {0xd20f8: 1, 0xd211e: 2, 0xd2132: 3, 0x42f54: 4, 0xa55da: 5}   # 老路 / 进组 / 返回 / 可见性 / 三角


def static(m, img, base_img):
    at = lambda a, n, im=img: im[a - BASE:a - BASE + n]
    word = lambda a: struct.unpack_from('<I', img, a - BASE)[0]
    assert sorted(sum(mg.GROUPS, [])) == list(range(34))
    for g, tab in zip(mg.GROUPS, mg.TABS):
        for j, i in enumerate(g):
            assert at(tab + 32 * j, 32) == at(mg.TABLE + 32 * i, 32, base_img), (tab, j, i)
        assert at(tab + 32 * len(g), 32) == mg.END_ROW
    assert [len(g) for g in mg.GROUPS] == [11, 6, 17]
    for j, (en, zh_s, zh) in enumerate(mg.NAMES):
        row = struct.unpack_from('<8I', img, mg.ROOT_TAB + 32 * j - BASE)
        assert img[row[0] - BASE:img.find(b'\0', row[0] - BASE)] == en.encode()
        assert row[1] == 0x10fe + j and row[5] == mg.OPTS and row[7] == mg.FMT
        assert m['text_add']['zh_s'][en] == zh_s and m['text_add']['zh'][en] == zh
    assert at(mg.ROOT_TAB + 96, 32) == mg.END_ROW
    assert word(mg.FM_TABS) == mg.ROOT_TAB
    assert word(mg.FM_TABS + 4) == 0x5af8c and word(mg.FM_TABS + 8) == 0x42344   # 两个子页不动
    a = Asm(0x4264a); a.li7('P1', 36)
    assert at(0x4264a, 2) == a.assemble()                                        # 扫描 36 行
    print('static: 11/6/17 rows, all 34 original rows byte-identical, root table, texts OK')


def run_case(img, setup, jump):
    """setup: 往测试镜像里写的数据 [(addr, bytes)]；jump: 钩子入口。返回 OUT 处的字。"""
    im = bytearray(0x500000 - BASE)
    im[:len(img)] = img
    for addr, marker in TAILS.items():
        stub = 0x440000 + marker * 0x100
        j = Asm(addr); j.jump_l(stub); jc = j.assemble(); j.verify()
        im[addr - BASE:addr - BASE + len(jc)] = jc
        s = Asm(stub)
        s.li('P0', OUT); s.li('R0', marker); s.st32('P0', 0, 'R0')
        s.st32('P0', 4, 'R6'); s.mov('R0', 'P1'); s.st32('P0', 8, 'R0')
        s.li('P0', mg.FM_TABS); s.ld32('R0', 'P0'); s.li('P0', OUT); s.st32('P0', 12, 'R0')
        s.li('P0', mg.MEM + 24); s.ld32('R0', 'P0'); s.li('P0', OUT); s.st32('P0', 16, 'R0')
        s.st32('P0', 20, 'R4'); s.st32('P0', 24, 'R7')
        s.mov('R0', 'P3'); s.st32('P0', 28, 'R0'); s.mov('R0', 'P4'); s.st32('P0', 32, 'R0')
        s.mov('R0', 'SP'); s.st32('P0', 36, 'R0')
        s.label('halt'); s.jump_s('halt')
        code = s.assemble(); s.verify()
        im[stub - BASE:stub - BASE + len(code)] = code
    for addr, data in setup:
        im[addr - BASE:addr - BASE + len(data)] = data
    a = Asm(HARN)
    a.li('P0', STACK); a.mov('SP', 'P0'); a.mov('FP', 'P0'); a.add7('SP', -0x40)
    for r, v in (('R4', 0x44444444), ('R7', 0x77777777), ('P3', 0x33333333), ('P4', 0x44444440)):
        a.li(r, v)
    a.li('P0', CASE); a.ld32('R0', 'P0', 0); a.li('P1', FM_MODE); a.st32('P1', 0, 'R0')
    a.li('P0', CASE); a.ld32('R0', 'P0', 4); a.li('P0', mg.FM_TABS); a.st32('P0', 0, 'R0')
    a.li('P0', CASE); a.ld32('R0', 'P0', 8); a.li('P5', LIST); a.st32('P5', 0x232c, 'R0')
    a.li('P0', CASE); a.ld32('R5', 'P0', 12); a.li('R6', 0x66666666)
    a.li('P0', CASE); a.ld32('R0', 'P0', 16); a.st32('P5', 0x18, 'R0')
    a.li('P0', CASE); a.ld32('R0', 'P0', 20); a.st32('P5', 0x20, 'R0')
    a.li('P0', CASE); a.ld32('R0', 'P0', 24); a.mov('FP', 'R0')
    a.li('P1', FM_MODE)
    a.jump_l(jump)
    code = a.assemble(); a.verify()
    im[HARN - BASE:HARN - BASE + len(code)] = code
    with tempfile.TemporaryDirectory() as tmp:
        raw, elf, dump = (os.path.join(tmp, x) for x in ('img.bin', 'img.elf', 'dump'))
        open(raw, 'wb').write(im)
        subprocess.run([OBJCOPY, '-I', 'binary', '-O', 'elf32-bfin', '-B', 'bfin',
                        '--change-section-address', f'.data={BASE:#x}',
                        '--rename-section', '.data=.text,alloc,load,code,contents',
                        '--set-start', f'{HARN:#x}', raw, elf],
                       check=True, capture_output=True)
        env = dict(os.environ, M9_MAX_INSNS='2000000', M9_DUMP=dump, M9_FIS=FIS, M9_PROM=PROM)
        subprocess.run([SIM, '--environment', 'operating', '--model', 'bf547',
                        '--memory-region', '0,0x4000000', elf],
                       check=True, capture_output=True, env=env, timeout=120)
        mem = open(dump, 'rb').read()
    return struct.unpack_from('<10I', mem, OUT), mem


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else os.path.join(ROOT, 'mods/m9-plus/mod-menu94.json')
    m = json.load(open(path)); img = built_image(m)
    base = json.load(open(os.path.join(os.path.dirname(path), 'mod-menu93.json')))
    static(m, img, built_image(base))

    def case(fm_mode, tabs0, sel, key, jump=mg.CODE, y=0, y2=0, fp=STACK):
        data = struct.pack('<7I', fm_mode, tabs0, sel, key, y, y2, fp)
        out, mem = run_case(img, [(CASE, data)], jump)
        assert out[5:9] == (0x44444444, 0x77777777, 0x33333333, 0x44444440), out   # 保存寄存器
        assert out[9] == STACK - 0x40, out                                        # SP
        return out, mem

    # 第一层按 SET 进三组，返回选中记下组号
    for sel, tab in enumerate(mg.TABS):
        out, _ = case(0, mg.ROOT_TAB, sel, ord('s'))
        assert out[0] == 2 and out[3] == tab and out[4] == sel, (sel, out)
    # 组里按 MENU 返回第一层，选中恢复到组号（桩在返回尾巴入口，P1 指选中/滚动的存放处）
    for sel, tab in enumerate(mg.TABS):
        out, mem = case(0, tab, 5, ord('m'))
        assert out[0] == 3 and out[3] == mg.ROOT_TAB and out[2] == mg.MEM + 20, (sel, out)
    # 组里按 SET、第一层按 MENU、子页里按 SET/MENU、选中越界：都走老路
    for fm_mode, tabs0, sel, key in ((0, mg.TABS[0], 0, ord('s')), (0, mg.ROOT_TAB, 0, ord('m')),
                                     (1, mg.TABS[1], 0, ord('s')), (2, mg.TABS[0], 0, ord('m')),
                                     (0, mg.ROOT_TAB, 3, ord('s'))):
        out, _ = case(fm_mode, tabs0, sel, key)
        assert out[0] == 1 and out[3] == tabs0, (fm_mode, tabs0, sel, key, out)
    # 可见性扫描：FP-16 / FP-12 放滤镜 / 系统组表，P1 从 FP-16 开始
    fp = 0x430000
    out, mem = case(0, mg.ROOT_TAB, 0, 0, jump=mg.EXTRA, fp=fp)
    assert out[0] == 4 and out[2] == fp - 16, out
    assert struct.unpack_from('<2I', mem, fp - 16) == (mg.TABS[1], mg.TABS[2])
    # 小三角中点：34 像素行和原来一样 +12，高行居中
    arrow = mg.extra_code(); arrow.assemble()
    for y, y2, want in ((32, 66, 44), (32, 132, 77)):
        out, mem = run_case(img, [(CASE, struct.pack('<7I', 0, mg.ROOT_TAB, 0, 0, y, y2, STACK))],
                            arrow.labels['arrow'])
        assert out[0] == 5 and out[1] == want, out
    print('simulator: enter 3 groups, MENU back, old paths, visibility tables, arrow OK')
    print('all OK')


if __name__ == '__main__':
    main()
