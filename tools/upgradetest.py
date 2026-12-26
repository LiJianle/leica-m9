#!/usr/bin/env python3
"""Firmware update in the emulator, as the owner does it (card, question on the screen, SET), then every flash partition
compared with the UPD.

    python3 tools/upgradetest.py FROM.UPD TO.UPD [--name M9-2_030.UPD]

--name: file name on the card. The camera asks only for a name with a newer version than its own, or the stock name."""
import argparse
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from emudrive import ROOT, Emu, TestFail


def card(img, upd, name):
    m = subprocess.run(['hdiutil', 'attach', '-imagekey', 'diskimage-class=CRawDiskImage', '-nobrowse', img], capture_output=True, text=True, check=True).stdout
    dev = m.split()[0]; vol = m.strip().split('\n')[-1].split('\t')[-1].strip()
    try:
        assert vol.startswith('/Volumes/M9EMU'), vol                # never the owner's card
        shutil.copyfile(upd, os.path.join(vol, name))
        for x in glob.glob(os.path.join(vol, '._*')): os.remove(x)
    finally:                                                        # another program (Capture One) may be looking at the new volume just now: ask again; it is our own image
        for k in range(10):
            if subprocess.run(['diskutil', 'eject', dev], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0: break
            time.sleep(1)
        else: subprocess.run(['sync'], check=True); subprocess.run(['hdiutil', 'detach', '-force', dev], check=True, stdout=subprocess.DEVNULL)


def main():
    ap = argparse.ArgumentParser(); ap.add_argument('old'); ap.add_argument('new'); ap.add_argument('--name', default='M9-2_030.UPD'); ap.add_argument('--shots'); a = ap.parse_args()
    t0 = time.time(); os.environ['M9_FAST_DIV'] = '1'
    with tempfile.TemporaryDirectory(prefix='m9up-') as d:
        e = Emu(a.old, d, speed=100); card(e.sd, a.new, a.name)
        with e:
            e.on(); t = time.time()
            while not (e.state()['power'] == 'on' and e.frame().any()):
                if time.time() - t > 120: raise TestFail('no question on the screen')
                time.sleep(0.2)
            e.sleep(3000); f = e.settle()
            if a.shots:
                from PIL import Image; Image.fromarray(f).save(a.shots + '-question.png')
            e.tap('right'); e.tap('set', change=5000); t = time.time()
            while 'deleting' not in e.log():
                if e.state()['power'] == 'off': raise TestFail('the camera switched off without updating: ' + e.log()[-300:])
                if time.time() - t > 900: raise TestFail('update not finished after 15 min: ' + e.log()[-300:])
                time.sleep(1)
            e.sleep(1500); e.off(300)
        r = subprocess.run([sys.executable, os.path.join(ROOT, 'emu', 'mkflash.py'), a.new, '--out', d, '--check'], capture_output=True, text=True)
        print(r.stdout.strip().split('\n')[-1]); ok = r.returncode == 0 and 'all updated partitions match' in r.stdout
        c = e.crashed()
        if not c:                                                   # the new program must start
            with Emu(None, d) as e:
                e.on(); e.down('menu'); t = time.time()
                while not e.frame().any() and time.time() - t < 90: e.up('menu'); e.sleep(500); e.down('menu'); e.sleep(500)
                up = e.frame().any(); e.up('menu'); c = e.crashed(); print('starts and shows MENU' if up else 'DOES NOT START'); ok &= bool(up)
    print(f'{time.time() - t0:.0f} s', 'all OK' if ok and not c else f'BAD {c}'); sys.exit(0 if ok and not c else 1)


if __name__ == '__main__':
    main()
