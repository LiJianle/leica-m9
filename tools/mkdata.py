#!/usr/bin/env python3
"""Regenerate the data files the m9-plus build replaces, from Leica's stock firmware.

They are modified copies of Leica's LUTS/PROCESS tables, so they are not in the repository:

    mods/m9-plus/LUTS-hl200-nrc   tone tables 1/6/11/16 (tools/tonemod.py --shoulder 200) + NR rows (tools/nrmod.py luts)
    mods/m9-plus/LUTS-hl200-nrc-x2  the same + tables 0/5/10/15 = 暗部高光细节 2x (tools/profiles.py make_luts)
    mods/m9-plus/LUTS-t42         the same with the step-42 curves in tables 0/5/10/15 and 1/6/11/16 (tools/tone42.py)
    mods/m9-plus/LENS-plus        lens table with the 2 borrowed lens codes (tools/lensadd.py)
    mods/m9-plus/GAINMAP-empty    empty user pixel list (tools/pixdetect.py)

Usage (from the repository root, after putting Leica's 1.216 at firmware/stock/m9-1_216.upd):

    python3 tools/mkdata.py
    python3 tools/m9fw.py build mods/m9-plus/mod-menu40.json -o build/M9-1_216.UPD

Every output is checked against the sha256 of the file the released build was made from.
"""
import hashlib
import os
import subprocess
import sys
import tempfile

TOOLS = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(TOOLS)
sys.path.insert(0, TOOLS)

STOCK = os.path.join(ROOT, 'firmware', 'stock', 'm9-1_216.upd')
STOCK_SHA = 'c3d30d7124abe6a3674cf2095719c178454b8773b1454cb70cf54ae468024da4'
UNPACKED = os.path.join(ROOT, 'work', 'unpacked')
OUT = os.path.join(ROOT, 'mods', 'm9-plus')
EXPECT = {
    'LUTS-hl200-nrc': 'c1caf1b38cc1fab851ba002e4e47d7ef567963e5b3426cfba415038685e54b78',
    'LUTS-hl200-nrc-x2': '6e821c1761ec29de3e9821ccc08054ead38d89a9b369ef377e84e3c9547d5a7e',
    'LUTS-t42': '194f4484b40ca80e8e2c20be095873d919fcd103aa524461d9a8f212e3e3ecbd',
    'LENS-plus': '2f1e4e93177a04ec2b483a626c46f34dd3b4fb8515209f08b4abeddef68df3b7',
    'GAINMAP-empty': '1f5ace7b52dce65384a3bb4f4180a9e360ee50718a97213a2fb84517a9d87346',
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def main():
    if not os.path.exists(STOCK):
        raise SystemExit(f'put Leica\'s firmware 1.216 at {os.path.relpath(STOCK, ROOT)} first')
    if sha(open(STOCK, 'rb').read()) != STOCK_SHA:
        raise SystemExit(f'{STOCK} is not the stock 1.216 file (sha256 differs)')
    if not os.path.exists(os.path.join(UNPACKED, 'BF547')):
        subprocess.check_call([sys.executable, os.path.join(TOOLS, 'm9fw.py'), 'unpack', STOCK, UNPACKED])

    import lensadd
    import pixdetect
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        tone = os.path.join(tmp, 'tone200'); luts = os.path.join(tmp, 'luts')
        run = lambda *a: subprocess.check_call([sys.executable, *a], stdout=subprocess.DEVNULL)
        run(os.path.join(TOOLS, 'tonemod.py'), os.path.join(UNPACKED, 'LUTS', 'PROCESS', 'LUTS'), tone,
            '--strength', '1', '--shoulder', '200')
        run(os.path.join(TOOLS, 'nrmod.py'), 'luts', tone, luts)
        out['LUTS-hl200-nrc'] = open(luts, 'rb').read()
        import profiles
        x2 = os.path.join(tmp, 'x2')
        profiles.make_luts(luts, x2)
        out['LUTS-hl200-nrc-x2'] = open(x2, 'rb').read()
        import tone42
        out['LUTS-t42'] = tone42.make(out['LUTS-hl200-nrc-x2'])
    out['LENS-plus'] = lensadd.lens_file()
    out['GAINMAP-empty'] = pixdetect.empty_gainmap()

    bad = 0
    for name, data in out.items():
        ok = sha(data) == EXPECT[name]
        bad += not ok
        open(os.path.join(OUT, name), 'wb').write(data)
        print(f'{"ok " if ok else "BAD"} mods/m9-plus/{name}  {len(data)} bytes')
    if bad:
        raise SystemExit(f'{bad} file(s) differ from the released build')


if __name__ == '__main__':
    main()
