#!/usr/bin/env python3
"""FRR pimd ECMP hash, ported from FRR 10.7.0.

pimd/pim_nht.c pim_compute_ecmp_hash() returns
prefix_hash_key(S/32) XOR prefix_hash_key(G/32). prefix_hash_key()
(lib/prefix.c) runs jhash() (lib/jhash.c) with initval 0x55aa5a5a over the
first 12 bytes of a zeroed struct prefix: family (AF_INET = 2), one pad
byte, prefixlen (16 bits, little endian), four pad bytes, then the address
in network byte order. The byte layout assumes a little-endian host, which
covers both x86_64 and arm64.
"""
import ipaddress
import struct

_GOLDEN = 0x9E3779B9
_M = 0xFFFFFFFF


def _mix(a, b, c):
    a = (a - b - c) & _M; a ^= c >> 13
    b = (b - c - a) & _M; b ^= (a << 8) & _M
    c = (c - a - b) & _M; c ^= b >> 13
    a = (a - b - c) & _M; a ^= c >> 12
    b = (b - c - a) & _M; b ^= (a << 16) & _M
    c = (c - a - b) & _M; c ^= b >> 5
    a = (a - b - c) & _M; a ^= c >> 3
    b = (b - c - a) & _M; b ^= (a << 10) & _M
    c = (c - a - b) & _M; c ^= b >> 15
    return a, b, c


def jhash(key: bytes, initval: int) -> int:
    a = b = _GOLDEN
    c = initval & _M
    k = key
    while len(k) >= 12:
        a = (a + int.from_bytes(k[0:4], "little")) & _M
        b = (b + int.from_bytes(k[4:8], "little")) & _M
        c = (c + int.from_bytes(k[8:12], "little")) & _M
        a, b, c = _mix(a, b, c)
        k = k[12:]
    c = (c + len(key)) & _M
    n = len(k)
    # Tail bytes; byte 8 and up go to c shifted by 8 (the low byte of c
    # holds the length), as in lib/jhash.c.
    if n >= 11: c = (c + (k[10] << 24)) & _M
    if n >= 10: c = (c + (k[9] << 16)) & _M
    if n >= 9:  c = (c + (k[8] << 8)) & _M
    if n >= 8:  b = (b + (k[7] << 24)) & _M
    if n >= 7:  b = (b + (k[6] << 16)) & _M
    if n >= 6:  b = (b + (k[5] << 8)) & _M
    if n >= 5:  b = (b + k[4]) & _M
    if n >= 4:  a = (a + (k[3] << 24)) & _M
    if n >= 3:  a = (a + (k[2] << 16)) & _M
    if n >= 2:  a = (a + (k[1] << 8)) & _M
    if n >= 1:  a = (a + k[0]) & _M
    a, b, c = _mix(a, b, c)
    return c


def prefix_hash_key(addr: str) -> int:
    key = struct.pack("<BxH4x", 2, 32) + ipaddress.IPv4Address(addr).packed
    return jhash(key, 0x55AA5A5A)


def ecmp_hash(source: str, group: str) -> int:
    return prefix_hash_key(source) ^ prefix_hash_key(group)


if __name__ == "__main__":
    import sys
    s, g = sys.argv[1], sys.argv[2]
    print(ecmp_hash(s, g))
