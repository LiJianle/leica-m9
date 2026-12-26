#!/usr/bin/env python3
"""Step 116 (the owner, 2026-12-23: 「awb 增强改成 awb 校正吧」, then 「矫正」): the setting is now called 「AWB 矫正」.

Since steps 102-109 it corrects the camera's own white balance within limits, it does not strengthen anything. Only the Chinese texts
change (row in 画质设置, cards of the INFO page and of the DELETE panel); the English ones (Enhanced AWB, AWB+) are the keys and stay.
矫 was still Leica's 1 bit glyph and 矯 had been emptied (no text used them), so both fonts are made again as in step 113; every
character that was drawn before must come out the same (checked here).

    python3 tools/awbname116.py mods/m9-plus/mod-menu115.json mods/m9-plus/mod-menu116.json
"""
import json
import os
import shutil
import struct
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import aafont
import fix98

STEP_NAME = '第 116 步：「AWB 增强」改名为「AWB 矫正」'
TEXTS = {'Enhanced AWB': (('AWB 增强', 'AWB 矫正'), ('AWB 增強', 'AWB 矯正')), 'AWB+': (('AWB增强', 'AWB矫正'), ('AWB增強', 'AWB矯正'))}


def glyph(f, c):
    """what the camera draws for c: (advance, offsets and size, pixels); None = Leica's 1 bit glyph or nothing"""
    cnt, tab = struct.unpack_from('<II', f, len(f) - 12); e = tab + 12 * c; o = int.from_bytes(f[e + 5:e + 8], 'little')
    return None if c >= cnt or not o else (f[e + 4], bytes(f[o:o + 4 + f[o + 2] * f[o + 3]]))


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); src = os.path.dirname(os.path.abspath(base_mod)); dst = os.path.dirname(os.path.abspath(out_mod))
    for k, v in TEXTS.items():
        for lang, (was, new) in zip(('zh_s', 'zh'), v): assert m['text_add'][lang][k] == was, (lang, k); m['text_add'][lang][k] = new
    m['name'] += '；' + STEP_NAME; json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    use = aafont.chars(out_mod)
    with tempfile.TemporaryDirectory() as t:
        fix98.fonts(out_mod, t)
        for n in ('FONT1', 'FONT2'):
            a, b = open(os.path.join(src, m['replace']['GUI/' + n]), 'rb').read(), open(os.path.join(t, f'{n}-t98'), 'rb').read()
            cnt = struct.unpack_from('<I', a, len(a) - 12)[0]; diff = {chr(c) for c in range(cnt) if glyph(a, c) != glyph(b, c)}
            assert len(a) == len(b) and diff == set('矫矯'), (n, diff); assert all(glyph(b, ord(c)) for c in '矫矯')
            left = {c for c in use if ord(c) < cnt and glyph(a, ord(c)) and not glyph(b, ord(c))}; assert not left, left
            shutil.copy(os.path.join(t, f'{n}-t98'), os.path.join(dst, f'{n}-t116')); m['replace']['GUI/' + n] = f'{n}-t116'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1); print('fonts: 矫 and 矯 added, everything else is drawn as before')


if __name__ == '__main__':
    if len(sys.argv) != 3: raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
