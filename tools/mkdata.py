#!/usr/bin/env python3
"""Regenerate the data files the m9-plus build replaces, from Leica's stock firmware.

They are modified copies of Leica's LUTS/PROCESS tables, so they are not in the repository:

    mods/m9-plus/LUTS-hl200-nrc   tone tables 1/6/11/16 (tools/tonemod.py --shoulder 200) + NR rows (tools/nrmod.py luts)
    mods/m9-plus/LUTS-hl200-nrc-x2  the same + tables 0/5/10/15 = 暗部高光细节 2x (tools/profiles.py make_luts)
    mods/m9-plus/LUTS-t42         the same with the step-42 curves in tables 0/5/10/15 and 1/6/11/16 (tools/tone42.py)
    mods/m9-plus/LUTS-t44         the same with the tone tables moved to the end + 10 adaptive 2x levels (tools/autotone.py)
    mods/m9-plus/LUTS-t46         the same + the 4 film looks (tools/filmlook.py)
    mods/m9-plus/LUTS-t49         the same + the look 5207 and 4 colour correction tables (tools/lookfix.py)
    mods/m9-plus/LUTS-t50         the same with the deepest shadows opened in the 暗部高光细节 tables (tools/tone50.py)
    mods/m9-plus/LUTS-t59         the same with the film look tables made again for the wider latitude (tools/looklat.py)
    mods/m9-plus/LUTS-t60         the same with a colour correction table for 500T (tools/look500.py)
    mods/m9-plus/LUTS-t62         the same with the look 800T in the place of 负片 + the tables of the red halo (tools/look800.py)
    mods/m9-plus/LUTS-t64         the same with the tables of the softer halo (tools/halo.py)
    (FONT1-aa, FONT2-aa: python3 tools/aafont.py BASE.json OUT.json; needs two open fonts in work/fonts, see the tool)
    mods/m9-plus/LENS-plus        lens table with the 2 borrowed lens codes (tools/lensadd.py)
    mods/m9-plus/GAINMAP-empty    empty user pixel list (tools/pixdetect.py)

Usage (from the repository root, after putting Leica's 1.216 at firmware/stock/m9-1_216.upd):

    python3 tools/mkdata.py                                                     the tables above, checked by their sha256: builds up to 64
    python3 tools/mkdata.py --from M9-2_013.UPD mods/m9-plus/mod-menu87.json    the files a released build needs, taken out of that release

Later tables and the fonts depend on files that are not in the repository, so a newer build is made with --from:

    python3 tools/m9fw.py build mods/m9-plus/mod-menu87.json -o build/M9-2_013.UPD
"""
import argparse
import hashlib
import json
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
    'LUTS-t42': 'b38742a167b7e55825f9d8237a88b37c51c65333b8f6a8d2f5604d10ccbf5c33',
    'LUTS-t44': '66a7af8d000d5e353edd2f5945ce2b3b92e643e8652e9c3b80e465732370aa77',
    'LUTS-t46': '2923af8ca5a5f89f43db95456bb4a34ec77109082ef94c8bbf6a3958aef68d1f',
    'LUTS-t49': '52bff82febfe78c0b92da8b8cfd9c2e8b6327116f56ffc1eb08ce428d2846ccd',
    'LUTS-t50': 'bb9f5a246c2c15931bc42067758fb7816b86324ef3ca88137c8b12f88afd0138',
    'LUTS-t59': 'ccf8bf3b401b0641d8be0daaf0fc0358638bb4824be06d1124b2cc8972b1e74b',
    'LUTS-t60': '1e629767f654eb5126165a87c5c52ae1807e609b8c74565716d5a46cb2e15c45',
    'LUTS-t62': '7f5787b4ad87a31bdb7f7c15ce073203249836f0b17b8aa18440deb56495d7d5',
    'LUTS-t64': '80ba8c456577c9850e315054e88b2aa051f9e48dd7caa638aee318e7ef944fa0',
    'LENS-plus': '2f1e4e93177a04ec2b483a626c46f34dd3b4fb8515209f08b4abeddef68df3b7',
    'GAINMAP-empty': '1f5ace7b52dce65384a3bb4f4180a9e360ee50718a97213a2fb84517a9d87346',
}


def sha(b):
    return hashlib.sha256(b).hexdigest()


def from_release(upd, mod):
    """copy every file `mod` replaces out of a finished firmware file"""
    with tempfile.TemporaryDirectory() as tmp:
        subprocess.check_call([sys.executable, os.path.join(TOOLS, 'm9fw.py'), 'unpack', upd, tmp], stdout=subprocess.DEVNULL)
        for src, name in json.load(open(mod))['replace'].items():
            data = open(os.path.join(tmp, src), 'rb').read(); dst = os.path.join(os.path.dirname(os.path.abspath(mod)), name)
            if os.path.exists(dst) and open(dst, 'rb').read() != data: raise SystemExit(f'{dst} already exists and is different: is {upd} the release of {mod}?')
            open(dst, 'wb').write(data); print(f'ok  {os.path.relpath(dst, ROOT)}  {len(data)} bytes')


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0]); ap.add_argument('--from', dest='release', metavar='UPD'); ap.add_argument('mod', nargs='?')
    a = ap.parse_args()
    if bool(a.release) != bool(a.mod): ap.error('--from needs a firmware file and a mod.json')
    if not os.path.exists(STOCK):
        raise SystemExit(f'put Leica\'s firmware 1.216 at {os.path.relpath(STOCK, ROOT)} first')
    if sha(open(STOCK, 'rb').read()) != STOCK_SHA:
        raise SystemExit(f'{STOCK} is not the stock 1.216 file (sha256 differs)')
    if not os.path.exists(os.path.join(UNPACKED, 'BF547')):
        subprocess.check_call([sys.executable, os.path.join(TOOLS, 'm9fw.py'), 'unpack', STOCK, UNPACKED])
    if a.release: return from_release(a.release, a.mod)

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
        import autotone
        out['LUTS-t44'] = autotone.make_luts(out['LUTS-t42'])
        import filmlook
        import lookfix
        out['LUTS-t46'] = filmlook.make_luts(out['LUTS-t44'])
        # look800 reads LUTS-t46 at import time (look800.STOCK_TABS); write it before that import
        open(os.path.join(OUT, 'LUTS-t46'), 'wb').write(out['LUTS-t46'])
        out['LUTS-t49'] = lookfix.make_luts(out['LUTS-t46'])
        import tone50
        out['LUTS-t50'] = tone50.make_luts(out['LUTS-t49'])
        import looklat
        out['LUTS-t59'] = looklat.make_luts(out['LUTS-t50'])
        import look500
        out['LUTS-t60'] = look500.make_luts(out['LUTS-t59'])
        import look800
        out['LUTS-t62'] = look800.make_luts(out['LUTS-t60'])
        import halo
        out['LUTS-t64'] = halo.make_luts(out['LUTS-t62'])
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
