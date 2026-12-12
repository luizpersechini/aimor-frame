# Spec

## Goal

A CLI run from a computer (`frame`) to work with an AiMOR PF1007L photo frame without depending on
the AiMOR phone app.

## Status (2026-12-11)

- Recon: done. The frame exposes only TCP 8086: no adb, no developer options, no USB data.
- Content: done for photos. `frame push` adds photos over the LAN protocol (docs/PROTOCOL.md).
- Config (brightness, volume, sleep): not on the LAN path; the app sends these through the vendor
  cloud. Not implemented.
- Software and UI customization: not possible with what the frame exposes.

## Acceptance criteria met

- `frame push FILE...` logs in with the account userId and adds each photo; the frame acks every
  step with errorCode OK and the photo appears in its slideshow.
- No identifiers (MAC, Frame ID, IPs, userId) in committed files; per-device values come from
  environment variables or the gitignored `dumps/auth.json`.

## Open

1. Multi-chunk uploads (files over 1 MiB) haven't been exercised live; `frame push` re-encodes
   large files below that by default.
2. Videos (MediaInfo type 2) untested.
3. Whether other AiMOR / moshare frame models speak the same protocol.
