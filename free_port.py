#!/usr/bin/env python3
"""Print a free UDP port; run.sh uses it when MIGRATE_HEADLESS_PORT is unset."""

import socket


def free_udp_port():
    """Return a port the kernel reports free, on both IP families where possible."""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_DGRAM) as s:
            s.setsockopt(socket.IPPROTO_IPV6, socket.IPV6_V6ONLY, 0)
            s.bind(("::", 0))
            return s.getsockname()[1]
    except OSError:  # no IPv6
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.bind(("", 0))
            return s.getsockname()[1]


if __name__ == "__main__":
    print(free_udp_port())
