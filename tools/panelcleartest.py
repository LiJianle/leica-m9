#!/usr/bin/env python3
"""Compare two DELETE panels in memory. Arguments: old.json new.json old.UPD new.UPD."""
import json
import os
import re
import struct
import sys
import tempfile
from pathlib import Path

import ckeeptest
import m9fw
import panelpick132
import quick100
from emudrive import Emu
from panel3test import add_record
from panelclear import START, END, CANVAS, TABLE, DRAW, code
from remeter91test import Sim
from panel3_129 import inside
from pixopts import BASE, built_image


def rows(images):
    # Replace only the foreground painter. The real pn_draw prologue, fill
    # and epilogue run with the original vtable or a copy at another address.
    obj, other, buf = 0x210000, 0x220000, 0x260000
    guard = b'\xa5'*32
    with tempfile.TemporaryDirectory() as tmp:
        for pitch, offset, table in ((320, 0, TABLE), (327, 1, TABLE), (325, 2, other)):
            ptr = buf + offset
            expected = guard + (bytes(960) + b'\xa5'*(3*pitch-960))*240 + guard
            for img in images:
                mem = {CANVAS: struct.pack('<I', obj), obj: struct.pack('<I', table),
                       obj+232: struct.pack('<II', ptr, pitch),
                       other: img[TABLE-BASE:TABLE-BASE+20],
                       ptr-32: b'\xa5'*len(expected), DRAW: bytes.fromhex('1000')}
                _, ram = Sim(img, {}, tmp).run(START-6, {}, mem)
                assert ram[ptr-32:ptr-32+len(expected)] == expected
    print('Row padding, guards and fallback OK')


def run(image, upd, mask, paint):
    assert m9fw.find(m9fw.Firmware(Path(upd).read_bytes()).tree, 'BF547').data == image
    frames = []
    def record(frame):
        assert frame.any()
        frames.append(frame.tobytes())

    with tempfile.TemporaryDirectory() as tmp:
        emu = Emu(upd, tmp)
        nv = Path(tmp)/'nvram.bin'
        ckeeptest.Settings(image).store(nv)
        word = quick100.MAGIC << 24 | panelpick132.FLAG | panelpick132.NEW_BIT | mask
        add_record(nv, quick100.TAG, word)
        os.environ['M9_TRACE_PCS'] = f'{START:x},{paint:x},{END:x}'
        with emu as e:
            e.on()
            e.sleep(9200, limit=300)
            dark = e.frame()
            assert not dark.any()
            e.down('key_x')
            record(e.settle(dark, change=6000))
            for _ in range(mask.bit_count()-1):
                record(e.tap('right'))
            assert len(set(frames)) == len(frames)
            assert e.tap('right').tobytes() == frames[0]
            record(e.tap('left'))
            record(e.wheel(1))
            record(e.wheel(-1))
            e.up('key_x')
            e.sleep(3500)
            assert not e.frame().any()
            info = e.tap('info')
            assert info.any()
            e.down('key_x')
            record(e.settle(info, change=6000))
            e.up('key_x')
            e.sleep(3500)
            assert e.settle().tobytes() == info.tobytes()
            e.half()
            e.down('key_x')
            record(e.settle(dark, change=6000))
            e.up('key_x')
            assert not e.half().any()
            e.off()
            log = e.log()
            assert 'EXCEPTION' not in log and 'cache_miss' not in log
    times = []
    for pc, count in re.findall(r'reached (\w+) after (\d+) insns', log):
        pc, count = int(pc, 16), int(count)
        if pc == START:
            begin = count
        elif pc == paint:
            cleared = count
        elif pc == END:
            assert begin < cleared < count
            times.append((cleared-begin, count-begin))
    assert len(times) >= len(frames)
    print(hex(mask), hex(paint), len(frames), times, flush=True)
    return frames, times


def main(old, new, before, after):
    images = [built_image(json.loads(Path(p).read_text())) for p in (old, new)]
    body, paint = code()
    assert images[1] == images[0][:START-BASE] + body + images[0][END-BASE:]
    for image in images:
        assert not inside(image, START, END-START)
    rows(images)
    old_count = new_count = 0
    for mask in (31, 31 << 5, 3 << 10):
        reference, base_times = run(images[0], before, mask, 0xc213a)
        actual, new_times = run(images[1], after, mask, paint)
        assert reference == actual, hex(mask)
        assert len(base_times) == len(new_times), 'different number of redraws'
        old_count += sum(full for clear, full in base_times)
        new_count += sum(full for clear, full in new_times)
    print(f'Panel instructions: {old_count} -> {new_count} ({100*(new_count/old_count-1):+.2f}%)')
    assert new_count < old_count


if __name__ == '__main__':
    main(*sys.argv[1:])
