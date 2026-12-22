#!/usr/bin/env python3
"""Compare JPEG encoder output bytes and simulator instruction counts between two mods.

    python3 tools/speedtest.py mods/m9-plus/mod-menu88.json mods/m9-plus/mod-menu92.json
Synthetic 640x432 gradient, plus neutral-chroma and grain variants. Output must be
byte-identical; counts are simulator instructions only (not wall time).
"""
import json, os, sys
import numpy as np
from PIL import Image
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import jpegencodetest as je
from pixopts import built_image

def planes(kind,W=128,H=96):
    yy,xx=np.mgrid[0:H,0:W]
    im=Image.fromarray(np.stack([xx*200//W,yy*150//H,90+0*xx],-1).astype(np.uint8))
    Y,Cb,Cr=(np.asarray(p) for p in im.convert('YCbCr').split())
    Cb,Cr=(((p[:,::2].astype(int)+p[:,1::2]+1)>>1).astype(np.uint8) for p in (Cb,Cr))
    if kind=='neutral': Cb[:]=128; Cr[:]=128
    return Y,Cb,Cr

def main():
    mods=sys.argv[1:]; assert len(mods)>=2
    bad=0
    for kind,grain in [('colour',0),('neutral',0),('colour',2)]:
        Y,Cb,Cr=planes(kind); ref=None
        for path in mods:
            b=built_image(json.load(open(path)))
            j,_=je.encode(b,je.fm_set(b),Y,Cb,Cr,grain=grain)
            print(kind,'grain',grain,os.path.basename(path),len(j),'bytes',je.encode.count,'insns')
            if ref is None: ref=j
            elif j!=ref: print('  DIFFERS from first mod'); bad+=1
    print('all OK' if not bad else f'{bad} BAD'); sys.exit(int(bad>0))
if __name__=='__main__': main()
