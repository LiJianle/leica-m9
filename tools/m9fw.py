#!/usr/bin/env python3
"""Leica M9 firmware (.upd) toolkit: unpack, modify, rebuild.

File layout (reverse-engineered from m9-1_216.upd):
  [ PWAD image XOR 1021-byte repeating key ][ u32 0x12345678 ][ u32 crc ]   (trailer is not XORed)
  crc = reflected CRC-32, init 0, no final xor, over everything before it; CRC of the whole file == 0

PWAD image:
  "PWAD" | u32 numlumps | u32 dir_offset(=12)
  dir entry = u32 offset | u32 size | char name[8]     (offsets relative to this PWAD's start;
                                                        bytes after the name's NUL are packer junk, kept as-is)
  lumps follow the directory in directory order, each 4-byte aligned, zero padded.
  A lump may itself be a PWAD (nested directory).

GUI/TRANS (translations, see parse_trans / build_trans):
  u32 1 | u32 0 | 10 slots x { char file[52] ("de.qm"...) | u32 count | u32 table_off | u32 pool_off }
  per language: table of count x { u32 src_off, u32 dst_off } (relative to pool), then the pool:
  UTF-8 strings, NUL-terminated, padded with 0xFD (at least one) to a 4-byte boundary.

Commands:
  m9fw.py verify  <stock.upd>                      round-trip check: parse + rebuild == original, byte for byte
  m9fw.py list    <file.upd>
  m9fw.py unpack  <file.upd> <outdir>
  m9fw.py build   <mod.json> -o <out.upd>          apply a mod file to its base firmware
  m9fw.py diff    <a.upd> <b.upd>                  which sections differ
"""
import argparse
import hashlib
import json
import os
import re
import struct
import sys
import zlib
from collections import Counter

KEYLEN = 1021
TRAILER_MAGIC = 0x12345678
BF547_BASE = 0x20000          # load address of the BF547 image (see README)
TRANS_SLOTS = 10


# ----------------------------------------------------------------------------- crypto
def recover_key(enc, klen=KEYLEN):
    """Most frequent ciphertext byte per key position == key byte (plaintext is mostly 0x00 there)."""
    return bytes(Counter(enc[k:-8:klen]).most_common(1)[0][0] for k in range(klen))


def xor(data, key):
    k = len(key)
    stream = (key * (len(data) // k + 1))[: len(data)]
    return (int.from_bytes(data, "little") ^ int.from_bytes(stream, "little")).to_bytes(len(data), "little")


def crc32_raw(data, init=0):
    """Reflected CRC-32 (poly 0xEDB88320) with NO pre/post inversion - BF547 @0xd3300."""
    return ~zlib.crc32(data, ~init & 0xFFFFFFFF) & 0xFFFFFFFF


def checksum(enc_body):
    """Trailer checksum, as verified by BF547 @0x9e400: the camera runs crc32_raw over the WHOLE file
    (encrypted body + magic + checksum) and accepts it only if the result is 0. Storing the CRC of
    body+magic little-endian makes that true."""
    return crc32_raw(enc_body + struct.pack("<I", TRAILER_MAGIC))


# ----------------------------------------------------------------------------- PWAD tree
class Node:
    __slots__ = ("name", "raw", "data", "children")

    def __init__(self, name, raw=None, data=None, children=None):
        self.name = name
        self.raw = raw if raw is not None else name.encode("latin1").ljust(8, b"\0")
        self.data = data
        self.children = children

    @property
    def is_dir(self):
        return self.children is not None


def parse_wad(buf, base=0):
    if buf[base: base + 4] != b"PWAD":
        return None
    n, diroff = struct.unpack_from("<II", buf, base + 4)
    if n > 10000 or base + diroff + 16 * n > len(buf):
        return None
    out = []
    for i in range(n):
        off, size, raw = struct.unpack_from("<II8s", buf, base + diroff + 16 * i)
        name = raw.split(b"\0")[0].decode("latin1")
        blob = buf[base + off: base + off + size]
        sub = parse_wad(blob) if size >= 12 else None
        out.append(Node(name, raw, None if sub else bytes(blob), sub))
    return out


def build_wad(children):
    n = len(children)
    head = bytearray(b"PWAD" + struct.pack("<II", n, 12) + b"\0" * (16 * n))
    body = bytearray()
    cur = 12 + 16 * n
    for i, ch in enumerate(children):
        blob = build_wad(ch.children) if ch.is_dir else ch.data
        pad = (-cur) % 4
        body += b"\0" * pad
        cur += pad
        struct.pack_into("<II8s", head, 12 + 16 * i, cur, len(blob), ch.raw)
        body += blob
        cur += len(blob)
    return bytes(head + body)


def walk(nodes, prefix=""):
    for nd in nodes:
        path = prefix + nd.name
        yield path, nd
        if nd.is_dir:
            yield from walk(nd.children, path + "/")


def find(nodes, path):
    for p, nd in walk(nodes):
        if p == path:
            return nd
    raise KeyError(path)


# ----------------------------------------------------------------------------- TRANS
def parse_trans(t):
    """-> list of (qm_name_raw52, [(src, dst), ...]) in slot order, plus header bytes."""
    langs = []
    for s in range(TRANS_SLOTS):
        e = 8 + 64 * s
        raw = t[e: e + 52]
        if not raw.split(b"\0")[0]:
            continue
        count, tab, pool = struct.unpack_from("<III", t, e + 52)

        def cstr(o):
            return t[o: t.index(b"\0", o)].decode("utf-8")

        pairs = [(cstr(pool + a), cstr(pool + b)) for a, b in
                 (struct.unpack_from("<II", t, tab + 8 * i) for i in range(count))]
        langs.append((raw, pairs))
    return t[:8], langs


def _pool_str(s, align=4):
    b = s.encode("utf-8") + b"\0"
    return b + b"\xfd" * (align - len(b) % align if len(b) % align else align)


def build_trans(header, langs, align=4):
    """align=4 matches stock; align=1 is the opt-in compact pool for mods with 8-language text_add."""
    out = bytearray(header + b"\0" * (64 * TRANS_SLOTS))
    for slot, (raw, pairs) in enumerate(langs):
        tab = len(out)
        pool = tab + 8 * len(pairs)
        table, data = bytearray(), bytearray()
        for src, dst in pairs:
            a = len(data); data += _pool_str(src, align)
            b = len(data); data += _pool_str(dst, align)
            table += struct.pack("<II", a, b)
        out += table + data
        struct.pack_into("<52sIII", out, 8 + 64 * slot, raw, len(pairs), tab, pool)
    return bytes(out)


def lang_code(raw):
    return raw.split(b"\0")[0].decode().removesuffix(".qm")


# ----------------------------------------------------------------------------- font glyph check
def font_has(font, cp):
    # font trailer (last 20 bytes): u32 line_height | u32 descent | u32 count | u32 table_off | u32 0
    count, tab = struct.unpack_from("<II", font, len(font) - 12)
    if cp >= count:
        return False
    off = struct.unpack_from("<I", font, tab + 12 * cp + 8)[0]
    return off != 0 or cp == 0x20


# ----------------------------------------------------------------------------- firmware container
class Firmware:
    def __init__(self, enc, key=None):
        if len(enc) < 20 or struct.unpack_from("<I", enc, len(enc) - 8)[0] != TRAILER_MAGIC:
            raise ValueError("no 0x12345678 trailer: not an M9 .upd?")
        self.enc = enc
        self.key = key or recover_key(enc)
        self.plain = xor(enc[:-8], self.key)
        self.trailer_sum = struct.unpack_from("<I", enc, len(enc) - 4)[0]
        self.tree = parse_wad(self.plain)
        if self.tree is None:
            raise ValueError("decryption failed (no PWAD header)")

    @classmethod
    def load(cls, path, key=None):
        with open(path, "rb") as f:
            return cls(f.read(), key)

    def pack(self):
        """Rebuild .upd bytes (re-encrypt, append magic + CRC)."""
        plain = build_wad(self.tree)
        body = xor(plain, self.key)
        out = body + struct.pack("<II", TRAILER_MAGIC, checksum(body))
        assert crc32_raw(out) == 0, "camera-side CRC check would fail"
        return out


# ----------------------------------------------------------------------------- mod application
def apply_mod(fw, mod, base_dir):
    log = []
    # 1) text overrides: {"zh_s": {"English source": "new translation"}}
    text = mod.get("text") or mod.get("overrides") or {}
    if text or mod.get("text_add"):
        tn = find(fw.tree, "GUI/TRANS")
        header, langs = parse_trans(tn.data)
        fonts = [find(fw.tree, "GUI/FONT1").data, find(fw.tree, "GUI/FONT2").data]
        by_code = {lang_code(raw): pairs for raw, pairs in langs}
        for code, table in text.items():
            if code == "en":
                raise SystemExit("English text lives inside the BF547 program (it is the lookup key for every "
                                 "translation); editing it is not supported yet. Edit a translation instead.")
            if code not in by_code:
                raise SystemExit(f"unknown language '{code}', have: {sorted(by_code)}")
            pairs = by_code[code]
            for src, new in table.items():
                hits = [i for i, (s, _) in enumerate(pairs) if s == src]
                if not hits:
                    raise SystemExit(f"[{code}] source string not found: {src!r}")
                for i in hits:
                    pairs[i] = (src, new)
                missing = sorted({ch for ch in new if ch != "\n" and not all(font_has(f, ord(ch)) for f in fonts)})
                warn = f"  !! no glyph for {''.join(missing)!r} (will show blank)" if missing else ""
                log.append(f"text [{code}] {src!r} -> {new!r}{warn}")
        # new source strings (English keys that only our BF547 code uses): {"zh_s": {"key": "译文"}}.
        # The camera binary-searches each table, sorted DESCENDING by byte value (0x8a0f4 / strcmp 0xbb224),
        # so every new pair goes in at its sorted place; a key that already exists is refused.
        for code, table in (mod.get("text_add") or {}).items():
            if code not in by_code:
                raise SystemExit(f"unknown language '{code}', have: {sorted(by_code)}")
            pairs = by_code[code]
            for src, new in table.items():
                if any(s == src for s, _ in pairs):
                    raise SystemExit(f"[{code}] text_add: {src!r} already exists")
                k = src.encode("utf-8")
                i = 0
                while i < len(pairs) and pairs[i][0].encode("utf-8") > k:
                    i += 1
                pairs.insert(i, (src, new))
                missing = sorted({ch for ch in new if ch != "\n" and not all(font_has(f, ord(ch)) for f in fonts)})
                warn = f"  !! no glyph for {''.join(missing)!r} (will show blank)" if missing else ""
                log.append(f"text_add [{code}] {src!r} -> {new!r}{warn}")
        new_trans = build_trans(header, [(raw, by_code[lang_code(raw)]) for raw, _ in langs],
                                align=mod.get("trans_pack", 4))
        log.append(f"GUI/TRANS {len(tn.data)} -> {len(new_trans)} bytes")
        tn.data = new_trans

    # 2) whole-file replacements: {"GUI/USBLOGO": "assets/logo.jpg"}
    for path, src in (mod.get("replace") or {}).items():
        nd = find(fw.tree, path)
        if nd.is_dir:
            raise SystemExit(f"{path} is a directory")
        data = open(os.path.join(base_dir, src), "rb").read()
        if nd.data[:2] == b"\xff\xd8" and data[:2] != b"\xff\xd8":
            raise SystemExit(f"{path} is a JPEG; replacement {src} is not")
        log.append(f"replace {path}: {len(nd.data)} -> {len(data)} bytes from {src}")
        nd.data = data

    # 3) byte patches: [{"file": "BF547", "addr": "0x5ecf6", "orig": "hex", "new": "hex", "note": "..."}]
    for p in mod.get("patches") or []:
        nd = find(fw.tree, p["file"])
        base = BF547_BASE if p["file"] == "BF547" and "addr" in p else 0
        off = int(p.get("addr", p.get("offset")), 0) - base
        orig, new = bytes.fromhex(p["orig"]), bytes.fromhex(p["new"])
        if len(orig) != len(new):
            raise SystemExit(f"patch at {p.get('addr')}: orig/new length differ")
        cur = nd.data[off: off + len(orig)]
        if cur != orig:
            raise SystemExit(f"patch at {p.get('addr', p.get('offset'))} in {p['file']}: expected {orig.hex()} found {cur.hex()}")
        nd.data = nd.data[:off] + new + nd.data[off + len(new):]
        log.append(f"patch {p['file']} @{p.get('addr', p.get('offset'))}: {orig.hex()} -> {new.hex()}  {p.get('note', '')}")
    return log


def check_l1_targets(old, new):
    """Refuse a BF547 change that overwrites the start of a function the L1 code calls.

    The L1 code (JPEG codec, interrupt handlers) runs from 0xffa00000; its calls into SDRAM only show
    with that base address, and its paths never run in the emulator, so "dead" stock code can still be
    live. Step 86 put menu code over jpeg_dma_methods 0x84e04 this way: garbage on screen after every shot.
    """
    if "BF547" not in old or old["BF547"] == new.get("BF547"):
        return []
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import deadcode
    o, n = old["BF547"], new["BF547"]
    bad = sorted({t for f, t in deadcode.l1_refs(o)
                  if o[t - BF547_BASE: t - BF547_BASE + 4] != n[t - BF547_BASE: t - BF547_BASE + 4]})
    return [f"BF547 code at {t:#x} is called from the L1 code (JPEG / interrupts) and was overwritten" for t in bad]


# ----------------------------------------------------------------------------- CLI
def sha256(b):
    return hashlib.sha256(b).hexdigest()


def cmd_verify(a):
    fw = Firmware.load(a.upd)
    # 1. container round trip
    rebuilt_plain = build_wad(fw.tree)
    ok_wad = rebuilt_plain == fw.plain
    out = fw.pack()
    ok_file = out == fw.enc
    # 2. TRANS round trip
    tn = find(fw.tree, "GUI/TRANS")
    h, langs = parse_trans(tn.data)
    pad = next((n for n in (4, 1) if build_trans(h, langs, align=n) == tn.data), None)
    ok_trans = pad is not None
    print(f"file      {a.upd}  sha256 {sha256(fw.enc)}")
    print(f"key       {len(fw.key)} bytes, sha256 {sha256(fw.key)[:16]}…")
    print(f"PWAD      rebuild identical: {ok_wad}")
    print(f"TRANS     rebuild identical: {ok_trans}  ({len(langs)} languages, pad={pad})")
    print(f".upd      rebuild identical: {ok_file}")
    ok_crc = checksum(fw.enc[:-8]) == fw.trailer_sum and crc32_raw(fw.enc) == 0
    print(f"checksum  trailer {fw.trailer_sum:#010x}; recomputed matches & camera CRC == 0: {ok_crc}")
    if not (ok_wad and ok_trans and ok_file and ok_crc):
        sys.exit(1)


def cmd_list(a):
    fw = Firmware.load(a.upd)
    for path, nd in walk(fw.tree):
        size = len(build_wad(nd.children)) if nd.is_dir else len(nd.data)
        print(f"{size:10d}  {path}{'/' if nd.is_dir else ''}")


def cmd_unpack(a):
    fw = Firmware.load(a.upd)
    for path, nd in walk(fw.tree):
        if nd.is_dir:
            continue
        p = os.path.join(a.outdir, path)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as f:
            f.write(nd.data)
    print(f"unpacked -> {a.outdir}")


def cmd_diff(a):
    x, y = Firmware.load(a.a), Firmware.load(a.b)
    dx = {p: (build_wad(n.children) if n.is_dir else n.data) for p, n in walk(x.tree)}
    dy = {p: (build_wad(n.children) if n.is_dir else n.data) for p, n in walk(y.tree)}
    for p in sorted(set(dx) | set(dy)):
        if dx.get(p) != dy.get(p):
            print(f"differs: {p}  ({len(dx.get(p, b''))} -> {len(dy.get(p, b''))} bytes)")


# sections that contain executable code / FPGA logic. If one of these is broken the camera may not boot
# far enough to run the SD-card updater again (the updater is part of BF547), so SD-card recovery is lost.
CODE_SECTIONS = ("BF547", "BF561/bf0", "BF561/bf1", "BODY", "FPGA")

# Fixed flash partitions the updater writes each component into (BF547 1.216, handlers 0x77c68..0x77d18,
# all calling 0x9e7c4(name, data, len, flash_addr, max_len)). They are packed back to back, so a
# component larger than its partition would run into the next one.
#   FPGA 0x20320000 | BF561 0x20360000 | GUI 0x203e0000 | LUTS 0x208e0000 | ... | BODY 0x20ea0000
FLASH_PARTITIONS = {"FPGA": 0x40000, "BF561": 0x80000, "GUI": 0x500000, "LUTS": 0x500000, "BODY": 0x40000}
# At boot FONT1, FONT2 and TRANS are copied out of flash into a 4 MB RAM buffer at 0x0141c700
# (0x4bf4c sets it up, 0x4bd8c / 0x4be1c copy, each rounded up to 32 bytes). The copy is size-checked,
# but a lump that does not fit is silently left out, so treat overflow as an error.
GUI_RAM_BUFFER = 0x400000
# The buffer is 0x141c700..0x181c700. Since step 45 the grain / date effect (tools/filmfx.py) keeps its tiles and
# planes in the unused end from 0x175b000, so FONT1+FONT2+TRANS must stop before that (watched in the emulator at
# step 45: the loader wrote up to 0x17567a0 with 3383488 bytes).
GUI_RAM_BASE, GUI_RAM_FILMFX = 0x141c700, 0x175b000
GUI_RAM_LUMPS = ("GUI/FONT1", "GUI/FONT2", "GUI/TRANS")


def check_limits(fw):
    """Return (report lines, errors) for the size limits the camera imposes."""
    lines, errors = [], []
    for name, limit in FLASH_PARTITIONS.items():
        nd = find(fw.tree, name)
        size = len(build_wad(nd.children)) if nd.is_dir else len(nd.data)
        lines.append(f"{name:6} {size:8d} / {limit:8d} bytes flash ({size * 100 // limit}%)")
        if size > limit:
            errors.append(f"{name} is {size} bytes, its flash partition holds {limit}")
    used = sum((len(find(fw.tree, p).data) + 31) & ~31 for p in GUI_RAM_LUMPS)
    lines.append(f"RAM    {used:8d} / {GUI_RAM_BUFFER:8d} bytes for FONT1+FONT2+TRANS ({used * 100 // GUI_RAM_BUFFER}%)")
    if used > GUI_RAM_BUFFER:
        errors.append(f"FONT1+FONT2+TRANS need {used} bytes, the boot-time RAM buffer holds {GUI_RAM_BUFFER}")
    room = GUI_RAM_FILMFX - GUI_RAM_BASE
    lines.append(f"RAM    {used:8d} / {room:8d} bytes before the grain / date buffer 0x175b000 ({room - used} left)")
    if used > room:
        errors.append(f"FONT1+FONT2+TRANS need {used} bytes and would run into the grain / date buffer at 0x175b000 "
                      f"(room {room}); free text or font space first")
    return lines, errors


NEVER_CHANGE = ("BODY", "FPGA", "LUTS/CCD")          # metering / shutter program, FPGA, CCD data
LUTS_FILE = "LUTS/PROCESS/LUTS"
LUTS_OPEN = ((0x20c, 0x310), (0x3bc, 0x3e0), (0x694, 0x6c8),    # noise reduction tables (docs/jpeg-noise.md)
             (0x4, 0x8), (0x30, 0x34),                            # hdr[1], hdr[12]: pointers, checked below
             (0xcf8, 0xacf8))                                     # stock place of the 20 tone tables
LUTS_TONE, LUTS_WEIGHT, LUTS_WEIGHT_LEN, LUTS_ARCHIVE_MAX = 0xcf8, 0x648a4, 15932, 0x400000


def check_protected(old, new):
    """old / new = {path: data}. Errors for data the camera needs unchanged. Build 45 put tone tables over the
    weight table: the right half of every picture, DNG included, was noise (docs/m9-plus.md, step 46)."""
    errors = [f"{p} differs from stock; it must never change" for p in sorted(set(old) | set(new))
              if any(p == n or p.startswith(n + "/") for n in NEVER_CHANGE) and old.get(p) != new.get(p)]
    a, b = old[LUTS_FILE], new[LUTS_FILE]
    if a == b:
        return errors
    if len(b) < len(a):
        return errors + [f"{LUTS_FILE} is shorter than stock"]
    tone, weight = struct.unpack_from("<I", b, 4)[0], struct.unpack_from("<I", b, 0x30)[0]
    if b[weight:weight + LUTS_WEIGHT_LEN] != a[LUTS_WEIGHT:LUTS_WEIGHT + LUTS_WEIGHT_LEN]:
        errors.append(f"{LUTS_FILE}: the weight table at hdr[12] = {weight:#x} is damaged (right half of every picture)")
    if tone + 20 * 2048 > len(b):
        errors.append(f"{LUTS_FILE}: the tone tables at hdr[1] = {tone:#x} run past the end of the file")
    free = LUTS_OPEN + (((LUTS_WEIGHT, len(a)),) if weight != LUTS_WEIGHT else ())
    bad = [i for i in range(len(a)) if a[i] != b[i] and not any(lo <= i < hi for lo, hi in free)]
    if bad:
        errors.append(f"{LUTS_FILE}: {len(bad)} bytes changed outside the known areas, first at {bad[0]:#x}; find every "
                      f"reader in BF547 AND BF561 before adding an area to LUTS_OPEN")
    return errors


def cmd_build(a):
    mod_path = os.path.abspath(a.mod)
    mod_dir = os.path.dirname(mod_path)
    mod = json.load(open(mod_path, encoding="utf-8"))
    if a.base:
        base = a.base
    elif mod.get("base"):
        base = os.path.join(mod_dir, mod["base"])
    else:
        raise SystemExit("no base firmware: pass --base <stock.upd> or put \"base\" in the mod file")
    stock = Firmware.load(base)
    if mod.get("base_sha256") and mod["base_sha256"] != sha256(stock.enc):
        raise SystemExit(f"base firmware sha256 mismatch: mod expects {mod['base_sha256'][:16]}…, "
                         f"{base} is {sha256(stock.enc)[:16]}…")
    if stock.pack() != stock.enc:
        raise SystemExit(f"{base} does not round-trip byte-for-byte; refusing to build on top of it")

    fw = Firmware.load(base, key=stock.key)
    for line in apply_mod(fw, mod, mod_dir):
        print(line)
    out = fw.pack()

    # self-checks: CRC as the camera computes it, and the output decodes back to exactly what we built
    assert crc32_raw(out) == 0
    back = Firmware(out, key=stock.key)
    assert build_wad(back.tree) == build_wad(fw.tree)
    if out == stock.enc:
        print("note: output is identical to the base firmware (mod changed nothing)")

    old = {p: n.data for p, n in walk(stock.tree) if not n.is_dir}
    new = {p: n.data for p, n in walk(back.tree) if not n.is_dir}
    changed = [p for p in new if old.get(p) != new[p]]
    print("changed sections:", ", ".join(changed) or "none")
    risky = [p for p in changed if p in CODE_SECTIONS]
    if risky:
        print(f"!! CODE CHANGED ({', '.join(risky)}): if this build does not boot, the camera can NOT be "
              f"recovered from the SD card. Data-only mods keep the SD-card updater intact.")
    else:
        print("data-only change: BF547 (which holds the SD-card updater) is untouched. GUI data is still read "
              "at boot, before the update prompt, so it must stay well-formed.")

    lines, errors = check_limits(back)
    for line in lines:
        print("size  ", line)
    size = len(build_wad(find(back.tree, "LUTS/PROCESS").children))
    if size > LUTS_ARCHIVE_MAX:
        errors.append(f"LUTS/PROCESS is {size} bytes, the RAM buffer holds {LUTS_ARCHIVE_MAX}")
    errors += check_protected(old, new)
    errors += check_l1_targets(old, new)
    if errors:
        raise SystemExit("refusing to write: " + "; ".join(errors))

    os.makedirs(os.path.dirname(os.path.abspath(a.o)), exist_ok=True)
    with open(a.o, "wb") as f:
        f.write(out)
    print(f"wrote {a.o}  {len(out)} bytes  sha256 {sha256(out)}")
    name = os.path.basename(a.o)
    if not re.fullmatch(r"(?i)m9-\d_\d{3}\.upd", name):
        print(f"note: on the card the file must be named like M9-1_216.UPD (8.3 name, version in it); "
              f"'{name}' will not be found by the camera")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest="cmd", required=True)
    s = sp.add_parser("verify"); s.add_argument("upd"); s.set_defaults(f=cmd_verify)
    s = sp.add_parser("list"); s.add_argument("upd"); s.set_defaults(f=cmd_list)
    s = sp.add_parser("unpack"); s.add_argument("upd"); s.add_argument("outdir"); s.set_defaults(f=cmd_unpack)
    s = sp.add_parser("diff"); s.add_argument("a"); s.add_argument("b"); s.set_defaults(f=cmd_diff)
    s = sp.add_parser("build"); s.add_argument("mod"); s.add_argument("-o", required=True)
    s.add_argument("--base", help="stock .upd to build on (overrides 'base' in the mod file)"); s.set_defaults(f=cmd_build)
    a = ap.parse_args()
    a.f(a)


if __name__ == "__main__":
    main()
