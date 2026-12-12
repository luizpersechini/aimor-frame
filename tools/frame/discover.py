"""Find the frame on the LAN by MAC address and probe its TCP ports."""

from __future__ import annotations

import errno
import ipaddress
import re
import socket
import subprocess
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

KNOWN_PORTS = {
    21: "ftp",
    22: "ssh",
    23: "telnet",
    53: "dns",
    80: "http",
    443: "https",
    554: "rtsp",
    1883: "mqtt",
    5555: "adb",
    7000: "airplay",
    8008: "cast/http",
    8009: "cast",
    8080: "http-alt",
    8086: "frame service, unknown protocol",
    8443: "https-alt",
    8883: "mqtt-tls",
}
COMMON_PORTS = sorted(
    set(KNOWN_PORTS)
    | {
        81,
        1080,
        2323,
        3000,
        4444,
        5000,
        5556,
        6466,
        6467,
        7100,
        7681,
        8000,
        8001,
        8081,
        8088,
    }
    | {8554, 8888, 9000, 9090, 9999, 10000, 49152}
)
MAX_SWEEP = 1024  # never ping-sweep more hosts than this
LAN_BLOCKED = (
    "this process is being kept off the local network (macOS Local Network privacy). "
    "Run it from Terminal, or allow the app you launched it from in "
    "System Settings > Privacy & Security > Local Network"
)


def norm_mac(mac: str) -> str:
    """Zero-pad and lowercase (macOS arp prints 88:0:33 for 88:00:33)."""
    return ":".join(f"{int(part, 16):02x}" for part in mac.strip().split(":"))


def mac_from_docs(root: Path) -> str:
    text = (root / "docs" / "device.md").read_text()
    m = re.search(r"\|\s*MAC\s*\|\s*([0-9a-fA-F:]{11,17})\s*\|", text)
    if not m:
        raise LookupError("no MAC row found in docs/device.md, pass --mac")
    return norm_mac(m.group(1))


def _out(*cmd: str) -> str:
    return subprocess.run(cmd, capture_output=True, text=True).stdout


def arp_table() -> dict[str, str]:
    """MAC -> IP from this Mac's ARP cache."""
    table = {}
    raw = _out("arp", "-an")
    if not raw.strip():
        raise LookupError(LAN_BLOCKED)
    for line in raw.splitlines():
        m = re.search(r"\((\d+\.\d+\.\d+\.\d+)\) at ([0-9a-fA-F:]+)", line)
        if m and m.group(2).count(":") == 5:
            table[norm_mac(m.group(2))] = m.group(1)
    return table


def local_network() -> ipaddress.IPv4Network:
    """The LAN this Mac's default route is on, capped at MAX_SWEEP addresses."""
    m = re.search(r"interface:\s*(\S+)", _out("route", "-n", "get", "default"))
    if not m:
        raise LookupError("no default route, pass --ip")
    iface = m.group(1)
    ip = _out("ipconfig", "getifaddr", iface).strip()
    if not ip:
        raise LookupError(
            f"no IPv4 address on {iface} (VPN as default route?), pass --ip"
        )
    mask = (
        _out("ipconfig", "getoption", iface, "subnet_mask").strip() or "255.255.255.0"
    )
    net = ipaddress.ip_network(f"{ip}/{mask}", strict=False)
    if net.num_addresses > MAX_SWEEP:
        net = ipaddress.ip_network(f"{ip}/24", strict=False)
    return net


def sweep(net: ipaddress.IPv4Network) -> None:
    """Ping every host once so the ARP cache fills up."""

    def ping(ip: ipaddress.IPv4Address) -> None:
        subprocess.run(
            ["ping", "-c", "1", "-W", "400", "-q", str(ip)], capture_output=True
        )

    with ThreadPoolExecutor(64) as pool:
        list(pool.map(ping, net.hosts()))


def find_ip(mac: str, allow_sweep: bool = True) -> str | None:
    ip = arp_table().get(mac)
    if ip or not allow_sweep:
        return ip
    sweep(local_network())
    return arp_table().get(mac)


def probe(
    ip: str, ports: list[int] | range, timeout: float = 0.6, workers: int = 256
) -> list[int]:
    """TCP-connect scan. Returns the open ports."""

    def check(port: int) -> tuple[int, int]:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(timeout)
            return port, s.connect_ex((ip, port))

    with ThreadPoolExecutor(workers) as pool:
        results = list(pool.map(check, ports))
    # A LAN host that refuses or drops gives ECONNREFUSED or a timeout. EHOSTUNREACH on
    # every port means macOS is keeping this process off the local network.
    if results and all(code == errno.EHOSTUNREACH for _, code in results):
        raise LookupError(LAN_BLOCKED)
    return sorted(port for port, code in results if code == 0)
