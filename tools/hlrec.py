#!/usr/bin/env python3
"""Step 51: highlight reconstruction in the BF561 white balance stage (the owner, 2026-12-17: more highlight
latitude with unchanged exposure, no separate mode).  Model first; the firmware code must match it bit for bit.

Per RGGB quad (values after black subtraction, integer):
    R = r gR >> 14, B = b gB >> 14          not clamped (stock clamps at 0x3fff here: that is where highlights die)
    b raw >= T:  B = max(B, R)              a clipped blue takes the red (neutral)
    r raw >= T:  R = max(R, B)
    m = (R + B) >> 1
    g raw >= T:  G = max(g, m)              a clipped green is rebuilt from red and blue
    knee(x): y = x - ((x - K1)+ * C1 >> 15); y - ((y - K2P)+ * C2 >> 15); then + black, clamp 0..0x3fff
The two knees put twice the white level exactly on the white level; below K1 (0.4 of white) nothing changes.
Only used when the green gain is exactly 1.0 (the normal case) and the switch is on.
"""
import numpy as np

T_RAW = 0x3f00


K1, C1, K2P, C2 = 6553, 13107, 11469, 17875      # two knees: 2 x 16383 lands on 16383, nothing changes below 0.4 of white
KNEE51 = (K1, C1, K2P, C2)
KNEE78 = (9830, 9830, 13106, 17526)              # step 78: 1.5 x 16383 lands on 16383, nothing changes below 0.6 of white


def set_knee(kc):
    """switch the model and the code generators between KNEE51 and KNEE78"""
    global K1, C1, K2P, C2
    K1, C1, K2P, C2 = kc
G_FLAG = 0x4001                                  # green gain that asks for the reconstruction (1.0 is 0x4000)


def knee(x):
    x = np.asarray(x, np.int64)
    y = np.where(x > K1, x - (((x - K1) * C1) >> 15), x)
    return np.where(y > K2P, y - (((y - K2P) * C2) >> 15), y)


def quad(r, g1, g2, b, gr, gb, blk, t_raw=T_RAW):
    """raw u16 arrays (black included) -> the four outputs (black included), bit exact with the firmware"""
    r, g1, g2, b = (np.asarray(v, np.int64) for v in (r, g1, g2, b))
    R = ((r - blk) * gr) >> 14
    B = ((b - blk) * gb) >> 14
    B = np.where(b >= t_raw, np.maximum(B, R), B)
    R = np.where(r >= t_raw, np.maximum(R, B), R)
    m = (R + B) >> 1
    G1 = np.where(g1 >= t_raw, np.maximum(g1 - blk, m), g1 - blk)
    G2 = np.where(g2 >= t_raw, np.maximum(g2 - blk, m), g2 - blk)
    return [np.clip(knee(v) + blk, 0, 0x3fff) for v in (R, G1, G2, B)]


def stock(r, g1, g2, b, gr, gb, blk):
    r, g1, g2, b = (np.asarray(v, np.int64) for v in (r, g1, g2, b))
    f = lambda v, g: np.clip(blk + (((v - blk) * g) >> 14), 0, 0x3fff)
    return [f(r, gr), g1, g2, f(b, gb)]


# ------------------------------------------------------------------ BF561 code: a new Process_WB in the place of the stock one
WB_ADDR = (0xffa02e90, 0xff6030d0)               # core A, core B (bf0 and bf1 hold the same bytes)
WB_SIZE, PRO = 510, 0x60                         # the stock set-up (first 0x60 bytes) is kept as it is


def wb_code(stock_fn):
    """-> 510 bytes. Stock results for every gain set the stock code handles; green gain 0x4001 = reconstruction.
    After the stock set-up: R1 rows/2, R4 and [SP+0x24] columns/2, R3 line step, R2 / R5 / R7 gains of the
    P2 / (P1, P5) / P0 sites, R6 black, P2 P1 / P5 P0 the four sites of the first quad."""
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from bfasm import Asm
    a = Asm(0)
    R = lambda r: int(r[1])
    raw = lambda w, t: a._emit(2 * len(w), lambda pc: list(w), t)
    ldx = lambda d, p: raw([0x9540 | R(p) << 3 | R(d)], f'{d} = W[{p}] (X);')
    stp = lambda p, s: raw([0x8a00 | R(s) << 6 | 4 << 3 | R(p)], f'W[{p} ++ P4] = {s}.L;')
    mx = lambda d, x, y: raw([0xc407, R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MAX ({x}, {y});')
    mn = lambda d, x, y: raw([0xc407, 0x4000 | R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MIN ({x}, {y});')
    spl = lambda d, off: raw([(0xac00 if d[0] == 'P' else 0xa000) | (off // 4) << 6 | 0x30 | R(d)], f'{d} = [SP + {off:#x}];')
    sps = lambda off, s: raw([0xb000 | (off // 4) << 6 | 0x30 | R(s)], f'[SP + {off:#x}] = {s};')
    step = lambda p: raw([0x5c00 | R(p) << 6 | 3 << 3 | R(p)], f'{p} = {p} + (P3 << 0x1);')

    def lsetup(lc, top, end):
        def enc(pc):
            so, eo = (a.addr(top) - pc) >> 1, (a.addr(end) - pc) >> 1
            assert 0 < so < 16 and 0 < eo < 1024
            return [0xe0a0 | lc << 4 | so, 3 << 12 | eo]
        a._emit(4, enc, lambda pc: f'LSETUP({a.addr(top):#x}, {a.addr(end):#x}) LC{lc} = P3;')

    def loops(name, body, last):
        """rows x columns of quads; `last` emits the final instruction of the inner loop"""
        lsetup(1, name + '_o', name + '_oe')
        a.label(name + '_o'); spl('P3', 0x24)
        lsetup(0, name + '_i', name + '_ie')
        a.label(name + '_i'); body()
        a.label(name + '_ie'); last()
        spl('P3', 0x20)

    def site(p, g, last=False):
        ldx('R0', p); a.sub('R0', 'R0', 'R6'); a.mul('R0', g); a.asr('R0', 14); a.add('R0', 'R6', 'R0')
        mx('R0', 'R0', 'R4'); mn('R0', 'R0', 'R3')
        if not last:
            stp(p, 'R0')

    a.data(stock_fn[:PRO])
    sps(0x20, 'R3')
    a.li('R0', 0x4000)
    a.cmp('R1', '<=', 0); a.if_cc('ret')
    a.cmp('R4', '<', 1); a.if_cc('ret')
    a.mov('P3', 'R1'); raw([0x6800 | 4 << 3 | 4], 'P4 = 0x4 (X);')
    a.li('R3', 0x3fff); a.li7('R4', 0)
    a.cmp('R5', '==', 'R0'); a.if_cc('gone')
    a.cmp('R2', '==', 'R0'); a.if_cc('gen')
    a.cmp('R7', '==', 'R0'); a.if_cc('gen')
    a.add7('R0', 1); a.cmp('R5', '==', 'R0'); a.if_cc('hl')  # the BF547 asks only when red and blue gains are not 1.0
    a.mov('R3', 'R4')                                        # no gain is 1.0: the stock code writes zeros (upper clamp 0)
    a.label('gen')                                           # every site times its gain (a gain of 1.0 changes nothing)
    loops('g', lambda: (site('P2', 'R2'), site('P1', 'R5'), site('P5', 'R5'), site('P0', 'R7', True)), lambda: stp('P0', 'R0'))
    step('P2'); step('P1'); step('P5'); a.label('g_oe'); step('P0')
    a.jump_s('ret')
    a.label('gone')                                          # green gain 1.0: red and blue only (the usual stock path)
    loops('b', lambda: (site('P2', 'R2'), site('P0', 'R7', True)), lambda: stp('P0', 'R0'))
    step('P2'); a.label('b_oe'); step('P0')
    a.label('ret')
    raw([0x05a3], '(R7:4, P5:3) = [SP++];'); a.rts()

    a.label('hl')
    raw([0x3107], 'R0 = RETS;'); sps(0x28, 'R0')
    a.li('R5', T_RAW)

    def hbody():
        ldx('R0', 'P2'); ldx('R1', 'P0')
        a.sub('R4', 'R0', 'R6'); a.mul('R4', 'R2'); a.asr('R4', 14)
        a.sub('R3', 'R1', 'R6'); a.mul('R3', 'R7'); a.asr('R3', 14)
        a.cmp('R5', '<=', 'R1'); mx('R1', 'R3', 'R4'); a.movcc('R3', 'R1')
        a.cmp('R5', '<=', 'R0'); mx('R0', 'R4', 'R3'); a.movcc('R4', 'R0')
        a.add('R1', 'R4', 'R3'); a.asr('R1', 1)
        a.mov('P3', 'R3')
        a.mov('R0', 'R4'); a.call('knee'); stp('P2', 'R0')
        a.mov('R0', 'P3'); a.call('knee'); stp('P0', 'R0')
        ldx('R0', 'P1'); a.call('gknee'); stp('P1', 'R0')
        ldx('R0', 'P5'); a.call('gknee')
    loops('h', hbody, lambda: stp('P5', 'R0'))
    step('P2'); step('P1'); step('P5'); a.label('h_oe'); step('P0')
    spl('R0', 0x28); raw([0x3838], 'RETS = R0;')
    a.jump_s('ret')

    a.label('gknee')                                         # green: R0 raw, R1 = (R + B) / 2
    a.cmp('R5', '<=', 'R0'); a.sub('R0', 'R0', 'R6'); mx('R4', 'R0', 'R1'); a.movcc('R0', 'R4')
    a.label('knee')                                          # R0 -> knee(R0) + black, 0..0x3fff; uses R3, R4
    for k, c, out in ((K1, C1, 'kn2'), (K2P, C2, 'kfin')):
        a.li('R4', k); a.cmp('R0', '<=', 'R4'); a.if_cc('kfin')
        a.sub('R3', 'R0', 'R4'); a.li('R4', c); a.mul('R3', 'R4'); a.asr('R3', 15); a.sub('R0', 'R0', 'R3')
    a.label('kfin')
    a.add('R0', 'R0', 'R6'); a.li('R4', 0x3fff); mn('R0', 'R0', 'R4'); a.li7('R4', 0); mx('R0', 'R0', 'R4'); a.rts()
    code = a.assemble(); n = a.verify()
    assert len(code) <= WB_SIZE, len(code)
    return code + bytes(WB_SIZE - len(code)), n, len(code)



# ------------------------------------------------------------------ BF547: switch, and the same thing for the small picture
BASE = 0x20000
REG_A = (0x35c40, 0x35d7c)                       # acq_ctor_dup: hl_line
REG_B = (0x7e89c, 0x7e9d8)                       # ptp_responder_ctor_dup: hl_cur, hl_end, knee
END_SITE = 0xb023c                               # thumbproc_compute_awb: CALL acqrec_signal_flag_5e8 ("gains ready"), R0 = record
FLAG5E8, LINE, LINE_MONO = 0x372d0, 0xafa24, 0xafb2a
REG_C = (0x473be + 2, 0x474e8)                   # prodtest_page_ctor_dup: hl_q, hl_end, hl_g
G_SITE = 0x39ff2                                 # fsf_job_fill_fileinfo: R0 = W[P2 + 0xb4] (Z), the green gain for the BF561; P3 = record
T_TH = 0x3c00                                    # small picture: clipped when shaded value / 4 >= this
STEP_NAME = '第 51 步：高光重建（这张照片用的是暗部高光细节的色调表时：溢出的绿色用红蓝补回，多出的一档压进白点以内；缩略图同样处理）'


def thumb(src, shade, gr, gb):
    """the small picture's three channel values (16 bit) of hl_line; src H x W x 3 u16, shade u8"""
    u = np.minimum((np.asarray(src, np.int64) * shade) >> 6, 0xffff) >> 2
    R, G, B = (u[..., 0] * gr) >> 14, u[..., 1], (u[..., 2] * gb) >> 14
    B = np.where(u[..., 2] >= T_TH, np.maximum(B, R), B)
    R = np.where(u[..., 0] >= T_TH, np.maximum(R, B), R)
    G = np.where(u[..., 1] >= T_TH, np.maximum(G, (R + B) >> 1), G)
    return np.stack([np.clip(knee(v), 0, 0x3fff) << 2 for v in (R, G, B)], -1)


def bf547_code(lt_cur, lt_line):
    import os, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from bfasm import Asm

    def helpers(a):
        R = lambda r: int(r[1])
        raw = lambda w, t: a._emit(2 * len(w), lambda pc: list(w), t)
        mx = lambda d, x, y: raw([0xc407, R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MAX ({x}, {y});')
        mn = lambda d, x, y: raw([0xc407, 0x4000 | R(d) << 9 | R(x) << 3 | R(y)], f'{d} = MIN ({x}, {y});')
        return raw, mx, mn
    b = Asm(REG_B[0]); raw, mx, mn = helpers(b)
    b.label('hl_cur'); b.data(bytes(4))                      # 1 = the picture being made gets the reconstruction
    b.label('kn')                                            # R0 -> min(knee(R0), 0x3fff) * 4, at least 0; uses R1, R7
    for k, c in ((K1, C1), (K2P, C2)):
        b.li('R1', k); b.cmp('R0', '<=', 'R1'); b.if_cc('kfin')
        b.sub('R7', 'R0', 'R1'); b.li('R1', c); b.mul('R7', 'R1'); b.asr('R7', 15); b.sub('R0', 'R0', 'R7')
    b.label('kfin')
    b.li('R1', 0x3fff); mn('R0', 'R0', 'R1'); b.li7('R1', 0); mx('R0', 'R0', 'R1'); b.shl('R0', 2); b.rts()
    b.label('hlpix')                                         # R4, R5, R6 = shaded r, g, b (14 bit), P1 = obj -> rebuilt, knee, x 4
    b.link(0)
    b.li('R7', T_TH)
    b.ld32('R0', 'P1', 0x42b0); b.mov('R2', 'R4'); b.mul('R2', 'R0'); b.asr('R2', 14)
    b.ld32('R0', 'P1', 0x42b8); b.mov('R3', 'R6'); b.mul('R3', 'R0'); b.asr('R3', 14)
    b.cmp('R7', '<=', 'R6'); mx('R0', 'R3', 'R2'); b.movcc('R3', 'R0')
    b.cmp('R7', '<=', 'R4'); mx('R0', 'R2', 'R3'); b.movcc('R2', 'R0')
    b.add('R1', 'R2', 'R3'); b.asr('R1', 1)
    b.cmp('R7', '<=', 'R5'); mx('R0', 'R5', 'R1'); b.movcc('R5', 'R0')
    for src, dst in (('R2', 'R4'), ('R5', 'R5'), ('R3', 'R6')):
        b.mov('R0', src); b.call('kn'); b.mov(dst, 'R0')
    b.unlink(); b.rts()
    b.assemble()

    c = Asm(REG_C[0])
    # hl_c: P0 = record, R3 = 1 on entry -> R3 = 0 unless the contrast byte the image chip gets is a 暗部高光细节 table
    # (1 = 开启, 20..44 = the 2x levels; looks are 45 and up). Uses R1, R2.
    c.label('hl_c')
    c.ldb('R1', 'P0', 0x136, signed=True); c.cmp('R1', '==', 1); c.if_cc('c_r')
    c.add7('R1', -20); c.li('R2', 25); c.cmp('R1', '<u', 'R2'); c.if_cc('c_r')
    c.li('R3', 0)
    c.label('c_r'); c.rts()

    def gains_ok(ld, offs):                                  # green gain 1.0, red and blue not, else R3 = 0
        c.li('R3', 1); c.li('R2', 0x4000)
        for off, want in zip(offs, (False, True, False)):
            ld('R1', off); c.cmp('R1', '==', 'R2'); c.if_cc('g%d' % len(c.items), neg=not want); c.li('R3', 0); c.label('g%d' % (len(c.items) - 2))
    # in the place of CALL acqrec_signal_flag_5e8 at the end of thumbproc_compute_awb: R0 = record (kept), P3 = thumbproc,
    # its gains (+0x42b0, s32) final. The small picture is made next; it gets the reconstruction when the JPG will.
    c.label('hl_end')
    c.link(0); c.mov('P0', 'R0')
    gains_ok(lambda r, off: c.ld32(r, 'P3', off), (0x42b0, 0x42b4, 0x42b8))
    c.call('hl_c')
    c.ld32('R1', 'P0', 0xc); c.cmp('R1', '==', 0); c.li('R1', 0); c.movcc('R3', 'R1')               # no JPG is written
    c.li('P1', b.labels['hl_cur']); c.st32('P1', 0, 'R3')
    c.unlink(); c.jump_l(FLAG5E8)
    # in the place of "R0 = W[P2 + 0xb4] (Z)" in fsf_job_fill_fileinfo (P3 = record, gains u16 at +0x40c / 0x414 / 0x41c):
    # the green gain for the image chip, + 1 = reconstruction
    c.label('hl_g')
    c.link(0x10); c.st32('FP', -4, 'R1'); c.st32('FP', -8, 'R2'); c.st32('FP', -12, 'R3'); c.st32('FP', -16, 'P0')
    c.mov('P0', 'P3')
    gains_ok(lambda r, off: c.ldw(r, 'P0', off), (0x40c, 0x414, 0x41c))
    c.call('hl_c'); c.ldw('R0', 'P0', 0x414); c.add('R0', 'R0', 'R3')
    c.ld32('R1', 'FP', -4); c.ld32('R2', 'FP', -8); c.ld32('R3', 'FP', -12); c.ld32('P0', 'FP', -16)
    c.unlink(); c.rts()
    c.assemble()

    a = Asm(REG_A[0]); raw, mx, mn = helpers(a)
    a.label('hl_line')                                       # entry of thumb_line_to_rgb: R0 obj, R1 line
    a.li('P0', b.labels['hl_cur']); a.ld32('R3', 'P0', 0); a.cmp('R3', '==', 0); a.if_cc('hn', neg=True)
    a.jump_l(lt_line)
    a.label('hn')
    a.push(4, 3); a.link(0x10)
    a.mov('P1', 'R0')
    a.li('R2', 1920); a.mul('R1', 'R2'); a.ld32('R2', 'P1', 0x4208); a.add('R1', 'R1', 'R2')
    raw([0x3409], 'I1 = R1;'); a.mov('P4', 'R1'); a.mov('P0', 'R1')
    a.li('R0', 0x2580); a.add('R0', 'R0', 'R2'); a.mov('P5', 'R0')
    a.li('R0', 0x2940); a.add('R0', 'R0', 'R2'); a.st32('FP', -4, 'R0')
    a.li('R0', 320); a.st32('FP', -8, 'R0')
    a.label('px')
    a.li('R1', 0xffff)
    for i, r in enumerate(('R4', 'R5', 'R6')):               # shaded value, at most 0xffff, / 4
        a.ldw(r, 'P4', 2 * i); a.ldb('R0', 'P5', i); a.mul(r, 'R0'); a.lsr(r, 6); mn(r, r, 'R1'); a.lsr(r, 2)
    a.call(b.labels['hlpix'])
    a.mov('R0', 'P1'); a.li('R1', 0x42cc); a.add('R0', 'R0', 'R1'); a.mov('P2', 'R0')
    a.li('R7', 3)
    a.label('ch')
    a.ld32('R1', 'P2', 0); a.mul('R1', 'R4'); a.ld32('R0', 'P2', 4); a.mul('R0', 'R5'); a.add('R1', 'R1', 'R0')
    a.ld32('R0', 'P2', 8); a.mul('R0', 'R6'); a.add('R1', 'R1', 'R0'); a.add7('P2', 12)
    a.li7('R0', 0); mx('R1', 'R1', 'R0'); a.asr('R1', 18); a.li('R0', 0x7ff); mn('R1', 'R1', 'R0')
    a.ld32('R0', 'FP', -4); a.add('R1', 'R1', 'R0'); a.mov('R3', 'P2'); a.mov('P2', 'R1'); a.ldb('R1', 'P2', 0); a.mov('P2', 'R3')
    a.stb('P0', 0, 'R1'); a.add7('P0', 1)
    a.add7('R7', -1); a.cmp('R7', '==', 0); a.if_cc('ch', neg=True)
    a.add7('P4', 6); a.add7('P5', 3)
    a.ld32('R0', 'FP', -8); a.add7('R0', -1); a.st32('FP', -8, 'R0'); a.cmp('R0', '==', 0); a.if_far('px', neg=True)
    a.jump_l(LINE_MONO)                                      # the stock tail: monochrome pass if asked, UNLINK, restore, RTS
    return a, b, c


def build(base_mod, out_mod):
    import json, os, struct, sys
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import bf561
    from bfasm import Asm
    from infocells import call_target
    from pixopts import ROOT, built_image, put
    import thumbpair as tp
    m = json.load(open(base_mod)); img = built_image(m)
    stock = open(os.path.join(ROOT, 'work', 'unpacked', 'BF547'), 'rb').read()
    at = lambda x, k: bytes(img[x - BASE:x - BASE + k])
    lt_line = call_target(img, LINE); assert lt_line == tp.REG[0], hex(lt_line)
    lt_cur = tp.REG2[0]
    assert call_target(img, END_SITE) == FLAG5E8 and at(END_SITE, 4) == stock[END_SITE - BASE:END_SITE - BASE + 4]
    a, b, c3 = bf547_code(lt_cur, lt_line)
    spans = [(int(p['addr'], 16), int(p['addr'], 16) + len(p['new']) // 2) for p in m['patches'] if p['file'] == 'BF547']
    n = 0
    for (lo, hi), c, nm in ((REG_A, a, 'hl_line：缩略图一行的高光重建'), (REG_B, b, 'hlpix / kn：补通道和压缩曲线'), (REG_C, c3, 'hl_q / hl_end / hl_g：这张照片要不要重建')):
        code = c.assemble(); n += c.verify(); assert lo + len(code) <= hi, (nm, len(code), hi - lo)
        assert all(q <= lo or p >= lo + len(code) for p, q in spans) and at(lo, len(code)) == stock[lo - BASE:lo - BASE + len(code)]
        for p, q in spans:                                    # nothing of the earlier steps calls into this space
            for x in range(p, q - 3, 2):
                h = struct.unpack_from('<H', img, x - BASE)[0]
                assert not (h >> 8 in (0xe2, 0xe3) and lo <= call_target(img, x) < hi), hex(x)
        m['patches'].append({'file': 'BF547', 'addr': hex(lo), 'orig': at(lo, len(code)).hex(), 'new': code.hex(),
                             'note': f'第 51 步：{nm}（{len(code)} 字节，没人调用的原厂代码 {lo:#x}–{hi:#x}）'})
        print(nm, len(code), 'of', hi - lo)

    def site(addr, fn, note, add=False):
        c = Asm(addr); fn(c); nb = c.assemble(); c.verify(); old = at(addr, len(nb))
        if add:
            m['patches'].append({'file': 'BF547', 'addr': hex(addr), 'orig': old.hex(), 'new': nb.hex(), 'note': '第 51 步：' + note})
        else:
            put(m, addr, old, nb, '第 51 步：' + note)
    site(LINE, lambda c: c.jump_l(a.labels['hl_line']), '缩略图逐行上色：先看要不要高光重建')
    site(END_SITE, lambda c: c.call(c3.labels['hl_end']), '白平衡增益定下来以后：记下缩略图要不要高光重建', add=True)
    assert at(G_SITE, 4) == stock[G_SITE - BASE:G_SITE - BASE + 4] == bytes.fromhex('50e45a00')
    site(G_SITE, lambda c: c.call(c3.labels['hl_g']), '发给图像芯片的绿色增益：要重建时写 0x4001', add=True)
    # ---- BF561: the four copies of Process_WB
    fw = os.path.join(ROOT, 'work', 'unpacked')
    fn = next(d[WB_ADDR[0] - a_:][:WB_SIZE] for o, a_, c, fl, d in bf561.blocks('bf0') if d is not None and a_ <= WB_ADDR[0] < a_ + c)
    new, n2, size = wb_code(fn)
    for core in ('bf0', 'bf1'):
        d = open(os.path.join(fw, 'BF561', core), 'rb').read()
        hits = [i for i in range(len(d) - WB_SIZE) if d[i:i + WB_SIZE] == fn]
        assert len(hits) == 2, (core, hits)
        for i, which in zip(hits, ('核 A', '核 B')):
            m['patches'].append({'file': f'BF561/{core}', 'offset': hex(i), 'orig': fn.hex(), 'new': new.hex(),
                                 'note': f'第 51 步：Process_WB（{core} {which}）：原厂各条路径结果不变；绿色增益 0x4001 时做高光重建（{size} / {WB_SIZE} 字节）'})
    m['name'] += '；' + STEP_NAME
    json.dump(m, open(out_mod, 'w'), ensure_ascii=False, indent=1)
    print(n, '+', n2, 'instructions verified; wrote', out_mod)


if __name__ == '__main__':
    import sys
    if len(sys.argv) != 3:
        raise SystemExit('python3 tools/hlrec.py BASE.json OUT.json')
    build(sys.argv[1], sys.argv[2])
