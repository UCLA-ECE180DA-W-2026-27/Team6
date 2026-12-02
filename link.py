"""
Wire protocol between the Pi body (body_server.py) and the laptop brain (remote_body.py).

One TCP socket, both directions. Each message is:

    struct "!II"  (JSON header length, binary payload length)
    JSON header   (UTF-8, always has "t" = message type)
    payload       (optional raw bytes, e.g. a JPEG frame)

Pi -> laptop:  frame{seq, pose} + JPEG | telem{...} | hello_ok | error{msg}
laptop -> Pi:  hello{token} | drive{l, r} | enable{on} | stop | mood{name, hold} | sound{name} | imu_reset | ping

Stdlib only, so it runs on the Pi and on Windows without extra packages.
"""
import json
import socket
import struct

PORT = 8765
LINK_TIMEOUT_S = 1.0          # Pi: nothing from the laptop for this long -> motors disabled
PING_HZ = 5                   # laptop pings at this rate so the Pi knows it's alive
MAX_HDR = 64 * 1024
MAX_PAYLOAD = 8 * 1024 * 1024
_HEAD = struct.Struct("!II")


class LinkClosed(Exception):
    pass


def tune(sock):
    """Low-latency socket: no Nagle delay, and keepalive so dead peers are noticed."""
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)


def send_msg(sock, hdr, payload=b"", lock=None):
    """Send one message. Pass a lock when several threads write to the same socket."""
    h = json.dumps(hdr, separators=(",", ":")).encode()
    data = _HEAD.pack(len(h), len(payload)) + h + bytes(payload)
    if lock is None:
        sock.sendall(data)
    else:
        with lock:
            sock.sendall(data)


def _recv_exact(sock, n):
    buf = bytearray()
    while len(buf) < n:
        chunk = sock.recv(min(n - len(buf), 1 << 16))
        if not chunk:
            raise LinkClosed("peer closed the connection")
        buf += chunk
    return bytes(buf)


def recv_msg(sock):
    """Receive one message -> (header dict, payload bytes). Raises LinkClosed / socket.timeout / ValueError."""
    nh, np_ = _HEAD.unpack(_recv_exact(sock, _HEAD.size))
    if nh > MAX_HDR or np_ > MAX_PAYLOAD:
        raise ValueError(f"message too big ({nh}, {np_})")
    hdr = json.loads(_recv_exact(sock, nh))
    if not isinstance(hdr, dict) or "t" not in hdr:
        raise ValueError("bad header")
    payload = _recv_exact(sock, np_) if np_ else b""
    return hdr, payload
