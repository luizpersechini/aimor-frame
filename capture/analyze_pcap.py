#!/usr/bin/env python3
"""Summarize a pcap of frame traffic: who talks to whom, and what the bytes look like.

Stdlib only. Reads classic pcap (not pcapng). Handles Ethernet, raw IP and
loopback link types, which covers tcpdump on a bridge/en0 (Ethernet) and on
rvi0 (raw). Point it at a capture and it tells you, per TCP conversation, whether
the payload is TLS, HTTP or an unknown binary protocol, with a sample.

    python3 capture/analyze_pcap.py capture.pcap [--host <frame-ip>] [--port 8086]

Nothing here touches the device; it only reads a file.
"""

from __future__ import annotations

import argparse
import socket
import struct
import sys
from collections import defaultdict

LINKTYPE_ETHERNET = 1
LINKTYPE_NULL = 0  # BSD loopback
LINKTYPE_RAW = 12  # raw IP
LINKTYPE_RAW_ALT = 101
LINKTYPE_LOOP = 108


def _magic(data: bytes) -> tuple[str, bool]:
    m = data[:4]
    if m == b"\xd4\xc3\xb2\xa1":
        return "<", False  # little-endian, microsecond
    if m == b"\xa1\xb2\xc3\xd4":
        return ">", False  # big-endian, microsecond
    if m == b"\x4d\x3c\xb2\xa1":
        return "<", True  # little-endian, nanosecond
    if m == b"\xa1\xb2\x3c\x4d":
        return ">", True
    if m[:4] == b"\x0a\x0d\x0d\x0a":
        raise SystemExit(
            "this is a pcapng file; capture with 'tcpdump -w' (classic pcap), not Wireshark-ng"
        )
    raise SystemExit(f"not a pcap file (magic {m.hex()})")


def packets(data: bytes):
    """Yield raw link-layer frames and the global header's link type."""
    endian, _ = _magic(data)
    (_, _, _, _, _, linktype) = struct.unpack(
        endian + "IHHiIII"[:0] + "HHIIII", data[4:24]
    )
    off = 24
    n = len(data)
    while off + 16 <= n:
        _, _, incl, orig = struct.unpack(endian + "IIII", data[off : off + 16])
        off += 16
        yield data[off : off + incl], linktype
        off += incl


def ip_payload(frame: bytes, linktype: int) -> bytes | None:
    """Strip the link layer, return the IP packet."""
    if linktype == LINKTYPE_ETHERNET:
        if len(frame) < 14:
            return None
        etype = struct.unpack(">H", frame[12:14])[0]
        if etype == 0x8100:  # VLAN tag
            frame = frame[4:]
            etype = struct.unpack(">H", frame[12:14])[0]
        return frame[14:] if etype == 0x0800 else None
    if linktype in (LINKTYPE_NULL, LINKTYPE_LOOP):
        return frame[4:]
    if linktype in (LINKTYPE_RAW, LINKTYPE_RAW_ALT):
        return frame
    return None


def parse_tcp(ip: bytes):
    """(src, dst, sport, dport, flags, payload) for a TCP/IPv4 packet, else None."""
    if len(ip) < 20 or (ip[0] >> 4) != 4:
        return None
    ihl = (ip[0] & 0x0F) * 4
    if ip[9] != 6:  # not TCP
        return None
    src = socket.inet_ntoa(ip[12:16])
    dst = socket.inet_ntoa(ip[16:20])
    tcp = ip[ihl:]
    if len(tcp) < 20:
        return None
    sport, dport = struct.unpack(">HH", tcp[0:4])
    data_off = (tcp[12] >> 4) * 4
    flags = tcp[13]
    return src, dst, sport, dport, flags, tcp[data_off:]


def classify(payload: bytes) -> str:
    if not payload:
        return ""
    if payload[0] == 0x16 and payload[1:2] == b"\x03":
        return "TLS handshake"
    if payload[:1] == b"\x17" and payload[1:2] == b"\x03":
        return "TLS app-data"
    methods = (b"GET ", b"POST", b"PUT ", b"HEAD", b"HTTP", b"OPTI", b"DELE")
    if payload[:4] in methods:
        return "HTTP"
    printable = sum(32 <= b < 127 or b in (9, 10, 13) for b in payload[:64])
    if printable >= len(payload[:64]) * 0.85:
        return "text/ascii"
    return "binary"


def sample(payload: bytes, n: int = 48) -> str:
    chunk = payload[:n]
    hexs = chunk.hex(" ")
    ascii_ = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
    return f"{hexs}\n      |{ascii_}|"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(
        description="Summarize frame traffic in a pcap (read-only)."
    )
    ap.add_argument("pcap")
    ap.add_argument("--host", help="only conversations with this IP (the frame)")
    ap.add_argument("--port", type=int, help="only this TCP port (e.g. 8086)")
    args = ap.parse_args(argv)

    data = open(args.pcap, "rb").read()
    convs: dict[tuple, dict] = defaultdict(
        lambda: {"pkts": 0, "bytes": 0, "kinds": set(), "sample": None, "syn": 0}
    )
    endpoints: dict[str, int] = defaultdict(int)
    total = 0

    for frame, linktype in packets(data):
        ip = ip_payload(frame, linktype)
        if ip is None:
            continue
        parsed = parse_tcp(ip)
        if not parsed:
            continue
        src, dst, sport, dport, flags, payload = parsed
        total += 1
        if args.host and args.host not in (src, dst):
            continue
        if args.port and args.port not in (sport, dport):
            continue
        # Canonical conversation key: lower endpoint first.
        a, b = (src, sport), (dst, dport)
        key = (a, b) if a <= b else (b, a)
        c = convs[key]
        c["pkts"] += 1
        c["bytes"] += len(payload)
        if flags & 0x02:  # SYN
            c["syn"] += 1
        kind = classify(payload)
        if kind:
            c["kinds"].add(kind)
        if payload and c["sample"] is None:
            c["sample"] = sample(payload)
        remote = dst if args.host == src or dport in (443, 8086, 80) else src
        endpoints[remote] += 1

    print(f"pcap: {args.pcap}  ({total} TCP packets total)\n")
    if not convs:
        print("no matching TCP conversations.")
        print(
            "if the frame used UDP/QUIC, re-capture without a port filter and look for UDP 443."
        )
        return 0

    for (a, b), c in sorted(convs.items(), key=lambda kv: -kv[1]["bytes"]):
        kinds = ", ".join(sorted(c["kinds"])) or "no payload (handshake only)"
        print(f"{a[0]}:{a[1]}  <->  {b[0]}:{b[1]}")
        print(
            f"  packets={c['pkts']}  payload_bytes={c['bytes']}  syn={c['syn']}  => {kinds}"
        )
        if c["sample"]:
            print(f"  first payload: {c['sample']}")
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())
