#!/usr/bin/env python3
"""Step 33: run the AWB code with the grey-edge blend (tools/awbedge.py) in the GDB Blackfin simulator and
compare it bit for bit with awbedge.model(). Same harness as tools/awbtest.py (callee-saved registers,
SP, grid untouched, switch off = stock), with awb_edge assembled behind the AWB code. Also runs the
grids of the owner's library when work/refset/awb/cache.json exists (local only).

    python3 tools/awbedgetest.py [N]
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import awbpatch
import awbedge
import awbtest

_emit, _model = awbpatch.emit, awbpatch.model


def emit_both(a, edge=False):
    _emit(a, edge=True)
    awbedge.emit_edge(a)


awbpatch.emit = emit_both
awbpatch.model = lambda sb, iso, grid, edge=None: _model(sb, iso, grid, edge=awbedge.edge_model)

if __name__ == '__main__':
    cache = os.path.join(awbtest.ROOT, 'work', 'refset', 'awb', 'cache.json')
    if os.path.exists(cache):
        import awbtest as T
        old_scene = T.scene
        def gains(neutral):
            g = [1 / n for n in neutral]
            return tuple(min(0xffff, int(round(0x4000 * x / min(g)))) for x in g)
        # the camera's grid is black-subtracted and clipped to 0..0x3fff (docs/awb-path.md)
        real = [(gains(r['neutral']), [tuple(min(max(int(v), 0), 0x3fff) for v in c) for c in r['grid']], r['iso'])
                for r in json.load(open(cache))]
        it = iter(real)

        def scene(rng):
            try:
                st, g, iso = next(it)
                return st, g
            except StopIteration:
                return old_scene(rng)
        T.scene = scene
        if len(sys.argv) < 2:
            sys.argv.append(str(len(real) + 150))
    awbtest.main()
