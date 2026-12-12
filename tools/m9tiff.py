"""minimal TIFF/EXIF/DNG reader: tiff.ifds(buf, off) -> list of (ifd_name, {tag: value})"""
import struct, sys

TYPES = {1: ('B', 1), 2: ('s', 1), 3: ('H', 2), 4: ('I', 4), 5: ('II', 8), 6: ('b', 1), 7: ('B', 1), 8: ('h', 2),
         9: ('i', 4), 10: ('ii', 8), 11: ('f', 4), 12: ('d', 8), 13: ('I', 4)}


def read_ifd(b, base, off, e):
    n = struct.unpack_from(e + 'H', b, base + off)[0]
    tags = {}
    for i in range(n):
        p = base + off + 2 + 12 * i
        tag, typ, cnt = struct.unpack_from(e + 'HHI', b, p)
        if typ not in TYPES:
            continue
        fmt, sz = TYPES[typ]
        total = sz * cnt
        dp = p + 8 if total <= 4 else base + struct.unpack_from(e + 'I', b, p + 8)[0]
        if typ == 2:
            v = b[dp:dp + cnt].split(b'\0')[0].decode('latin1')
        elif typ in (5, 10):
            v = [struct.unpack_from(e + fmt, b, dp + 8 * k) for k in range(cnt)]
            v = [x[0] / x[1] if x[1] else 0 for x in v]
        elif typ == 7:
            v = ('undef', dp, cnt)
        else:
            v = list(struct.unpack_from(e + fmt * cnt, b, dp)) if cnt < 100000 else ('arr', dp, cnt, fmt)
        if isinstance(v, list) and len(v) == 1:
            v = v[0]
        tags[tag] = v
    nxt = struct.unpack_from(e + 'I', b, base + off + 2 + 12 * n)[0]
    return tags, nxt


def ifds(b, base=0):
    e = '<' if b[base:base + 2] == b'II' else '>'
    off = struct.unpack_from(e + 'I', b, base + 4)[0]
    out = []
    k = 0
    while off:
        t, off = read_ifd(b, base, off, e)
        out.append((f'IFD{k}', t)); k += 1
        for sub, name in ((0x8769, 'EXIF'), (0x8825, 'GPS')):
            if sub in t:
                out.append((name, read_ifd(b, base, t[sub], e)[0]))
        if 0x14a in t:
            subs = t[0x14a] if isinstance(t[0x14a], list) else [t[0x14a]]
            for j, s in enumerate(subs):
                out.append((f'SUB{j}', read_ifd(b, base, s, e)[0]))
    return out, e


def jpeg_exif(b):
    p = 2
    while p < len(b):
        mk, ln = b[p + 1], struct.unpack_from('>H', b, p + 2)[0]
        if mk == 0xe1 and b[p + 4:p + 10] == b'Exif\0\0':
            return p + 10
        p += 2 + ln
    return None
