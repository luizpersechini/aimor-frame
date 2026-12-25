# aimor-frame

Push photos and videos from your computer to an AiMOR digital photo frame over your home Wi-Fi,
without the phone app. Includes a written description of the frame's LAN protocol and a
dependency-free Python client.

Tested on two PF1007L frames: AiMOR 6.0.78 (firmware `...-PF1007L-321-OS-AIMOR.0.20260410`, photos)
and AiMOR 6.2.14 (firmware `...-PF1007L-V10-1680.0.20260903`, photos and videos).
Other AiMOR / eLink "moshare" frames probably speak the same protocol; reports welcome.

Not affiliated with AiMOR or eLink. For use with a frame you own, logged in with your own account.

## What works

- Log in to the frame on TCP 8086 with your account's userId.
- Push photos (JPEG; HEIC/PNG are converted on macOS). They're added to the frame's album and
  appear in its slideshow.
- Push videos. They're converted with `ffmpeg` to H.264 at most 1280x800, and play in the slideshow.

## What doesn't

- The LAN protocol is push-only. A photo can't be replaced or deleted over the network; delete
  photos on the frame itself. Re-pushing the same filename adds another copy.
- No adb, no developer options and no app installs: the frame exposes nothing beyond TCP 8086.
- Brightness, volume and sleep go through the vendor cloud in the app, not the LAN path, and aren't
  implemented here.

## Setup

Needs Python 3.11+ and [uv](https://docs.astral.sh/uv/). Sending videos also needs `ffmpeg`. No other
dependencies.

1. Install the AiMOR app and add the frame to your account (the app's "add device" flow).
   Until your account has added the frame, the frame rejects your login.
2. In the app, open Personal Center. The **ID** shown there is your userId: the LAN login token.
3. Find the frame's IP (your router's client list, or `uv run frame discover --ip <guess>` to
   check that TCP 8086 is open).
4. Give the client both values, either as environment variables

   ```
   export FRAME_IP=192.168.1.50
   export FRAME_USER_ID=12345678
   ```

   or in `dumps/auth.json` (gitignored):

   ```json
   { "frame_ip": "192.168.1.50", "user_id": "12345678" }
   ```

Treat the userId like a password: anyone on your network who has it can push to your frame.

## Usage

```
uv run frame push photo.jpg more/*.heic       # add photos to the frame
uv run frame push big.jpg --max-side 1280     # resize before sending
uv run frame push clip.mov                    # convert a video and add it
uv run frame discover --ip 192.168.1.50       # probe the frame's TCP ports
```

From Python:

```python
from frame import wifi

c = wifi.FrameClient("192.168.1.50").connect()
assert c.login_ok("12345678")
c.push_photo(open("photo.jpg", "rb").read(), "photo.jpg")
c.close()
```

## How it works

The frame listens on TCP 8086 for a binary protocol: a 12-byte big-endian header
(`seq`, `cmd`, `length`) followed by a protobuf payload, with no encryption. Login sends your userId;
a photo push sends a JSON description of the photo, then the file in 1 MiB chunks, each acknowledged.
Full details: [docs/PROTOCOL.md](docs/PROTOCOL.md).

The protocol was worked out by reading the public Android companion app and confirmed against a
real frame. This repository contains no code or assets from that app.

## Repository

- `tools/frame/wifi.py` — the LAN client (protocol, login, photo push)
- `tools/frame/cli.py` — the `frame` command
- `tools/frame/discover.py` — find the frame and probe its ports
- `tools/frame/adb.py`, `dump.py`, `backup.py`, `screen.py` — adb-based inspection tools, written
  before it turned out this frame has no adb; kept for frames that do
- `capture/` — notes and a pcap analyzer from an attempt to sniff app-to-frame traffic
- `docs/PROTOCOL.md` — the protocol
- `docs/device.md` — what's known about the PF1007L hardware and software
- `docs/device-log.md` — every change made to the test frame

## License

MIT
