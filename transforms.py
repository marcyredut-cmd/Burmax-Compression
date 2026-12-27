# SPDX-License-Identifier: GPL-3.0-only
"""Reversible block sorting, move-to-front, and zero-run transforms."""
import native


def bwt_python(data):
    n = len(data)
    if not n:
        raise ValueError('Empty BWT block')
    rank = list(data)
    order = list(range(n))
    k = 1
    while k < n:
        order.sort(key=lambda i: (rank[i], rank[(i+k)%n]))
        next_rank = [0]*n
        for j in range(1,n):
            a,b = order[j-1],order[j]
            next_rank[b] = next_rank[a]+int((rank[a],rank[(a+k)%n]) != (rank[b],rank[(b+k)%n]))
        rank = next_rank
        if rank[order[-1]] == n-1:
            break
        k *= 2
    order.sort(key=lambda i: (rank[i], i))
    return order.index(0), bytes(data[(i-1)%n] for i in order)


def bwt(data):
    result = native.bwt(data)
    return bwt_python(data) if result is None else result


def unbwt(primary, last):
    n = len(last)
    if not 0 <= primary < n:
        raise ValueError('Invalid BWT row')
    counts = [0]*256
    ranks = []
    for c in last:
        ranks.append(counts[c])
        counts[c] += 1
    total=0
    for i,c in enumerate(counts):
        counts[i]=total
        total+=c
    row=primary
    out=bytearray(n)
    for i in range(n-1,-1,-1):
        c=last[row]
        out[i]=c
        row=counts[c]+ranks[row]
    return bytes(out)


def mtf(data):
    alphabet=list(range(256))
    out=bytearray()
    for c in data:
        i=alphabet.index(c)
        out.append(i)
        if i:
            alphabet.insert(0,alphabet.pop(i))
    return bytes(out)


def unmtf(data):
    alphabet=list(range(256))
    out=bytearray()
    for i in data:
        c=alphabet[i]
        out.append(c)
        if i:
            alphabet.insert(0,alphabet.pop(i))
    return bytes(out)


def zero_runs(data, varint):
    out=bytearray()
    run=0
    for c in data:
        if c==0:
            run+=1
        else:
            if run:
                out.append(0)
                out.extend(varint(run))
                run=0
            out.append(c)
    if run:
        out.append(0)
        out.extend(varint(run))
    return bytes(out)


def unzero_runs(data,size,read_varint):
    out=bytearray()
    i=0
    while i<len(data):
        c=data[i]
        i+=1
        if c==0:
            run,i=read_varint(data,i)
            if not 0<run<=size-len(out):
                raise ValueError('Invalid zero run')
            out.extend(bytes(run))
        else:
            if len(out)>=size:
                raise ValueError('Oversized MTF block')
            out.append(c)
    if len(out)!=size:
        raise ValueError('Wrong MTF size')
    return bytes(out)
