"""`frame` command line entry point."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import adb, backup, discover, dump, screen, wifi

ROOT = Path(__file__).resolve().parents[2]


AUTH_FILE = ROOT / "dumps" / "auth.json"


def _local() -> dict:
    """Private per-device settings: dumps/auth.json (gitignored), overridden by
    FRAME_IP / FRAME_USER_ID / FRAME_MAC env vars."""
    import json
    import os

    cfg = json.loads(AUTH_FILE.read_text()) if AUTH_FILE.exists() else {}
    for key, env in (
        ("frame_ip", "FRAME_IP"),
        ("user_id", "FRAME_USER_ID"),
        ("mac", "FRAME_MAC"),
    ):
        if os.environ.get(env):
            cfg[key] = os.environ[env]
    return cfg


def _frame_ip(args: argparse.Namespace) -> tuple[str, str | None]:
    """(mac, ip) for the frame, using --ip/--mac when given."""
    local_mac = _local().get("mac")
    if getattr(args, "mac", None):
        mac = discover.norm_mac(args.mac)
    elif local_mac:
        mac = discover.norm_mac(local_mac)
    else:
        mac = discover.mac_from_docs(ROOT)
    if getattr(args, "ip", None):
        return mac, args.ip
    return mac, discover.find_ip(mac, allow_sweep=not getattr(args, "no_sweep", False))


def cmd_discover(args: argparse.Namespace) -> int:
    mac, ip = _frame_ip(args)
    print(
        f"mac:   {mac}" + ("  (from docs, not checked: --ip given)" if args.ip else "")
    )
    if not ip:
        print("ip:    not found on this LAN")
        print(
            "hint:  the frame may be asleep, on another network, or using a randomized Wi-Fi MAC;"
        )
        print("       check its IP in Settings > Wi-Fi and pass --ip")
        return 1
    print(f"ip:    {ip}")
    ports = range(1, 65536) if args.full else discover.COMMON_PORTS
    open_ports = discover.probe(ip, ports)
    scope = "all 65535" if args.full else f"{len(discover.COMMON_PORTS)} common"
    print(f"ports: scanned {scope} TCP ports")
    for port in open_ports:
        print(f"  {port:<6} open  {discover.KNOWN_PORTS.get(port, '')}".rstrip())
    if not open_ports:
        print("  none open")
    return 0


def cmd_devices(args: argparse.Namespace) -> int:
    devs = adb.devices()
    for d in devs:
        extra = " ".join(
            f"{k}={v}" for k, v in d.items() if k not in ("serial", "state")
        )
        print(f"{d['serial']}  {d['state']}  {extra}".rstrip())
    if not devs:
        print("no adb device attached")
    return 0 if devs else 1


def cmd_connect(args: argparse.Namespace) -> int:
    _, ip = _frame_ip(args)
    if not ip:
        print("frame not found on this LAN, pass --ip")
        return 1
    ok, msg = adb.connect(ip, args.port)
    print(msg)
    return 0 if ok else 1


def cmd_dump(args: argparse.Namespace) -> int:
    serial = adb.pick_serial(args.serial)
    out_dir, summary, failed = dump.dump(serial, ROOT)
    for key, value in summary.items():
        print(f"{key}: {value}")
    if failed:
        print(f"failed captures: {', '.join(failed)}")
    print(f"saved: {out_dir.relative_to(ROOT)}")
    return 0


def cmd_backup(args: argparse.Namespace) -> int:
    serial = adb.pick_serial(args.serial)
    out_dir, manifest = backup.backup(
        serial, ROOT, everything=args.all, match=args.match
    )
    errors = 0
    for entry in manifest:
        size = sum(f["bytes"] for f in entry["files"])
        print(
            f"{entry['package']}  {entry['versionName']}  {len(entry['files'])} file(s)  {size / 1e6:.1f} MB"
        )
        for err in entry["errors"]:
            errors += 1
            print(f"  error: {err}")
    print(f"saved: {out_dir.relative_to(ROOT)}")
    return 1 if errors else 0


def cmd_shot(args: argparse.Namespace) -> int:
    serial = adb.pick_serial(args.serial)
    result = screen.shot(serial, ROOT)
    for key, value in result.items():
        if key in ("png", "xml"):
            value = str(Path(value).relative_to(ROOT))
        print(f"{key}: {value}")
    return 0


def _as_jpeg(path: Path, max_side: int) -> bytes:
    """JPEG bytes for `path`. Small JPEGs go as-is; anything else (HEIC, PNG, big JPEG)
    is re-encoded with macOS `sips`, longest side capped at max_side."""
    import shutil
    import subprocess
    import tempfile

    data = path.read_bytes()
    is_jpeg = data[:3] == b"\xff\xd8\xff"
    w, h = wifi.jpeg_size(data) if is_jpeg else (0, 0)
    if is_jpeg and max(w, h) <= max_side and len(data) <= wifi.CHUNK:
        return data
    if not shutil.which("sips"):
        if is_jpeg:
            return data
        raise LookupError(
            f"{path.name}: not a JPEG and `sips` (macOS) is not available to convert it"
        )
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.jpg"
        subprocess.run(
            [
                "sips",
                "-s",
                "format",
                "jpeg",
                "-s",
                "formatOptions",
                "85",
                "-Z",
                str(max_side),
                str(path),
                "--out",
                str(out),
            ],
            check=True,
            capture_output=True,
        )
        return out.read_bytes()


VIDEO_SUFFIXES = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".webm"}


def _as_mp4(path: Path) -> tuple[bytes, int, int, float]:
    """(MP4 bytes, width, height, seconds) for a video, converted with `ffmpeg` to what the
    frame plays: H.264 at most 1280x800 and 30 fps, AAC audio, no metadata (GPS, dates)."""
    import json
    import shutil
    import subprocess
    import tempfile

    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        raise LookupError(f"{path.name}: sending a video needs `ffmpeg` installed")
    # Fit inside the screen without enlarging; H.264 needs even sides.
    fit = (
        "scale='min(1280,iw)':'min(800,ih)'"
        ":force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1"
    )
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "out.mp4"
        cmd = ["ffmpeg", "-v", "error", "-nostdin", "-i", str(path.resolve())]
        cmd += ["-map", "0:v:0", "-map", "0:a:0?", "-vf", fit, "-fpsmax", "30"]
        cmd += ["-c:v", "libx264", "-profile:v", "main", "-pix_fmt", "yuv420p"]
        cmd += ["-crf", "21", "-maxrate", "6M", "-bufsize", "12M"]
        cmd += ["-c:a", "aac", "-ar", "44100", "-ac", "2"]
        cmd += ["-map_metadata", "-1", "-movflags", "+faststart", str(out)]
        done = subprocess.run(cmd, capture_output=True, text=True)
        if done.returncode:
            reason = (done.stderr.strip().splitlines() or ["unknown error"])[-1]
            raise LookupError(f"{path.name}: ffmpeg could not convert it: {reason}")
        probe = ["ffprobe", "-v", "error", "-select_streams", "v:0", "-of", "json"]
        probe += ["-show_entries", "stream=width,height:format=duration", str(out)]
        info = json.loads(subprocess.run(probe, check=True, capture_output=True).stdout)
        video = info["streams"][0]
        seconds = round(float(info["format"]["duration"]), 1)
        return out.read_bytes(), video["width"], video["height"], seconds


def cmd_push(args: argparse.Namespace) -> int:
    local = _local()
    ip = args.ip or local.get("frame_ip")
    user_id = args.user or local.get("user_id")
    if not ip or not user_id:
        raise LookupError(
            "need the frame IP and your AiMOR userId: pass --ip/--user, set FRAME_IP/FRAME_USER_ID, "
            "or put frame_ip/user_id in dumps/auth.json"
        )
    failed = 0
    for path in map(Path, args.files):
        is_video = path.suffix.lower() in VIDEO_SUFFIXES
        if is_video:
            data, width, height, seconds = _as_mp4(path)
            name = path.stem + ".mp4"
        else:
            data = _as_jpeg(path, args.max_side)
            name = path.stem + ".jpg"
        client = wifi.FrameClient(ip, timeout=10).connect()
        try:
            if not client.login_ok(user_id):
                raise LookupError(
                    "frame refused the login: is this account bound to the frame in the AiMOR app?"
                )

            def log(m):
                print(f"  {m}")

            if is_video:
                ok = client.push_video(data, name, width, height, seconds, log=log)
            else:
                ok = client.push_photo(data, name, log=log)
        finally:
            client.close()
        print(
            f"{'pushed' if ok else 'FAILED'}  {path.name} -> {name} ({len(data)} bytes)"
        )
        failed += not ok
    return 1 if failed else 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="frame",
        description="Inspect a PF1007L (AiMOR) photo frame and push photos and videos to it over Wi-Fi.",
    )
    parser.add_argument(
        "-s", "--serial", help="adb serial (default: the only attached device)"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_target(p: argparse.ArgumentParser) -> None:
        p.add_argument("--mac", help="frame MAC (default: the one in docs/device.md)")
        p.add_argument("--ip", help="skip the MAC lookup and use this IP")
        p.add_argument(
            "--no-sweep",
            action="store_true",
            help="only read the ARP cache, do not ping the LAN",
        )

    p = sub.add_parser(
        "discover", help="find the frame on the LAN and probe its TCP ports"
    )
    add_target(p)
    p.add_argument(
        "--full",
        action="store_true",
        help="scan all 65535 ports instead of the common ones",
    )
    p.set_defaults(func=cmd_discover)

    p = sub.add_parser("devices", help="list adb devices")
    p.set_defaults(func=cmd_devices)

    p = sub.add_parser("connect", help="adb connect to the frame over Wi-Fi")
    add_target(p)
    p.add_argument("--port", type=int, default=5555)
    p.set_defaults(func=cmd_connect)

    p = sub.add_parser("dump", help="save a read-only dump of device state to dumps/")
    p.set_defaults(func=cmd_dump)

    p = sub.add_parser("backup", help="pull APKs to backups/")
    p.add_argument(
        "--all", action="store_true", help="every package, including system apps"
    )
    p.add_argument(
        "--match",
        default=backup.DEFAULT_MATCH,
        help="regex of extra package names to include",
    )
    p.set_defaults(func=cmd_backup)

    p = sub.add_parser(
        "shot", help="save a screenshot and the UI hierarchy to dumps/shots/"
    )
    p.set_defaults(func=cmd_shot)

    p = sub.add_parser(
        "push",
        help="push photos and videos to the frame over Wi-Fi (adds them to its album)",
    )
    p.add_argument(
        "files",
        nargs="+",
        help="image files (JPEG, HEIC, PNG...) or videos (MP4, MOV...)",
    )
    p.add_argument("--ip", help="frame IP (default: dumps/auth.json or FRAME_IP)")
    p.add_argument(
        "--user", help="AiMOR userId (default: dumps/auth.json or FRAME_USER_ID)"
    )
    p.add_argument(
        "--max-side",
        type=int,
        default=1920,
        help="resize photos so the longest side fits (default 1920); videos always fit 1280x800",
    )
    p.set_defaults(func=cmd_push)

    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except (adb.AdbError, LookupError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
