#!/usr/bin/env python3
"""Join (S,G) or (*,G) with IGMPv3 and count the packets received per group.

The sender puts "<group> seq=<n>" at the start of every payload, so gaps in
the sequence show packets lost while the tree moves between spines.
"""
import argparse
import ipaddress
import selectors
import socket
import struct
import time

# Linux value; Python exposes the constant on most Linux builds.
IP_ADD_SOURCE_MEMBERSHIP = getattr(socket, "IP_ADD_SOURCE_MEMBERSHIP", 39)


def seq_of(payload: bytes):
    """Sequence number from a payload written by mcast_send.py, or None."""
    try:
        field = payload[:64].split(b" ", 2)[1]
        return int(field[4:]) if field.startswith(b"seq=") else None
    except (IndexError, ValueError):
        return None


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--iface-ip", required=True, help="address of the interface to join on")
    p.add_argument("--source", help="source address S of (S,G) channels; omit to join (*,G) (ASM)")
    p.add_argument("--group-base", default="232.1.1.1", help="first group address")
    p.add_argument("--count", type=int, default=1, help="number of consecutive groups")
    p.add_argument("--port", type=int, default=5000)
    p.add_argument("--report", type=float, default=5.0, help="seconds between reports")
    p.add_argument("--loss-csv", help="file to rewrite at every report with the lost packets per group")
    a = p.parse_args()

    base = ipaddress.IPv4Address(a.group_base)
    groups = [str(base + i) for i in range(a.count)]
    sel = selectors.DefaultSelector()
    counts = {g: 0 for g in groups}
    last_seq = {g: None for g in groups}
    lost = {g: 0 for g in groups}

    # One socket per group keeps each socket at a single membership, so the
    # Linux defaults for igmp_max_memberships and igmp_max_msf are never hit.
    for g in groups:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        s.bind((g, a.port))
        if a.source:
            # Linux struct ip_mreq_source: multiaddr, interface, sourceaddr
            mreq = struct.pack("4s4s4s", socket.inet_aton(g),
                               socket.inet_aton(a.iface_ip), socket.inet_aton(a.source))
            s.setsockopt(socket.IPPROTO_IP, IP_ADD_SOURCE_MEMBERSHIP, mreq)
        else:
            # struct ip_mreq: multiaddr, interface (any-source join)
            mreq = struct.pack("4s4s", socket.inet_aton(g), socket.inet_aton(a.iface_ip))
            s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP, mreq)
        s.setblocking(False)
        sel.register(s, selectors.EVENT_READ, g)

    print(f"joined ({a.source or '*'}, {groups[0]}..{groups[-1]}) on {a.iface_ip}", flush=True)
    last = dict(counts)
    last_lost = dict(lost)
    next_report = time.monotonic() + a.report
    while True:
        for key, _ in sel.select(timeout=0.5):
            try:
                while True:
                    data = key.fileobj.recv(65535)
                    g = key.data
                    counts[g] += 1
                    seq = seq_of(data)
                    if seq is not None:
                        if last_seq[g] is not None and seq > last_seq[g] + 1:
                            lost[g] += seq - last_seq[g] - 1
                        if last_seq[g] is None or seq > last_seq[g]:
                            last_seq[g] = seq
            except BlockingIOError:
                pass
        if time.monotonic() >= next_report:
            receiving = sum(1 for g in groups if counts[g] > last[g])
            total = sum(counts[g] - last[g] for g in groups)
            new_lost = sum(lost[g] - last_lost[g] for g in groups)
            hit = sum(1 for g in groups if lost[g] > last_lost[g])
            print(f"{time.strftime('%H:%M:%S')} groups receiving: {receiving}/{len(groups)} "
                  f"packets in last {a.report:.0f}s: {total} lost: {new_lost} in {hit} groups",
                  flush=True)
            if a.loss_csv:
                with open(a.loss_csv, "w") as f:
                    f.write("group,received,lost\n")
                    for g in groups:
                        f.write(f"{g},{counts[g]},{lost[g]}\n")
            last = dict(counts)
            last_lost = dict(lost)
            next_report += a.report


if __name__ == "__main__":
    main()
