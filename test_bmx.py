# SPDX-License-Identifier: GPL-3.0-only
import io
import random
import unittest
import zipfile
import time
from bmx import compress, decompress, BLOCK, encode_layered, decode_layered
import bmx_v1
import bmx_v2
import bmx_v3
import bmx_v4
import bmx_v5
import bmx_v6
import arithmetic
import transforms
import bmx
import native
from pathlib import Path
from entropy import encode as hencode, decode as hdecode
from bmx import encode_adaptive, decode_adaptive, varint

rng = random.Random(42)
CASES = {
    'empty': b'',
    'one byte': b'x',
    'repeated text': b'Burmax compression experiment.\n'*10000,
    'zeros': bytes(300000),
    'structured records': b''.join(f'id={i:06d}; status=active; group={i%17:02d}\n'.encode() for i in range(12000)),
    'random': rng.randbytes(300000),
    'mixed': b'ABCD'*20000 + rng.randbytes(20000) + b'XYZ'*40000,
    'boundary': rng.randbytes(BLOCK+1),
    'identical random blocks': rng.randbytes(BLOCK)*5,
    'skewed random': bytes(rng.choices(range(256), weights=[100 if i < 8 else 1 for i in range(256)], k=120000)),
    'real Python source': Path(__file__).with_name('bmx.py').read_bytes(),
}


def pack(data,profile='max'):
    dst = io.BytesIO()
    compress(io.BytesIO(data), dst, profile)
    return dst.getvalue()


def pack_v1(data):
    dst = io.BytesIO()
    bmx_v1.compress(io.BytesIO(data), dst)
    return dst.getvalue()


def pack_v2(data):
    dst = io.BytesIO()
    bmx_v2.compress(io.BytesIO(data), dst)
    return dst.getvalue()


def pack_v3(data):
    dst = io.BytesIO()
    bmx_v3.compress(io.BytesIO(data), dst)
    return dst.getvalue()


def pack_v4(data):
    dst = io.BytesIO()
    bmx_v4.compress(io.BytesIO(data), dst)
    return dst.getvalue()


def pack_v5(data):
    dst = io.BytesIO()
    bmx_v5.compress(io.BytesIO(data), dst)
    return dst.getvalue()


def pack_v6(data):
    dst=io.BytesIO()
    bmx_v6.compress(io.BytesIO(data),dst)
    return dst.getvalue()


def unpack(data):
    dst = io.BytesIO()
    decompress(io.BytesIO(data), dst)
    return dst.getvalue()


class Tests(unittest.TestCase):
    def test_roundtrip(self):
        for name, data in CASES.items():
            with self.subTest(name=name):
                self.assertEqual(data, unpack(pack(data)))

    def test_compatibility_and_size(self):
        for name, data in CASES.items():
            with self.subTest(name=name):
                original = pack_v1(data)
                self.assertEqual(data, unpack(original))
                previous = pack_v2(data)
                self.assertEqual(data, unpack(previous))
                v3 = pack_v3(data)
                self.assertEqual(data, unpack(v3))
                v4 = pack_v4(data)
                self.assertEqual(data, unpack(v4))
                v5 = pack_v5(data)
                self.assertEqual(data, unpack(v5))
                v6 = pack_v6(data)
                self.assertEqual(data, unpack(v6))
                self.assertEqual(pack(data), v6)
                self.assertLessEqual(len(v6), len(v5))
                self.assertLessEqual(len(v5), len(v4))
                self.assertLessEqual(len(v4), len(v3))
                self.assertLessEqual(len(v3), len(previous))
                self.assertLessEqual(len(previous), len(original))

    def test_new_modes(self):
        # Repeated structured records generate recurring LZ tokens.
        data = CASES['structured records'][:BLOCK]
        mode, payload = encode_layered(data)
        self.assertEqual(mode, 2)
        self.assertEqual(data, decode_layered(mode, payload, len(data)))
        mode, payload = encode_layered(data, data)
        self.assertEqual((mode, payload), (3, b''))
        self.assertEqual(data, decode_layered(mode, payload, len(data), data))
        with self.assertRaises(ValueError):
            decode_layered(3, b'', len(data))
        with self.assertRaises(ValueError):
            decode_layered(2, b'\x00', len(data))

    def test_entropy(self):
        for data in [b'a'*1000, bytes(range(256))*3, CASES['skewed random'][:BLOCK]]:
            payload = hencode(data)
            self.assertEqual(data, hdecode(payload, len(data)))
            with self.assertRaises(ValueError):
                hdecode(payload[:-1], len(data))
            with self.assertRaises(ValueError):
                hdecode(payload+b'\0', len(data))
        data = CASES['skewed random'][:BLOCK]
        mode, payload = encode_adaptive(data)
        self.assertIn(mode, (4, 5, 6))
        self.assertEqual(data, decode_adaptive(mode, payload, len(data)))
        # Explicitly exercise all three entropy-wrapped representations.
        data = CASES['structured records'][:BLOCK]
        _, nested = encode_layered(data)
        _, tokens = bmx_v2.encode_block(data)
        for base_mode, base in enumerate((data, tokens, nested)):
            payload = varint(len(base)) + hencode(base)
            self.assertEqual(data, decode_adaptive(4+base_mode, payload, len(data)))

    def test_v4_modes(self):
        history = random.Random(42).randbytes(BLOCK)
        data = history[500:]+b'xyz'*100
        mode, payload = bmx.encode_v4(data, history)
        self.assertEqual(mode, 7)
        self.assertEqual(data, bmx.decode_v4(mode, payload, len(data), history))
        with self.assertRaises(ValueError):
            bmx.decode_v4(mode, payload, len(data))
        # Random walk: small increments make the difference distribution compact.
        r = random.Random(81)
        data = bytearray()
        last = 0
        for _ in range(BLOCK):
            last = (last+r.randrange(-2,3))&255
            data.append(last)
        data = bytes(data)
        mode, payload = bmx.encode_v4(data)
        self.assertEqual(mode, 8)
        self.assertEqual(data, bmx.decode_v4(mode, payload, len(data)))
        if native.lib:
            for a,b in [(history,data),(history,history[500:]),(b'',data),(b'abcd'*1000,b'bcda'*1000)]:
                self.assertEqual(bmx.encode_block_python(b,a), native.encode(b,a))

    def test_v5_modes(self):
        r=random.Random(22)
        for data in [b'a',b'abab',b'banana',b'xyz'*100,r.randbytes(1024),b'Z'*BLOCK]:
            primary,last=transforms.bwt(data)
            if len(data)<2000:
                self.assertEqual((primary,last),transforms.bwt_python(data))
            self.assertEqual(data,transforms.unbwt(primary,last))
            payload=bmx.encode_sorted(data,2*len(data)+30)
            self.assertEqual(data,bmx.decode_v5(11,payload,len(data)))
            with self.assertRaises(ValueError):
                bmx.decode_v5(11,payload[:-1],len(data))
        data=CASES['structured records'][:BLOCK]
        for mode,history in [(9,b''),(10,data)]:
            method,tokens=bmx.encode_block(data,history)
            self.assertEqual(method,1)
            payload=bmx.encode_split(tokens)
            self.assertEqual(data,bmx.decode_v5(mode,payload,len(data),history))
            with self.assertRaises(ValueError):
                bmx.decode_v5(mode,payload[:-1],len(data),history)
        with self.assertRaises(ValueError):
            bmx.decode_v5(10,b'abc',100)

    def test_arithmetic(self):
        r=random.Random(44)
        for data in (b'a',b'abc'*300,r.randbytes(1024),b'A'*20000):
            for order in (0,1):
                payload=arithmetic.encode(data,order)
                self.assertEqual(data,arithmetic.decode(payload,len(data),order))
                self.assertEqual(payload,arithmetic.encode_python(data,order))
                self.assertEqual(data,arithmetic.decode_python(payload,len(data),order))
                wrapper=bytes([0,order])+bmx.varint(len(data))+payload
                self.assertEqual(data,bmx.decode_v6(12,wrapper,len(data)))
        with self.assertRaises(ValueError):
            bmx.decode_v6(12,b'\x00\x02\x01\0',1)
        # Markov source: byte transitions are easier to predict than raw frequencies.
        r=random.Random(65)
        data=bytes(r.randrange(16)*16+r.randrange(2) for _ in range(12000))
        mode,payload=bmx.encode_v6(data)
        self.assertEqual(data,bmx.decode_v6(mode,payload,len(data)))

    def test_profiles(self):
        for name,data in CASES.items():
            for profile in bmx.PROFILES:
                with self.subTest(name=name,profile=profile):
                    archive=pack(data,profile)
                    self.assertEqual(data,unpack(archive))
                    # 0.6 reads 0.7 output; it uses the same on-disk format.
                    dst=io.BytesIO()
                    bmx_v6.decompress(io.BytesIO(archive),dst)
                    self.assertEqual(data,dst.getvalue())
        with self.assertRaises(ValueError):
            pack(b'abc','unknown')

    def test_many_small(self):
        for n in range(150):
            data = bytes(rng.randrange(5) for _ in range(n))
            self.assertEqual(data, unpack(pack(data)))

    def test_bad_archive(self):
        archive = pack(CASES['repeated text'])
        mutations = [archive[:-1], archive+b'x', b'BAD!'+archive[4:],
                     archive[:12]+bytes([archive[12]^1])+archive[13:]]
        for damaged in mutations:
            with self.assertRaises(ValueError):
                unpack(damaged)


def benchmark():
    print('Sample | Original | BMX 0.6 | BMX 0.7 max | ZIP (level 9) | BMX saved | BMX encode/decode ms')
    for name, data in CASES.items():
        start = time.perf_counter()
        archive = pack(data)
        encode_ms = (time.perf_counter()-start)*1000
        start = time.perf_counter()
        assert unpack(archive) == data
        decode_ms = (time.perf_counter()-start)*1000
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.writestr('data', data)
        saved = f'{100*(1-len(archive)/len(data)):.2f}%' if data else '-'
        print(f'{name} | {len(data)} | {len(pack_v6(data))} | {len(archive)} | {len(buf.getvalue())} | {saved} | {encode_ms:.1f}/{decode_ms:.1f}')


if __name__ == '__main__':
    result = unittest.main(exit=False).result
    if not result.wasSuccessful():
        raise SystemExit(1)
    benchmark()
