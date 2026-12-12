#!/usr/bin/env python3
"""Cache the firmware green-interpolation planes (G, X) of the noise-comparison crops, so new noise
reduction algorithms can be tried without re-running the simulator.

    python3 tools/nrplanes.py        -> work/refset/noise/planes/NAME_{flat,detail}.npz (private, local only)

Each file holds G, X (int32, the raw window with nrprev.PAD around the crop), the JPG crop, the
alignment offset (oy, ox) of the crop inside the window (found on the simulated stock render),
blk, gains, iso, iso_idx and the colour-matrix pair k.
"""
import json, os, sys
from multiprocessing import Pool
import numpy as np
from PIL import Image

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import nrsim, nrprev, tonesim

OUT = os.path.join(nrprev.OUT, 'planes')


def one(job):
    name, d, src, flat = job
    bayer, gains, blk, iso = nrsim.dng_bayer(os.path.join(src, d, name + '.DNG'))
    iso_idx = nrsim.ISOS.index(iso)
    jpg = np.asarray(Image.open(os.path.join(src, d, name + '.JPG')).convert('RGB'))
    meta = json.load(open(os.path.join(nrprev.ROOT, 'work', 'refset', 'all.json')))['pairs']
    k = tonesim.sat_pair([p for p in meta if p['name'] == name][0])
    R = json.load(open(os.path.join(nrprev.OUT, 'nrprev.json')))
    crops = [r for r in R if r['name'] == name][0]['crops']
    for c in crops:
        x0, y0 = c['xy']
        win, a, cc = nrprev.raw_crop(bayer, x0, y0, nrprev.CROP)
        G, X = nrsim.green_interp_frame(win, tile=win.shape, margin=0, progress=False)
        p = nrprev.params(iso_idx, gains, {})
        G2, X2 = nrsim.apply(G, X, p)
        stock = nrprev.render(G2.astype(np.int64), X2.astype(np.int64), blk, k)
        e, oy, ox = nrprev.best_shift(stock, jpg, a, cc, x0, y0)
        J = jpg[y0:y0 + nrprev.CROP, x0:x0 + nrprev.CROP]
        np.savez_compressed(os.path.join(OUT, f"{name}_{c['kind']}.npz"), G=G.astype(np.int32), X=X.astype(np.int32),
                            jpg=J, oy=oy, ox=ox, blk=blk, gains=np.array(gains), iso=iso, iso_idx=iso_idx, k=np.array(k))
    return name


if __name__ == '__main__':
    os.makedirs(OUT, exist_ok=True)
    J = nrprev.jobs()
    with Pool(6) as pool:
        for n in pool.imap_unordered(one, J):
            print(n, file=sys.stderr)
