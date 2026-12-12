# README images: emulator screenshots (320x240 PNG) at 2x nearest-neighbour, rounded corners, dark bezel.
#   M9_SHOTS=<dir of screenshots> python3 docs/readme/compose.py docs/readme hero=a,b,c info=a ...
import sys, os
from PIL import Image, ImageDraw
SH = os.environ.get('M9_SHOTS', 'shots') + '/'
OUT = sys.argv[1]
os.makedirs(OUT, exist_ok=True)
S, R, GAP = 2, 14, 28

def screen(name):
    im = Image.open(name if name.startswith('/') else SH + name + '.png').convert('RGB')
    assert im.size == (320, 240), (name, im.size)
    im = im.resize((320 * S, 240 * S), Image.NEAREST).convert('RGBA')
    mask = Image.new('L', im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.size[0] - 1, im.size[1] - 1), R, fill=255)
    im.putalpha(mask)
    P = 12                                           # bezel: dark grey rim with a thin lighter outline
    b = Image.new('RGBA', (im.size[0] + 2 * P, im.size[1] + 2 * P), (0, 0, 0, 0))
    ImageDraw.Draw(b).rounded_rectangle((0, 0, b.size[0] - 1, b.size[1] - 1), R + P, fill=(38, 38, 40, 255),
                                        outline=(78, 78, 82, 255), width=2)
    b.paste(im, (P, P), im)
    return b

def row(names, out):
    ims = [screen(n) for n in names]
    w = sum(i.size[0] for i in ims) + GAP * (len(ims) - 1)
    c = Image.new('RGBA', (w, ims[0].size[1]), (0, 0, 0, 0))
    x = 0
    for i in ims:
        c.paste(i, (x, 0), i); x += i.size[0] + GAP
    c.save(os.path.join(OUT, out), optimize=True)

for spec in sys.argv[2:]:
    out, names = spec.split('=')
    row(names.split(','), out + '.png')
