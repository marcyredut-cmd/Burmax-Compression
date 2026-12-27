# SPDX-License-Identifier: GPL-3.0-only
"""BMX 1.0.1: experimental lossless block dictionary codec, standard library only."""
import argparse
import hashlib
import os
import struct
import tempfile
import shutil
import stat
from collections import deque, Counter
from functools import lru_cache
import math
import native
import transforms
import arithmetic
from pathlib import Path
from entropy import encode as entropy_encode, decode as entropy_decode

MAGIC_V1 = b'BMX\x01'
MAGIC_V2 = b'BMX\x02'
MAGIC_V3 = b'BMX\x03'
MAGIC_V4 = b'BMX\x04'
MAGIC_V5 = b'BMX\x05'
MAGIC = b'BMX\x06'
WINDOWS = os.name == 'nt'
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


def encode_block(data, history=b''):
    return _cached_block(data,history)


@lru_cache(maxsize=12)
def _cached_block(data, history):
    fast = native.encode(data, history)
    if fast is not None:
        return fast
    return encode_block_python(data, history)


def encode_block_python(data, history=b''):
    original = data
    start = len(history)
    data = history + data
    out = bytearray()
    positions = {}
    n = len(data)
    literal_start = i = start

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

    for p in range(start):
        remember(p)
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
    return (1, bytes(out)) if len(out) < len(original) else (0, original)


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
        prefix = varint(len(base))
        coded = entropy_encode(base, limit=len(best[1])-len(prefix))
        if coded is None:
            continue
        candidate = prefix + coded
        if len(candidate) < len(best[1]):
            best = 4+base_mode, bytes(candidate)
    return best


def delta_encode(data):
    return bytes((x-y)&255 for x,y in zip(data, b'\0'+data))


def delta_decode(data):
    out = bytearray()
    last = 0
    for b in data:
        last = (last+b)&255
        out.append(last)
    return bytes(out)


def estimate(data):
    counts = Counter(data)
    n = len(data)
    return math.log2(n) - sum(v*math.log2(v) for v in counts.values())/n


def encode_v4(data, previous=None):
    best = encode_adaptive(data, previous)
    if best[0] == 3:
        return best
    # Mode 7: references may reach into the previously reconstructed block.
    if previous and len(best[1]) > 4:
        mode, tokens = encode_block(data, previous)
        if mode == 1:
            raw = b'\0'+tokens
            prefix = b'\1'+varint(len(tokens))
            coded = entropy_encode(tokens, limit=min(len(raw), len(best[1]))-len(prefix))
            if coded is not None:
                raw = prefix+coded
            if len(raw) < len(best[1]):
                best = 7, raw
    # Mode 8: reversible first-order prediction. Test only promising samples.
    if len(data) >= 64 and len(best[1]) > 8:
        sample = data[:4096]
        if estimate(delta_encode(sample)) + 0.15 < estimate(sample):
            mode, payload = encode_adaptive(delta_encode(data))
            if len(payload)+1 < len(best[1]):
                best = 8, bytes([mode])+payload
    return best


def split_tokens(tokens):
    tags, distances, literals = bytearray(), bytearray(), bytearray()
    offset=0
    while offset<len(tokens):
        start=offset
        tag,offset=read_varint(tokens,offset)
        tags.extend(tokens[start:offset])
        if tag&1:
            start=offset
            _,offset=read_varint(tokens,offset)
            distances.extend(tokens[start:offset])
        else:
            length=(tag>>1)+1
            if length>len(tokens)-offset:
                raise ValueError('Truncated literal stream')
            literals.extend(tokens[offset:offset+length])
            offset+=length
    return bytes(tags),bytes(distances),bytes(literals)


def encode_split(tokens):
    out=bytearray()
    for stream in split_tokens(tokens):
        mode, payload=encode_adaptive(stream) if stream else (0,b'')
        out.extend(bytes([mode])+varint(len(stream))+varint(len(payload))+payload)
    return bytes(out)


def decode_split(payload,size,history=b''):
    streams=[]
    offset=total=0
    for _ in range(3):
        if offset>=len(payload):
            raise ValueError('Truncated split stream')
        mode=payload[offset]
        offset+=1
        length,offset=read_varint(payload,offset)
        count,offset=read_varint(payload,offset)
        total+=length
        if mode not in (0,1,2,4,5,6) or total>=size or count>length or count>len(payload)-offset:
            raise ValueError('Invalid split stream')
        stream=decode_adaptive(mode,payload[offset:offset+count],length)
        streams.append(stream)
        offset+=count
    if offset!=len(payload):
        raise ValueError('Trailing split payload')
    tags,distances,literals=streams
    out=bytearray()
    t=d=l=0
    while t<len(tags):
        start=t
        tag,t=read_varint(tags,t)
        out.extend(tags[start:t])
        if tag&1:
            start=d
            _,d=read_varint(distances,d)
            out.extend(distances[start:d])
        else:
            length=(tag>>1)+1
            if length>len(literals)-l:
                raise ValueError('Truncated split literals')
            out.extend(literals[l:l+length])
            l+=length
    if d!=len(distances) or l!=len(literals):
        raise ValueError('Unused split data')
    return decode_block(1,out,size,history)


def encode_sorted(data,limit):
    primary,last=transforms.bwt(data)
    runs=transforms.zero_runs(transforms.mtf(last),varint)
    prefix=struct.pack('<H',primary)+varint(len(runs))
    best=prefix+b'\0'+runs
    coded=entropy_encode(runs,limit=min(limit,len(best))-len(prefix)-1)
    if coded is not None:
        best=prefix+b'\1'+coded
    return best


def decode_sorted(payload,size):
    if len(payload)<4:
        raise ValueError('Truncated sorted block')
    primary,=struct.unpack_from('<H',payload)
    length,offset=read_varint(payload,2)
    if not 0<length<=2*size or offset>=len(payload):
        raise ValueError('Invalid sorted block length')
    method=payload[offset]
    encoded=payload[offset+1:]
    if method==0 and len(encoded)==length:
        runs=encoded
    elif method==1:
        runs=entropy_decode(encoded,length)
    else:
        raise ValueError('Invalid sorted block mode')
    last=transforms.unmtf(transforms.unzero_runs(runs,size,read_varint))
    return transforms.unbwt(primary,last)


def encode_v5(data,previous=None):
    best=encode_v4(data,previous)
    if len(data)<64 or len(best[1])<16:
        return best
    # Structured and text-like blocks benefit from separating LZ token roles.
    score=estimate(data[:4096])
    if score<7.8:
        for mode,history in ((9,b''),(10,previous)):
            if history is None:
                continue
            method,tokens=encode_block(data,history)
            if method==1:
                candidate=encode_split(tokens)
                if len(candidate)<len(best[1]):
                    best=mode,candidate
    # Block sorting is costly on random data; only test plausible blocks.
    if len(data)>=256 and score<7.55 and len(best[1])>len(data)*0.08:
        candidate=encode_sorted(data,len(best[1]))
        if len(candidate)<len(best[1]):
            best=11,candidate
    return best


def encode_v6(data,previous=None):
    best=encode_v5(data,previous)
    if len(data)<64 or len(best[1])<24:
        return best
    candidates=[]
    # Order-1 raw coding exploits predictable byte transitions.
    if estimate(data[:4096])<7.7 and len(best[1])>len(data)*0.08:
        candidates.append((0,data))
    base_mode,payload=best
    if base_mode in (1,2,7,9,10):
        candidates.append((base_mode,payload))
    elif base_mode==11:
        # Compare arithmetic coding before the BWT representation's Huffman layer.
        length,offset=read_varint(payload,2)
        runs=payload[offset+1:] if payload[offset]==0 else entropy_decode(payload[offset+1:],length)
        candidates.append((11,payload[:offset]+b'\0'+runs))
    for mode,base in candidates:
        if len(base)<24 or len(base)>2*len(data)+10:
            continue
        for order in (0,1):
            prefix=bytes([mode,order])+varint(len(base))
            coded=arithmetic.encode(base,order)
            candidate=prefix+coded
            if len(candidate)<len(best[1]):
                best=12,candidate
    return best


def decode_v6(mode,data,size,previous=None):
    if mode==12:
        if len(data)<4 or data[0] not in (0,1,2,7,9,10,11) or data[1] not in (0,1):
            raise ValueError('Invalid arithmetic wrapper')
        length,offset=read_varint(data,2)
        if not 0<length<=2*size+10 or (data[0]==0 and length!=size):
            raise ValueError('Invalid arithmetic length')
        base=arithmetic.decode(data[offset:],length,data[1])
        return decode_v5(data[0],base,size,previous)
    return decode_v5(mode,data,size,previous)


def decode_v5(mode,data,size,previous=None):
    if mode==9:
        return decode_split(data,size)
    if mode==10:
        if not previous:
            raise ValueError('Missing split history')
        return decode_split(data,size,previous)
    if mode==11:
        return decode_sorted(data,size)
    return decode_v4(mode,data,size,previous)


def decode_v4(mode, data, size, previous=None):
    if mode == 7:
        if not previous or not data:
            raise ValueError('Missing cross-block history')
        if data[0] == 0:
            tokens = data[1:]
        elif data[0] == 1:
            length, offset = read_varint(data, 1)
            if not 0 < length < size:
                raise ValueError('Invalid cross-block token length')
            tokens = entropy_decode(data[offset:], length)
        else:
            raise ValueError('Unknown cross-block representation')
        return decode_block(1, tokens, size, previous)
    if mode == 8:
        if not data or data[0] not in (0, 1, 2, 4, 5, 6):
            raise ValueError('Invalid prediction mode')
        return delta_decode(decode_adaptive(data[0], data[1:], size))
    return decode_adaptive(mode, data, size, previous)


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


def decode_block(mode, data, size, history=b''):
    if mode == 0:
        if len(data) != size:
            raise ValueError('Invalid raw block')
        return data
    if mode != 1:
        raise ValueError('Unknown block mode')
    out = bytearray(history)
    size += len(history)
    i = 0
    while i < len(data):
        tag, i = read_varint(data, i)
        if tag & 1:
            length = (tag >> 1) + 4
            dist, i = read_varint(data, i)
            if not 0 < dist <= len(out) or length > size-len(out):
                raise ValueError('Invalid match')
            # Bulk copying also works for overlapping LZ references.
            start=len(out)-dist
            if length<=dist:
                out.extend(out[start:start+length])
            else:
                pattern=out[start:]
                out.extend((pattern*((length+dist-1)//dist))[:length])
        else:
            length = (tag >> 1) + 1
            if length > size-len(out) or length > len(data)-i:
                raise ValueError('Invalid literal')
            out.extend(data[i:i+length])
            i += length
    if len(out) != size:
        raise ValueError('Wrong block size')
    return bytes(out[len(history):])


def read_up_to(src, n):
    """Fill a block even if a binary input stream performs short reads."""
    data=src.read(n)
    if data is None:
        raise OSError('Nonblocking stream is unsupported')
    if len(data)==n or not data:
        return data
    parts=[data]
    remaining=n-len(data)
    while remaining:
        chunk=src.read(remaining)
        if chunk is None:
            raise OSError('Nonblocking stream is unsupported')
        if not chunk:
            break
        parts.append(chunk)
        remaining-=len(chunk)
    return b''.join(parts)


def exact(src, n):
    data=read_up_to(src,n)
    if len(data)!=n:
        raise ValueError('Truncated archive')
    return data


PROFILES = ('fast', 'balanced', 'max')


def encode_profile(data, previous=None, profile='balanced'):
    if profile not in PROFILES:
        raise ValueError('Unknown compression profile')
    if data == previous:
        return 3,b''
    try:
        if profile == 'max':
            return encode_v6(data,previous)
        score=estimate(data[:4096]) if data else 0
        if profile == 'fast':
            # Avoid dictionary work on a nearly uniform sample.
            if len(data)>=4096 and score>=7.85:
                return 0,data
            return encode_block(data)
        # One measured dictionary pass before skipping expensive candidates.
        local=encode_block(data)
        if len(data)>=4096 and score>=7.8 and len(local[1])>=0.995*len(data):
            return local
        return encode_v6(data,previous)
    finally:
        _cached_block.cache_clear()


def compress(src, dst, profile='balanced', progress=None, total=None):
    if profile not in PROFILES:
        raise ValueError('Unknown compression profile')

    start = dst.tell()
    dst.write(HEADER.pack(MAGIC, 0, bytes(32)))
    digest = hashlib.sha256()
    size = 0
    previous = None
    if progress:
        progress(0,total)
    while chunk := read_up_to(src,BLOCK):
        digest.update(chunk)
        size += len(chunk)
        mode, payload = encode_profile(chunk, previous, profile)
        previous = chunk
        dst.write(FRAME.pack(mode, len(payload)))
        dst.write(payload)
        if progress:
            progress(size,total)
    end = dst.tell()
    dst.seek(start)
    dst.write(HEADER.pack(MAGIC, size, digest.digest()))
    dst.seek(end)


def read_header(src):
    magic,size,expected=HEADER.unpack(exact(src,HEADER.size))
    if magic not in (MAGIC,MAGIC_V1,MAGIC_V2,MAGIC_V3,MAGIC_V4,MAGIC_V5):
        raise ValueError('Unsupported BMX format')
    return magic,size,expected


def decompress(src, dst, progress=None, max_output=None):
    magic,size,expected=read_header(src)
    if max_output is not None and (max_output<0 or size>max_output):
        raise ValueError('Declared output exceeds allowed byte limit')
    digest = hashlib.sha256()
    remaining = size
    previous = None
    if progress:
        progress(0,size)
    while remaining:
        block_size = min(BLOCK, remaining)
        mode, count = FRAME.unpack(exact(src, FRAME.size))
        if mode == 3 and magic in (MAGIC, MAGIC_V2, MAGIC_V3, MAGIC_V4, MAGIC_V5):
            if count != 0:
                raise ValueError('Invalid reference length')
        elif not 0 < count <= block_size:
            raise ValueError('Invalid frame length')
        payload = exact(src, count)
        if magic == MAGIC_V1:
            chunk = decode_block(mode, payload, block_size)
        elif magic == MAGIC_V2:
            chunk = decode_layered(mode, payload, block_size, previous)
        elif magic == MAGIC_V3:
            chunk = decode_adaptive(mode, payload, block_size, previous)
        elif magic == MAGIC_V4:
            chunk = decode_v4(mode, payload, block_size, previous)
        elif magic == MAGIC_V5:
            chunk = decode_v5(mode, payload, block_size, previous)
        else:
            chunk = decode_v6(mode, payload, block_size, previous)
        previous = chunk
        digest.update(chunk)
        dst.write(chunk)
        remaining -= len(chunk)
        if progress:
            progress(size-remaining,size)
    if src.read(1) or digest.digest() != expected:
        raise ValueError('Archive integrity check failed')


def fingerprint(info):
    return info.st_dev,info.st_ino,info.st_size,info.st_mtime_ns,info.st_ctime_ns


def source_snapshot(path,src,path_before):
    # Windows path.stat and fstat may report different inode, device and
    # timestamp precision for the same file. Compare each API to itself.
    opened=os.fstat(src.fileno())
    named=path.stat()
    if (fingerprint(named)!=fingerprint(path_before)
            or opened.st_size!=named.st_size
            or (not WINDOWS and fingerprint(opened)!=fingerprint(named))):
        raise ValueError('Source file changed during operation; retry with a stable file')
    return opened,named


def check_source(path,src,initial,named_initial):
    if (fingerprint(os.fstat(src.fileno()))!=fingerprint(initial)
            or fingerprint(path.stat())!=fingerprint(named_initial)):
        raise ValueError('Source file changed during operation; retry with a stable file')


class NullSink:
    def write(self,data):
        return len(data)


def verify_archive(source,progress=None,max_output=None):
    source=Path(source)
    if not source.is_file():
        raise ValueError('Input must be a regular file')
    path_before=source.stat()
    with source.open('rb') as src:
        initial,named_initial=source_snapshot(source,src,path_before)
        decompress(src,NullSink(),progress,max_output)
        check_source(source,src,initial,named_initial)
    return initial.st_size


def process(action, source, target, profile='balanced', progress=None,max_output=None):
    source,target=Path(source),Path(target)
    if action not in ('c','d'):
        raise ValueError('Invalid action')
    if not source.is_file():
        raise ValueError('Input must be a regular file')
    if target.exists() or source.resolve()==target.resolve():
        raise FileExistsError('Output already exists; choose a different name')
    path_before=source.stat()
    temp=None
    try:
        with source.open('rb') as src,tempfile.NamedTemporaryFile(
                mode='w+b',dir=target.parent,delete=False) as dst:
            temp=Path(dst.name)
            initial,named_initial=source_snapshot(source,src,path_before)
            if not stat.S_ISREG(initial.st_mode):
                raise ValueError('Input must be a regular file')
            if action=='c':
                compress(src,dst,profile,progress,initial.st_size)
            else:
                free=shutil.disk_usage(target.parent).free
                limit=free if max_output is None else min(free,max_output)
                decompress(src,dst,progress,limit)
            check_source(source,src,initial,named_initial)
            output_size=dst.tell()
        # Publish completed output without replacing any pre-existing file.
        # Windows rename is atomic on the same volume and refuses to replace
        # an existing target; it also works on filesystems without hard links.
        if WINDOWS:
            os.rename(temp,target)
        else:
            os.link(temp,target)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)
    return initial.st_size,output_size


def main():
    parser = argparse.ArgumentParser(description='BMX 1.0.1 lossless experimental codec')
    parser.add_argument('action', choices=['c','d','v','i'], help='c = compress, d = decompress, v = verify, i = inspect header')
    parser.add_argument('input')
    parser.add_argument('output',nargs='?')
    parser.add_argument('--profile', choices=PROFILES, default='balanced', help='compression speed/ratio trade-off')
    parser.add_argument('--max-output',type=int,help='optional maximum restored size, in bytes')
    args = parser.parse_args()
    try:
        if args.action in ('v','i'):
            if args.output is not None:
                parser.error('No output path is needed for verify or inspect')
            if args.action=='v':
                verify_archive(args.input,max_output=args.max_output)
                print('Archive verified: SHA-256 matches')
            else:
                with Path(args.input).open('rb') as src:
                    magic,size,digest=read_header(src)
                print(f'Format: {magic[-1]}; declared restored size: {size:,} bytes; stored SHA-256: {digest.hex()} (not verified)')
            return
        if args.output is None:
            parser.error('Output path required')
        a,b=process(args.action,args.input,args.output,args.profile,max_output=args.max_output)
        print(f'{a:,} -> {b:,} bytes')
        if args.action == 'c' and a:
            print(f'Space saved: {100*(1-b/a):.2f}%')
    except (OSError, ValueError, struct.error) as exc:
        parser.exit(1, f'Error: {exc}\n')


if __name__ == '__main__':
    main()
