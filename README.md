# Clos multicast reference lab

Reference topology for `draft-gomez-mboned-clos-multicast-operations`. Every
case described in the draft is meant to be reproducible here, with freely
available images only: FRRouting 10.7.0 for the fabric and Alpine Python for
the hosts. The host needs Docker, Containerlab, and Python 3.6 or later.

The results of the reference runs are in `results/` and summarized in
[Results of the reference runs](#results-of-the-reference-runs).

## Test plan

| Case | Variant | What it shows | Draft section |
|---|---|---|---|
| A | default and permuted | Default selection (first next hop); whether leaves agree depends on how their uplinks are numbered | 3.1, 6.2 |
| B | default and permuted | Selection with `ecmp` (hash mod N) over 64 groups | 3.1 |
| C | default | A leaf-spine link fails and recovers, with `ecmp` (keep) and `ecmp rebalance` (recompute); a third run holds the PIM adjacency down while the route returns | 4.2, 4.3 |

Run A, B and C on the default variant, then A and B on the permuted
variant. Every case lists what FRR's code predicts. The prediction is a
reading of the code; the lab output is the evidence, and nothing goes into
the draft until the lab confirms it.

## Topology

```
        +------+     +------+     +------+
        |  S1  |     |  S2  |     |  S3  |
        +------+     +------+     +------+
       (every spine connects to every leaf)
        +------+     +------+     +------+
        |  L1  |     |  L2  |     |  L3  |
        +------+     +------+     +------+
           |            |            |
          src          rcv2         rcv3
```

Wiring rule: spine `Sj` interface `eth<i>` connects to leaf `Li` interface
`eth<j>`. Leaf `eth4` faces the host.

| Item | Addressing |
|---|---|
| Spine loopbacks | S1 10.0.0.1, S2 10.0.0.2, S3 10.0.0.3 |
| Leaf loopbacks | L1 10.0.0.11, L2 10.0.0.12, L3 10.0.0.13 |
| Leaf Li to spine Sj | 10.(10+i).j.0/31, spine .0, leaf .1 (e.g. L2-S1 = 10.12.1.0/31) |
| Host LANs | L1 192.168.11.0/24, L2 192.168.12.0/24, L3 192.168.13.0/24, router .1, host .10 |
| Source | 192.168.11.10 behind L1 |
| Groups | SSM, one block of 232.1.x.0/24 per case, UDP port 5000 |

Underlay: OSPF area 0 with point-to-point links, so each leaf has three
equal-cost paths to every other leaf. Multicast: PIM-SSM (FRR default SSM
range 232.0.0.0/8), IGMPv3 on the host-facing interfaces. No RP.

Two variants share the same wiring, costs and container names:

| Variant | Topology file | L3 next-hop order toward the source |
|---|---|---|
| default | `clos-mcast.clab.yml` | S1, S2, S3 (same as L2) |
| permuted | `clos-mcast-permuted.clab.yml` | S3, S2, S1 |

The permuted variant swaps the subnets of the L3-S1 and L3-S3 links
(`configs-permuted/`). FRR keeps equal-cost next hops sorted by gateway
address, so this is the only change needed to make L3 list the spines in a
different order than L2. Destroy one variant before deploying the other.

## Files

| File | Purpose |
|---|---|
| `scripts/mcast_send.py`, `scripts/mcast_recv.py` | Source and receivers. The receiver reports lost packets per group from the sequence numbers the source writes. |
| `scripts/pim_mode.sh` | Sets `ecmp` off, on, or with `rebalance` on all six FRR nodes. |
| `scripts/predict.py` | Predicts, per (S,G), the spine each leaf selects. It follows the code of FRR 10.7.0 pimd and reads the next-hop order from the configs. |
| `scripts/frr_ecmp_hash.py` | Port of the pimd ECMP hash used by `predict.py`. |
| `scripts/collect.py` | Records the state of the running lab into `results/`, one row per (S,G), and compares it with a prediction. |
| `scripts/hrw_share.py` | Simulates the Router-ID and Color procedures of draft-ietf-pim-deterministic-ecmp-01 (share per neighbor, entries that move when a neighbor is added or removed). Checked against the draft's sample hash values. FRR does not implement that draft, so this part is a simulation, not a lab case. |

## Step 0: check that the kernel supports multicast routing

FRR's `pimd` needs IP multicast routing (`CONFIG_IP_MROUTE`) in the kernel of
the host that runs the containers. Check before deploying:

```
cat /proc/net/ip_mr_vif
```

If the file exists, it prints a header line and the kernel supports
multicast routing. If it does not exist, `pimd` cannot install multicast
routes and no case works. The reference runs used a Linux host running
RHEL 8.10, whose kernel has it.

## Images

The topology uses `quay.io/frrouting/frr:10.7.0` and `python:3.12-alpine`.
If Docker Hub refuses the second pull with "429 Too Many Requests", pull the
same image from the public ECR mirror and tag it with the expected name:

```
docker pull public.ecr.aws/docker/library/python:3.12-alpine
```

```
docker tag public.ecr.aws/docker/library/python:3.12-alpine python:3.12-alpine
```

## Deploy

```
sudo containerlab deploy -t clos-mcast.clab.yml
```

Wait until the underlay is complete before starting any case. On L2 and L3
the route to the source must have three next hops, and each leaf must have
three PIM neighbors:

```
docker exec clab-clos-mcast-L2 vtysh -c "show ip route 192.168.11.10" -c "show ip pim neighbor"
```

```
docker exec clab-clos-mcast-L3 vtysh -c "show ip route 192.168.11.10" -c "show ip pim neighbor"
```

## How each case runs

1. Set the mode with `scripts/pim_mode.sh`.
2. Write the prediction with `scripts/predict.py --csv`.
3. Start both receivers, then the source, each in its own terminal.
4. Wait about 15 seconds and run `scripts/collect.py --compare`.
5. Stop the source and the receivers (Ctrl-C) before the next case.

A mode change applies only to (S,G) entries created after it, so every case
uses its own block of groups. Each run of `collect.py` creates a folder in
`results/`.

## Case A: default upstream selection (no `ecmp`)

Without `ecmp`, FRR uses the first next hop. Groups 232.1.1.1 to 232.1.1.8.

```
sh scripts/pim_mode.sh off
```

```
python3 scripts/predict.py --mode off --group-base 232.1.1.1 --count 8 --csv results/pred-A-default.csv
```

Terminal 1, receiver behind L2:

```
docker exec -it clab-clos-mcast-rcv2 python3 /scripts/mcast_recv.py --iface-ip 192.168.12.10 --source 192.168.11.10 --group-base 232.1.1.1 --count 8
```

Terminal 2, receiver behind L3:

```
docker exec -it clab-clos-mcast-rcv3 python3 /scripts/mcast_recv.py --iface-ip 192.168.13.10 --source 192.168.11.10 --group-base 232.1.1.1 --count 8
```

Terminal 3, source behind L1:

```
docker exec -it clab-clos-mcast-src python3 /scripts/mcast_send.py --iface-ip 192.168.11.10 --group-base 232.1.1.1 --count 8
```

Terminal 4:

```
python3 scripts/collect.py --label A-default --group-base 232.1.1.1 --count 8 --compare results/pred-A-default.csv
```

Expected: default, all 8 groups on S1, one copy each. Permuted, L2 on S1 and
L3 on S3 for every group, two copies each.

## Case B: `ecmp`

With `ecmp`, FRR selects next hop number hash(S,G) mod N in its list.
Groups 232.1.2.1 to 232.1.2.64.

```
sh scripts/pim_mode.sh ecmp
```

```
python3 scripts/predict.py --mode ecmp --group-base 232.1.2.1 --count 64 --csv results/pred-B-default.csv
```

Start the receivers and the source as in Case A with `--group-base
232.1.2.1 --count 64`, then:

```
python3 scripts/collect.py --label B-default --group-base 232.1.2.1 --count 64 --compare results/pred-B-default.csv
```

Expected: default, L2 and L3 agree on all 64 groups, spread 21/20/23 over
S1/S2/S3. Permuted, they agree only on the 20 groups whose index selects
S2, which sits in the middle of both lists. The other 44 groups cross the
fabric twice, so the first-hop leaf sends 108 copies instead of 64.

## Case C: a change in the set of equal-cost neighbors

Default variant. Each sub-case uses a fresh block of 64 groups and takes
three snapshots: steady, with the L2-S1 link down, and after it comes back.

| Sub-case | Mode | Groups |
|---|---|---|
| C1 | `ecmp` | 232.1.3.1 to 232.1.3.64 |
| C2 | `ecmp rebalance` | 232.1.4.1 to 232.1.4.64 |

C1:

```
sh scripts/pim_mode.sh ecmp
```

```
for s in steady down restored; do python3 scripts/predict.py --mode ecmp --state $s --group-base 232.1.3.1 --count 64 --csv results/pred-C1-$s.csv; done
```

Start the receivers with `--loss-csv /results/C1-rcv2-loss.csv` (and
`C1-rcv3-loss.csv` on rcv3), and the source, all with `--group-base
232.1.3.1 --count 64`. Then:

```
python3 scripts/collect.py --label C1-steady --group-base 232.1.3.1 --count 64 --compare results/pred-C1-steady.csv
```

```
docker exec clab-clos-mcast-L2 ip link set eth1 down
```

Wait 10 seconds:

```
python3 scripts/collect.py --label C1-down --group-base 232.1.3.1 --count 64 --compare results/pred-C1-down.csv
```

```
docker exec clab-clos-mcast-L2 ip link set eth1 up
```

Wait until L2 shows three PIM neighbors again, then 30 seconds more:

```
python3 scripts/collect.py --label C1-restored --group-base 232.1.3.1 --count 64 --compare results/pred-C1-restored.csv
```

C2: the same steps with `sh scripts/pim_mode.sh rebalance`, `--mode
rebalance`, groups 232.1.4.1 and labels `C2-...`.

Expected:

| Snapshot | C1 `ecmp`: redundant groups | C2 `ecmp rebalance`: redundant groups |
|---|---|---|
| steady | 0 | 0 |
| L2-S1 down | 24 (only the groups that were on S1 move) | 38 (every group is recomputed over two next hops) |
| restored | 24 (nothing moves back) | 0 (every group is recomputed over three next hops) |

The receivers' loss files show which groups lost packets while moving.

### C2 with the PIM adjacency held down

With `ecmp rebalance`, the result after recovery depends on whether the
route via S1 returns before the PIM neighbor on that link. In this lab the
PIM neighbor comes up first: FRR sends a Hello as soon as the link is up,
and OSPF takes a few seconds longer. This run forces the other order by
disabling PIM on the S1 side of the link before it comes back. It reuses the
C2 groups and needs the race prediction:

```
python3 scripts/predict.py --mode rebalance --state restored --race --group-base 232.1.4.1 --count 64 --csv results/pred-C2-restored-race.csv
```

With `rebalance` still set, start the receivers and the source with
`--group-base 232.1.4.1 --count 64` (loss files `C2r-rcv2-loss.csv` and
`C2r-rcv3-loss.csv`) and take a steady snapshot:

```
python3 scripts/collect.py --label C2r-steady --group-base 232.1.4.1 --count 64 --compare results/pred-C2-steady.csv
```

Take the link down, disable PIM on the S1 side, and bring the link back:

```
docker exec clab-clos-mcast-L2 ip link set eth1 down
```

Wait 10 seconds:

```
docker exec clab-clos-mcast-S1 vtysh -c 'conf t' -c 'interface eth2' -c 'no ip pim'
```

```
docker exec clab-clos-mcast-L2 ip link set eth1 up
```

Wait until the route to the source lists 10.12.1.0 again, then 15 seconds
more. L2 must show three next hops and only two PIM neighbors:

```
docker exec clab-clos-mcast-L2 vtysh -c 'show ip route 192.168.11.0/24' -c 'show ip pim neighbor'
```

```
python3 scripts/collect.py --label C2-race --group-base 232.1.4.1 --count 64 --compare results/pred-C2-restored-race.csv
```

Enable PIM again on S1:

```
docker exec clab-clos-mcast-S1 vtysh -c 'conf t' -c 'interface eth2' -c 'ip pim'
```

Wait until L2 shows three PIM neighbors, then 30 seconds more:

```
python3 scripts/collect.py --label C2-race-after --group-base 232.1.4.1 --count 64 --compare results/pred-C2-restored-race.csv
```

Expected: 36 redundant groups in both snapshots, with every L2 group on S2.
FRR does not recompute an (S,G) that already has an upstream neighbor when a
new PIM neighbor comes up, so the result stays after the adjacency returns.
vtysh may print "No changes found to be committed!" after the `conf t`
commands; the change is applied anyway.

## Permuted variant: Cases A and B again

```
sudo containerlab destroy -t clos-mcast.clab.yml --cleanup && sudo containerlab deploy -t clos-mcast-permuted.clab.yml
```

Check the underlay as in Deploy; on L3, `show ip route 192.168.11.10` now
lists 10.13.1.0 (S3) first. A redeploy loads the mode from the configs
(`ecmp` off), so set it again for Case B. Run Cases A and B with
`--variant permuted` on `predict.py` and labels ending in `-permuted`, for
example:

```
python3 scripts/predict.py --variant permuted --mode ecmp --group-base 232.1.2.1 --count 64 --csv results/pred-B-permuted.csv
```

```
python3 scripts/collect.py --label B-permuted --group-base 232.1.2.1 --count 64 --compare results/pred-B-permuted.csv
```

## Results

`collect.py` writes `results/<label>-<timestamp>/` with the raw output of
every command, `summary.csv`, and `summary.txt`. The summary includes the
FRR version, the transmit rate of each L1 uplink, the downstream state of
each spine, and the comparison with the prediction. The receivers' loss
files go to `results/` too. Nothing goes into the draft until it has been
reproduced here.

## Results of the reference runs

Run on 7 December 2026 with FRRouting 10.7.0, Containerlab 0.83.0 and
Docker 29.10.1 on a RHEL 8.10 host. Every snapshot matched its prediction
for every group. "Copies" is the number of (S,G) copies that the first-hop
leaf L1 sends to the spines; one per group means no redundant flows.

| Snapshot | Mode | Groups | Redundant | Copies | L2 groups per spine (S1/S2/S3) |
|---|---|---|---|---|---|
| A-default | off | 8 | 0 | 8 | 8/0/0 |
| A-permuted | off | 8 | 8 | 16 | 8/0/0 |
| B-default | ecmp | 64 | 0 | 64 | 21/20/23 |
| B-permuted | ecmp | 64 | 44 | 108 | 21/20/23 |
| C1-steady | ecmp | 64 | 0 | 64 | 24/23/17 |
| C1-down | ecmp | 64 | 24 | 88 | 0/33/31 |
| C1-restored | ecmp | 64 | 24 | 88 | 0/33/31 |
| C2-steady | rebalance | 64 | 0 | 64 | 13/28/23 |
| C2-down | rebalance | 64 | 38 | 102 | 0/27/37 |
| C2-restored | rebalance | 64 | 0 | 64 | 13/28/23 |
| C2r-steady | rebalance | 64 | 0 | 64 | 13/28/23 |
| C2-race | rebalance | 64 | 36 | 100 | 0/64/0 |
| C2-race-after | rebalance | 64 | 36 | 100 | 0/64/0 |

In the permuted runs, L3 selected S3 where L2 selected S1 (Case A) and
disagreed with L2 on 44 groups (Case B). In C2, 13 groups used the failed
link, but 38 moved. The receivers sent 10 packets per second per group and
recorded no loss in Case C; at that rate, gaps shorter than 100 ms cannot be
detected.

`scripts/hrw_share.py` (seed 1, 200000 samples per case) gave:

| Router IDs or Colors | Share per neighbor |
|---|---|
| 10.0.0.1 to 10.0.0.3 | 35.2%, 29.5%, 35.3% |
| 10.0.0.1 to 10.0.0.4 | 27.3%, 22.8%, 22.8%, 27.1% |
| Colors 1 to 3 | 35.4%, 29.3%, 35.2% |
| Colors 1 to 4 | 27.1%, 22.9%, 22.7%, 27.2% |
| 10.1.0.1, 10.2.0.1, 10.3.0.1 | 33.4%, 33.3%, 33.3% |
| three random Router IDs | 33.4%, 33.5%, 33.1% |

Adding 10.0.0.4 to 10.0.0.1-3 moved 27.1% of the entries; removing 10.0.0.2
moved 29.6%.

## Clean up

```
sudo containerlab destroy -t clos-mcast.clab.yml --cleanup
```

Use `clos-mcast-permuted.clab.yml` if that variant is deployed.
