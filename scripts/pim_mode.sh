#!/bin/sh
# Set the PIM upstream selection mode on all six FRR nodes of the lab.
#   off        no "ecmp": the first next hop is used
#   ecmp       "ecmp": (S,G) flows are spread over the equal-cost next hops
#   rebalance  "ecmp rebalance": as ecmp, and every flow is recomputed when
#              the set of next hops changes
# The mode applies to (S,G) entries created after the change. Existing
# entries keep their upstream until the next hops change, so start each case
# with a new block of groups.
# Usage: sh scripts/pim_mode.sh off|ecmp|rebalance
set -eu
case "${1:-}" in
  off)       cmds="-c 'no ecmp rebalance' -c 'no ecmp'" ;;
  ecmp)      cmds="-c 'no ecmp rebalance' -c 'ecmp'" ;;
  rebalance) cmds="-c 'ecmp rebalance'" ;;
  *) echo "usage: $0 off|ecmp|rebalance" >&2; exit 1 ;;
esac
for n in S1 S2 S3 L1 L2 L3; do
  eval docker exec clab-clos-mcast-$n vtysh -c "'configure terminal'" -c "'router pim'" $cmds >/dev/null
  printf '%s: ' "$n"
  docker exec clab-clos-mcast-$n vtysh -c 'show ip multicast' | grep -E '^PIM ECMP' | tr '\n' ' '
  echo
done
