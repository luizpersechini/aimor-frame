"""Read-only capture of device state into dumps/<timestamp>/."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from . import adb

# (file stem, device command, timeout in seconds). Every command only reads.
COMMANDS: list[tuple[str, str, int]] = [
    ("getprop", "getprop", 30),
    ("id", "id", 10),
    (
        "su_paths",
        "ls -l /system/bin/su /system/xbin/su /sbin/su /vendor/bin/su 2>&1",
        10,
    ),
    ("su_id", "su 0 id 2>&1", 8),
    ("uname", "uname -a", 10),
    ("proc_version", "cat /proc/version", 10),
    ("cpuinfo", "cat /proc/cpuinfo", 10),
    ("meminfo", "cat /proc/meminfo", 10),
    ("partitions", "cat /proc/partitions", 10),
    ("mounts", "cat /proc/mounts", 10),
    ("df", "df", 15),
    ("wm_size", "wm size", 10),
    ("wm_density", "wm density", 10),
    ("ip_addr", "ip addr", 10),
    ("ip_route", "ip route", 10),
    ("listening", "netstat -tlnpu 2>&1", 15),
    ("ps", "ps -A 2>/dev/null || ps", 20),
    ("services", "service list", 20),
    ("features", "pm list features", 20),
    ("packages", "pm list packages -f", 30),
    ("packages_third_party", "pm list packages -3", 30),
    ("packages_disabled", "pm list packages -d", 30),
    (
        "home_activity",
        "cmd package resolve-activity --brief -a android.intent.action.MAIN "
        "-c android.intent.category.HOME 2>&1",
        15,
    ),
    ("settings_system", "settings list system", 20),
    ("settings_secure", "settings list secure", 20),
    ("settings_global", "settings list global", 20),
    ("dumpsys_display", "dumpsys display", 30),
    ("dumpsys_window", "dumpsys window", 30),
    ("dumpsys_activity_activities", "dumpsys activity activities", 30),
    ("dumpsys_activity_services", "dumpsys activity services", 30),
    ("dumpsys_package", "dumpsys package", 120),
    ("dumpsys_wifi", "dumpsys wifi", 30),
    ("dumpsys_connectivity", "dumpsys connectivity", 30),
    ("dumpsys_power", "dumpsys power", 30),
    ("dumpsys_alarm", "dumpsys alarm", 30),
    ("dumpsys_usb", "dumpsys usb", 30),
    ("dumpsys_input", "dumpsys input", 30),
    ("dumpsys_audio", "dumpsys audio", 30),
    ("dumpsys_battery", "dumpsys battery", 15),
    ("dumpsys_diskstats", "dumpsys diskstats", 30),
    ("dumpsys_meminfo", "dumpsys meminfo", 90),
    (
        "ls_apps",
        "ls -l /system/app /system/priv-app /vendor/app /product/app /data/app 2>&1",
        20,
    ),
    ("ls_sdcard", "ls -la /sdcard/ 2>&1", 20),
    ("ls_sdcard_recursive", "ls -laR /sdcard/ 2>&1", 180),
    ("logcat", "logcat -d -t 3000", 60),
]

PROPS = {
    "brand": "ro.product.brand",
    "manufacturer": "ro.product.manufacturer",
    "model": "ro.product.model",
    "device": "ro.product.device",
    "android": "ro.build.version.release",
    "sdk": "ro.build.version.sdk",
    "security_patch": "ro.build.version.security_patch",
    "build": "ro.build.display.id",
    "build_type": "ro.build.type",
    "fingerprint": "ro.build.fingerprint",
    "abi": "ro.product.cpu.abi",
    "platform": "ro.board.platform",
    "hardware": "ro.hardware",
    "debuggable": "ro.debuggable",
    "adb_tcp_port": "service.adb.tcp.port",
}
INTERESTING = re.compile(r"aimor|frame|photo|launcher|ota|update|yhk", re.I)


def parse_props(text: str) -> dict[str, str]:
    return dict(re.findall(r"^\[([^\]]+)\]: \[(.*)\]$", text, re.M))


def _first(pattern: str, text: str) -> str:
    m = re.search(pattern, text, re.M)
    return m.group(1).strip() if m else ""


def summarize(out: dict[str, str]) -> dict[str, str]:
    """Pick the headline facts out of the raw captures."""
    props = parse_props(out.get("getprop", ""))
    s = {name: props.get(key, "") for name, key in PROPS.items()}

    kb = _first(r"^MemTotal:\s+(\d+)", out.get("meminfo", ""))
    s["ram_mb"] = str(int(kb) // 1024) if kb else ""
    s["cpu"] = _first(r"^Hardware\s*:\s*(.+)$", out.get("cpuinfo", ""))
    s["cores"] = str(
        len(re.findall(r"^processor\s*:", out.get("cpuinfo", ""), re.M)) or ""
    )
    s["kernel"] = _first(r"^(Linux version \S+)", out.get("proc_version", ""))
    s["resolution"] = _first(r"Physical size:\s*(\S+)", out.get("wm_size", ""))
    s["density"] = _first(r"Physical density:\s*(\S+)", out.get("wm_density", ""))
    s["data_partition"] = _first(r"^(\S+.*\s/data)$", out.get("df", ""))
    s["adbd_user"] = _first(r"^(uid=\S+)", out.get("id", ""))
    if "uid=0" in out.get("id", ""):
        s["root"] = "yes, adbd runs as root"
    elif "uid=0" in out.get("su_id", ""):
        s["root"] = "yes, via su"
    else:
        s["root"] = "no"
    home = [
        l
        for l in out.get("home_activity", "").splitlines()
        if "/" in l and " " not in l.strip()
    ]
    s["home_activity"] = home[-1].strip() if home else ""
    s["focus"] = _first(r"mCurrentFocus=(.+)$", out.get("dumpsys_window", ""))
    s["wifi_ip"] = _first(
        r"inet (\d+\.\d+\.\d+\.\d+)/\d+ .*wlan0", out.get("ip_addr", "")
    )

    packages = [
        l.rpartition("=")[2]
        for l in out.get("packages", "").splitlines()
        if l.startswith("package:")
    ]
    s["package_count"] = str(len(packages))
    s["third_party"] = ", ".join(
        l.removeprefix("package:")
        for l in out.get("packages_third_party", "").split()
        if l.startswith("package:")
    )
    s["interesting_packages"] = ", ".join(
        sorted(p for p in packages if INTERESTING.search(p))
    )
    return s


def dump(serial: str, root: Path) -> tuple[Path, dict[str, str], list[str]]:
    """Run every capture. Returns (dump dir, summary, names of failed captures)."""
    out_dir = root / "dumps" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True)
    out: dict[str, str] = {}
    failed: list[str] = []
    for name, cmd, timeout in COMMANDS:
        try:
            _, text = adb.shell(cmd, serial, timeout=timeout)
        except adb.AdbError as e:
            text = f"ERROR: {e}\n"
            failed.append(name)
        out[name] = text
        (out_dir / f"{name}.txt").write_text(f"$ {cmd}\n{text}")

    summary = summarize(out)
    lines = ["# Dump summary", "", f"Serial: {serial}", ""]
    lines += [f"- {k}: {v}" for k, v in summary.items()]
    if failed:
        lines += ["", "Failed captures: " + ", ".join(failed)]
    (out_dir / "SUMMARY.md").write_text("\n".join(lines) + "\n")
    return out_dir, summary, failed
