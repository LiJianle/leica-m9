#!/usr/bin/env python3
"""Unpack and disassemble the BF561 programs of the M9 firmware.

The BF561 component (work/unpacked/BF561) holds two boot streams, bf0 (DP1) and bf1 (DP2), each with
a symbol map (bf0.map, bf1.map) that Leica left in the update file.

  python3 tools/bf561.py blocks bf0          list the boot-stream blocks
  python3 tools/bf561.py syms bf0            list the symbols (address, size, name), sorted
  python3 tools/bf561.py dis bf0 [out.dis]   disassemble every loaded code region, labelled with symbols

Boot stream (ADSP-BF561 loader format): a 4-byte global header 0xA00000DE, then blocks of
{u32 address, u32 byte count, u16 flags} followed by the data. Flag bit 0 = zero-fill (no data),
0x0010 = ignore (the 4-byte "DXE size" block), 0x0008 = init code run during boot, 0x8000 = final block.
Map records are 32 bytes: a 24-byte NUL-padded name (truncated by the tool that wrote it),
then u32 address and u32 size.
"""
import os, re, struct, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.environ.get('BF561_SRC') or os.path.join(ROOT, 'work', 'unpacked', 'BF561')
OBJDUMP = os.environ.get('OBJDUMP', '/opt/homebrew/opt/binutils/bin/objdump')

# Code-bearing memories of one BF561: core A and core B L1 instruction SRAM, shared L2, external SDRAM.
CODE = [(0xffa00000, 0xffa14000, 'core A L1 code'), (0xff600000, 0xff614000, 'core B L1 code'),
        (0xfeb00000, 0xfeb20000, 'L2 (shared)')]


def blocks(name):
    d = open(os.path.join(SRC, name), 'rb').read()
    if struct.unpack_from('<I', d, 0)[0] != 0xA00000DE:
        raise SystemExit('%s: not a BF561 boot stream' % name)
    o, out = 4, []
    while o + 10 <= len(d):
        addr, count, flags = struct.unpack_from('<IIH', d, o)
        data = None if flags & 1 else d[o + 10:o + 10 + count]
        out.append((o, addr, count, flags, data))
        o += 10 + (0 if flags & 1 else count)
    if o != len(d):
        raise SystemExit('%s: stream ends at %d, file is %d bytes' % (name, o, len(d)))
    return out


def image(name):
    """Memory contents after boot: {address: byte value} as a dict of contiguous runs."""
    mem = {}
    for _, addr, count, flags, data in blocks(name):
        if flags & 0x10:            # ignore block (DXE size), not loaded
            continue
        mem.setdefault('runs', []).append((addr, data if data is not None else bytes(count), flags))
    return mem.get('runs', [])


def syms(name):
    d = open(os.path.join(SRC, name + '.map'), 'rb').read()
    out = set()
    for i in range(0, len(d) - 31, 32):
        nm = d[i:i + 24].split(b'\0')[0].decode('latin1')
        nm = re.sub(r"['\x00-\x1f\x7f-\xff].*$", '', nm)   # names are padded with junk after a quote
        addr, size = struct.unpack_from('<II', d, i + 24)
        if nm:
            out.add((addr, size, nm))
    return sorted(out)


def region_bytes(runs, lo, hi):
    buf = bytearray(hi - lo)
    used = bytearray(hi - lo)
    for addr, data, _ in runs:
        for a in range(max(addr, lo), min(addr + len(data), hi)):
            buf[a - lo] = data[a - addr]
            used[a - lo] = 1
    return bytes(buf), used


def dis(name, out):
    runs = image(name)
    labels = {}
    for addr, size, nm in syms(name):
        labels.setdefault(addr, []).append('%s (size %d)' % (nm, size))
    tmp = os.path.join(ROOT, 'work', 'bf561', name)
    os.makedirs(tmp, exist_ok=True)
    with open(out, 'w') as f:
        for lo, hi, what in CODE:
            buf, used = region_bytes(runs, lo, hi)
            if not any(used):
                continue
            end = max(i for i, u in enumerate(used) if u) + 1
            path = os.path.join(tmp, '%08x.bin' % lo)
            open(path, 'wb').write(buf[:end])
            f.write('\n;; ===== %s %08x-%08x (%d bytes loaded) =====\n' % (what, lo, lo + end, sum(used)))
            txt = subprocess.run([OBJDUMP, '-D', '-b', 'binary', '-m', 'bfin', '--adjust-vma=0x%x' % lo, path],
                                 capture_output=True, text=True, check=True).stdout.splitlines()[7:]
            for line in txt:
                m = re.match(r'\s*([0-9a-f]+):', line)
                if m and int(m.group(1), 16) in labels:
                    for l in labels[int(m.group(1), 16)]:
                        f.write('\n%s:\n' % l)
                f.write(line + '\n')
    print('wrote', out)


def main():
    if len(sys.argv) < 3:
        raise SystemExit(__doc__)
    cmd, name = sys.argv[1], sys.argv[2]
    if cmd == 'blocks':
        for o, addr, count, flags, data in blocks(name):
            print('@%06x addr %08x count %7d flags %04x%s' % (o, addr, count, flags, ' zero-fill' if flags & 1 else ''))
    elif cmd == 'syms':
        for addr, size, nm in syms(name):
            print('%08x %6d %s' % (addr, size, nm))
    elif cmd == 'dis':
        dis(name, sys.argv[3] if len(sys.argv) > 3 else os.path.join(ROOT, 'work', 'bf561', name + '.dis'))
    else:
        raise SystemExit(__doc__)


if __name__ == '__main__':
    main()
