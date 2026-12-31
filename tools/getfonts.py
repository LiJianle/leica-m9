#!/usr/bin/env python3
"""Download the SIL OFL 1.1 font sources used by tools/openfont.py into work/fonts/.

F5.6   : https://dotcolon.net/fonts/f5_6/ (Sora Sagano / dot colon, SIL OFL 1.1)
Noto   : https://github.com/notofonts/noto-fonts (SIL OFL 1.1)
NotoCJK: https://github.com/notofonts/noto-cjk (SIL OFL 1.1)

All files are ~38 MB in total and land in work/, which is gitignored. Re-running skips existing files.

    python3 tools/getfonts.py
"""
import os
import sys
import urllib.request
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FONTS = {
    'f56/F5.6-Regular.otf': ('https://dotcolon.net/files/fonts/f5_6_0110.zip', 'F5.6-Regular.otf'),
    'noto/NotoSans-Regular.ttf': (
        'https://github.com/notofonts/noto-fonts/raw/main/hinted/ttf/NotoSans/NotoSans-Regular.ttf', None),
    'noto/NotoSansCJKjp-Regular.otf': (
        'https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/Japanese/NotoSansCJKjp-Regular.otf', None),
    'noto/NotoSansCJKsc-Regular.otf': (
        'https://github.com/notofonts/noto-cjk/raw/main/Sans/OTF/SimplifiedChinese/NotoSansCJKsc-Regular.otf', None),
}


def fetch(url, dst):
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    print(f'downloading {url}')
    req = urllib.request.Request(url, headers={'User-Agent': 'leica-m9-fonts/1.0'})
    with urllib.request.urlopen(req, timeout=120) as r, open(dst, 'wb') as f:
        while True:
            b = r.read(1 << 20)
            if not b:
                break
            f.write(b)
    print(f'  -> {dst} ({os.path.getsize(dst)} bytes)')


def main():
    for rel, (url, member) in FONTS.items():
        dst = os.path.join(ROOT, 'work', 'fonts', *rel.split('/'))
        if os.path.exists(dst):
            print(f'have {dst}')
            continue
        if member:
            tmp = dst + '.zip'
            fetch(url, tmp)
            with zipfile.ZipFile(tmp) as z:
                data = z.read(member)
            open(dst, 'wb').write(data)
            os.remove(tmp)
            print(f'  -> {dst} ({len(data)} bytes)')
        else:
            fetch(url, dst)
    print('all font sources ready')


if __name__ == '__main__':
    main()
