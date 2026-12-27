# SPDX-License-Identifier: GPL-3.0-only
"""Canonical Huffman coding, implemented without compression libraries."""
from collections import Counter
import heapq
import struct


def codes(lengths):
    result = {}
    code = previous = 0
    for symbol, length in sorted(lengths.items(), key=lambda item: (item[1], item[0])):
        if not 1 <= length <= 32:
            raise ValueError('Invalid Huffman code length')
        code <<= length-previous
        if code >= 1 << length:
            raise ValueError('Oversubscribed Huffman tree')
        result[symbol] = code, length
        code += 1
        previous = length
    if len(result) > 1 and code != 1 << previous:
        raise ValueError('Incomplete Huffman tree')
    if len(result) == 1 and previous != 1:
        raise ValueError('Invalid single-symbol code')
    return result


def encode(data, limit=None):
    if not data:
        raise ValueError('Empty Huffman input')
    heap = [(count, sym, sym) for sym, count in Counter(data).items()]
    heapq.heapify(heap)
    serial = 256
    while len(heap) > 1:
        a, _, left = heapq.heappop(heap)
        b, _, right = heapq.heappop(heap)
        heapq.heappush(heap, (a+b, serial, (left, right)))
        serial += 1
    lengths = {}

    def walk(node, depth):
        if isinstance(node, int):
            lengths[node] = max(depth, 1)
        else:
            walk(node[0], depth+1)
            walk(node[1], depth+1)

    walk(heap[0][2], 0)
    mapping = codes(lengths)
    if limit is not None:
        bit_count = sum(count*lengths[symbol] for symbol, count in Counter(data).items())
        if 2+2*len(lengths)+(bit_count+7)//8 >= limit:
            return None
    out = bytearray(struct.pack('<H', len(lengths)))
    for symbol, length in sorted(lengths.items()):
        out.extend((symbol, length))
    pending = bits = 0
    for b in data:
        code, width = mapping[b]
        pending = (pending << width) | code
        bits += width
        while bits >= 8:
            bits -= 8
            out.append(pending >> bits)
            pending &= (1 << bits)-1
    if bits:
        out.append(pending << (8-bits))
    return bytes(out)


def decode(payload, size):
    if size <= 0 or len(payload) < 2:
        raise ValueError('Invalid Huffman stream')
    count, = struct.unpack_from('<H', payload)
    end = 2+2*count
    if not 1 <= count <= 256 or len(payload) <= end:
        raise ValueError('Invalid Huffman table')
    lengths = dict(zip(payload[2:end:2], payload[3:end:2]))
    if len(lengths) != count:
        raise ValueError('Duplicate Huffman symbol')
    mapping = {(code, width): sym for sym, (code, width) in codes(lengths).items()}
    max_width = max(lengths.values())
    out = bytearray()
    code = width = 0
    stream = payload[end:]
    for i, b in enumerate(stream):
        for shift in range(7, -1, -1):
            code = (code << 1) | ((b >> shift) & 1)
            width += 1
            symbol = mapping.get((code, width))
            if symbol is not None:
                out.append(symbol)
                code = width = 0
                if len(out) == size:
                    if i != len(stream)-1 or b & ((1 << shift)-1):
                        raise ValueError('Trailing Huffman data')
                    return bytes(out)
            elif width >= max_width:
                raise ValueError('Invalid Huffman code')
    raise ValueError('Truncated Huffman stream')
