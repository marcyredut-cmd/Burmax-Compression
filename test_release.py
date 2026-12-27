# SPDX-License-Identifier: GPL-3.0-only
"""Release-candidate tests: boundaries, malformed input, safety, fallback."""
import hashlib
import io
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import os
from pathlib import Path
import bmx
import native
import bmx_v6


class ShortReader(io.BytesIO):
    def read(self,n=-1):
        return super().read(min(n,17) if n>=0 else 17)


def pack(data,profile='fast',short=False):
    out=io.BytesIO()
    bmx.compress((ShortReader if short else io.BytesIO)(data),out,profile)
    return out.getvalue()


def unpack(data,limit=2<<20,short=False):
    dst=io.BytesIO()
    bmx.decompress((ShortReader if short else io.BytesIO)(data),dst,max_output=limit)
    return dst.getvalue()


class ReleaseTests(unittest.TestCase):
    def test_boundaries_and_short_reads(self):
        r=random.Random(920)
        for size in (0,1,2,127,128,255,256,4095,4096,65535,65536,65537,131072,131073):
            for data in (r.randbytes(size),(b'ABCD'*((size+3)//4))[:size]):
                arc=pack(data,short=True)
                self.assertEqual(arc,pack(data))
                self.assertEqual(unpack(arc,short=True),data)

    def test_randomized_profiles(self):
        r=random.Random(921)
        for i in range(60):
            size=r.randrange(1,6000)
            alphabet=r.choice((2,5,16,128,256))
            data=bytes(r.randrange(alphabet) for _ in range(size))
            profile=bmx.PROFILES[i%3]
            arc=pack(data,profile)
            self.assertEqual(unpack(arc),data)
            dst=io.BytesIO()
            bmx_v6.decompress(io.BytesIO(arc),dst)
            self.assertEqual(dst.getvalue(),data)

    def test_malformed_and_bitflips(self):
        r=random.Random(922)
        data=(b'abc'*3000)+r.randbytes(4000)
        arc=pack(data,'max')
        bad=[arc[:i] for i in (0,1,4,43,44,48,len(arc)-1)]
        bad += [arc+b'X',b'BAD!'+arc[4:],arc[:4]+(1<<63).to_bytes(8,'little')+arc[12:]]
        for damaged in bad:
            with self.assertRaises((ValueError,OSError)):
                unpack(damaged)
        for _ in range(150):
            i=r.randrange(len(arc))
            mutated=arc[:i]+bytes([arc[i]^(1<<r.randrange(8))])+arc[i+1:]
            try:
                restored=unpack(mutated)
            except (ValueError,OSError):
                continue
            # Padding can change without altering the restored file.
            self.assertEqual(restored,data)

    def test_size_limit(self):
        arc=pack(b'A'*70000)
        with self.assertRaises(ValueError):
            unpack(arc,69999)
        self.assertEqual(unpack(arc,70000),b'A'*70000)

    def test_source_change_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            src=root/'sample';dst=root/'sample.bmx'
            src.write_bytes(b'ABCD'*40000)
            changed=False
            def progress(done,total):
                nonlocal changed
                if done and not changed:
                    with src.open('ab') as stream:stream.write(b'changed')
                    changed=True
            with self.assertRaisesRegex(ValueError,'Source file changed'):
                bmx.process('c',src,dst,'fast',progress)
            self.assertFalse(dst.exists())
            self.assertEqual(list(root.iterdir()),[src])
            dst.write_bytes(b'keep')
            with self.assertRaises(FileExistsError):
                bmx.process('c',src,dst)
            self.assertEqual(dst.read_bytes(),b'keep')

    def test_windows_stat_views_roundtrip(self):
        # Windows fstat can return a different identity and timestamp
        # precision than stat(path), even on an unchanged file.
        real_fstat=os.fstat
        def windows_fstat(fd):
            info=real_fstat(fd)
            return SimpleNamespace(st_dev=0,st_ino=0,st_size=info.st_size,
                st_mode=info.st_mode,st_mtime_ns=info.st_mtime_ns//1000*1000,
                st_ctime_ns=info.st_ctime_ns//1000*1000)
        data=random.Random(101).randbytes(180000)
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);src=root/'файл (1).jpg';arc=root/'файл (1).jpg.bmx'
            dst=root/'restored.jpg';src.write_bytes(data)
            with patch.object(bmx,'WINDOWS',True),patch.object(bmx.os,'fstat',windows_fstat):
                bmx.process('c',src,arc,'max')
                bmx.verify_archive(arc)
                bmx.process('d',arc,dst)
                self.assertEqual(dst.read_bytes(),data)
                arc.unlink()
                def change(done,total):
                    if done and src.stat().st_size==len(data):
                        with src.open('ab') as stream:stream.write(b'changed')
                with self.assertRaisesRegex(ValueError,'Source file changed'):
                    bmx.process('c',src,arc,'fast',change)
                self.assertFalse(arc.exists())

    def test_cli_inspect_verify_and_limit(self):
        with tempfile.TemporaryDirectory() as work:
            root=Path(work);src=root/'sample.bin';arc=root/'sample.bmx';dst=root/'restored.bin'
            src.write_bytes(b'Burmax'*1000)
            cli=[sys.executable,str(Path(bmx.__file__).resolve())]
            def run(*args):
                return subprocess.run(cli+list(map(str,args)),capture_output=True,text=True,check=False)
            self.assertEqual(run('c',src,arc,'--profile','fast').returncode,0)
            info=run('i',arc)
            self.assertEqual(info.returncode,0)
            self.assertIn(hashlib.sha256(src.read_bytes()).hexdigest(),info.stdout)
            self.assertIn('not verified',info.stdout)
            self.assertEqual(run('v',arc).returncode,0)
            self.assertNotEqual(run('d',arc,dst,'--max-output','10').returncode,0)
            self.assertFalse(dst.exists())
            self.assertEqual(run('d',arc,dst).returncode,0)
            self.assertEqual(src.read_bytes(),dst.read_bytes())

    def test_python_fallback(self):
        saved=native.lib
        try:
            native.lib=None
            r=random.Random(923)
            for data in (b'abc'*3000,r.randbytes(4000),bytes(r.randrange(8) for _ in range(8000))):
                arc=pack(data,'max')
                self.assertEqual(unpack(arc),data)
        finally:
            native.lib=saved


if __name__=='__main__':
    unittest.main()
