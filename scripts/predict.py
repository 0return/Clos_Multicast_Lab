#!/usr/bin/env python3
"""Predict, per (S,G), which spine each last-hop leaf selects in this lab.

The prediction follows the upstream selection of FRR 10.7.0 pimd
(pim_ecmp_nexthop_search() in pimd/pim_nht.c):

* The candidate list is the set of next hops toward S, in the order zebra
  keeps them: sorted by gateway address (lib/nexthop.c, nexthop_cmp()).
* Without "ecmp", the first candidate with a PIM neighbor is used.
* With "ecmp", index = hash(S,G) % N, where N is the number of candidates
  (or the number with a PIM neighbor, if smaller). A candidate without a
  PIM neighbor is skipped, and if it sat at the selected index the index
  moves to the next position.
* Without "ecmp rebalance", an (S,G) keeps its current upstream as long as
  that next hop is still a candidate with a PIM neighbor.
* With static routes of different distances in the MRIB (--mrib-pref, Case E),
  the only candidate is the best route that is still available.

The leaf-to-spine wiring is fixed (leaf ethJ faces spine SJ); the next-hop
order is read from the leaf configuration files, so a change in addressing
is reflected here.

This is a prediction derived from reading the code, not a measurement.
The lab is the evidence: compare with scripts/collect.py.
"""
import argparse
import csv
import ipaddress
import pathlib
import re
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
from frr_ecmp_hash import ecmp_hash  # noqa: E402

LAB = pathlib.Path(__file__).resolve().parent.parent
LEAVES = ("L2", "L3")
SPINES = ("S1", "S2", "S3")


def leaf_order(leaf: str, variant: str) -> list:
    """Spines in the order zebra lists them as next hops on this leaf."""
    cfg = LAB / "configs" / leaf / "frr.conf"
    if variant == "permuted" and (LAB / "configs-permuted" / leaf / "frr.conf").exists():
        cfg = LAB / "configs-permuted" / leaf / "frr.conf"
    text = cfg.read_text()
    gw = {}
    for m in re.finditer(r"interface eth(\d)\n(?:(?!exit).*\n)*? ip address (\S+)/31", text):
        j = int(m.group(1))
        if 1 <= j <= 3:
            gw["S%d" % j] = ipaddress.IPv4Address(m.group(2)) - 1  # spine side is .0
    return sorted(gw, key=lambda s: gw[s])


def frr_select(cands, nbr_up, h, ecmp, current=None, rebalance=False):
    """Emulates pim_ecmp_nexthop_search() for one (S,G)."""
    if current is not None and not rebalance and current in cands and current in nbr_up:
        return current
    mod = 0
    if ecmp:
        consider = min(len(cands), sum(1 for s in cands if s in nbr_up))
        if consider == 0:
            return None
        mod = h % consider
    for i, s in enumerate(cands):
        if s not in nbr_up:
            if i == mod:
                mod += 1
            continue
        if i == mod:
            return s
    return None


def predict(variant, mode, state, source, group_base, count, race,
            down_spine="S1", mrib_pref=None):
    ecmp = mode in ("ecmp", "rebalance")
    rebalance = mode == "rebalance"
    order = {leaf: leaf_order(leaf, variant) for leaf in LEAVES}

    def candidates(leaf, failed):
        avail = [s for s in order[leaf] if not (failed and s == down_spine)]
        if mrib_pref:
            # Unequal costs in the MRIB: only the best available route is a candidate.
            return [s for s in mrib_pref if s in avail][:1]
        return avail

    rows = []
    base = ipaddress.IPv4Address(group_base)
    for i in range(count):
        g = str(base + i)
        h = ecmp_hash(source, g)
        choice = {}
        for leaf in LEAVES:
            cands = candidates(leaf, False)
            sel = frr_select(cands, set(cands), h, ecmp)  # steady state
            if leaf == "L2" and state in ("down", "restored"):
                down = candidates(leaf, True)
                sel = frr_select(down, set(down), h, ecmp, current=sel, rebalance=rebalance)
            if leaf == "L2" and state == "restored":
                # Routing brings the failed spine back; "race" means the route
                # returns before the PIM neighbor on that link is up.
                nbr = set(cands) - ({down_spine} if race else set())
                sel = frr_select(cands, nbr, h, ecmp, current=sel, rebalance=rebalance)
            choice[leaf] = sel
        spines = sorted({choice["L2"], choice["L3"]} - {None})
        rows.append({
            "group": g,
            "hash": h,
            "L2_upstream": choice["L2"],
            "L3_upstream": choice["L3"],
            "L1_uplinks": "+".join(spines),
            "copies": len(spines),
        })
    return order, rows


def summarize(rows):
    n = len(rows)
    agree = sum(1 for r in rows if r["L2_upstream"] == r["L3_upstream"])
    load = {s: sum(1 for r in rows if s in r["L1_uplinks"].split("+")) for s in SPINES}
    copies = sum(r["copies"] for r in rows)
    return (f"groups: {n}  L2/L3 agree: {agree}  redundant (2 copies): {n - agree}  "
            f"copies crossing L1 uplinks: {copies}  "
            f"groups per spine: " + ", ".join(f"{s} {load[s]}" for s in SPINES))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--variant", choices=("default", "permuted"), default="default")
    p.add_argument("--mode", choices=("off", "ecmp", "rebalance"), required=True)
    p.add_argument("--state", choices=("steady", "down", "restored"), default="steady",
                   help="steady; down = the L2 link to --down-spine is down; restored = after it comes back")
    p.add_argument("--down-spine", choices=("S1", "S2", "S3"), default="S1",
                   help="spine whose link to L2 fails in --state down/restored (default S1)")
    p.add_argument("--mrib-pref", help="Case E: spines in order of preference in the MRIB, e.g. S2,S3,S1")
    p.add_argument("--race", action="store_true",
                   help="for --state restored: the route returns before the PIM neighbor")
    p.add_argument("--source", default="192.168.11.10")
    p.add_argument("--group-base", default="232.1.1.1")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--csv", help="write the per-group prediction to this file")
    a = p.parse_args()

    pref = a.mrib_pref.split(",") if a.mrib_pref else None
    order, rows = predict(a.variant, a.mode, a.state, a.source, a.group_base, a.count, a.race,
                          a.down_spine, pref)
    print("next-hop order: " + "  ".join(f"{leaf} [{', '.join(order[leaf])}]" for leaf in LEAVES))
    print(summarize(rows))
    if a.csv:
        with open(a.csv, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
        print(f"written: {a.csv}")


if __name__ == "__main__":
    main()
