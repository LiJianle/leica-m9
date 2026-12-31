#!/usr/bin/env python3
"""Step 144 (PR): all new m9-plus strings translated for all eight camera languages.

Upstream step 26 / 39 put the English keys in BF547 and added zh_s / zh pairs to GUI/TRANS; the other six camera
languages fall back to English. This step fills in de / fr / it / es / jp / ru for every one of the 91 keys in
`text_add` (tools/i18n8.json), keeping the short wording that fits the 320x240 LCD, and corrects the `Enhanced AWB`
/ `AWB+` wording to match the step-116 rename (AWB correction, not enhancement).

No BF547 code changes: GUI/TRANS is rebuilt by tools/m9fw.py, which inserts each new pair in the descending
strcmp order the camera's binary search expects. Fonts are changed separately in step 145 (tools/openfont.py).

    python3 tools/i18n8.py mods/m9-plus/mod-menu143.json mods/m9-plus/mod-menu144.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import m9fw  # noqa: E402

LANGS = ("de", "fr", "it", "es", "jp", "ru")
STEP_NAME = '第 144 步：新增的 91 条界面文字补齐八种相机语言（PR：多语言优化）'
HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(HERE, 'i18n8.json')


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    data = json.load(open(DATA))
    keys = set(m.get('text_add', {}).get('zh_s', {}))
    assert set(data) == keys, (len(set(data) ^ keys), sorted(set(data) ^ keys)[:10])
    for lang in LANGS:
        table = m['text_add'].setdefault(lang, {})
        added = 0
        for key, row in data.items():
            assert lang in row, (key, lang)
            # A pair identical to the English key adds no translation; let UI_TR fall back to it.
            val = None if row[lang] == key else row[lang]
            if key in table:
                assert table[key] == val, (lang, key, table[key], val)
            elif val is not None:
                table[key] = val
                added += 1
        print(f'text_add [{lang}]: +{added} pairs (total {len(table)})')
    # 8 languages add ~36 KB to GUI/TRANS; 1-byte 0xFD-padded pool saves ~11 KB so
    # FONT1+FONT2+TRANS stays below the 0x175b000 grain/date buffer (m9fw.py).
    m['trans_pack'] = 1
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'wrote {out_mod}')


if __name__ == '__main__':
    build(sys.argv[1], sys.argv[2])
