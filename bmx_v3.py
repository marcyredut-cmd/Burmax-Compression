# SPDX-License-Identifier: GPL-3.0-only
"""BMX 0.3: experimental lossless block dictionary codec, standard library only."""
import argparse
import hashlib
import os
import struct
import tempfile
from collections import deque
from pathlib import Path
from entropy import encode as entropy_encode, decode as entropy_decode

MAGIC_V1 = b'BMX\x01'
MAGIC_V2 = b'BMX\x02'
MAGIC = b'BMX\x03'
BLOCK = 65536
HEADER = struct.Struct('<4sQ32s')
FRAME = struct.Struct('<BI')


def varint(n):
    out = bytearray()
    while n >= 128:
        out.append((n & 127) | 128)
        n >>= 7
    out.append(n)
    return out


def read_varint(data, i):
    n = 0
    for shift in range(0, 21, 7):
        if i >= len(data):
            raise ValueError('Truncated integer')
        b = data[i]
        i += 1
        n |= (b & 127) << shift
        if b < 128:
            return n, i
    raise ValueError('Oversized integer')


def encode_block(data):
    out = bytearray()
    positions = {}
    n = len(data)
    literal_start = i = 0

    def remember(p):
        if p + 4 <= n:
            key = data[p:p+4]
            bucket = positions.get(key)
            if bucket is None:
                bucket = positions[key] = deque(maxlen=8)
            bucket.append(p)

    def literals(a, b):
        if b > a:
            out.extend(varint((b-a-1) << 1))
            out.extend(data[a:b])

    while i < n:
        best_len = best_dist = 0
        if i + 4 <= n:
            for p in reversed(positions.get(data[i:i+4], ())):
                length = 4
                while i + length < n and data[p+length] == data[i+length]:
                    length += 1
                if length > best_len:
                    best_len, best_dist = length, i-p
                if i + length == n:
                    break
        if best_len >= 4:
            literals(literal_start, i)
            out.extend(varint(((best_len-4) << 1) | 1))
            out.extend(varint(best_dist))
            for p in range(i, i+best_len):
                remember(p)
            i += best_len
            literal_start = i
        else:
            remember(i)
            i += 1
    literals(literal_start, n)
    return (1, bytes(out)) if len(out) < n else (0, data)


def encode_layered(data, previous=None):
    """Select the smallest of raw, LZ tokens, nested tokens or previous block."""
    if data == previous:
        return 3, b''
    mode, payload = encode_block(data)
    if mode == 1:
        inner_mode, inner_payload = encode_block(payload)
        nested = varint(len(payload)) + inner_payload
        if inner_mode == 1 and len(nested) < len(payload):
            return 2, bytes(nested)
    return mode, payload


def encode_adaptive(data, previous=None):
    mode, payload = encode_layered(data, previous)
    if mode == 3:
        return mode, payload
    best = mode, payload
    # Compare entropy coding on the raw bytes and the best dictionary representation.
    candidates = [(0, data)] if mode == 0 else [(0, data), (mode, payload)]
    for base_mode, base in candidates:
        # Every Huffman symbol uses at least one bit, plus a table.
        if (len(base)+7)//8 + 5 >= len(best[1]):
            continue
        candidate = varint(len(base)) + entropy_encode(base)
        if len(candidate) < len(best[1]):
            best = 4+base_mode, bytes(candidate)
    return best


def decode_adaptive(mode, data, size, previous=None):
    if 4 <= mode <= 6:
        base_mode = mode-4
        length, offset = read_varint(data, 0)
        if not 0 < length <= size or (base_mode == 0 and length != size) or (base_mode != 0 and length >= size):
            raise ValueError('Invalid entropy input length')
        base = entropy_decode(data[offset:], length)
        return decode_layered(base_mode, base, size, previous)
    return decode_layered(mode, data, size, previous)


def decode_layered(mode, data, size, previous=None):
    if mode == 3:
        if data or previous is None or len(previous) != size:
            raise ValueError('Invalid previous-block reference')
        return previous
    if mode == 2:
        token_size, offset = read_varint(data, 0)
        if not 0 < token_size < size:
            raise ValueError('Invalid nested token length')
        tokens = decode_block(1, data[offset:], token_size)
        return decode_block(1, tokens, size)
    return decode_block(mode, data, size)


def decode_block(mode, data, size):
    if mode == 0:
        if len(data) != size:
            raise ValueError('Invalid raw block')
        return data
    if mode != 1:
        raise ValueError('Unknown block mode')
    out = bytearray()
    i = 0
    while i < len(data):
        tag, i = read_varint(data, i)
        if tag & 1:
            length = (tag >> 1) + 4
            dist, i = read_varint(data, i)
            if not 0 < dist <= len(out) or length > size-len(out):
                raise ValueError('Invalid match')
            for _ in range(length):
                out.append(out[-dist])
        else:
            length = (tag >> 1) + 1
            if length > size-len(out) or length > len(data)-i:
                raise ValueError('Invalid literal')
            out.extend(data[i:i+length])
            i += length
    if len(out) != size:
        raise ValueError('Wrong block size')
    return bytes(out)


def exact(src, n):
    data = src.read(n)
    if len(data) != n:
        raise ValueError('Truncated archive')
    return data


def compress(src, dst):
    start = dst.tell()
    dst.write(HEADER.pack(MAGIC, 0, bytes(32)))
    digest = hashlib.sha256()
    size = 0
    previous = None
    while chunk := src.read(BLOCK):
        digest.update(chunk)
        size += len(chunk)
        mode, payload = encode_adaptive(chunk, previous)
        previous = chunk
        dst.write(FRAME.pack(mode, len(payload)))
        dst.write(payload)
    end = dst.tell()
    dst.seek(start)
    dst.write(HEADER.pack(MAGIC, size, digest.digest()))
    dst.seek(end)


def decompress(src, dst):
    magic, size, expected = HEADER.unpack(exact(src, HEADER.size))
    if magic not in (MAGIC, MAGIC_V1, MAGIC_V2):
        raise ValueError('Unsupported BMX format')
    digest = hashlib.sha256()
    remaining = size
    previous = None
    while remaining:
        block_size = min(BLOCK, remaining)
        mode, count = FRAME.unpack(exact(src, FRAME.size))
        if mode == 3 and magic in (MAGIC, MAGIC_V2):
            if count != 0:
                raise ValueError('Invalid reference length')
        elif not 0 < count <= block_size:
            raise ValueError('Invalid frame length')
        payload = exact(src, count)
        if magic == MAGIC_V1:
            chunk = decode_block(mode, payload, block_size)
        elif magic == MAGIC_V2:
            chunk = decode_layered(mode, payload, block_size, previous)
        else:
            chunk = decode_adaptive(mode, payload, block_size, previous)
        previous = chunk
        digest.update(chunk)
        dst.write(chunk)
        remaining -= len(chunk)
    if src.read(1) or digest.digest() != expected:
        raise ValueError('Archive integrity check failed')


def process(action, source, target):
    source, target = Path(source), Path(target)
    if target.exists() or source.resolve() == target.resolve():
        raise FileExistsError('Output already exists; choose a different name')
    temp = None
    try:
        with source.open('rb') as src, tempfile.NamedTemporaryFile(
                mode='w+b', dir=target.parent, delete=False) as dst:
            temp = Path(dst.name)
            (compress if action == 'c' else decompress)(src, dst)
        # Publish only a completely verified result, without replacing existing files.
        os.link(temp, target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return source.stat().st_size, target.stat().st_size


def main():
    parser = argparse.ArgumentParser(description='BMX 0.3 lossless experimental codec')
    parser.add_argument('action', choices=['c', 'd'], help='c = compress, d = decompress')
    parser.add_argument('input')
    parser.add_argument('output')
    args = parser.parse_args()
    try:
        a, b = process(args.action, args.input, args.output)
        print(f'{a:,} -> {b:,} bytes')
        if args.action == 'c' and a:
            print(f'Space saved: {100*(1-b/a):.2f}%')
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
