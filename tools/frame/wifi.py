"""LAN client for the AiMOR/eLink frame "Mine" protocol (TCP 8086).

Reverse-engineered from the AiMOR Android app; see docs/PROTOCOL.md.
Stdlib only. Read-only by default: this connects, logs in, and reads replies.
Pushing media / control commands are separate, explicit methods (not wired to the CLI yet).
"""

from __future__ import annotations

import socket
import struct
import time

# eCommand (header cmd) values
CMD_HEARTBEAT = 101
CMD_DISCONNECT = 102
CMD_CONNECT = 110009
CMD_UPLOAD_NORMAL_FILE = 110027
CMD_AUTO_SPEECH_RECOGNITION = 110028
CMD_DEVICE_INFO_REQ = 110041
CMD_DEVICE_INFO_RESP = 160021

CMD_NAMES = {
    101: "HEARTBEAT",
    102: "DISCONNECT",
    110009: "CONNECT",
    110019: "PIPELINE_MESSAGE_REQ",
    110022: "GET_CLIENT_PRESENT_STATUS",
    110027: "UPLOAD_NORMAL_FILE",
    110028: "AUTO_SPEECH_RECOGNITION",
    110041: "DEVICE_INFO_REQ",
    160021: "DEVICE_INFO_RESP",
    160000: "AEEZO_HERAT",
    160001: "AEEZO_HERAT_recv",
    160002: "AEEZO_BIND",
    160003: "AEEZO_BIND_recv",
    160004: "AEEZO_PUSH_MEDIA",
    160005: "AEEZO_PUSH_MEDIA_recv",
    160008: "AEEZO_SENDVOLUME",
    160010: "AEEZO_SLEEPSTART",
    160012: "AEEZO_SLEEPSTOP",
    160018: "AEEZO_REMOTE",
    160020: "AEEZO_LIGHT",
}

CLIENT_MOBILE_ANDROID = 1
HEADER_LEN = 12

# A few error codes from eErrorCode (for pretty-printing replies)
ERROR_NAMES = {
    0: "NONE",
    1: "OK",
    0x65: "NOT_EXIST_THE_USER",
    0x78: "INVALID_TOKEN",
    0x79: "NOT_EXIST_THE_TOKEN",
    0x7D: "NOT_BOUND_THE_DEVICE",
    0x7E: "BOUND_THE_DEVICE",
    0x7F: "INVALID_SIGN",
    0x72: "NOT_DOING_AUTHENTICATION",
}


# ---- minimal protobuf encoding ----


def _varint(n: int) -> bytes:
    out = bytearray()
    n &= (1 << 64) - 1
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _tag(field: int, wire: int) -> bytes:
    return _varint((field << 3) | wire)


def _pb_varint_field(field: int, value: int) -> bytes:
    return _tag(field, 0) + _varint(value)


def _pb_bytes_field(field: int, value: bytes) -> bytes:
    return _tag(field, 2) + _varint(len(value)) + value


def _pb_string_field(field: int, value: str) -> bytes:
    return _pb_bytes_field(field, value.encode("utf-8"))


def encode_direct_connect(user_id: str) -> bytes:
    """DirectConnect { client=1 : CLIENT_MOBILE_ANDROID, token=2 : userId }"""
    return _pb_varint_field(1, CLIENT_MOBILE_ANDROID) + _pb_string_field(2, user_id)


def encode_upload_file(name: str, datas: bytes, start: int, size: int) -> bytes:
    """DirectUploadFile { name=1, size=2 (whole file), start=3 (offset), length=4 (chunk), datas=5 }."""
    return (
        _pb_string_field(1, name)
        + _pb_varint_field(2, size)
        + _pb_varint_field(3, start)
        + _pb_varint_field(4, len(datas))
        + _pb_bytes_field(5, datas)
    )


def encode_message_wrapper(cmd: int, msg: bytes) -> bytes:
    """DirectMessageWrapper { cmd=1, msg=2, key=3, errorCode=10 }."""
    return _pb_varint_field(1, cmd) + _pb_bytes_field(2, msg)


def pb_decode(buf: bytes) -> dict:
    """Decode top-level protobuf fields -> {field: value}. Varints as int, length-delimited as bytes."""
    out, i = {}, 0

    def varint():
        nonlocal i
        val = shift = 0
        while i < len(buf):
            b = buf[i]
            i += 1
            val |= (b & 0x7F) << shift
            if not b & 0x80:
                return val
            shift += 7
        raise ValueError("truncated varint")

    try:
        while i < len(buf):
            key = varint()
            field, wire = key >> 3, key & 7
            if wire == 0:
                out[field] = varint()
            elif wire == 2:
                ln = varint()
                out[field] = buf[i : i + ln]
                i += ln
            elif wire == 1:
                out[field] = buf[i : i + 8]
                i += 8
            elif wire == 5:
                out[field] = buf[i : i + 4]
                i += 4
            else:
                break
    except ValueError:
        pass
    return out


def _seq() -> int:
    return int(time.time() * 1000) & 0xFFFFFFFF


def pack(seq: int, cmd: int, payload: bytes = b"") -> bytes:
    return struct.pack(">III", seq, cmd, len(payload)) + payload


def try_error_code(payload: bytes):
    """errorCode from a reply: field 8 in IotResponse (login), field 10 in Direct* messages."""
    f = pb_decode(payload)
    for field in (10, 8):
        if isinstance(f.get(field), int):
            return f[field]
    return None


def jpeg_size(data: bytes):
    """(width, height) from a JPEG's SOF marker, or (0, 0) if not found."""
    i = 2
    while i + 9 < len(data):
        if data[i] != 0xFF:
            i += 1
            continue
        marker = data[i + 1]
        if marker in (0xC0, 0xC1, 0xC2):
            h, w = struct.unpack(">HH", data[i + 5 : i + 9])
            return w, h
        seglen = struct.unpack(">H", data[i + 2 : i + 4])[0]
        i += 2 + seglen
    return 0, 0


CHUNK = 1048576  # NETTY_SPLIT_SIZE in the app

# MediaInfo "type"
MEDIA_PICTURE = 1
MEDIA_VIDEO = 2


class FrameClient:
    def __init__(self, ip: str, port: int = 8086, timeout: float = 5.0):
        self.ip = ip
        self.port = port
        self.timeout = timeout
        self.sock: socket.socket | None = None

    def connect(self):
        self.sock = socket.create_connection((self.ip, self.port), self.timeout)
        self.sock.settimeout(self.timeout)
        return self

    def send(self, cmd: int, payload: bytes = b""):
        assert self.sock
        self.sock.sendall(pack(_seq(), cmd, payload))

    def login(self, user_id: str):
        self.send(CMD_CONNECT, encode_direct_connect(user_id))

    def heartbeat(self):
        self.send(CMD_HEARTBEAT)

    def recv_frame(self):
        """Read one framed message. Returns (seq, cmd, payload) or None on timeout/close."""
        assert self.sock
        hdr = self._recv_n(HEADER_LEN)
        if not hdr:
            return None
        seq, cmd, ln = struct.unpack(">III", hdr)
        payload = self._recv_n(ln) if ln else b""
        return seq, cmd, payload

    def _recv_n(self, n: int):
        buf = b""
        while len(buf) < n:
            try:
                chunk = self.sock.recv(n - len(buf))
            except socket.timeout:
                return None
            if not chunk:
                return None if not buf else buf
            buf += chunk
        return buf

    def wait_for(self, cmd: int, secs: float = 30.0):
        """Read frames until one with `cmd` arrives; returns its payload or None. Other frames are skipped."""
        deadline = time.time() + secs
        while time.time() < deadline:
            fr = self.recv_frame()
            if fr is None:
                continue
            if fr[1] == cmd:
                return fr[2]
        return None

    def login_ok(self, user_id: str) -> bool:
        self.login(user_id)
        reply = self.wait_for(CMD_CONNECT, 10)
        return reply is not None and try_error_code(reply) == 1

    def push_photo(
        self, data: bytes, filename: str, log=print, addtime: int | None = None
    ) -> bool:
        """Upload one JPEG. See _push_media."""
        w, h = jpeg_size(data)
        return self._push_media(data, filename, MEDIA_PICTURE, w, h, 0, log, addtime)

    def push_video(
        self,
        data: bytes,
        filename: str,
        width: int,
        height: int,
        duration: float,
        log=print,
        addtime: int | None = None,
    ) -> bool:
        """Upload one MP4 (H.264 video, AAC audio). `duration` is in seconds. See _push_media."""
        return self._push_media(
            data, filename, MEDIA_VIDEO, width, height, duration, log, addtime
        )

    def _push_media(
        self,
        data: bytes,
        filename: str,
        media_type: int,
        w: int,
        h: int,
        duration: float,
        log,
        addtime: int | None,
    ) -> bool:
        """Upload one file the way the app's WifiTasksHandler does:
        media-info JSON (110028) -> 1 MB DirectUploadFile chunks (110027), each acked with errorCode=1."""
        import json

        info = [
            {
                "addtime": addtime if addtime is not None else int(time.time() * 1000),
                "centerX": 0.5,
                "centerY": 0.5,
                "duration": duration,
                "filename": filename,
                "height": h,
                "index": 0,
                "latitude": 0.0,
                "longitude": 0.0,
                "publishDate": 0,
                "scale": 0.0,
                "sizeByte": len(data),
                "sizeMB": len(data) / 1024 / 1024,
                "title": "",
                "type": media_type,
                "width": w,
                "x": -1.0,
                "y": -1.0,
            }
        ]
        js = json.dumps(info, separators=(",", ":")).encode()
        self.send(CMD_AUTO_SPEECH_RECOGNITION, encode_message_wrapper(len(js), js))
        reply = self.wait_for(CMD_AUTO_SPEECH_RECOGNITION)
        err = try_error_code(reply) if reply is not None else None
        log(f"media-info -> {ERROR_NAMES.get(err, err)} ({w}x{h}, {len(data)} bytes)")
        if err != 1:
            return False
        for start in range(0, len(data), CHUNK):
            chunk = data[start : start + CHUNK]
            self.send(
                CMD_UPLOAD_NORMAL_FILE,
                encode_upload_file(filename, chunk, start, len(data)),
            )
            reply = self.wait_for(CMD_UPLOAD_NORMAL_FILE)
            err = try_error_code(reply) if reply is not None else None
            log(f"chunk @{start} ({len(chunk)} bytes) -> {ERROR_NAMES.get(err, err)}")
            if err != 1:
                return False
        return True

    def close(self):
        if self.sock:
            try:
                self.send(CMD_DISCONNECT)
            except OSError:
                pass
            self.sock.close()
            self.sock = None


def probe(ip: str, user_id: str = "", read_secs: float = 4.0):
    """Connect, log in (userId may be empty to test framing), print any replies."""
    c = FrameClient(ip).connect()
    print(f"connected to {ip}:8086")
    c.login(user_id)
    print(f"sent CONNECT (login) token={user_id!r}")
    deadline = time.time() + read_secs
    got = False
    while time.time() < deadline:
        fr = c.recv_frame()
        if fr is None:
            break
        got = True
        seq, cmd, payload = fr
        name = CMD_NAMES.get(cmd, str(cmd))
        err = try_error_code(payload)
        err_s = f" error={ERROR_NAMES.get(err, err)}" if err is not None else ""
        print(
            f"<- cmd={name}({cmd}) seq={seq} len={len(payload)}{err_s} "
            f"payload={payload[:64].hex()}"
        )
    if not got:
        print("(no reply before timeout)")
    c.close()


if __name__ == "__main__":
    import argparse

    ap = argparse.ArgumentParser(description="AiMOR frame LAN client (TCP 8086)")
    ap.add_argument("ip", help="frame LAN IP")
    ap.add_argument("--user", default="", help="account userId (LAN login token)")
    ap.add_argument("--secs", type=float, default=4.0, help="seconds to read replies")
    a = ap.parse_args()
    probe(a.ip, a.user, a.secs)
