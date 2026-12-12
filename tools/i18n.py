#!/usr/bin/env python3
"""Step 26: the texts of the m9-plus settings in English, Chinese only when the camera language is Chinese.

How the stock camera does it: the program holds the English text, the UI translates it at draw time
(UI_TR 0x40570: binary search in the current language's GUI/TRANS table, sorted descending; English or
not found -> the English text itself). So:
- every Chinese text of the m9-plus MENU rows, the WB-shift panel and the 坏点屏蔽 options / boxes is
  replaced IN PLACE by an English key (same slot, NUL padded; all fit);
- the Chinese texts go into GUI/TRANS as new pairs for zh_s (Simplified) and zh (Traditional)
  (mod "text_add", tools/m9fw.py keeps the descending order);
- texts our code draws or composes itself get translated on the way:
  * tr (new): R0 key -> R0 text, keeps R1-R3 / P0-P2, returns the key while no translator is set up;
  * our strcpy (step 14, 0x4a334, used to compose 「开启 42点」, error texts, the result box) translates its
    source first (rewritten in place with 16-bit load/store so the entry jump fits; paths / file names
    have no pair and come back unchanged);
  * the WB-shift panel's text helper atext (0x2b548) translates its string;
  * the WB-shift value formatter (0x2b3cc, 「暖2 绿1」) -> wf_sel: Chinese tables -> the stock-Chinese
    formatter, otherwise an English one: 「A2 G1」 (A amber / B blue, G green / M magenta);
  * the 坏点屏蔽 box buttons (tools/pixguide.py pg_cap) are marked "translate" (label +0xc4 = 1).
- 「 点」 needs more room than its slot: " pts" goes right after "On" in the old 「开启」 slot and the two
  code references (0xd1288, 0xd165e) point there.
Not changed: the INFO page card titles and the playback INFO page (still Chinese).

    python3 tools/i18n.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put

BASE = 0x20000
CODE = 0x50dcc                         # after step 24 (0x50d30 + 156)
REGION_END = 0x51140
UI_TR, TRANSLATOR = 0x40570, 0x2adf34
STRCPY, WBS_FMT, ATEXT, CAP_FLAG = 0x4a334, 0x2b3cc, 0x2b548, 0xd2be0
UT_CLR, SET_LABELS = 0xd12b4, 0xd124a     # ut_names: its copy of the removed lab_clr; set_labels
WBS_KEY = 0x2bcd4                      # "WB shift" (the row label)
T_ON, T_PTS_OLD, T_PTS_REFS = 0xd2a64, 0xd2a6b, (0xd1288, 0xd165e)
STEP_NAME = '第 26 步：新加的设置文字支持英文（简体 / 繁体中文时显示中文，其他语言显示英文）'

# addr: (English key, 简体, 繁体)
TEXTS = {
    0x282bd: ('AWB fine-tune', '自动白平衡细调', '自動白平衡細調'),
    0x282d3: ('Shadow & highlight', '暗部高光细节', '暗部高光細節'),
    0x2bcd4: ('WB shift', '白平衡偏移', '白平衡偏移'),
    0x2bce4: ('WB shift', None, None),
    0x2bcf4: ('Off', None, None),                            # stock key: 关闭 / 關閉
    0x2bcfb: ('G ', '绿', '綠'),
    0x2bcff: ('M ', '品红', '品紅'),
    0x2bd06: ('B ', '冷', '冷'),
    0x2bd0a: ('A ', '暖', '暖'),
    0x2bd84: ('High ISO NR', '高感降噪', '高感降噪'),
    0x2c00c: ('Pixel mapping', '坏点屏蔽', '壞點屏蔽'),
    0x2c074: ('Fast playback', '回放快速预览', '回放快速預覽'),
    0xd2a04: ('On', None, None),                             # lab_on buffer (stock key 开启 / 開啓)
    0xd2a24: ('Run mapping', '检测坏点', '檢測壞點'),          # lab_det buffer
    0xd2a6f: ('Done: +', '完成:新增', '完成:新增'),
    0xd2a7d: ('Run mapping', None, None),                    # t_det
    0xd2aa4: ('Failed: read error', '失败:读取错误', '失敗:讀取錯誤'),
    0xd2ac4: ('Failed: bad format', '失败:格式不对', '失敗:格式不對'),
    0xd2ae4: ('Failed: not flat', '失败:画面不平', '失敗:畫面不平'),
    0xd2b04: ('Failed: no memory', '失败:内存不足', '失敗:記憶體不足'),
    0xd2b24: ('Failed: need 3 DNG', '失败:无3张DNG', '失敗:無3張DNG'),
    0xd2b44: ('Failed: card write', '失败:写卡错误', '失敗:寫卡錯誤'),
    0xd31ba: ('Pixel mapping: detect', '坏点屏蔽 · 检测坏点', '壞點屏蔽 · 檢測壞點'),
    0xd31d7: ('Aim at a white wall or overcast sky\nDefocus, shoot 3 DNG',
              '先对着白墙或阴天的天空\n不要对焦, 拍 3 张 DNG', '先對著白牆或陰天的天空\n不要對焦, 拍 3 張 DNG'),
    0xd3215: ('Detecting pixels\nPlease wait ~10 s', '正在检测坏点\n请稍候, 约 10 秒', '正在檢測壞點\n請稍候, 約 10 秒'),
    0xd323e: ('Done: ', '完成: 共 ', '完成: 共 '),
    0xd3259: (' pixels\nTable on card: PIXMAP.BIN\nDeleting it disables masking',
              ' 点\n坏点表存在卡上 PIXMAP.BIN\n删除后会失效, 需要重新检测', ' 點\n壞點表存在卡上 PIXMAP.BIN\n刪除後會失效, 需要重新檢測'),
    0xd32a7: ('Shoot 3 DNG of a white wall, retry', '对着白墙或天空拍 3 张 DNG 再试', '對著白牆或天空拍 3 張 DNG 再試'),
    0xd32d1: ('Got it', '知道了', '知道了'),
    0xd32db: ('Ready', '拍好了', '拍好了'),
    0xd32e5: ('OK', '好的', '好的'),
    0xd32ec: ('Retry', '重新检测', '重新檢測'),
}
EXTRA = {' pts': ('点', '點')}          # key placed by hand (see the docstring)


def cstr(img, a):
    o = a - BASE
    return img[o:img.index(b'\0', o)]


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    stock = open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'work', 'unpacked', 'BF547'), 'rb').read()
    for p in m['patches']:
        if p['file'] == 'BF547':
            a = int(p['addr'], 16); n = len(p['new']) // 2
            assert a >= REGION_END or a + n <= CODE, f'space at {CODE:#x} used by {p["addr"]}'

    # 1) texts in place
    zs, zt = {}, {}
    for addr, (key, s, t) in TEXTS.items():
        old = cstr(img, addr)
        assert any('一' <= ch <= '鿿' for ch in old.decode()) or old == b'', (hex(addr), old)
        new = key.encode()
        end, lim = addr + len(old) + 1, (addr + len(old) + 1 + 3) & ~3
        while end < lim and img[end - BASE] == 0:     # zero alignment padding after the NUL may be used too
            end += 1
        slot = img[addr - BASE:end - BASE]
        assert len(new) < len(slot), f'{addr:#x}: {key!r} longer than {old.decode()!r}'
        put(m, addr, slot, new.ljust(len(slot), b'\0'), f'第 26 步：英文 {key!r}')
        if s:
            assert zs.get(key, s) == s
            zs[key] = s; zt[key] = t
    # " pts" right after "On" in the old 「开启」 slot (6 + NUL) + 「点」 slot (3 + NUL)
    old = cstr(img, T_ON) + b'\0' + cstr(img, T_PTS_OLD) + b'\0'
    assert old.decode() == '开启\0点\0'
    new = b'On\0 pts\0'
    put(m, T_ON, old, new.ljust(len(old), b'\0'), '第 26 步：「On」「 pts」')
    t_pts = T_ON + 3
    for r in T_PTS_REFS:
        c = Asm(r); c.lo('P1', t_pts); n = c.assemble()
        put(m, r, img[r - BASE:r - BASE + 4], n, '第 26 步：t_pts 指向新位置')
        assert img[r + 4 - BASE:r + 8 - BASE] == bytes.fromhex('49e10d00')      # P1.H = 0xd
    for k, (s, t) in EXTRA.items():
        zs[k] = s; zt[k] = t

    # 2) new code
    a = Asm(CODE)
    a.label('tr')                               # R0 key -> R0 text; R1-R3, P0-P2 kept
    a.link(0x28)
    for i, r in enumerate(('R1', 'R2', 'R3', 'P0', 'P1', 'P2')):
        a.st32('FP', -4 * (i + 1), r)
    a.li('P2', TRANSLATOR); a.ld32('R1', 'P2', 0); a.cmp('R1', '==', 0); a.if_cc('tr_out')
    a.call(UI_TR)
    a.label('tr_out')
    for i, r in enumerate(('R1', 'R2', 'R3', 'P0', 'P1', 'P2')):
        a.ld32(r, 'FP', -4 * (i + 1))
    a.unlink(); a.rts()

    a.label('st_tr')                            # strcpy entry: translate the source, then copy
    a.link(0x10); a.mov('R0', 'P1'); a.call('tr'); a.mov('P1', 'R0'); a.unlink()
    a.jump_l(STRCPY + 4)

    a.label('at_tr')                            # atext entry (LINK 0x28 replaced)
    a.link(0x28); a.call('tr'); a.jump_l(ATEXT + 4)

    a.label('wf_sel')                           # wbs_fmt entry (P0 = R0; P1 = R0 replaced)
    a.link(0x10); a.mov('P0', 'R0')
    a.li('R0', WBS_KEY); a.call('tr'); a.li('R3', WBS_KEY); a.cmp('R0', '==', 'R3')
    a.mov('R0', 'P0'); a.unlink()
    a.if_cc('wf_en')
    a.mov('P0', 'R0'); a.mov('P1', 'R0'); a.jump_l(WBS_FMT + 4)

    def put_s(s):
        for i, ch in enumerate(s.encode()):
            a.li('R3', ch); a.stb('P0', i, 'R3')
        a.add7('P0', len(s))

    a.label('wf_en')                            # English: "Off" / "A2 G1" / "B3 M2" ... (leaf, like wbs_fmt)
    a.mov('P0', 'R0'); a.mov('P1', 'R0')
    a.cmp('R1', '==', 0); a.if_cc('we_nz', neg=True)
    a.cmp('R2', '==', 0); a.if_cc('we_nz', neg=True)
    put_s('Off'); a.jump_s('we_end')
    a.label('we_nz')
    a.cmp('R1', '==', 0); a.if_cc('we_g')
    a.cmp('R1', '<', 0); a.if_cc('we_cool')
    put_s('A'); a.mov('R3', 'R1'); a.jump_s('we_da')
    a.label('we_cool')
    put_s('B'); a.li('R3', 0); a.sub('R3', 'R3', 'R1')
    a.label('we_da')
    a.add7('R3', 48); a.stb('P0', 0, 'R3'); a.add7('P0', 1)
    a.cmp('R2', '==', 0); a.if_cc('we_end')
    put_s(' ')
    a.label('we_g')
    a.cmp('R2', '==', 0); a.if_cc('we_end')
    a.cmp('R2', '<', 0); a.if_cc('we_mag')
    put_s('G'); a.mov('R3', 'R2'); a.jump_s('we_dg')
    a.label('we_mag')
    put_s('M'); a.li('R3', 0); a.sub('R3', 'R3', 'R2')
    a.label('we_dg')
    a.add7('R3', 48); a.stb('P0', 0, 'R3'); a.add7('P0', 1)
    a.label('we_end')
    a.li('R3', 0); a.stb('P0', 0, 'R3')
    a.mov('R0', 'P0'); a.mov('R1', 'P1'); a.sub('R0', 'R0', 'R1')
    a.rts()
    code = a.assemble(); a.verify()
    L = a.labels
    assert CODE + len(code) <= REGION_END
    m['patches'].append({'file': 'BF547', 'addr': hex(CODE), 'orig': stock[CODE - BASE:CODE - BASE + len(code)].hex(),
                         'new': code.hex(), 'note': f'第 26 步：tr / st_tr / at_tr / wf_sel / 英文白平衡偏移格式（{len(code)} 字节）'})

    # 3) hooks
    # strcpy, rewritten in place (20 bytes): JUMP.L st_tr; loop: R0 = B[P1]; B[P0] = R0; CC = R0 == 0;
    # IF CC JUMP ret; P0 += 1; P1 += 1; JUMP.S loop; ret: RTS
    old = bytes.fromhex('88e4000080e60000000c041808 6c096cf82f1000'.replace(' ', ''))
    c = Asm(STRCPY); c.jump_l(L['st_tr'])
    c.label('loop'); c.data(bytes.fromhex('0899009b'), text='R0 = B[P1] (Z); B[P0] = R0;')
    c.cmp('R0', '==', 0); c.if_cc('ret'); c.add7('P0', 1); c.add7('P1', 1); c.jump_s('loop')
    c.label('ret'); c.rts()
    new = c.assemble(); c.verify()
    assert len(new) == len(old) == 20 and c.labels['loop'] == STRCPY + 4
    put(m, STRCPY, old, new, '第 26 步：strcpy 先翻译源字符串')

    for site, old_hex, target, note in ((ATEXT, '00e80a00', 'at_tr', 'atext 先翻译'),
                                        (WBS_FMT, '00320832', 'wf_sel', '白平衡偏移格式按语言选')):
        c = Asm(site); c.jump_l(L[target]); new = c.assemble(); c.verify()
        put(m, site, bytes.fromhex(old_hex), new, '第 26 步：' + note)
    put(m, CAP_FLAG, bytes.fromhex('0060'), bytes.fromhex('0860'), '第 26 步：按钮文字也翻译（+0xc4 = 1）')
    # 「开启 N点」 is built by set_labels when the table loads, in the language of that moment.
    # ut_names runs on every draw of the row; its copy of the removed 「清除坏点表」 label
    # (P0 = lab_clr; P1 = text; CALL strcpy, 20 bytes) becomes CALL set_labels, so the label
    # follows a language change. The caller (0x2bf6c) keeps only R2, which it saves itself.
    old = bytes.fromhex('08e1442a48e10d0009e18a2a49e10d00fbe338c8')
    c = Asm(UT_CLR); c.call(SET_LABELS)
    for _ in range(8):
        c.data(bytes.fromhex('0000'), text='NOP;')
    new = c.assemble(); c.verify(); assert len(new) == len(old)
    put(m, UT_CLR, old, new, '第 26 步：每次画这一行都重写「开启 N点」，切换语言后跟着变')

    # 4) translations
    m.setdefault('text_add', {})
    for code_, d in (('zh_s', zs), ('zh', zt)):
        m['text_add'].setdefault(code_, {}).update(d)
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'tr {L["tr"]:#x}, st_tr {L["st_tr"]:#x}, at_tr {L["at_tr"]:#x}, wf_sel {L["wf_sel"]:#x}; code {len(code)} B; '
          f'{len(zs)} zh_s + {len(zt)} zh pairs; wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
