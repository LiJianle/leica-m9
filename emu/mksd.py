#!/usr/bin/env python3
"""Make an empty SD card image for the emulator (M9_SD=...): an SDHC card with one FAT32
partition, laid out like a freshly formatted card (partition at 4 MiB, 32 KiB clusters).

    python3 emu/mksd.py emu/work/sd.img [--size-mb 4096] [--label M9EMU]

The file is sparse, so a 4 GB card takes only a few MB of disk until it fills up.
"""
import argparse
import os
import struct
import sys
import time


def fat32_image(path, size_mb, label):
    sectors = size_mb * 2048
    start = 8192                       # partition start (4 MiB), as SD cards are formatted
    psec = sectors - start
    spc = 64                           # 32 KiB clusters
    reserved = 32
    fatsz = 1
    while True:                        # FAT size that fits the clusters it describes
        clusters = (psec - reserved - 2 * fatsz) // spc
        need = (4 * (clusters + 2) + 511) // 512
        if need <= fatsz:
            break
        fatsz = need

    with open(path, "wb") as f:
        f.truncate(sectors * 512)

        # MBR: one FAT32 (LBA) partition
        mbr = bytearray(512)
        mbr[446:462] = struct.pack("<B3sB3sII", 0x00, b"\xfe\xff\xff", 0x0c, b"\xfe\xff\xff",
                                   start, psec)
        mbr[510:512] = b"\x55\xaa"
        f.seek(0)
        f.write(mbr)

        lab = label.upper().encode()[:11].ljust(11)
        bs = bytearray(512)
        bs[0:3] = b"\xeb\x58\x90"
        bs[3:11] = b"MSDOS5.0"
        struct.pack_into("<HBHBHHBHHHII", bs, 11, 512, spc, reserved, 2, 0, 0, 0xf8, 0, 63, 255,
                         start, psec)
        struct.pack_into("<IHHIHH12s", bs, 36, fatsz, 0, 0, 2, 1, 6, bytes(12))
        struct.pack_into("<BBBI11s8s", bs, 64, 0x80, 0, 0x29, int(time.time()) & 0xffffffff, lab,
                         b"FAT32   ")
        bs[510:512] = b"\x55\xaa"
        fsinfo = bytearray(512)
        struct.pack_into("<I", fsinfo, 0, 0x41615252)
        struct.pack_into("<IIII", fsinfo, 484, 0x61417272, clusters - 1, 3, 0)
        struct.pack_into("<I", fsinfo, 508, 0xaa550000)
        for base in (0, 6):            # boot sector and its backup
            f.seek((start + base) * 512)
            f.write(bs)
            f.write(fsinfo)

        fat = struct.pack("<III", 0x0ffffff8, 0x0fffffff, 0x0fffffff)   # cluster 2: root dir
        for i in range(2):
            f.seek((start + reserved + i * fatsz) * 512)
            f.write(fat)

        root = bytearray(spc * 512)    # root directory: just the volume label
        root[0:11] = lab
        root[11] = 0x08
        f.seek((start + reserved + 2 * fatsz) * 512)
        f.write(root)
    return clusters


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("image")
    ap.add_argument("--size-mb", type=int, default=4096)
    ap.add_argument("--label", default="M9EMU")
    a = ap.parse_args()
    if a.size_mb < 2100:                # below 65525 clusters of 32 KiB it is not FAT32 any more, and an SDHC card is over 2 GB
        sys.exit("size must be at least 2100 MB")
    if os.path.exists(a.image):
        sys.exit(f"{a.image} exists; remove it first or pick another name")
    n = fat32_image(a.image, a.size_mb, a.label)
    print(f"{a.image}: {a.size_mb} MB SDHC, FAT32, {n} clusters of 32 KiB")


if __name__ == "__main__":
    main()
