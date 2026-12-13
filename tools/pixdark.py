#!/usr/bin/env python3
"""Step 35: 检测坏点 works with lens-cap (dark) shots, and the guidance says so (owner, 2026-12-13:
「巡查坏点功能 有人说没效果 比如拍的 3 张图是否达标或者引导用语合适点之类」).

What was wrong (step 14 rule: a candidate differs from all 8 same-colour neighbours n by > n/4 + 24):
- The guidance asked for a white wall. Hot pixels (the usual bright dots) add a fixed small amount, far
  below n/4 on a bright wall, so they were hardly ever found: 0 or a few points, "no effect".
- With the lens cap on they are obvious (owner's ISO 800 1/125 s dark frame: hot pixels 100..850 above
  their neighbours, noise sigma ~17), but the fixed 24 is inside the noise: > 8192 candidates per frame,
  so detection stopped with 「失败:画面不平」.

Now:
- The constant 24 is a per-frame threshold T (context word F_T = 0x48, unused so far). Each frame starts
  with T = 24 (as before). When a frame overflows (>= 8192 candidates), T doubles and the frame is read
  again from its strip, up to T = 768; only then 「失败:画面不平」. Frames that did not overflow give the
  same result as before (the owner's L1001357-59 -> the same 42 points).
- Guidance (prompt / failure hint / result) now: lens cap on, ISO 2500, shutter 1/60 s, 3 DNG; the result
  page says only photos taken afterwards are fixed. English keys replaced in place (same slots), the
  Chinese translations follow (text_add). The failure hint is copied (and translated) from the '\n' in
  front of it, so its key includes that '\n' - without it the hint stayed English in Chinese since step 26.

Same-length patches only (nothing moves):
  scan_row (region A, tools/pixdetect.py):
    `R6 = 200` (R6.L + R6.H)            -> `R6 = 25; R6 <<= 3; R3 = [P5 + F_T]`  (P5 = context there)
    8 x `R2 += 24`                       -> `R2 = R2 + R3`
    8 x `R3 = R1 - R2; R3 += -24; CC = R0 < R3` -> `R2 = R1 - R2; R2 = R2 - R3; CC = R0 < R2`
  frame setup: `[P5 + F_RI] = R0` before the row loop -> `CALL pd_init` ([F_RI] = 0, [F_T] = 24)
  after scan_row: the `JUMP.L fr_err_flat` of the overflow test -> `JUMP.L pd_retry`
  pd_init / pd_retry: in the free end of the dead code 0xd65d0-0xd68f0 (after step 34).

    python3 tools/pixdark.py mods/m9-plus/mod-menu34.json mods/m9-plus/mod-menu35.json
    python3 tools/pixdark.py ref DNG1 DNG2 DNG3       reference result (Python, same integer rule)
"""
import json
import os
import struct
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from bfasm import Asm
from pixopts import built_image, put
import pixdetect as PD

BASE = 0x20000
REG = (0xd6850, 0xd68f0)
F_T = 0x48
T0, TMAX = 24, 768
FS_FSEEK = PD.FS_FSEEK

TEXTS = [   # (old English key, new English key, zh_s, zh)
    ('Aim at a white wall or overcast sky\nDefocus, shoot 3 DNG', 'Lens cap on, ISO 2500, 1/60 s\nShoot 3 DNG',
     '盖上镜头盖, ISO 2500\n快门 1/60, 拍 3 张 DNG', '蓋上鏡頭蓋, ISO 2500\n快門 1/60, 拍 3 張 DNG'),
    (' pixels\nTable on card: PIXMAP.BIN\nDeleting it disables masking', ' pixels\nOnly new photos are fixed\nTable on card: PIXMAP.BIN',
     ' 点\n只修之后拍的照片\n坏点表存在卡上 PIXMAP.BIN', ' 點\n只修之後拍的照片\n壞點表存在卡上 PIXMAP.BIN'),
    ('Shoot 3 DNG of a white wall, retry', 'Cap on, ISO 2500, 1/60: 3 DNG',
     '盖上镜头盖再拍 3 张 DNG', '蓋上鏡頭蓋再拍 3 張 DNG'),
]


# ---------------------------------------------------------------- Python reference
def ref_frame(path):
    """-> (sorted sensor keys, T used) or (None, T) if it still overflows at TMAX"""
    import numpy as np, m9tiff as tiff
    b = open(path, 'rb').read()
    d = dict(tiff.ifds(b)[0]); raw = d['SUB0']
    W, H, bps = raw[0x100], raw[0x101], raw[0x102]
    so = raw[0x111]; so = so[0] if isinstance(so, list) else so
    black = raw[0xc61a]; black = black[0] if isinstance(black, list) else black
    white = raw[0xc61d]; white = white[0] if isinstance(white, list) else white
    if bps == 8:
        a = np.frombuffer(b, np.uint8, W * H, so).reshape(H, W)
        v = np.maximum(np.array(raw[0xc618], np.int64) - black, 0)[a]
    else:
        v = np.maximum(np.frombuffer(b, '<u2', W * H, so).reshape(H, W).astype(np.int64) - black, 0)
    clip = ((white - black) * 922) >> 10
    p = v[2:-2, 2:-2]
    nb = [v[2 + dy:H - 2 + dy, 2 + dx:W - 2 + dx] for dy, dx in ((0, -2), (0, 2), (-2, -2), (-2, 0), (-2, 2), (2, -2), (2, 0), (2, 2))]
    T = T0
    while True:
        hot = np.ones_like(p, bool); dark = np.ones_like(p, bool)
        for n in nb:
            hot &= (n < clip) & (n + (n >> 2) + T < p)
            dark &= (n < clip) & (n > 200) & (p < n - (n >> 2) - T)
        ys, xs = np.nonzero(hot | dark)
        if len(ys) < PD.CAP:
            keys = np.sort(((ys + 2 + PD.DNG_TO_SENSOR[1]) << 16) + xs + 2 + PD.DNG_TO_SENSOR[0])
            return keys.astype(np.int64), T
        if T >= TMAX:
            return None, T
        T <<= 1


def ref(paths):
    from collections import Counter
    c = Counter(); ts = []
    for p in paths:
        k, t = ref_frame(p)
        ts.append(t)
        if k is None:
            return None, ts
        c.update(k.tolist())
    return sorted(k for k, n in c.items() if n >= 2)[:PD.MAX_POINTS], ts


# ---------------------------------------------------------------- firmware
def seq(emit):
    a = Asm(0x100000); emit(a); return a.assemble()


def find_all(img, b, lo, hi):
    out, i = [], img.find(b, lo - BASE, hi - BASE)
    while i >= 0:
        out.append(i + BASE); i = img.find(b, i + 2, hi - BASE)
    return [x for x in out if x % 2 == 0]


def jl_target(img, at):
    w0, w1 = struct.unpack('<HH', img[at - BASE:at - BASE + 4])
    assert w0 & 0xff00 == 0xe200, f'no JUMP.L at {at:#x}'
    off = (w0 & 0xff) << 16 | w1
    off -= (1 << 24) if off & 0x800000 else 0
    return at + 2 * off


def build(base_mod, out_mod):
    m = json.load(open(base_mod))
    stock = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'work', 'unpacked', 'BF547'), 'rb').read()
    img = built_image(m)
    lo, hi = PD.REGION_A
    one = lambda b, what: (lambda r: (r[0] if len(r) == 1 else (_ for _ in ()).throw(AssertionError(f'{what}: {len(r)} matches'))))(find_all(img, b, lo, hi))
    # scan_row prologue
    pro = seq(lambda a: (a.li('R4', 2), a.li('R6', 200), a.li('P5', PD.W_DNG - 4)))
    p_at = one(pro, 'scan_row prologue')
    r6 = p_at + len(seq(lambda a: a.li('R4', 2)))
    old_r6 = seq(lambda a: a.li('R6', 200))
    new_r6 = seq(lambda a: (a.li('R6', 25), a.shl('R6', 3), a.ld32('R3', 'P5', F_T)))
    assert len(old_r6) == len(new_r6) == 8
    # hot / dark thresholds
    hot_old = seq(lambda a: (a.mov('R2', 'R1'), a.lsr('R2', 2), a.add('R2', 'R2', 'R1'), a.add7('R2', 24)))
    hot_new = seq(lambda a: (a.mov('R2', 'R1'), a.lsr('R2', 2), a.add('R2', 'R2', 'R1'), a.add('R2', 'R2', 'R3')))
    dk_old = seq(lambda a: (a.mov('R2', 'R1'), a.lsr('R2', 2), a.sub('R3', 'R1', 'R2'), a.add7('R3', -24), a.cmp('R0', '<', 'R3')))
    dk_new = seq(lambda a: (a.mov('R2', 'R1'), a.lsr('R2', 2), a.sub('R2', 'R1', 'R2'), a.sub('R2', 'R2', 'R3'), a.cmp('R0', '<', 'R2')))
    hots = find_all(img, hot_old, p_at, p_at + 0x400); darks = find_all(img, dk_old, p_at, p_at + 0x400)
    assert len(hots) == 8 and len(darks) == 8, (len(hots), len(darks))
    assert len(find_all(img, hot_old, lo, hi)) == 8 and len(find_all(img, dk_old, lo, hi)) == 8
    # frame setup: R0 = 0 ; [P5+F_Y] = R0 ; [P5+F_RI] = R0 ; fr_row: R0 = [P5+F_FILE]
    ini = seq(lambda a: (a.li('R0', 0), a.st32('P5', PD.F_Y, 'R0'), a.st32('P5', PD.F_RI, 'R0'), a.ld32('R0', 'P5', PD.F_FILE)))
    i_at = one(ini, 'frame setup')
    ri_site = i_at + 2 + 4
    fr_row = ri_site + 4
    # overflow: [P5+F_LP] = P4 ; CC = R0 == 0 ; IF CC JUMP +6 ; JUMP.L fr_err_flat
    ov = seq(lambda a: (a.st32('P5', PD.F_LP, 'P4'), a.cmp('R0', '==', 0)))
    o_at = one(ov, 'overflow test')
    jl = o_at + len(ov) + 2
    flat = jl_target(img, jl)
    err = lambda e: seq(lambda a: (a.ld32('R0', 'P5', PD.F_FILE),))
    # fr_err_read / _fmt / _flat: [ld32 R0 ; CALL fclose ; R0 = err ; JUMP.S] x 3, 12 bytes each
    for k, e in ((0, PD.ERR_READ), (1, PD.ERR_FMT), (2, PD.ERR_FLAT)):
        at = flat - 24 + 12 * k
        assert img[at - BASE:at - BASE + 4] == err(e) and img[at + 8 - BASE:at + 10 - BASE] == seq(lambda a: a.li('R0', e)), hex(at)
    fr_err_read = flat - 24

    # new code
    a = Asm(REG[0])
    a.label('pd_init')                                   # [F_RI] = R0 (0), [F_T] = 24
    a.st32('P5', PD.F_RI, 'R0'); a.li('R0', T0); a.st32('P5', F_T, 'R0'); a.li('R0', 0); a.rts()
    a.label('pd_retry')                                  # frame overflowed: T *= 2 and read it again
    a.ld32('R0', 'P5', F_T); a.li('R1', TMAX); a.cmp('R1', '<=', 'R0'); a.if_far(flat)
    a.shl('R0', 1); a.st32('P5', F_T, 'R0')
    a.ld32('R0', 'P5', PD.F_FILE); a.ld32('R1', 'P5', PD.F_STRIP); a.li('R2', 0); a.call(FS_FSEEK)
    a.cmp('R0', '==', 0); a.if_far(fr_err_read, neg=True)
    a.ld32('R0', 'P5', PD.F_LBASE); a.st32('P5', PD.F_LP, 'R0')
    a.li('R0', 0); a.st32('P5', PD.F_Y, 'R0'); a.st32('P5', PD.F_RI, 'R0')
    a.jump_l(fr_row)
    code = a.assemble(); a.verify()
    assert REG[0] + len(code) <= REG[1], len(code)
    for p in m['patches']:
        if p['file'] == 'BF547':
            a0 = int(p['addr'], 16); a1 = a0 + len(p['new']) // 2
            assert a1 <= REG[0] or a0 >= REG[1], f'{p["addr"]} overlaps {REG[0]:#x}'
    m['patches'].append({"file": "BF547", "addr": hex(REG[0]), "orig": stock[REG[0] - BASE:REG[0] - BASE + len(code)].hex(),
                         "new": code.hex(), "note": f"第 35 步：检测坏点门限自适应（{len(code)} 字节，没人调用的原厂代码）"})
    put(m, r6, old_r6, new_r6, '第 35 步：scan_row 读每张的门限 T')
    for h in hots:
        put(m, h, hot_old, hot_new, '第 35 步：亮点门限 24 → T')
    for d in darks:
        put(m, d, dk_old, dk_new, '第 35 步：暗点门限 24 → T')
    c = Asm(ri_site); c.call(a.labels['pd_init']); put(m, ri_site, img[ri_site - BASE:ri_site - BASE + 4], c.assemble(), '第 35 步：每张开始 T = 24')
    c = Asm(jl); c.jump_l(a.labels['pd_retry']); put(m, jl, img[jl - BASE:jl - BASE + 4], c.assemble(), '第 35 步：候选太多 → 门限加倍重读')

    # texts: English keys in place, translations follow
    ta = m.setdefault('text_add', {})
    for old, new, zs, zt in TEXTS:
        ob = old.encode() + b'\0'
        at = img.find(ob)
        assert at >= 0 and img.find(ob, at + 1) < 0, old
        nb = new.encode()
        assert len(nb) < len(ob)
        put(m, at + BASE, ob, nb.ljust(len(ob), b'\0'), f'第 35 步：引导文字 {new!r}')
        nl = img[at - 1] == 0x0a        # the failure hint is strcpy'd from its '\n' (pixguide r_fail): that is the key
        for code_, t in (('zh_s', zs), ('zh', zt)):
            ta[code_].pop(old, None)
            ta[code_][new] = t
            if nl:
                ta[code_]['\n' + new] = '\n' + t
    m['name'] += '；第 35 步：检测坏点支持盖镜头盖拍（门限自适应），引导文字改为盖镜头盖 ISO 2500 1/60'
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(f'scan_row {p_at:#x}; init {ri_site:#x}; retry jump {jl:#x} (flat {flat:#x}); code {REG[0]:#x}+{len(code)}; '
          f'{len(a.listing)} instructions verified')


if __name__ == '__main__':
    if len(sys.argv) >= 2 and sys.argv[1] == 'ref':
        r, ts = ref(sys.argv[2:5])
        print('T per frame', ts, '->', 'overflow' if r is None else f'{len(r)} points')
        if r is not None and len(sys.argv) > 5:
            open(sys.argv[5], 'wb').write(PD.pixmap_bin(r))
    elif len(sys.argv) == 3:
        build(sys.argv[1], sys.argv[2])
    else:
        sys.exit(__doc__)
