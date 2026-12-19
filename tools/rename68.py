#!/usr/bin/env python3
"""Step 68 (the owner, 2026-12-18: 「名称可以优化吗 现在感觉不够专业」, then picked every name below).

Renamed (English key in the BF547 program, 简体 / 繁體 in GUI/TRANS, mod "text_add"):
  自动白平衡细调  AWB fine-tune  -> AWB 增强 / AWB 增強            Enhanced AWB      (in place, 0x282bd)
  暗部高光细节    Tone detail    -> 动态范围优化 / 動態範圍優化    DR optimizer      (in place, 0x282d3)
     options 关闭 / 开启 / 开启 2x -> 关闭 / 标准 / 增强
     (value 1 points at the stock key "Standard" = 标准 / 標準, value 2 at "Enhanced" in the free tail of the AWB slot)
  INFO 页自定义   Custom INFO    -> INFO 页布局 / INFO 頁佈局      INFO layout       (in place, 0xd51b8)
  JPEG 高画质     JPEG quality+  -> JPEG 超精细 / JPEG 超精細      JPEG super fine   (in place, 0x2c074)
  高感降噪        High ISO NR    -> 高 ISO 降噪                    (English unchanged)
  仿色            Film look      -> 胶片风格 / 底片風格            (English unchanged)
  胶片颗粒        Film grain     -> 颗粒效果 / 顆粒效果            Grain effect      (longer: new string in the
                                    unused tail of the old 「Negative」 slot, 0xc0aea; both references moved)
     options 细 / 中 / 粗 -> 弱 / 中 / 强: Fine -> Weak (stock key 弱), Coarse -> Heavy (强 / 強)
     ("Strong" is a stock key that means 鲜艳)
  日期印          Date print     -> 日期水印 / 日期浮水印          (English unchanged)
Only texts and two option pointers change; no code, no setting values.

    python3 tools/rename68.py BASE.json OUT.json
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pixopts import ROOT, built_image, put
import aafont
import seticons

BASE = 0x20000
STEP_NAME = '第 68 步：设置名称改得更专业（AWB 增强、动态范围优化、INFO 页布局、JPEG 超精细、高 ISO 降噪、胶片风格、颗粒效果、日期水印）'

# address: (old English, new English), the new one written in place (NUL padded to the old length)
IN_PLACE = {0x282bd: ('AWB fine-tune', 'Enhanced AWB'), 0x282d3: ('Tone detail', 'DR optimizer'),
            0xd51b8: ('Custom INFO', 'INFO layout'), 0x2c074: ('JPEG quality+', 'JPEG super fine'),
            0xc0b07: ('Fine', 'Weak'), 0xc0b13: ('Coarse', 'Heavy')}
ENHANCED = 0x282ca                     # free: tail of the old 22-byte slot of 0x282bd (自动白平衡细调)
GRAIN_NEW = 0xc0aea                    # free: tail of the old 「Negative」 slot (800T took its head)
GRAIN_OLD = 0xc0aac
GRAIN_REFS = (0x42494, 0x5afac)
STANDARD = 0xf35cc                     # stock key "Standard"
TONE_OPTS = 0xcb9e8                    # 关闭 / 开启 / 开启 2x: 3 x 20 bytes (label, value, 0, 0x100, 0)
ON, ON2X = 0xf38c8, 0xcba38

# old key -> (new key or None = removed, 简体, 繁體); new key None and texts None: pair removed
TEXT = {'AWB fine-tune': ('Enhanced AWB', 'AWB 增强', 'AWB 增強'),
        'Tone detail': ('DR optimizer', '动态范围优化', '動態範圍優化'),
        'Custom INFO': ('INFO layout', 'INFO 页布局', 'INFO 頁佈局'),
        'JPEG quality+': ('JPEG super fine', 'JPEG 超精细', 'JPEG 超精細'),
        'High ISO NR': ('High ISO NR', '高 ISO 降噪', '高 ISO 降噪'),
        'Film look': ('Film look', '胶片风格', '底片風格'),
        'Film grain': ('Grain effect', '颗粒效果', '顆粒效果'),
        'Date print': ('Date print', '日期水印', '日期浮水印'),
        'On 2x': ('Enhanced', '增强', '增強'),
        'Fine': (None, None, None),                      # now the stock key "Weak" (弱)
        'Coarse': ('Heavy', '强', '強')}


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    at = lambda a, n: bytes(img[a - BASE:a - BASE + n])

    def slot(a):                                       # the string and the NULs after it
        n = img.index(b'\0', a - BASE) - (a - BASE)
        while img[a - BASE + n + 1] == 0 and n < 40:
            n += 1
        return n

    for a, (old, new) in IN_PLACE.items():
        if a == 0x282bd:                               # with "Enhanced" right after it: the whole 22-byte slot
            o = at(a, 0x282d3 - a); assert o == old.encode() + bytes(len(o) - len(old)), o
            put(m, a, o, new.encode() + b'\0' + b'Enhanced\0', f'第 68 步：{old!r} → {new!r}，后面放「增强」的英文 Enhanced')
            continue
        n = max(len(old), len(new)) + 1
        o = at(a, n)
        assert o[:len(old) + 1] == old.encode() + b'\0' and not any(o[len(old) + 1:]), (hex(a), o)
        assert len(new) + 1 <= slot(a) + 1, (new, slot(a))
        put(m, a, o, new.encode().ljust(n, b'\0'), f'第 68 步：{old!r} → {new!r}')
    # "Grain effect"
    assert at(GRAIN_OLD, 11) == b'Film grain\0' and at(GRAIN_NEW - 5, 5) == b'800T\0' and at(GRAIN_NEW, 13) == bytes(4) + b'Vision 25'
    put(m, GRAIN_NEW, at(GRAIN_NEW, 13), b'Grain effect\0', '第 68 步：「颗粒效果」英文 Grain effect（放在没用的「Negative」「Vision 250D」位置）')
    for r in GRAIN_REFS:
        put(m, r, struct.pack('<I', GRAIN_OLD), struct.pack('<I', GRAIN_NEW), '第 68 步：颗粒那一行的名字 → Grain effect')
    # tone options
    t = [struct.unpack_from('<5I', img, TONE_OPTS - BASE + 20 * i) for i in range(3)]
    assert [x[1] for x in t] == [0, 1, 2] and t[1][0] == ON and t[2][0] == ON2X, t
    put(m, TONE_OPTS + 20, struct.pack('<I', ON), struct.pack('<I', STANDARD), '第 68 步：动态范围优化 选项 1 → 标准（原厂 Standard）')
    put(m, TONE_OPTS + 40, struct.pack('<I', ON2X), struct.pack('<I', ENHANCED), '第 68 步：动态范围优化 选项 2 → 增强（Enhanced）')
    for code, k in (('zh_s', 1), ('zh', 2)):
        tab = m['text_add'][code]
        for old, row in TEXT.items():
            assert old in tab, (code, old)
            del tab[old]
            if row[0]:
                assert row[0] not in tab, (code, row[0])
                tab[row[0]] = row[k]
    # the smooth fonts hold only the characters in use: make them again with the new names
    d = os.path.dirname(os.path.abspath(out_mod)); tmp = os.path.join(d, 'mod-tmp68.json')
    json.dump(m, open(tmp, 'w'), ensure_ascii=False); use = aafont.chars(tmp) | set('布乐松'); os.remove(tmp)
    src = lambda n: open(os.path.join(ROOT, 'work', 'unpacked', 'GUI', n), 'rb').read()
    f, c0 = seticons.add(aafont.make_font('FONT1', src('FONT1'), use), use | aafont.gb1())
    assert c0 == 0x502b, hex(c0)                       # the icons keep their characters (tools/setpage.py)
    open(os.path.join(d, 'FONT1-t68'), 'wb').write(f); m['replace']['GUI/FONT1'] = 'FONT1-t68'
    open(os.path.join(d, 'FONT2-t68'), 'wb').write(aafont.make_font('FONT2', src('FONT2'), use)); m['replace']['GUI/FONT2'] = 'FONT2-t68'
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print('wrote', out_mod)


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
