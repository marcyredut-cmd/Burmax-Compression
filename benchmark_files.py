# SPDX-License-Identifier: GPL-3.0-only
"""Measure BMX, ZIP and XZ on actual files, without modifying originals."""
import argparse
import hashlib
import lzma
import shutil
import tempfile
import time
import zipfile
from pathlib import Path
from bmx import compress, decompress


def measure(path):
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        archive, restored = work/'test.bmx', work/'restored'
        start = time.perf_counter()
        with path.open('rb') as src, archive.open('w+b') as dst:
            compress(src, dst)
        encode_time = time.perf_counter()-start
        start = time.perf_counter()
        with archive.open('rb') as src, restored.open('wb') as dst:
            decompress(src, dst)
        decode_time = time.perf_counter()-start
        digest = hashlib.sha256()
        with path.open('rb') as a, restored.open('rb') as b:
            while True:
                x, y = a.read(1<<20), b.read(1<<20)
                if x != y:
                    raise ValueError('Byte comparison failed')
                if not x:
                    break
                digest.update(x)
        with zipfile.ZipFile(work/'test.zip', 'w', compression=zipfile.ZIP_DEFLATED,
                             compresslevel=9) as z:
            z.write(path, 'data')
        with path.open('rb') as src, lzma.open(work/'test.xz', 'wb', preset=6) as dst:
            shutil.copyfileobj(src, dst)
        size = path.stat().st_size
        bmx_size = archive.stat().st_size
        return (size, bmx_size, (work/'test.zip').stat().st_size,
                (work/'test.xz').stat().st_size,
                100*(1-bmx_size/size) if size else None,
                encode_time, decode_time, digest.hexdigest())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    args = parser.parse_args()
    print('File | Original B | BMX B | ZIP9 B | XZ6 B | Savings | Encode s | Decode s | SHA-256')
    for path in args.files:
        a, b, z, x, saved, c, d, sha = measure(path)
        pct = f'{saved:.2f}%' if saved is not None else '-'
        print(f'{path.name} | {a} | {b} | {z} | {x} | {pct} | {c:.3f} | {d:.3f} | {sha} (verified)')
