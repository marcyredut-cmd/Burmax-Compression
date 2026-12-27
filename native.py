# SPDX-License-Identifier: GPL-3.0-only
"""Optional native accelerator. Build: python native.py (GCC or Clang)."""
import ctypes
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
NAME = 'bmx_native.dll' if sys.platform == 'win32' else ('libbmx_native.dylib' if sys.platform == 'darwin' else 'libbmx_native.so')
try:
    lib = ctypes.CDLL(str(ROOT / NAME))
    lib.encode_window.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
    lib.encode_window.restype = ctypes.c_int
    lib.bwt.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_void_p]
    lib.bwt.restype = ctypes.c_int
    lib.arithmetic_encode.argtypes = [ctypes.c_char_p, ctypes.c_uint32, ctypes.c_int, ctypes.c_void_p, ctypes.c_uint32]
    lib.arithmetic_encode.restype = ctypes.c_int
    lib.arithmetic_decode.argtypes = lib.arithmetic_encode.argtypes
    lib.arithmetic_decode.restype = ctypes.c_int
except (OSError, AttributeError):
    lib = None


def encode(data, history=b''):
    if lib is None:
        return None
    joined = history + data
    out = ctypes.create_string_buffer(2*len(data)+32)
    n = lib.encode_window(joined, len(joined), len(history), out)
    if n < 0:
        raise ValueError('Native encoder failed')
    return (1, out.raw[:n]) if n < len(data) else (0, data)


def bwt(data):
    if lib is None:
        return None
    out = ctypes.create_string_buffer(len(data))
    primary = lib.bwt(data, len(data), out)
    if primary < 0:
        raise ValueError('Native BWT failed')
    return primary, out.raw


if __name__ == '__main__':
    flags = ['-O3', '-shared']
    if sys.platform != 'win32':
        flags.append('-fPIC')
    subprocess.run([os.environ.get('CC', 'gcc'), *flags, str(ROOT/'native.c'), str(ROOT/'arithmetic.c'), '-o', str(ROOT/NAME)], check=True)
    print(ROOT/NAME)
