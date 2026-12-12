#!/usr/bin/env python3
"""Turn the BF547 UI framebuffer in an emulator memory dump into a PNG.

    python3 emu/fb2png.py emu/work/ddr.bin out.png [--addr 0x9fe400] [--order rgb]

The dump is the 64 MB DDR image written by emu/run.sh with M9_DUMP=path. In firmware 1.216 the
UI is drawn into a 320x240 buffer at 0x9fe400, 3 bytes per pixel (found by tracing the drawing
loop at 0x88aaa). The bytes are red, blue, green: the pixel writer at 0x3ff28 takes a colour word
whose bytes in memory are {unused, red, green, blue} and stores bytes 1, 3, 2 of it (confirmed on
the camera: the INFO battery bar, word 0x00ff0000, is green).
"""
import argparse
import struct
import zlib

W, H = 320, 240


def write_png(path, width, height, rows):
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + r for r in rows)
    with open(path, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n")
        f.write(chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)))
        f.write(chunk(b"IDAT", zlib.compress(raw, 9)))
        f.write(chunk(b"IEND", b""))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("dump")
    ap.add_argument("png")
    ap.add_argument("--addr", default="0x9fe400")
    ap.add_argument("--order", default="rbg", help="byte order of a pixel in memory (the M9 uses rbg)")
    ap.add_argument("--scale", type=int, default=2)
    a = ap.parse_args()

    addr = int(a.addr, 0)
    with open(a.dump, "rb") as f:
        f.seek(addr)
        fb = f.read(W * H * 3)
    idx = [a.order.index(c) for c in "rgb"]
    rows = []
    for y in range(H):
        line = fb[y * W * 3:(y + 1) * W * 3]
        px = bytearray()
        for x in range(W):
            p = line[x * 3:x * 3 + 3]
            px += bytes((p[idx[0]], p[idx[1]], p[idx[2]])) * a.scale
        rows += [bytes(px)] * a.scale
    write_png(a.png, W * a.scale, H * a.scale, rows)
    print(f"wrote {a.png} ({W * a.scale}x{H * a.scale}) from {a.dump} @{addr:#x}")


if __name__ == "__main__":
    main()
