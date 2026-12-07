#!/usr/bin/env python3
"""Share of (S,G) entries per upstream neighbor under the Router-ID and Color
procedures of draft-ietf-pim-deterministic-ecmp-01 (highest hash wins).

The hash is Bob Jenkins' one-at-a-time over S, G and the Router ID (or the
32-bit Color), laid out in network byte order, as in Section 3 of the draft.
The implementation is checked against the sample values in its Appendix C.
Sources are drawn uniformly from 1.0.0.0-223.255.255.255 and groups from
232.0.0.0/8. Ties (equal hash values) are counted separately.

Usage: python3 scripts/hrw_share.py [--samples N] [--seed N]
"""
import argparse
import ipaddress
import random
import struct

M = 0xFFFFFFFF


def one_at_a_time(key: bytes) -> int:
    h = 0
    for b in key:
        h = (h + b) & M
        h = (h + (h << 10)) & M
        h ^= h >> 6
    h = (h + (h << 3)) & M
    h ^= h >> 11
    return (h + (h << 15)) & M


def dhash(s: int, g: int, rid: int) -> int:
    return one_at_a_time(struct.pack("!III", s, g, rid))


def ip(a: str) -> int:
    return int(ipaddress.IPv4Address(a))


def check_samples():
    s, g = ip("192.0.0.2"), ip("224.1.1.1")
    assert [dhash(s, g, ip(r)) for r in ("10.0.0.1", "10.0.0.2", "10.0.0.3")] == \
        [361722995, 4027394415, 670832976]
    assert [dhash(s, g, c) for c in (10, 20, 30)] == [3358313248, 2756903791, 2580115048]


def shares(ids, samples, rng):
    wins = [0] * len(ids)
    ties = 0
    for _ in range(samples):
        s = rng.randrange(ip("1.0.0.0"), ip("224.0.0.0"))
        g = rng.randrange(ip("232.0.0.0"), ip("233.0.0.0"))
        hs = [dhash(s, g, i) for i in ids]
        best = max(hs)
        if hs.count(best) > 1:
            ties += 1
            continue
        wins[hs.index(best)] += 1
    total = samples - ties
    return [100.0 * w / total for w in wins], ties


def moved(before, after, samples, rng):
    """Fraction of entries whose selected neighbor changes between two sets."""
    n = 0
    for _ in range(samples):
        s = rng.randrange(ip("1.0.0.0"), ip("224.0.0.0"))
        g = rng.randrange(ip("232.0.0.0"), ip("233.0.0.0"))
        pick = lambda ids: max(ids, key=lambda i: dhash(s, g, i))
        n += pick(before) != pick(after)
    return 100.0 * n / samples


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--samples", type=int, default=200000)
    p.add_argument("--seed", type=int, default=1)
    a = p.parse_args()
    check_samples()
    rng = random.Random(a.seed)
    rand_ids = [rng.getrandbits(32) for _ in range(3)]
    cases = [
        ("Router IDs 10.0.0.1-10.0.0.3", [ip("10.0.0.%d" % i) for i in (1, 2, 3)]),
        ("Router IDs 10.0.0.1-10.0.0.4", [ip("10.0.0.%d" % i) for i in (1, 2, 3, 4)]),
        ("Colors 1-3", [1, 2, 3]),
        ("Colors 1-4", [1, 2, 3, 4]),
        ("Router IDs 10.1.0.1, 10.2.0.1, 10.3.0.1", [ip("10.%d.0.1" % i) for i in (1, 2, 3)]),
        ("Random Router IDs (3)", rand_ids),
    ]
    print(f"samples per case: {a.samples}, seed {a.seed}; Appendix C sample values match")
    for name, ids in cases:
        sh, ties = shares(ids, a.samples, rng)
        print(f"{name:42s} " + "  ".join(f"{x:5.1f}%" for x in sh) + f"  (ties: {ties})")
    three = [ip("10.0.0.%d" % i) for i in (1, 2, 3)]
    four = three + [ip("10.0.0.4")]
    print(f"entries that move when 10.0.0.4 is added to 10.0.0.1-3: "
          f"{moved(three, four, a.samples, rng):.1f}%")
    print(f"entries that move when 10.0.0.2 is removed from 10.0.0.1-3: "
          f"{moved(three, [three[0], three[2]], a.samples, rng):.1f}%")


if __name__ == "__main__":
    main()
