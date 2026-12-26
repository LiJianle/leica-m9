#!/usr/bin/env python3
"""Step 103 (the owner, 2026-12-22: 「123 做了」, item 2 of the audit at the end of step 101): the 动态范围优化 level chosen on
the camera is the one the previews showed.

Fault: step 82 fitted its rule on the average brightness of each of the 600 metering cells, computed from RAW files. The
camera's cell is one 8 x 8 pixel patch (maker note 0x3903), so it sees more dark and more bright cells: on the owner's 459
shots the level differs from the preview on 31 %, by 2 or more of the 5 levels on 20 %, nearly always too strong
(public photo 07: preview 1, camera 3).

New numbers, same rule and same tables (dark = cells < 20, bright = cells >= 192, stock standard levels):
      d = clip(dark - 44, 0, 56)     b = clip(bright, 4, 10)     L = ((d b + 48) x 7) >> 10          0..4
Fitted on 230 shots against the preview level; on the other 229: off by 2 or more 20 % -> 8 %, same level 69 % -> 79 %,
mean level 3.01 -> 2.42 (preview 2.40), with the corners 0.5 EV darker than in the picture (the level is chosen before the
lens-shading correction); 9 % / 13 % off by 2 or more with corners 0 / 1 EV darker.
Only kd (0x475fc, 100 bytes, same length) changes; the thumbnail uses the same level, as before.

    python3 tools/tone103.py BASE.json OUT.json
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tone82
from pixopts import built_image, put

BASE = 0x20000
RULE = (44, 56, 4, 10, 48, 7, 10)
STEP_NAME = '第 103 步：动态范围优化的档位按相机真实的测光格重新定（以前相机上选的档位常比效果图高）'


def rule_of(mod_name):
    return RULE if '第 103 步' in mod_name else tone82.RULE


def build(base_mod, out_mod):
    m = json.load(open(base_mod)); img = bytes(built_image(m))
    assert {tone82.level(d, b, RULE) for d in range(601) for b in range(601 - d)} == {0, 1, 2, 3, 4}
    old = tone82.kd_code().assemble(); k = tone82.kd_code(RULE); new = k.assemble(); k.verify()
    assert len(new) == len(old) == 100 and img[tone82.KD - BASE:tone82.KD - BASE + 100] == old, 'kd is not step 82\'s'
    put(m, tone82.KD, old, new, '第 103 步：kd 的门槛按相机真实的测光格重新定，标准 20–24、增强 40–44 不变')
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'kd: {sum(a != b for a, b in zip(old, new))} bytes changed; wrote {out_mod}')


if __name__ == '__main__':
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    build(sys.argv[1], sys.argv[2])
