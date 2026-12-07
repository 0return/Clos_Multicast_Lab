#!/usr/bin/env python3
"""Record the multicast state of the running lab, one row per (S,G).

Run on the lab host (where containerlab runs), from the lab folder:

    python3 scripts/collect.py --label B-default --group-base 232.1.2.1 --count 64

For every group it records the upstream spine selected by L2 and by L3
(from "show ip pim rpf json") and the spine-facing interfaces in the
outgoing list of the first-hop leaf L1 (from "show ip mroute json"). Each
spine-facing interface on L1 is one copy of the flow crossing the fabric.
It also samples the transmit counters of L1's uplinks.

Everything goes to results/<label>-<timestamp>/: the raw output of every
command, summary.csv (same columns as scripts/predict.py) and summary.txt.
With --compare it also checks the result against a predicted CSV.
"""
import argparse
import csv
import datetime
import ipaddress
import json
import pathlib
import subprocess
import time

LAB = pathlib.Path(__file__).resolve().parent.parent
PREFIX = "clab-clos-mcast-"
FRR_NODES = ("L1", "L2", "L3", "S1", "S2", "S3")
SPINES = ("S1", "S2", "S3")
UPLINKS = {"eth1": "S1", "eth2": "S2", "eth3": "S3"}  # leaf ethJ faces spine SJ


def sh(node, *cmd):
    return subprocess.run(["docker", "exec", PREFIX + node, *cmd],
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, check=True).stdout


def vtysh(node, command):
    return sh(node, "vtysh", "-c", command)


def vtysh_json(node, command):
    out = vtysh(node, command)
    return out, (json.loads(out) if out.strip() else {})


def entry(data, group, source):
    g = data.get(group)
    return g.get(source) if isinstance(g, dict) else None


def tx_packets(node, ifaces):
    out = sh(node, "sh", "-c", " ".join(
        f"echo {i} $(cat /sys/class/net/{i}/statistics/tx_packets);" for i in ifaces))
    return {line.split()[0]: int(line.split()[1]) for line in out.strip().splitlines()}


def summarize(rows):
    n = len(rows)
    agree = sum(1 for r in rows if r["L2_upstream"] and r["L2_upstream"] == r["L3_upstream"])
    load = {s: sum(1 for r in rows if s in r["L1_uplinks"].split("+")) for s in SPINES}
    copies = sum(int(r["copies"]) for r in rows)
    redundant = sum(1 for r in rows if int(r["copies"]) > 1)
    return (f"groups: {n}  L2/L3 agree: {agree}  redundant (2+ copies): {redundant}  "
            f"copies crossing L1 uplinks: {copies}  "
            f"groups per spine: " + ", ".join(f"{s} {load[s]}" for s in SPINES))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--label", required=True, help="name for this snapshot, e.g. C-ecmp-down")
    p.add_argument("--source", default="192.168.11.10")
    p.add_argument("--group-base", default="232.1.1.1")
    p.add_argument("--count", type=int, default=1)
    p.add_argument("--interval", type=float, default=5.0, help="seconds between counter samples")
    p.add_argument("--compare", help="predicted CSV from scripts/predict.py")
    a = p.parse_args()

    stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    out = LAB / "results" / f"{a.label}-{stamp}"
    out.mkdir(parents=True)

    raw = {}
    (out / "frr-version.txt").write_text(vtysh("L1", "show version"))
    for node in FRR_NODES:
        (out / f"{node}-multicast.txt").write_text(vtysh(node, "show ip multicast"))
        (out / f"{node}-pim-neighbor.txt").write_text(vtysh(node, "show ip pim neighbor"))
        text, raw[node, "rpf"] = vtysh_json(node, "show ip pim rpf json")
        (out / f"{node}-pim-rpf.json").write_text(text)
        text, raw[node, "mroute"] = vtysh_json(node, "show ip mroute json")
        (out / f"{node}-mroute.json").write_text(text)
    for leaf in ("L2", "L3"):
        (out / f"{leaf}-route-to-source.txt").write_text(
            vtysh(leaf, f"show ip route {a.source}"))

    t0 = tx_packets("L1", UPLINKS)
    time.sleep(a.interval)
    t1 = tx_packets("L1", UPLINKS)
    pps = {UPLINKS[i]: (t1[i] - t0[i]) / a.interval for i in UPLINKS}

    rows = []
    base = ipaddress.IPv4Address(a.group_base)
    for k in range(a.count):
        g = str(base + k)
        row = {"group": g}
        for leaf in ("L2", "L3"):
            e = entry(raw[leaf, "rpf"], g, a.source)
            row[f"{leaf}_upstream"] = UPLINKS.get(e["rpfInterface"], e["rpfInterface"]) if e else ""
        e = entry(raw["L1", "mroute"], g, a.source)
        oil = sorted(UPLINKS[i] for i in (e or {}).get("oil", {}) if i in UPLINKS)
        row["L1_uplinks"] = "+".join(oil)
        row["copies"] = len(oil)
        rows.append(row)

    with open(out / "summary.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

    # Downstream state on each spine: (S,G) entries whose outgoing list still
    # points at L2 (eth2) or L3 (eth3). Stale entries toward L2 show up here
    # after a failure that L2 has already routed around (Case D).
    spine_oil = []
    for sp in SPINES:
        toward = {"L2": 0, "L3": 0}
        for k in range(a.count):
            e = entry(raw[sp, "mroute"], str(base + k), a.source) or {}
            for i in e.get("oil", {}):
                if i == "eth2":
                    toward["L2"] += 1
                elif i == "eth3":
                    toward["L3"] += 1
        spine_oil.append(f"{sp} L2 {toward['L2']} L3 {toward['L3']}")

    lines = [f"label: {a.label}  time: {stamp}  source: {a.source}  "
             f"groups: {a.group_base} x {a.count}",
             summarize(rows),
             "L1 uplink tx pps: " + ", ".join(f"{s} {pps[s]:.0f}" for s in SPINES),
             "spine (S,G) entries forwarding toward each leaf: " + "; ".join(spine_oil)]
    missing = [r["group"] for r in rows if not r["L2_upstream"] or not r["L3_upstream"]]
    if missing:
        lines.append(f"WARNING: no RPF entry on L2 or L3 for {len(missing)} groups "
                     f"(first: {missing[0]}); are both receivers running?")

    if a.compare:
        with open(a.compare) as f:
            pred = {r["group"]: r for r in csv.DictReader(f)}
        diff = [(r, pred[r["group"]]) for r in rows if r["group"] in pred and
                (r["L2_upstream"], r["L3_upstream"], r["L1_uplinks"]) !=
                (pred[r["group"]]["L2_upstream"], pred[r["group"]]["L3_upstream"],
                 pred[r["group"]]["L1_uplinks"])]
        lines.append(f"compared with {a.compare}: {len(rows) - len(diff)} of {len(rows)} groups match")
        for r, q in diff[:20]:
            lines.append(f"  {r['group']}: observed L2 {r['L2_upstream']} L3 {r['L3_upstream']} "
                         f"L1 {r['L1_uplinks']} / predicted L2 {q['L2_upstream']} "
                         f"L3 {q['L3_upstream']} L1 {q['L1_uplinks']}")

    (out / "summary.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"saved in {out.relative_to(LAB)}")


if __name__ == "__main__":
    main()
