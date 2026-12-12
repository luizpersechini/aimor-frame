"""Thin wrapper over the adb binary. Read-only unless a caller opts in."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

# Device commands that change state. shell() and exec_out() refuse them unless
# allow_write=True (project rule: read-only by default, see CLAUDE.md).
# This is a seatbelt against mistakes, not a security boundary.
_WRITE = re.compile(
    r"(settings\s+(put|delete|reset)"
    r"|pm\s+(install\S*|uninstall|disable\S*|enable|clear|hide|unhide|suspend|unsuspend|grant|revoke|set-\S+)"
    r"|cmd\s+package\s+(install\S*|uninstall|set-home-activity|compile)"
    r"|am\s+(start\S*|force-stop|kill\S*|broadcast|instrument|stopservice)"
    r"|wm\s+(size|density|overscan)\s+\S"
    r"|content\s+(insert|update|delete)"
    r"|(input|svc|setprop|monkey|reboot|rm|mv|cp|dd|mkdir|rmdir|chmod|chown|mount|umount|touch|tee|sed\s+-i|ln)\b)"
)
_HARMLESS_REDIRECT = re.compile(r"\d?>\s*(&\d|/dev/null)")
_SU_PREFIX = re.compile(r"^su\s+(0\s+|root\s+)?(-c\s+)?[\"']?")


class AdbError(RuntimeError):
    pass


def is_write(cmd: str) -> bool:
    """True if a device shell command looks like it would change device state."""
    cmd = _HARMLESS_REDIRECT.sub("", cmd)
    if ">" in cmd:
        return True
    for segment in re.split(r"[;&|]+", cmd):
        segment = _SU_PREFIX.sub("", segment.strip())
        if _WRITE.match(segment):
            return True
    return False


def _adb() -> str:
    path = shutil.which("adb")
    if not path:
        raise AdbError("adb not found. Install it: brew install android-platform-tools")
    return path


def run(
    args: list[str], serial: str | None = None, timeout: int = 60
) -> tuple[int, bytes, str]:
    """Run adb and return (exit code, stdout bytes, stderr text)."""
    cmd = [_adb()]
    if serial:
        cmd += ["-s", serial]
    cmd += args
    try:
        p = subprocess.run(cmd, capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise AdbError(f"timed out after {timeout}s: adb {' '.join(args)}") from e
    return p.returncode, p.stdout, p.stderr.decode("utf-8", "replace")


def _text(data: bytes) -> str:
    return data.decode("utf-8", "replace").replace("\r\n", "\n")


def devices() -> list[dict[str, str]]:
    """Attached devices as dicts with serial, state and any adb -l fields."""
    _, out, _ = run(["devices", "-l"])
    lines = _text(out).splitlines()
    start = next(
        (i for i, l in enumerate(lines) if l.startswith("List of devices")), -1
    )
    found = []
    for line in lines[start + 1 :]:
        parts = line.split()
        if len(parts) < 2:
            continue
        extra = dict(p.split(":", 1) for p in parts[2:] if ":" in p)
        found.append({"serial": parts[0], "state": parts[1], **extra})
    return found


def pick_serial(serial: str | None = None) -> str:
    """Resolve which device to talk to, or raise with a hint on what to fix."""
    devs = devices()
    if not devs:
        raise AdbError(
            "no adb device attached. USB: enable USB debugging on the frame and plug it in. "
            "Wi-Fi: frame connect"
        )
    if serial:
        chosen = next((d for d in devs if d["serial"] == serial), None)
        if not chosen:
            raise AdbError(
                f"{serial} is not attached. Attached: {', '.join(d['serial'] for d in devs)}"
            )
    else:
        ready = [d for d in devs if d["state"] == "device"]
        if len(ready) > 1:
            raise AdbError(
                f"several devices attached, pass --serial: {', '.join(d['serial'] for d in ready)}"
            )
        chosen = ready[0] if ready else devs[0]
    if chosen["state"] == "unauthorized":
        raise AdbError(
            f"{chosen['serial']} is unauthorized: accept the USB debugging prompt on the frame's screen"
        )
    if chosen["state"] != "device":
        raise AdbError(f"{chosen['serial']} is '{chosen['state']}', not ready")
    return chosen["serial"]


def shell(
    cmd: str, serial: str, timeout: int = 60, allow_write: bool = False
) -> tuple[int, str]:
    """Run a shell command on the device. Returns (exit code, combined output)."""
    if not allow_write and is_write(cmd):
        raise AdbError(f"refused, would write to the device: {cmd}")
    rc, out, err = run(["shell", cmd], serial=serial, timeout=timeout)
    return rc, _text(out) + err


def exec_out(
    cmd: str, serial: str, timeout: int = 60, allow_write: bool = False
) -> bytes:
    """Run a device command and return its raw stdout (binary safe)."""
    if not allow_write and is_write(cmd):
        raise AdbError(f"refused, would write to the device: {cmd}")
    rc, out, err = run(["exec-out", cmd], serial=serial, timeout=timeout)
    if rc != 0 and not out:
        raise AdbError(f"exec-out failed: {cmd}: {err.strip()}")
    return out


def pull(remote: str, local: Path, serial: str, timeout: int = 600) -> None:
    """Copy a file from the device to the Mac."""
    rc, out, err = run(["pull", remote, str(local)], serial=serial, timeout=timeout)
    if rc != 0:
        raise AdbError((err or _text(out)).strip() or f"pull failed: {remote}")


def connect(host: str, port: int = 5555) -> tuple[bool, str]:
    """adb connect over TCP. Returns (connected, adb's message)."""
    _, out, err = run(["connect", f"{host}:{port}"], timeout=20)
    msg = (_text(out) + err).strip()
    return msg.startswith(("connected to", "already connected")), msg
