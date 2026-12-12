#!/usr/bin/env python3
"""Print the structure of every file in the unpacked LUTS archive of the M9 firmware (1.216).

  python3 -I tools/luts.py work/unpacked/LUTS            all files
  python3 -I tools/luts.py work/unpacked/LUTS -v         also print long tables in full

Every file is described as a list of fields (offset, size, name, value). At the end of each file the
tool checks that the fields cover every byte exactly once; bytes no field explains are listed as
"unknown". Layouts and the code that reads them are documented in docs/luts-formats.md.
All values are little-endian (Blackfin) except the ICC profiles, which are big-endian by definition.
"""
import os, struct, sys

VERBOSE = False


class Layout:
    def __init__(self, path, data):
        self.path, self.d, self.fields = path, data, []

    def add(self, off, size, name, value=''):
        self.fields.append((off, size, name, value))

    def scalar(self, off, fmt, name, note=''):
        v = struct.unpack_from('<' + fmt, self.d, off)[0]
        txt = ('0x%x (%d)' % (v, v)) if isinstance(v, int) else ('%g' % v)
        self.add(off, struct.calcsize(fmt), name, txt + (('  ' + note) if note else ''))
        return v

    def array(self, off, fmt, count, name, note='', show=8):
        size = struct.calcsize('<%d%s' % (count, fmt))
        v = struct.unpack_from('<%d%s' % (count, fmt), self.d, off) if count else ()
        lim = len(v) if VERBOSE else show
        txt = ', '.join(('%g' % x) if isinstance(x, float) else str(x) for x in v[:lim])
        if len(v) > lim:
            txt += ', ...'
        self.add(off, size, '%s[%d] %s' % (fmt, count, name), '[' + txt + ']' + (('  ' + note) if note else ''))
        return v

    def text(self, off, size, name):
        s = self.d[off:off + size].split(b'\0')[0]
        self.add(off, size, 'char[%d] %s' % (size, name), repr(s.decode('latin1')))

    def winpath(self, off, size, name):
        # embedded Windows paths of the source data files; only the file name is printed
        s = self.d[off:off + size].split(b'\0')[0].decode('latin1')
        self.add(off, size, 'char[%d] %s' % (size, name), '"...\\%s"' % s.split('\\')[-1] if s else '(empty)')

    def fill(self, off, size, name='padding'):
        b = self.d[off:off + size]
        kind = ('0x%02x' % b[0]) if b and b.count(b[:1]) == len(b) else 'mixed'
        self.add(off, size, name, '%d bytes of %s' % (size, kind))

    def report(self):
        print('=' * 100)
        print('%s  (%d bytes)' % (self.path, len(self.d)))
        cover = bytearray(len(self.d))
        overlap = 0
        for off, size, name, value in sorted(self.fields, key=lambda f: (f[0], -f[1])):
            print('  %08x %8d  %-44s %s' % (off, size, name, value))
            for i in range(off, min(off + size, len(self.d))):
                overlap += cover[i]
                cover[i] = 1
            if off + size > len(self.d):
                print('  !! field runs past end of file by %d bytes' % (off + size - len(self.d)))
        gaps, i = [], 0
        while i < len(cover):
            if not cover[i]:
                j = i
                while j < len(cover) and not cover[j]:
                    j += 1
                gaps.append((i, j))
                i = j
            else:
                i += 1
        for a, b in gaps:
            print('  %08x %8d  %-44s %s' % (a, b - a, 'unknown', self.d[a:min(b, a + 16)].hex()))
        known = sum(cover)
        print('  coverage: %d of %d bytes explained, %d unknown, %d overlapping -> %s' % (
            known, len(self.d), len(self.d) - known, overlap,
            'OK' if known == len(self.d) and not overlap else 'INCOMPLETE'))
        return known == len(self.d) and not overlap


# ---------------------------------------------------------------------------------------------- CCD

def p_create(L):
    L.text(0, len(L.d), 'creation date and time, ASCII "dd.mm.yyyy \\r\\nhh:mm\\r\\n"')


def p_blemish(L):
    d = L.d
    L.array(0, 'H', 2, 'unknown (both equal the body length)')
    n = L.scalar(4, 'I', 'body length = file size - 8 (LoadBlemishDataL3_len)')
    L.scalar(8, 'H', 'version major (must be 1)')
    L.scalar(0xa, 'H', 'version minor (must be 2)')
    L.scalar(0xc, 'I', 'unknown (not read by BF561)')
    npt = L.scalar(0x10, 'H', 'nPoints: single-pixel defects')
    nca = L.scalar(0x12, 'H', 'nColumnsA: column defects, list 1')
    ncb = L.scalar(0x14, 'H', 'nColumnsB: column defects, list 2')
    nrw = L.scalar(0x16, 'H', 'nRows: row defects')
    ncl = L.scalar(0x18, 'H', 'nClusters')
    L.scalar(0x1a, 'H', 'unknown (not read by BF561)')
    L.scalar(0x1c, 'I', 'unknown (not read by BF561)')
    L.fill(0x20, 8, 'MSVC heap fill')
    o = 0x28
    L.array(o, 'H', 2 * npt, 'points (x, y) pairs', show=8); o += 4 * npt
    L.array(o, 'H', 3 * nca, 'column list 1 (x, y0, y1) triples'); o += 6 * nca
    L.array(o, 'H', 3 * ncb, 'column list 2 (x, y0, y1) triples'); o += 6 * ncb
    L.array(o, 'H', 3 * nrw, 'row list (y, x0, x1) triples [inferred order]'); o += 6 * nrw
    words = n // 2 - 2 * npt - 3 * (nca + ncb + nrw) - 16
    start = o
    for i in range(ncl):
        x, y, w, h = struct.unpack_from('<4H', d, o)
        nm = (w * h + 15) // 16
        if VERBOSE or i < 4:
            L.array(o, 'H', 4 + nm, 'cluster %d (x, y, w, h, mask words)' % i)
        else:
            L.add(o, 8 + 2 * nm, 'cluster %d' % i, 'x=%d y=%d %dx%d mask=%s' % (
                x, y, w, h, struct.unpack_from('<%dH' % nm, d, o + 8)))
        o += 8 + 2 * nm
    if (o - start) // 2 != words:
        print('  !! cluster words %d, header formula gives %d' % ((o - start) // 2, words))


def p_lin(L):
    n = L.scalar(0, 'H', 'number of points [inferred]')
    L.array(2, 'H', 2 * n, '(x, y) points [inferred]; no reader found')


def p_wref(L):
    v = L.scalar(0, 'I', 'version (must be 3)')
    nx = L.scalar(4, 'I', 'grid columns nx')
    ny = L.scalar(8, 'I', 'grid rows ny')
    L.scalar(0xc, 'I', 'cell width in 2x2 Bayer quads (16 -> 32 px)')
    L.scalar(0x10, 'I', 'cell height in quads')
    L.scalar(0x14, 'I', 'grid x origin in quads')
    L.scalar(0x18, 'I', 'grid y origin in quads')
    L.array(0x1c, 'I', 4, 'per-channel reference levels [inferred]')
    cnt = nx * ny * 4
    vals = struct.unpack_from('<%dH' % cnt, L.d, 0x2c)
    L.add(0x2c, 2 * cnt, 'u16[%d][%d][4] white reference' % (ny, nx),
          'min %d max %d; gain = 2^28 / v (Q13), 32768 = gain 1.0' % (min(vals), max(vals)))


# ------------------------------------------------------------------------------------------ PROCESS

def p_process_luts(L):
    d = L.d
    h = struct.unpack_from('<13I', d, 0)
    names = ['version (must be 13)', 'offset of tone LUTs', 'offset of colour matrix pairs',
             'offset of DNG colour matrices', 'offset of sharpening tables', 'end of sharpening tables',
             'number of tone LUTs', 'bytes per tone LUT', 'unknown (0)', 'ISO block stride in words',
             'offset of ISO section', 'offset of dual-output row table', 'offset of weight table']
    for i, nm in enumerate(names):
        L.scalar(4 * i, 'I', 'hdr[%d] %s' % (i, nm))
    L.fill(0x34, 0x18, 'MSVC 0xcc padding')
    # The BF561 (LoadLutDataL3) copies these blocks into g_L2Parameter ("L2" below):
    #   0x4c..0x60 -> L2+0x7b4, 0x60..0xac -> L2+0x1e4, 0xac..0x200 -> L2+0x88,
    #   0x200..0x5f0 -> L2+0x268, 0x5f0..0x6fc -> L2+0x66c, 0x6fc..0x770 -> L2+0x7c8,
    #   0x770..0x8dc -> gsm, 0x8dc..0x998 -> gcl
    L.array(0x4c, 'I', 5, 'L2+0x7b4: ?, LUT stride, mono-matrix row, ?, matrices per group')
    L.array(0x60, 'I', 3, 'L2+0x1e4: unknown parameters')
    L.fill(0x6c, 0x40, 'MSVC 0xcc padding (also copied to L2+0x1f0)')
    # ISO section (hdr[10]), 4 blocks of 22 words, copied to L2+0x88
    o = h[10]
    n = L.scalar(o, 'I', 'L2+0x88: ISO count')
    L.array(o + 4, 'I', n, 'L2+0x8c: ISO speeds'); L.fill(o + 4 + 4 * n, 88 - 4 - 4 * n, 'MSVC 0xcc padding')
    for k, nm in enumerate(['L2+0xe0: black level per ISO; LoadISODataL1 -> W[L2+0x7c]',
                            'L2+0x134: per-ISO value; LoadISODataL1 -> L2+0x80',
                            'L2+0x188: per-ISO value; LoadISODataL1 -> L2+0x84']):
        b = o + 88 + 84 * k
        L.array(b, 'I', n, nm, show=13); L.fill(b + 4 * n, 84 - 4 * n, 'MSVC 0xcc padding')
    # 0x200: 1008 bytes -> L2+0x268
    L.array(0x200, 'I', 3, 'L2+0x268: unknown parameters')
    for r in range(5):
        L.array(0x20c + 52 * r, 'I', 13, 'L2+0x274: param A [sharpness %d][ISO]; Set -> L2+0x238' % r, show=13)
    for r in range(5):
        L.array(0x310 + 52 * r, 'I', 13, 'L2+0x378: param B [sharpness %d][ISO]; Set -> L2+0x23c' % r, show=13)
    L.array(0x414, 'I', 13, 'L2+0x47c: mode per ISO; Set -> L2+0x260', show=13)
    L.array(0x448, 'f', 13, 'L2+0x4b0: per-ISO float, no reader found', show=13)
    L.array(0x47c, 'I', 13, 'L2+0x4e4: per-ISO value; Set -> W[L2+0x264]', show=13)
    L.array(0x4b0, 'I', 13, 'L2+0x518: per-ISO value; Set -> W[L2+0x266]', show=13)
    L.scalar(0x4e4, 'I', 'L2+0x54c: placeholder, overwritten with hdr[5]')
    L.scalar(0x4e8, 'I', 'L2+0x550: unknown')
    L.scalar(0x4ec, 'f', 'L2+0x554: unknown')
    L.array(0x4f0, 'B', 256, 'L2+0x558: unknown u8 curve', show=24)
    # 0x5f0: 268 bytes -> L2+0x66c
    L.scalar(0x5f0, 'I', 'L2+0x66c: unknown')
    L.scalar(0x5f4, 'I', 'L2+0x670: entries per sharpening table')
    for r in range(5):
        L.array(0x5f8 + 52 * r, 'I', 13, 'L2+0x674: sharpening mode [sharpness %d][ISO]; Set -> L2+0x658' % r, show=13)
    # 0x6fc: 116 bytes -> L2+0x7c8 (dual-output correction)
    L.array(0x6fc, 'I', 3, 'L2+0x7c8: dual-output parameters')
    L.array(0x708, 'f', 13, 'L2+0x7d4: dual-output factor per ISO; -> L2+0x83c', show=13)
    L.array(0x73c, 'f', 7, 'L2+0x808: unused slots (-1.0)')
    L.fill(0x758, 4, 'MSVC 0xcc padding (L2+0x824)')
    L.array(0x75c, 'd', 2, 'L2+0x828: unknown doubles')
    L.scalar(0x76c, 'I', 'L2+0x838: unknown')
    # 0x770..0x998: copied to gsm (364 B) and gcl (188 B); no BF561 code reads them
    L.scalar(0x770, 'f', 'generator parameter (gsm)')
    L.array(0x774, 'I', 3, 'generator parameters: height 3516, 300, 123456')
    L.fill(0x780, 4, 'MSVC 0xcc padding')
    L.array(0x784, 'd', 9, 'camera matrix (double) [inferred]')
    L.array(0x7cc, 'd', 9, 'XYZ->RGB matrix 1 (sRGB-like) [inferred]')
    L.array(0x814, 'd', 9, 'XYZ->RGB matrix 2 (Adobe RGB-like) [inferred]')
    L.array(0x85c, 'd', 9, 'XYZ->RGB matrix 3 (ECI-RGB?) [inferred]')
    L.array(0x8a4, 'd', 9, 'DNG ColorMatrix1 (double), crosses into gcl at 0x8dc')
    L.array(0x8ec, 'd', 9, 'DNG ColorMatrix2 (double)')
    L.array(0x934, 'I', 2, 'EXIF illuminants (17 = Std A, 21 = D65)')
    L.array(0x93c, 'd', 3, 'luma weights (Rec.709)')
    L.scalar(0x954, 'I', 'count of saturation factors')
    L.fill(0x958, 4, 'MSVC 0xcc padding')
    L.array(0x95c, 'd', 5, 'saturation factors')
    L.scalar(0x984, 'I', 'unknown (2)')
    L.array(0x988, 'I', 11, 'index list')
    # 0x998..0xb44: not copied by the BF561
    L.fill(0x9b4, 0x18, 'MSVC 0xcc padding')
    L.array(0x9cc, 'd', 9, 'alternative camera matrix (double), not copied by BF561')
    L.scalar(0xa14, 'I', 'count (5)')
    L.fill(0xa18, 4, 'MSVC 0xcc padding')
    L.array(0xa1c, 'd', 5, 'unknown doubles')
    L.array(0xa44, 'I', 6, 'zero')
    L.array(0xa5c, 'd', 11, 'unknown doubles')
    L.array(0xab4, 'I', 12, 'zero')
    L.scalar(0xae4, 'I', 'unknown (2)')
    L.array(0xae8, 'i', 18, 'index list (-1 = end)')
    L.fill(0xb30, 4, 'MSVC 0xcc padding')
    L.scalar(0xb34, 'd', 'unknown')
    L.scalar(0xb3c, 'I', 'unknown (1)')
    L.scalar(0xb40, 'I', 'unknown (checksum?)')
    # colour matrices: 11 entries of two 3x3 s16 matrices, Q13
    for i in range(11):
        L.array(h[2] + 36 * i, 'h', 18, 'colour matrix pair %d (2 x 3x3, Q13)' % i, show=18)
    for i in range(2):
        b = h[3] + 20 * i
        L.scalar(b, 'H', 'DNG matrix %d illuminant' % (i + 1))
        L.array(b + 2, 'h', 9, 'DNG ColorMatrix%d x10000' % (i + 1), show=9)
    for i in range(h[6]):
        # u8[2048]: 11-bit index (colour-matrix output, clamped 0..0x7ff) -> 8-bit value; see bf0
        # ASMExecuteColorMatrix_10 0xffa0109c..0xffa010ee (B[LUT + v] byte loads).
        t = d[h[1] + h[7] * i:h[1] + h[7] * (i + 1)]
        L.add(h[1] + h[7] * i, h[7], 'u8[2048] tone LUT %d (11-bit in, 8-bit out)' % i,
              't[0]=%d t[512]=%d t[1024]=%d t[2047]=%d monotonic=%s' % (
                  t[0], t[512], t[1024], t[2047], all(t[j] <= t[j + 1] for j in range(len(t) - 1))))
    n = (h[5] - h[4]) // 4100
    for i in range(n):
        t = struct.unpack_from('<2050h', d, h[4] + 4100 * i)
        L.add(h[4] + 4100 * i, 4100, 's16[2050] sharpening table ISO#%d' % i, 'min %d max %d' % (min(t), max(t)))
    rows = struct.unpack_from('<3516H', d, h[11])
    L.add(h[11], 7032, 'u16[3516] dual-output row -> pattern index', 'values %d..%d' % (min(rows), max(rows)))
    L.add(h[11] + 7032, 300 * 1024, 'u8[300][1024] dual-output 0/1 pattern', 'ones: %d' % d[h[11] + 7032:h[11] + 7032 + 307200].count(1))
    o = h[12]
    L.array(o, 'I', 8, 'weight table: levels and sizes')
    L.array(o + 32, 'I', 8, 'weight table: unknown list')
    o += 64
    nrec = (len(d) - o) // 16
    L.add(o, 16 * nrec, 'u32[%d][4] weight records' % nrec, 'blocks of 512/256/128/64/32 records; first %s' % (
        struct.unpack_from('<4I', d, o),))
    tail = len(d) - (o + 16 * nrec)
    if tail:
        L.array(o + 16 * nrec, 'I', tail // 4, 'truncated last record (file ends 4 bytes early)')


def p_wbparam(L):
    d = L.d
    L.scalar(0, 'I', 'version/count (9)')
    L.array(4, 'f', 5, 'parameters')
    L.array(0x18, 'H', 4, 'flags')
    L.array(0x20, 'f', 7, 'parameters (last two: 5800 K, 13500 K)')
    # 130-byte string buffer that holds only 5 stale bytes; shown as hex, never as text
    L.add(0x3c, 5, 'u8[5] stale bytes of an unused string buffer', L.d[0x3c:0x41].hex())
    L.fill(0x41, 0x7d, 'zero (rest of the string buffer)')
    L.winpath(0xbe, 128, 'source spectral measurement file')
    L.winpath(0x13e, 128, 'source reference file')
    L.fill(0x1be, 0xe, 'zero')
    L.array(0x1cc, 'H', 4, 'unknown (12, 12, 2, 2)')
    n = L.scalar(0x1d4, 'I', 'number of WB presets')
    o = 0x1d8
    for nm in ['preset gain 1 (Q14)', 'preset gain 2 (Q14, 0x4000 = 1.0)', 'preset gain 3 (Q14)', 'preset colour temperature K']:
        L.array(o, 'I', n, nm, show=n); o += 4 * n
    L.scalar(o, 'I', 'zero'); o += 4
    L.scalar(o, 'I', 'unknown (1)'); o += 4
    m = L.scalar(o, 'I', 'curve length N'); o += 4
    L.scalar(o, 'f', 'unknown'); o += 4
    for nm in ['curve A', 'curve B', 'curve C']:
        L.array(o, 'f', m, nm); o += 4 * m
    L.array(o, 'I', m, 'colour temperature K per curve entry'); o += 4 * m
    L.fill(o, 0xa58 - o, 'zero'); o = 0xa58
    L.array(o, 'f', 6, 'parameters'); o += 24
    L.array(o, 'I', 2, 'unknown (9, 0)'); o += 8
    w = L.scalar(o, 'I', 'map width'); hh = L.scalar(o + 4, 'I', 'map height')
    L.array(o + 8, 'I', 2, 'unknown (404, 407)')
    L.scalar(o + 16, 'f', 'unknown')
    o += 20
    L.add(o, w * hh, 'u8[%d][%d] chroma weight map [inferred]' % (hh, w), 'values %d..%d' % (min(d[o:o + w * hh]), max(d[o:o + w * hh])))
    o += w * hh
    k = L.scalar(o, 'I', 'table length'); o += 4
    L.array(o, 'I', k, 'colour temperature K'); o += 4 * k
    L.array(o, 'f', k, 'table X'); o += 4 * k
    L.array(o, 'f', k, 'table Y'); o += 4 * k
    L.array(o, 'I', (len(d) - o) // 4, 'unknown (1, then colour temperatures K)', show=10)


def p_lens(L):
    d = L.d
    h = struct.unpack_from('<9I', d, 0)
    for i, nm in enumerate(['version (must be 10)', 'number of lens records', 'rows per record (A)',
                            'columns per row (B)', 'number of polynomial sets', 'number of triplets',
                            'offset of polynomial sets', 'unknown (= hdr[6] + 18*hdr[4])',
                            'unknown (= hdr[7] + 12*hdr[5])']):
        L.scalar(4 * i, 'I', 'hdr[%d] %s' % (i, nm))
    L.winpath(0x24, 256, 'source data-record file')
    L.winpath(0x124, 256, 'source colour-shading file')
    b = 0x224   # 624 bytes copied to g_L2Parameter+0x8a0
    L.array(b, 'I', 3, 'lens count, A, floats per polynomial set (-> L2+0x8a0)')
    m = d[b + 0xc:b + 0x10c]
    L.add(b + 0xc, 256, 'u8[256] lens code -> record index (0xff = none)',
          '%d codes mapped' % sum(1 for x in m if x != 0xff))
    L.array(b + 0x10c, 'I', 4, 'runtime pointers (overwritten by LoadVignettingDataL3)')
    L.array(b + 0x11c, 'I', 12, 'runtime state (stale)')
    L.array(b + 0x14c, 'I', 8, 'runtime state: f32, 1, grid nx, ny, cell w, h, origin x, y')
    m2 = d[b + 0x16c:b + 0x26c]
    L.add(b + 0x16c, 256, 'u8[256] lens code -> colour-shading table', 'max %d' % max(m2))
    L.scalar(b + 0x26c, 'I', 'words per colour-shading table')
    nrec, A, B = h[1], h[2], h[3]
    o = 0x494
    for i in range(nrec):
        key = struct.unpack_from('<I', d, o)[0]
        g = struct.unpack_from('<%dH' % (A * (2 + 2 * B)), d, o + 4)
        polys = sorted(set(g[k * (2 + 2 * B) + 1] for k in range(A)))
        if VERBOSE or i < 2:
            L.add(o, 4, 'lens record %d key' % i, '0x%x' % key)
            L.array(o + 4, 'H', A * (2 + 2 * B), 'record %d: %d x (a, poly, %d x (b, triplet))' % (i, A, B), show=30)
        else:
            L.add(o, 620, 'lens record %d' % i, 'key 0x%x, polynomial sets %s' % (key, polys))
        o += 4 + 2 * A * (2 + 2 * B)
    L.add(o, 72 * h[4], 'f32[%d][18] polynomial sets' % h[4], 'first %s' % (struct.unpack_from('<6f', d, o),))
    o += 72 * h[4]
    L.add(o, 12 * h[5], 'f32[%d][3] triplets' % h[5], 'first %s' % (struct.unpack_from('<3f', d, o),))
    o += 12 * h[5]
    words = struct.unpack_from('<I', d, b + 0x26c)[0]
    i = 0
    while o + 4 * words <= len(d):
        name = d[o:o + 256].split(b'\0')[0].decode('latin1').split('\\')[-1]
        L.add(o, 256, 'colour-shading table %d: source file name' % i, name)
        L.add(o + 256, 4 * 36852, 'f32[2][111][166] colour-shading planes', '')
        L.add(o + 256 + 4 * 36852, 4 * 143, 'f32[11][13] scalar table', '')
        o += 4 * words
        i += 1


# ------------------------------------------------------------------------------------------ ICC

def p_icc(L):
    d = L.d
    size, cmm, ver = struct.unpack_from('>I4sI', d, 0)
    L.add(0, 128, 'ICC header', 'size %d, CMM %r, version %x, class %r, space %r, PCS %r' % (
        size, cmm, ver, d[12:16], d[16:20], d[20:24]))
    n = struct.unpack_from('>I', d, 128)[0]
    L.add(128, 4, 'tag count (big-endian)', str(n))
    seen = set()
    for i in range(n):
        sig, off, sz = struct.unpack_from('>4sII', d, 132 + 12 * i)
        L.add(132 + 12 * i, 12, 'tag table entry %d' % i, '%s at %d, %d bytes' % (sig.decode(), off, sz))
        if (off, sz) in seen:
            continue
        seen.add((off, sz))
        L.add(off, sz, 'tag data %s' % sig.decode(), 'type %r' % d[off:off + 4])
        pad = (-sz) % 4
        if pad and off + sz + pad <= len(d):
            L.fill(off + sz, pad, 'tag alignment padding')


PARSERS = {
    'CCD/CREATE': p_create, 'PROCESS/CREATE': p_create, 'CCD/BLEMISH': p_blemish, 'CCD/LIN': p_lin,
    'CCD/WREF': p_wref, 'PROCESS/LUTS': p_process_luts, 'PROCESS/GAINMAP': p_wbparam, 'WBPARAM': p_wbparam,
    'PROCESS/LENS': p_lens, 'ICCPROF/sRGB': p_icc, 'ICCPROF/A-RGB': p_icc, 'ICCPROF/ECI-RGB': p_icc,
}


def main():
    global VERBOSE
    args = [a for a in sys.argv[1:] if a != '-v']
    VERBOSE = '-v' in sys.argv[1:]
    if len(args) != 1:
        raise SystemExit(__doc__)
    root = args[0]
    files = []
    for dp, _, fs in os.walk(root):
        for f in fs:
            files.append(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, '/'))
    ok = True
    for rel in sorted(files):
        data = open(os.path.join(root, rel), 'rb').read()
        L = Layout(rel, data)
        fn = PARSERS.get(rel)
        if fn:
            fn(L)
        else:
            print('(no parser for %s)' % rel)
        ok &= L.report()
    print('=' * 100)
    print('all files fully explained' if ok else 'SOME FILES HAVE UNEXPLAINED OR OVERLAPPING BYTES')
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
