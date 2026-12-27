# SPDX-License-Identifier: GPL-3.0-only
"""Measure compression profiles on real files (never modifies originals)."""
import argparse
import time
import tempfile
from pathlib import Path
from bmx import process, PROFILES


def measure(path, profile):
    path=Path(path)
    with tempfile.TemporaryDirectory() as work:
        archive, restored=Path(work)/'data.bmx',Path(work)/'restored'
        start=time.perf_counter()
        size, compressed=process('c',path,archive,profile)
        enc=time.perf_counter()-start
        start=time.perf_counter()
        process('d',archive,restored)
        dec=time.perf_counter()-start
        with path.open('rb') as a,restored.open('rb') as b:
            while True:
                x,y=a.read(1<<20),b.read(1<<20)
                if x!=y:
                    raise ValueError('Byte comparison failed')
                if not x:
                    break
        return size,compressed,enc,dec


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files',nargs='+',type=Path)
    parser.add_argument('--profile',choices=('all',*PROFILES),default='all')
    args=parser.parse_args()
    print('Type | Profile | Original B | BMX B | Encode s | Decode s | Verified',flush=True)
    for path in args.files:
        for profile in PROFILES if args.profile=='all' else (args.profile,):
            size,compressed,enc,dec=measure(path,profile)
            print(f'{path.suffix.upper()[1:]} | {profile} | {size} | {compressed} | {enc:.3f} | {dec:.3f} | yes',flush=True)
