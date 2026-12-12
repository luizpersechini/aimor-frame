# Device

Facts observed on one PF1007L unit. Identifiers (MAC, Frame ID, IPs, account IDs) are
deliberately left out; per-device values live in `dumps/auth.json`, which is gitignored.

## About screen

| Field            | Value                                                     |
| ---------------- | --------------------------------------------------------- |
| Model            | PF1007L                                                   |
| Firmware version | YHK.F-null-A33-1001-D1024-PF1007L-321-OS-AIMOR.0.20260410 |
| AiMOR version    | 6.0.78                                                    |
| MAC              | vendor prefix 88:00:33                                    |
| Frame ID         | `PF1007` followed by 10 digits                            |

## Network (2026-11-15 to 2026-12-11)

| Field             | Value                                                                                                                                                    |
| ----------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Open TCP          | 8086 only (full 1-65535 scan). This is the AiMOR LAN protocol, see docs/PROTOCOL.md.                                                                     |
| TCP 8086          | No banner; silent until it receives a framed CMD_CONNECT.                                                                                                |
| adb over TCP      | Off: 5555 closed (dropped at first, later refused with RST).                                                                                             |
| Closed ports      | Dropped, not refused, so scans run at timeout speed.                                                                                                     |
| mDNS              | No service traced to the frame.                                                                                                                          |
| Developer options | Not reachable through the AiMOR UI. The About screen is AiMOR's own, not Android's; tapping its entries 7x does nothing.                                 |
| Wi-Fi             | Joins a normal WPA2 home network. Would not join a macOS Internet Sharing hotspot (WPA2/WPA3 transition or WPA3-only); WPA3-only showed "error code002". |
| MAC randomization | The Wi-Fi MAC changed once between recon sessions; find the frame by the 8086 port, not the MAC.                                                         |

## Hardware

- 10.1" touchscreen, USB-C port, microSD slot, power button, recessed reset pinhole.
- Reset pinhole = plain reboot. Power button = power only.
- USB-C: nothing enumerates on a Mac during normal boot, in AiMOR recovery, or across a reset,
  through a powered hub with a known-good data cable. That shows no USB gadget mode (adb/MTP) is
  enabled; it does not prove the data lines are unwired. USB host/OTG mode is untested.
- The microSD slot needs FAT32. A 64 GB SDXC card (exFAT) showed "no external storage device".

## AiMOR recovery menu

A "Recovery Mode" option appears briefly during boot. It is AiMOR's own UI, not Android recovery
(no adb, sideload or shell). Options: Backup (photos/videos to external storage), Restore (from
external storage), Clear user data, Reset network, Factory reset.

Clear user data and Factory reset are destructive and there is no known stock image to restore from.

## AiMOR phone app (v4.1.5)

- White-labelled: the package is `com.elink.robot.moshare`. Min SDK 26, 32-bit native libs only.
- Cloud stack: AWS Cognito (auth), AWS Kinesis Video + WebRTC (live view), Aliyun OSS (photo
  storage), Tencent MMKV and Bugly.
- The app also talks to the frame directly on the LAN (TCP 8086). docs/PROTOCOL.md describes that
  protocol; tools/frame/wifi.py implements it.

## LAN protocol, confirmed live

- Login (CMD_CONNECT) with an empty token returns NOT_EXIST_THE_USER: framing and parsing confirmed.
- Login with the account userId returns OK only after that account has added the frame in the app.
  Heartbeat after login returns OK.
- Before a successful login the frame ignores every other command.
- Photo push works: media-info then 1 MiB chunks, each acked OK.
- The LAN path is push-only: no overwrite, no delete (details in docs/PROTOCOL.md).

## Unverified (guesses from the firmware string)

- Android-based; the frame UI is the AiMOR app running as or on top of the launcher.
- `A33` may be the SoC (Allwinner A33) or a board code.
- `1001` / `PF1007L` suggests a 10.1" panel; `D1024` could be panel width or RAM in MB.
- `20260410` reads as a build date.
