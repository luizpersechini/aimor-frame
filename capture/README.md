# Capturing the AiMOR app <-> frame traffic (port 8086)

> Status 2026-12-11: the Mac-hotspot method below does NOT work for this frame.
> The frame won't join a macOS Internet Sharing network (WPA2/WPA3 or WPA3 only;
> see docs/device.md). A capture needs an access point that offers plain WPA2,
> e.g. an OpenWrt travel router running tcpdump, or a home router with a
> packet-capture feature.

Goal: learn what protocol the frame speaks on TCP 8086 so we can talk to it
ourselves. The AiMOR phone app is the only known client, so we capture it.

## Method: Mac Wi-Fi hotspot (no installs; works on this Apple Silicon Mac)

`rvictl` (iPhone traffic mirror) needs full Xcode, which isn't installed, so we
route both devices through the Mac instead and capture there.

1. System Settings > General > Sharing > Internet Sharing:
   share **from Wi-Fi** to **computers using Wi-Fi**, set a network name +
   password, turn it on. (Apple Silicon allows Wi-Fi -> Wi-Fi via `ap1`.)
2. On the **frame**: Settings > Wi-Fi, join the Mac's hotspot.
3. On the **phone**: join the same hotspot. Confirm the AiMOR app still sees the frame.
4. Find the frame's hotspot IP: `arp -an | rg -i "88:0:33"` (the vendor prefix; likely 192.168.2.x).
5. Start the capture (run in Terminal; needs sudo because BPF is root-only):

   ```
   sudo tcpdump -i bridge100 -s 0 -w capture/aimor.pcap host <frame-hotspot-ip>
   ```

   If `bridge100` doesn't exist, use `ifconfig | rg '^bridge'` to find it, or
   capture on `ap1`.

6. In the app, do each config action once, slowly, pausing between: change
   brightness, change slideshow interval, rotate, rename the frame, reorder/delete
   a photo. These are the messages we want to decode.
7. Stop with Ctrl-C. Turn Internet Sharing back off. Rejoin both devices to the
   home Wi-Fi.

## Analyze

```
python3 capture/analyze_pcap.py capture/aimor.pcap --host <frame-hotspot-ip>
python3 capture/analyze_pcap.py capture/aimor.pcap --host <frame-hotspot-ip> --port 8086
```

It reports, per TCP conversation, whether the payload is TLS, HTTP or unknown
binary, with a byte sample. That tells us the next move:

- **plaintext / HTTP on 8086** -> we can likely script the frame directly.
- **TLS on 8086** -> local control is encrypted; check for cert pinning before
  trying to MITM.
- **nothing on 8086, only TLS to cloud hosts** -> the app configures via cloud,
  not LAN, and 8086 is something else; pivot to the cloud API or revisit adb.

pcap files are gitignored (they contain network data); keep them under capture/.
