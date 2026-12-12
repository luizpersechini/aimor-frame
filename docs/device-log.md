# Device change log

Every change made to the frame goes here, newest first. Read-only commands don't.

Entry format:

```
## YYYY-MM-DD — short title
Firmware: <version at the time>
Command:  <exact command>
Before:   <previous value, or path of the backup>
After:    <new value>
Revert:   <exact command>
```

## 2026-12-12 — pushed a dashboard snapshot over LAN

Firmware: AiMOR 6.0.78
Command: uv run frame push dashboard.png (home-dashboard page rendered at 1280x800 by headless Chrome)
Before: 4 test photos on the frame (unless the owner deleted them)
After: dashboard.jpg added, 1920x1200, 212115 bytes; media-info and chunk acked OK
Revert: delete it from the frame's photo list on the frame itself (no LAN delete command known)

## 2026-12-11 — overwrite/delete probes over LAN

Firmware: AiMOR 6.0.78
Command: push_photo(inverted test card, same name "df_1797042195.jpg"); chunk-only re-send (greyscale,
no media-info); media-info "[]"; push_photo("PROBE A"/"PROBE B", name "df_probe.jpg", same addtime)
Before: 1 test card on the frame
After: frame shows test card + inverted test card + PROBE A + PROBE B (4 photos). Greyscale chunk-only
push changed nothing; "[]" was rejected with INVALID_DATA (11).
Revert: delete the 4 photos on the frame itself

## 2026-12-11 — pushed a test photo over LAN

Firmware: AiMOR 6.0.78 / YHK.F-...-PF1007L-321-OS-AIMOR.0.20260410
Command: FrameClient.push_photo(testcard.jpg, "df_1797042195.jpg") (tools/frame/wifi.py)
Before: photo not on the frame
After: 1280x800 colour-bar test card added (frame acked OK)
Revert: delete it from the frame's photo list on the frame itself (no LAN delete command known yet)

## 2026-12-11 — account bound to the frame (done by the owner in the AiMOR app)

Firmware: AiMOR 6.0.78
Command: AiMOR app > add device (not a tools/frame command)
Before: frame bound only to the preset "aimor" profile
After: Owner's account also bound; its userId (kept in dumps/auth.json, gitignored) can log in on 8086
Revert: remove the frame from the account in the AiMOR app
