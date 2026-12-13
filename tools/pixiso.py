#!/usr/bin/env python3
"""Step 37: 检测坏点 at ISO 400, and shots that are too noisy fail clearly (owner, 2026-12-13).

What happened with step 35's guidance (lens cap, ISO 2500, 1/60 s) on the owner's camera
(work/shots/pix2500, L1001414-17, private):
- ISO 2500 noise sd ~83 (ISO 800 lens-cap frame: ~17). The adaptive threshold climbed to T = 384, so only
  1-2 points were found: the "no effect" again, without any warning.
- Worse, hot pixels depend on ISO on the M9: the 19 pixels that are +230..+900 above their neighbours in
  an ISO 800 lens-cap frame are not there at all at ISO 2500 (average of 4 frames: ~0), and the points
  ISO 2500 finds are not hot at ISO 800. A table made at ISO 2500 does not fix everyday photos.

Now:
- Guidance: lens cap on, ISO 400, 1/30 s, 3 DNG (owner's choice of ISO; 1/30 s: hot pixels brighter than
  at 1/125, and the owner's 1/30 s white-wall frames still showed them, so no long-exposure subtraction).
- The adaptive threshold stops at T = 96 (was 768): ISO 800 lens-cap frames need 96, ISO 2500 needs 384.
  A frame that still has >= 8192 candidates at 96 fails: 「失败:照片不达标」 + 「盖上镜头盖, ISO 400,
  1/30 再拍 3 张」 instead of a table of 1-2 points. A failure keeps the old table (unchanged).
- White-wall frames that worked before still work (owner's L1001357-59: T = 24, 42 points).

Same-length patches only: the T limit constant in pd_retry (step 35), and three texts (English keys in
place, translations follow; the failure hint key also with its leading '\n', see tools/pixdark.py).

    python3 tools/pixiso.py mods/m9-plus/mod-menu36.json mods/m9-plus/mod-menu37.json
    python3 tools/pixiso.py ref DNG1 DNG2 DNG3        reference result (Python, same integer rule)
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
import pixdark as PX

BASE = 0x20000
OLD_TMAX, TMAX = 768, 96
PD_REG = (0xd6850, 0xd68f0)          # step 35 pd_init / pd_retry

TEXTS = [   # (old English key, new English key, zh_s, zh)
    ('Lens cap on, ISO 2500, 1/60 s\nShoot 3 DNG', 'Lens cap on, ISO 400, 1/30 s\nShoot 3 DNG',
     '盖上镜头盖, ISO 400\n快门 1/30, 拍 3 张 DNG', '蓋上鏡頭蓋, ISO 400\n快門 1/30, 拍 3 張 DNG'),
    ('Cap on, ISO 2500, 1/60: 3 DNG', 'Cap on, ISO 400, 1/30: 3 DNG',
     '盖上镜头盖, ISO 400, 1/30 再拍 3 张', '蓋上鏡頭蓋, ISO 400, 1/30 再拍 3 張'),
    ('Failed: not flat', 'Failed: shots not OK', '失败:照片不达标', '失敗:照片不達標'),
]


def seq(emit):
    a = Asm(0x100000); emit(a); return a.assemble()


def ref(paths):
    """step 35 reference with the new limit"""
    PX.TMAX = TMAX
    return PX.ref(paths)


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    img = built_image(m)
    old = seq(lambda a: a.li('R1', OLD_TMAX)); new = seq(lambda a: a.li('R1', TMAX))
    assert len(old) == len(new)
    at = img.find(old, PD_REG[0] - BASE, PD_REG[1] - BASE)
    assert at >= 0 and img.find(old, at + 1, PD_REG[1] - BASE) < 0, 'T limit not found once'
    put(m, at + BASE, old, new, f'第 37 步：门限最多 {TMAX}（原 {OLD_TMAX}），噪点太大 → 照片不达标')

    ta = m.setdefault('text_add', {})
    for o, n, zs, zt in TEXTS:
        ob = o.encode() + b'\0'
        a0 = img.find(ob)
        assert a0 >= 0 and img.find(ob, a0 + 1) < 0, o
        room = len(ob)
        while img[a0 + room] == 0:      # zero padding behind it (step 35 shortened these)
            room += 1
        nb = n.encode() + b'\0'
        assert len(nb) <= room, (n, room)
        slot = img[a0:a0 + room]
        put(m, a0 + BASE, slot, nb.ljust(room, b'\0'), f'第 37 步：文字 {n!r}')
        nl = img[a0 - 1] == 0x0a
        for code_, t in (('zh_s', zs), ('zh', zt)):
            ta[code_].pop(o, None); ta[code_][n] = t
            if nl:
                ta[code_].pop('\n' + o, None); ta[code_]['\n' + n] = '\n' + t
    m['name'] += '；第 37 步：检测坏点引导改为 ISO 400 1/30，噪点太大时提示照片不达标'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'T limit at {at + BASE:#x}: {OLD_TMAX} -> {TMAX}; {len(TEXTS)} texts')


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == 'ref':
        r, ts = ref(sys.argv[2:5])
        print('T per frame', ts, '->', 'not OK (照片不达标)' if r is None else f'{len(r)} points')
    elif len(sys.argv) == 3:
        build(sys.argv[1], sys.argv[2])
    else:
        sys.exit(__doc__)
