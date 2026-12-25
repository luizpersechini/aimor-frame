# AiMOR / eLink "Mine" LAN protocol (TCP 8086)

Reverse-engineered from the AiMOR Android app (APKPure v4.1.5, pkg `com.elink.robot.moshare`),
package `www.wen.com.common.lib.netty.*` and the embedded protobuf
`www.wen.com.common.lib.sample.demo.ProtoDemo(header)`. 2026-12-11.

Platform is white-labelled ("AEEZO"/"eLink"/"moshare"); the proto namespace is
`iot.platform.child.edu.service.commons.net.coder.mine`. Everything here is from static
analysis; not yet confirmed live against the frame.

## Transport

- Two Netty endpoints:
  - Cloud "top" push server: `EnvUtil.getNettyHost()` : **7806** (`NETTY_PORT`). Persistent.
  - Direct-to-frame LAN control: **frameIP : 8086** (default in `NettyWifiClient*.connect`).
- Plain TCP. No TLS. Payloads are NOT encrypted (`ByteArrayMineSerializer.serialize` is identity).

## Frame format (`MineFixHeader` + payload)

12-byte fixed header, big-endian (Netty `writeInt`), then `len` payload bytes:

```
+--------+--------+--------+---------------------+
| seq i32| cmd i32| len i32|  payload (len bytes)|
+--------+--------+--------+---------------------+
```

- `seq`: sequence/id. App uses `(int) System.currentTimeMillis()`. Echoed in responses.
- `cmd`: a `ProtoDemoheader.eCommand` value (see below).
- `len`: payload length. `0` for bodiless frames (heartbeat, disconnect).
- Decoder waits for 12 + len bytes before dispatch. Messages are chunked at
  `NETTY_SPLIT_SIZE = 1048576` (1 MiB).

Payload is a protobuf message (`ProtoDemo.*`) serialized with `.toByteArray()`.

## eCommand values (header `cmd`)

| name                          | value           | payload type         |
| ----------------------------- | --------------- | -------------------- |
| CMD_HEARTBEAT                 | 101             | none                 |
| CMD_DISCONNECT                | 102             | none                 |
| CMD_CONNECT (login)           | 110009          | DirectConnect        |
| CMD_PIPELINE_MESSAGE_REQ      | 110019          | (pipeline msg)       |
| CMD_GET_CLIENT_PRESENT_STATUS | 110022          | (status list)        |
| CMD_UPLOAD_NORMAL_FILE        | 110027          | DirectUploadFile     |
| CMD_AUTO_SPEECH_RECOGNITION   | 110028          | DirectMessageWrapper |
| DEVICE_INFO_REQ               | 110041          | (device info req)    |
| DEVICE_INFO_RESP              | 160021          | (device info resp)   |
| AEEZO_HERAT / _recv           | 160000 / 160001 | heartbeat (app)      |
| AEEZO_BIND / _recv            | 160002 / 160003 | bind/pair            |
| AEEZO_PUSH_MEDIA / _recv      | 160004 / 160005 | push media           |
| AEEZO_SHARE / _recv           | 160006 / 160007 |                      |
| AEEZO_SENDVOLUME              | 160008          | set volume           |
| AEEZO_SLEEPSTART / STOP       | 160010 / 160012 | screen sleep         |
| AEEZO_P2P_PUSH / _recv        | 160016 / 160017 |                      |
| AEEZO_REMOTE                  | 160018          | remote control       |
| AEEZO_LIGHT                   | 160020          | brightness/light     |

App-level AEEZO commands are carried inside `DirectMessageWrapper{cmd,msg}` (cmd = the AEEZO
code) over the wrapper channel.

## Login handshake (the only auth)

`NettyWifiClientNew.wifiNettyLogin()`:

```
DirectConnect { client = CLIENT_MOBILE_ANDROID(1);  token = LoginEntity.getUserId() }
-> frame, cmd = CMD_CONNECT (110009)
```

**The entire LAN credential is the account's `userId` string.** No signature, no session token,
no per-connection nonce. The frame validates it is a bound user (error codes
ERROR_NOT_EXIST_THE_USER=0x65, ERROR_INVALID_TOKEN=0x78, ERROR_NOT_BOUND_THE_DEVICE=0x7d).

`userId` is obtained from cloud login and stored locally (`LoginEntity`: account, userId,
mobile, email, headPicUrl, password, token, refreshToken, imei, nickname).

## Key protobuf messages (field numbers)

- `DirectConnect` : client=1 (enum eClient), token=2 (string)
- `DirectUploadFile`: name=1 (string), size=2 (int, whole file), start=3 (int, offset),
  length=4 (int, this chunk), datas=5 (bytes), errorCode=10 (int, in replies)
- `DirectMessageWrapper`: cmd=1 (int), msg=2 (bytes), key=3 (string), errorCode=10 (int, in replies)
- Login replies carry IotResponse.errorCode at field 8; Direct* replies use field 10. OK = 1.

(Field numbers read from the generated `*_FIELD_NUMBER` constants; an earlier draft of this
file had the wrapper as cmd=4/msg=5 and an extname=14 field, both wrong.)

Enums: eClient { NONE=0, MOBILE_ANDROID=1, MOBILE_IOS=2, DEVICE=3, SERVICE=4 }.

## Minimal client recipe

1. TCP connect frameIP:8086.
2. Send CMD_CONNECT(110009) + DirectConnect{client=1, token=userId}.
3. Read reply frame; expect a connect-ack or an ERROR_* code in the payload.
4. Heartbeat: CMD_HEARTBEAT(101), empty payload, ~every 60 s.
5. Push photo (from the app's WifiTasksHandler + WifiSingleChannelHandler):
   a. CMD_AUTO_SPEECH_RECOGNITION(110028) + DirectMessageWrapper{cmd=len(json), msg=json}, where
   json is a compact JSON array of MediaInfo objects: addtime(ms), centerX/centerY (0.5),
   duration(0), filename, height, index, latitude/longitude(0.0), publishDate(0), scale(0.0),
   sizeByte, sizeMB, title(""), type (1=PICTURE, 2=VIDEO), width, x/y(-1.0).
   b. Wait for a 110028 reply with errorCode=1.
   c. For each 1 MiB slice: CMD_UPLOAD_NORMAL_FILE(110027) + DirectUploadFile{name, size, start,
   length, datas}; wait for a 110027 reply with errorCode=1 before sending the next slice.
   The app times out each wait at 30 s. APPLY_FOR_UPLOADING_FILE / UPLOAD_ALL_FILE_FINISH are not
   used on the LAN path.
6. Control (volume/light/sleep/remote): DirectMessageWrapper{cmd=AEEZO, msg=...} (unverified).

## Live validation (2026-12-11)

- Frame at <frame-ip>:8086. `tools/frame/wifi.py` sent CMD_CONNECT with empty token;
  frame replied cmd=110009 len=2 payload=`40 65` = IotResponse.errorCode(8)=0x65 NOT_EXIST_THE_USER.
  Framing + login message + response parse CONFIRMED.
- The frame drops ALL other commands (DEVICE_INFO_REQ, HEARTBEAT, GET_CLIENT_PRESENT_STATUS) with
  no reply until a successful CMD_CONNECT. So a valid `userId` is a hard gate for everything.

## Open items

- userId: shown in the app under Personal Center (`tvID`). It only works after the account has
  added the frame; before that the frame answers NOT_EXIST_THE_USER.
- Login with the real userId: errorCode=OK. Heartbeat after login: OK.
- Photo push: a 1280x800 JPEG (51 KB, one chunk) got OK for media-info and for the chunk.
- The LAN path is push-only. Every media-info + chunk push adds a new photo, even with the same
  filename and the same addtime (each push keeps its own image). A chunk sent without media-info
  is acked OK but changes nothing on screen. Media-info "[]" is rejected with INVALID_DATA (11).
  The phone app has no photo-delete call at all (LAN or cloud); deletes happen on the frame.
- Still open: control command payloads (volume, light, sleep, remote; these go through the cloud
  path in the app, NettyManager).

## Videos and multi-chunk uploads (live, 2026-12-25, AiMOR 6.2.14)

- A video is pushed exactly like a photo, with MediaInfo `type`=2, `duration` in seconds (decimals
  allowed), and the video's own `width`/`height`. The frame makes its own preview image.
- A 2.5 MB MP4 went in three chunks, each acked with errorCode=1, and was stored at its full size.
- Converted clips play in the slideshow. A portrait clip is centred, with the sides filled by a blur.
- Tested format: H.264 Main profile, yuv420p, 30 fps, AAC 44.1 kHz stereo, MP4 with the index at the front.
