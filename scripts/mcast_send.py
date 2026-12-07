#!/usr/bin/env python3
"""Send UDP traffic to one or more SSM groups (232.1.1.1, 232.1.1.2, ...)."""
import argparse
import ipaddress
import socket
import time


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--iface-ip", required=True, help="address of the interface to send from")
    p.add_argument("--group-base", default="232.1.1.1", help="first group address")
    p.add_argument("--count", type=int, default=1, help="number of consecutive groups")
    p.add_argument("--port", type=int, default=5000)
    p.add_argument("--pps", type=float, default=10.0, help="packets per second, per group")
    p.add_argument("--size", type=int, default=1000, help="payload size in bytes")
    p.add_argument("--ttl", type=int, default=16)
    a = p.parse_args()

    base = ipaddress.IPv4Address(a.group_base)
    groups = [str(base + i) for i in range(a.count)]

    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, a.ttl)
    s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(a.iface_ip))

    print(f"sending to {groups[0]}..{groups[-1]} ({len(groups)} groups), "
          f"port {a.port}, {a.pps} pps per group, from {a.iface_ip}", flush=True)
    seq = 0
    interval = 1.0 / a.pps
    while True:
        for g in groups:
            header = f"{g} seq={seq} ".encode()
            s.sendto(header + b"x" * max(0, a.size - len(header)), (g, a.port))
        seq += 1
        time.sleep(interval)


if __name__ == "__main__":
    main()
