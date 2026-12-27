# SPDX-License-Identifier: GPL-3.0-only
"""32-bit adaptive arithmetic codec; order 0 or previous-byte context."""
import ctypes
import native

MASK=(1<<32)-1
HALF=1<<31
Q1=1<<30
Q3=3<<30


class Model:
    def __init__(self):
        self.t=[0]+[i&-i for i in range(1,257)]
        self.total=256

    def sum(self,i):
        s=0
        while i:
            s+=self.t[i]
            i-=i&-i
        return s

    def update(self,s):
        if self.total>=16384:
            return
        self.total+=1
        i=s+1
        while i<=256:
            self.t[i]+=1
            i+=i&-i

    def find(self,v):
        i=s=0
        b=256
        while b:
            j=i+b
            if j<=256 and s+self.t[j]<=v:
                i=j
                s+=self.t[j]
            b>>=1
        return i,s


def encode_python(data,order):
    ms=[Model() for _ in range(257 if order else 1)]
    lo,hi,pending,ctx=0,MASK,0,256 if order else 0
    out=bytearray()
    bits=0
    def bit(b):
        nonlocal bits
        if bits%8==0:
            out.append(0)
        out[-1]|=b<<(7-bits%8)
        bits+=1
    def emit(b):
        nonlocal pending
        bit(b)
        while pending:
            bit(b^1)
            pending-=1
    for s in data:
        m=ms[ctx]
        span=hi-lo+1
        hi=lo+span*m.sum(s+1)//m.total-1
        lo+=span*m.sum(s)//m.total
        while True:
            if hi<HALF:
                emit(0)
            elif lo>=HALF:
                emit(1);lo-=HALF;hi-=HALF
            elif lo>=Q1 and hi<Q3:
                pending+=1;lo-=Q1;hi-=Q1
            else:
                break
            lo=(lo<<1)&MASK
            hi=((hi<<1)|1)&MASK
        m.update(s)
        if order:
            ctx=s
    pending+=1
    emit(int(lo>=Q1))
    return bytes(out)


def decode_python(data,size,order):
    ms=[Model() for _ in range(257 if order else 1)]
    lo,hi,ctx=0,MASK,256 if order else 0
    pos=0
    def bit():
        nonlocal pos
        i=pos
        pos+=1
        return (data[i//8]>>(7-i%8))&1 if i//8<len(data) else 0
    val=0
    for _ in range(32):
        val=(val<<1)|bit()
    out=bytearray()
    for _ in range(size):
        m=ms[ctx]
        span=hi-lo+1
        if not lo<=val<=hi:
            raise ValueError('Invalid arithmetic interval')
        s,a=m.find(((val-lo+1)*m.total-1)//span)
        if s>=256:
            raise ValueError('Invalid arithmetic symbol')
        hi=lo+span*m.sum(s+1)//m.total-1
        lo+=span*a//m.total
        while True:
            if hi<HALF:
                pass
            elif lo>=HALF:
                lo-=HALF;hi-=HALF;val-=HALF
            elif lo>=Q1 and hi<Q3:
                lo-=Q1;hi-=Q1;val-=Q1
            else:
                break
            lo=(lo<<1)&MASK
            hi=((hi<<1)|1)&MASK
            val=((val<<1)|bit())&MASK
        out.append(s)
        m.update(s)
        if order:
            ctx=s
    return bytes(out)


def encode(data,order):
    if not 0<len(data)<=131082 or order not in (0,1):
        raise ValueError('Invalid arithmetic input')
    if native.lib is None:
        return encode_python(data,order)
    out=ctypes.create_string_buffer(2*len(data)+16)
    n=native.lib.arithmetic_encode(data,len(data),order,out,len(out))
    if n<0:
        raise ValueError('Native arithmetic encoder failed')
    return out.raw[:n]


def decode(data,size,order):
    if not data or not 0<size<=131082 or order not in (0,1):
        raise ValueError('Invalid arithmetic stream')
    if native.lib is None:
        return decode_python(data,size,order)
    out=ctypes.create_string_buffer(size)
    if native.lib.arithmetic_decode(data,len(data),order,out,size)!=0:
        raise ValueError('Native arithmetic decoder failed')
    return out.raw
