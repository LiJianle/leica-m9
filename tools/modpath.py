#!/usr/bin/env python3
"""Where the files of a build are: upd(MOD.json) -> the update file made from mods/m9-plus/mod-menuN.json."""
import os, re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def upd(mod):
    return os.path.join(ROOT, 'build', 'm9-plus-menu' + re.search(r'menu(\d+)', os.path.basename(mod)).group(1), 'M9-1_216.UPD')
