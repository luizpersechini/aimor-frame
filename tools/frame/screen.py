"""Screenshot and UI hierarchy of the current screen (nothing written on the device)."""

from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path

from . import adb


def shot(serial: str, root: Path) -> dict[str, str]:
    """Save <timestamp>.png and, when available, <timestamp>.xml under dumps/shots/."""
    out_dir = root / "dumps" / "shots"
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    result: dict[str, str] = {}

    png = adb.exec_out("screencap -p", serial)
    if not png.startswith(b"\x89PNG"):
        raise adb.AdbError(f"screencap did not return a PNG: {png[:120]!r}")
    png_path = out_dir / f"{stamp}.png"
    png_path.write_bytes(png)
    result["png"] = str(png_path)

    # Dumping to /dev/tty streams the XML back instead of leaving a file on /sdcard.
    raw = adb.exec_out("uiautomator dump /dev/tty", serial, timeout=45).decode(
        "utf-8", "replace"
    )
    m = re.search(r"<\?xml.*</hierarchy>", raw, re.S)
    if m:
        xml_path = out_dir / f"{stamp}.xml"
        xml_path.write_text(m.group(0))
        result["xml"] = str(xml_path)
    else:
        result["xml_error"] = raw.strip()[:200] or "uiautomator returned nothing"

    _, window = adb.shell("dumpsys window", serial)
    focus = re.search(r"mCurrentFocus=(.+)$", window, re.M)
    result["focus"] = focus.group(1).strip() if focus else ""
    return result
