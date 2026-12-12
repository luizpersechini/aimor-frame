"""Pull APKs from the device into backups/<timestamp>/ (read-only on the device)."""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path

from . import adb

DEFAULT_MATCH = r"aimor|frame|photo|launcher|ota|update|yhk"


def _packages(serial: str, flag: str = "") -> list[str]:
    _, out = adb.shell(f"pm list packages {flag}".strip(), serial)
    return [
        l.removeprefix("package:").strip()
        for l in out.splitlines()
        if l.startswith("package:")
    ]


def _home_package(serial: str) -> str | None:
    _, out = adb.shell(
        "cmd package resolve-activity --brief -a android.intent.action.MAIN "
        "-c android.intent.category.HOME 2>&1",
        serial,
    )
    hits = [l.strip() for l in out.splitlines() if "/" in l and " " not in l.strip()]
    return hits[-1].split("/")[0] if hits else None


def select(serial: str, everything: bool, match: str) -> list[str]:
    """Packages to back up: third-party, the HOME app and name matches, or all."""
    all_pkgs = _packages(serial)
    if everything:
        return sorted(all_pkgs)
    chosen = set(_packages(serial, "-3"))
    chosen |= {p for p in all_pkgs if re.search(match, p, re.I)}
    home = _home_package(serial)
    if home:
        chosen.add(home)
    return sorted(chosen)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def backup(
    serial: str, root: Path, everything: bool = False, match: str = DEFAULT_MATCH
) -> tuple[Path, list[dict]]:
    """Pull the selected packages' APKs and write manifest.json."""
    out_dir = root / "backups" / datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir.mkdir(parents=True)
    manifest = []
    for pkg in select(serial, everything, match):
        _, paths_out = adb.shell(f"pm path {pkg}", serial)
        remotes = [
            l.removeprefix("package:").strip()
            for l in paths_out.splitlines()
            if l.startswith("package:")
        ]
        _, info = adb.shell(f"dumpsys package {pkg}", serial, timeout=60)
        entry = {
            "package": pkg,
            "versionName": (re.search(r"versionName=(\S+)", info) or [None, ""])[1],
            "versionCode": (re.search(r"versionCode=(\d+)", info) or [None, ""])[1],
            "files": [],
            "errors": [],
        }
        pkg_dir = out_dir / pkg
        pkg_dir.mkdir()
        for remote in remotes:
            local = pkg_dir / Path(remote).name
            try:
                adb.pull(remote, local, serial)
            except adb.AdbError as e:
                entry["errors"].append(f"{remote}: {e}")
                continue
            entry["files"].append(
                {
                    "device_path": remote,
                    "file": str(local.relative_to(out_dir)),
                    "bytes": local.stat().st_size,
                    "sha256": _sha256(local),
                }
            )
        if not remotes:
            entry["errors"].append("pm path returned nothing")
        files = " ".join(f["file"] for f in entry["files"])
        verb = "install-multiple -r" if len(entry["files"]) > 1 else "install -r"
        entry["restore"] = f"adb {verb} {files}" if files else ""
        manifest.append(entry)
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
    return out_dir, manifest
