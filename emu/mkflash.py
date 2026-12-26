#!/usr/bin/env python3
"""Build the emulator's 16 MB NOR flash from a firmware file, laid out as the camera's updater
writes it, plus the flash partition directory that RedBoot would hold.

    python3 emu/mkflash.py [firmware.upd] [--out emu/work] [--force]
    python3 emu/mkflash.py [firmware.upd] [--out emu/work] --check

--check changes nothing: it lists the partition directory and compares every partition the
updater writes with that component of the firmware file (after an update in the emulator, all
of them should match the file that was installed).

Default firmware: firmware/stock/m9-1_216.upd. Writes <out>/flash.bin, <out>/fis.bin and
<out>/prom.bin; refuses to replace an existing flash.bin unless --force (the emulated camera
writes to its flash, e.g. during a firmware update).

Partitions (firmware 1.216, updater 0x77c68-0x77dc0; the updater looks each one up by name
through RedBoot's FIS calls and writes the component as stored in the .upd):

    name      flash        size       content
    RedBoot   0x20000000   128 KB     (not in the .upd; left erased)
    app       0x20020000   1.5 MB     BF547, loaded at 0x20000. The updater writes a new BF547 to
                                      0x201a0000 when the current one is at 0x20020000 (and back),
                                      then points the entry at it.
    fpga      0x20320000   256 KB     FPGA
    bf.ar     0x20360000   512 KB     BF561 (a PWAD archive)
    gui.ar    0x203e0000   5 MB       GUI   (PWAD: fonts, translations, images)
    luts.ar   0x208e0000   5 MB       LUTS  (PWAD)
    misc      0x20de0000   128 KB     factory data of the control board (PWAD; not in the .upd)
    ccddata   0x20e20000   256 KB     copy of the sensor board's factory data (made by the program)
    body      0x20ea0000   256 KB     BODY  (top-cover controller program)

Factory data differs per camera (serial numbers, sensor calibration) and is written at the
factory. The control board's lives in the misc partition; the sensor board's lives in a 256 KB
serial flash on that board ("prom", prom.bin here, emulated in m9hle.c): a PWAD archive whose
last word is a CRC-32 (start value 0, no final inversion) of everything before it. At start-up
the program compares that word with the copy in the ccddata partition and, when they differ or
the partition is missing, copies the chip into a new ccddata partition (0x71d34), so this tool
leaves ccddata out and the first start creates it, as after a sensor board change.

The program reads 16-byte records by name (table 0xe9afc, reader 0x71a88): misc holds FFLAGS
PRODTST CTRLBNR CAMNR, the sensor board GAINOFS COLBAL CCDDATA CCDBNR CCDNR AWBCALI DUOUTP. A
serial record is 14 bytes of serial number text and two ASCII digits, the hardware ID; the
updater checks the IDs of CTRLBNR, CCDBNR and CCDNR against the RULES ranges ("IDs: CCD %d
CcdBoard %d CtrlBoard %d" on the debug console) and refuses with "Update file is incompatible
with your camera" when they are missing. This tool writes only the four serial records, marked
as emulator data, all with hardware ID 00 (the RULES comment says that is what every range must
allow); calibration records are left out.

fis.bin holds the directory as RedBoot's FIS_OP2 call returns it: 64 entries of 44 bytes
{char name[16]; u32 flash_base, mem_base, size, entry_point, data_length, desc_cksum,
file_cksum}, little endian, unused entries all 0xff. emu/m9hle.c answers the FIS calls from it
(M9_FIS) and writes changes back.
"""
import argparse
import importlib.util
import os
import struct
import sys
import zlib

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FLASH_BASE = 0x20000000
FLASH_SIZE = 0x1000000
FIS_ENTRIES = 64
PROM_SIZE = 0x40000

# name, flash address, partition size, component in the .upd, mem_base, entry_point
LAYOUT = [
    ("RedBoot", 0x20000000, 0x020000, None, 0, 0),
    ("app", 0x20020000, 0x180000, "BF547", 0x20000, 0x20000),
    ("fpga", 0x20320000, 0x040000, "FPGA", 0, 0),
    ("bf.ar", 0x20360000, 0x080000, "BF561", 0, 0),
    ("gui.ar", 0x203E0000, 0x500000, "GUI", 0, 0),
    ("luts.ar", 0x208E0000, 0x500000, "LUTS", 0, 0),
    ("misc", 0x20DE0000, 0x020000, "misc", 0, 0),
    ("body", 0x20EA0000, 0x040000, "BODY", 0, 0),
    ("RedBoot config", 0x20FC0000, 0x020000, None, 0, 0),
    ("FIS directory", 0x20FE0000, 0x020000, None, 0, 0),
]


def load_m9fw():
    spec = importlib.util.spec_from_file_location("m9fw", os.path.join(ROOT, "tools", "m9fw.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def components(m9fw, path):
    """Top-level .upd entries as raw bytes (a directory entry is its whole PWAD blob)."""
    fw = m9fw.Firmware.load(path)
    plain = fw.plain
    n, diroff = struct.unpack_from("<II", plain, 4)
    out = {}
    for i in range(n):
        off, size, raw = struct.unpack_from("<II8s", plain, diroff + 16 * i)
        out[raw.split(b"\0")[0].decode("latin1")] = plain[off:off + size]
    return out


def factory_data(m9fw, hw="00"):
    """Stand-in factory data, serial number records only (see the module comment): the misc
    partition and the sensor board's serial flash image. hw: the hardware ID, two digits."""
    def rec(name, serial):
        return m9fw.Node(name, data=serial.encode().ljust(14, b"\0")[:14] + hw.encode())
    misc = m9fw.build_wad([rec("CTRLBNR", "EMU-CTRL"), rec("CAMNR", "EMU-CAMERA")])
    prom = bytearray(b"\xff" * PROM_SIZE)
    wad = m9fw.build_wad([rec("CCDBNR", "EMU-CCDBOARD"), rec("CCDNR", "EMU-CCD")])
    prom[:len(wad)] = wad
    crc = zlib.crc32(prom[:-4], 0xFFFFFFFF) ^ 0xFFFFFFFF  # table CRC-32 from 0, as 0xd3390
    struct.pack_into("<I", prom, PROM_SIZE - 4, crc)
    return misc, bytes(prom)


UPDATED = {"app": "BF547", "fpga": "FPGA", "bf.ar": "BF561", "gui.ar": "GUI", "luts.ar": "LUTS",
           "body": "BODY"}


def check(comp, flash_path, fis_path):
    """Print the directory and compare the updated partitions with the firmware file."""
    with open(flash_path, "rb") as f:
        flash = f.read()
    with open(fis_path, "rb") as f:
        fis = f.read()
    seen, bad = set(), 0
    for i in range(FIS_ENTRIES):
        name, base, mem, size, entry, length = struct.unpack_from("<16s5I", fis, 44 * i)
        if name[0] == 0xFF:
            continue
        name = name.split(b"\0")[0].decode("latin1")
        o = base - FLASH_BASE
        data = flash[o:o + length]
        key = UPDATED.get(name)
        if key:
            seen.add(name)
            ok = data == comp.get(key)
            bad += not ok
            verdict = "matches the firmware file" if ok else "DIFFERS from the firmware file"
        else:
            verdict = ""
        print(f"  {i:2d} {name:15s} {base:#010x} {length:9d} bytes  {verdict}")
    for name in sorted(set(UPDATED) - seen):
        print(f"  -- {name:15s} missing")
        bad += 1
    print("all updated partitions match" if not bad else f"{bad} partition(s) missing or different")
    return bad


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("upd", nargs="?", default=os.path.join(ROOT, "firmware", "stock", "m9-1_216.upd"))
    ap.add_argument("--out", default=os.path.join(ROOT, "emu", "work"))
    ap.add_argument("--force", action="store_true", help="replace an existing flash.bin")
    ap.add_argument("--check", action="store_true",
                    help="compare the flash with the firmware file instead of writing it")
    a = ap.parse_args()

    flash_path = os.path.join(a.out, "flash.bin")
    fis_path = os.path.join(a.out, "fis.bin")
    m9fw = load_m9fw()
    comp = components(m9fw, a.upd)
    if a.check:
        sys.exit(1 if check(comp, flash_path, fis_path) else 0)
    if os.path.exists(flash_path) and not a.force:
        sys.exit(f"{flash_path} exists (the emulated camera may have written to it); use --force to replace it")

    comp["misc"], prom = factory_data(m9fw)
    flash = bytearray(b"\xff" * FLASH_SIZE)
    fis = bytearray(b"\xff" * (44 * FIS_ENTRIES))
    for i, (name, addr, size, key, mem, entry) in enumerate(LAYOUT):
        data = comp.get(key, b"") if key else b""
        if len(data) > size:
            sys.exit(f"{key}: {len(data)} bytes does not fit the {name} partition ({size} bytes)")
        o = addr - FLASH_BASE
        flash[o:o + len(data)] = data
        struct.pack_into("<16s7I", fis, 44 * i, name.encode(), addr, mem, size, entry, len(data), 0, 0)
        print(f"  {name:15s} {addr:#010x} {size:#9x}  {len(data):9d} bytes" + (f"  ({key})" if key else ""))
    os.makedirs(a.out, exist_ok=True)
    with open(flash_path, "wb") as f:
        f.write(flash)
    with open(fis_path, "wb") as f:
        f.write(fis)
    with open(os.path.join(a.out, "prom.bin"), "wb") as f:
        f.write(prom)
    print(f"wrote {flash_path}, {fis_path} and prom.bin from {a.upd}")


if __name__ == "__main__":
    main()
