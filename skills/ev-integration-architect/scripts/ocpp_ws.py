#!/usr/bin/env python3
"""Minimal OCPP-J 1.6 transport: WebSocket client, tiny test server and the OCPP-J RPC layer (standard library only).

Used by charge_sim.py (same directory) and by the unit tests. No third-party packages, no network access other than
the URL given by the caller.

WebSocket layer (opening handshake, framing, masking, ping/pong, close) follows RFC 6455, which is NOT in the source
registry (sources/*.yaml). Only the subset needed here is implemented: text frames, continuation of fragmented text,
ping/pong, close; no extensions, no compression (OCPP-J recommends no compression outside RFC 6455 [J16 §5.1]).
OCPP-J SHOULD use the protocol of RFC 6455 [J16 §2].

OCPP-J specifics implemented here (OCA documents, see sources/oca-ocpp.yaml):
  - connection URL = OCPP-J endpoint URL + "/" + percent-encoded charge point identity [J16 §3.1.1];
  - subprotocol "ocpp1.6" in Sec-WebSocket-Protocol [J16 §3.1.2]; a server that does not agree on one of the offered
    subprotocols MUST answer without Sec-WebSocket-Protocol and close at once, so the client treats a missing header
    as "not agreed" [J16 §3.2]; HTTP 404 = unknown identity [J16 §3.2] (retry with back-off [J16E §3.4] is left to
    the caller);
  - RPC frames CALL [2, id, action, payload], CALLRESULT [3, id, payload], CALLERROR [4, id, code, description,
    details] [J16 §4.1.3] [J16 §4.2.1] [J16 §4.2.2] [J16 §4.2.3]; other message type numbers are ignored [J16 §4.1.3];
  - message id: string of at most 36 characters, unique for every CALL of the sender on every connection with the same
    identity; responses carry the id of the CALL [J16 §4.1.4] [J16E §3.1];
  - at most one outstanding CALL per connection; a CALL from the other side may cross it [J16 §4.1.1];
  - CALLERROR codes of OCPP-J 1.6 (with the spellings kept by the errata) [J16 §4.2.3] [J16E §5.1] [J16E §5.2];
    errorDetails MUST be an object ({} when empty) [J16 §4.2.3];
  - whole message valid JSON in UTF-8 [J16 §4.1.2].

Security (OCPP 1.6 Security Whitepaper ed. 4):
  - HTTP Basic authentication in the upgrade request, username = charge point identity (profile 1 and 2)
    [SWP4 §2.3] [SWP4 A00.FR.204] [SWP4 A00.FR.303]; the server side of the test server validates it [SWP4 A00.FR.207];
  - wss:// with TLS 1.2 or higher (profile 2) [SWP4 A00.FR.312] using the system or a given CA file; host name check
    is done by Python's ssl module (certificate SAN/CN), see the reference for the difference to A00.FR.308;
  - profile 3 (client certificates), security events and the cipher suite lists are NOT implemented.
"""
from __future__ import annotations

import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import threading
import time
import uuid
from typing import Callable
from urllib.parse import quote, unquote, urlsplit

WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"  # RFC 6455 (not in the registry)
SUBPROTOCOL_16 = "ocpp1.6"  # [J16 §3.1.2]
CALL, CALLRESULT, CALLERROR = 2, 3, 4  # [J16 §4.1.3]
MAX_MESSAGE_ID = 36  # [J16 §4.1.4]
# [J16 §4.2.3]; the misspellings OccurenceConstraintViolation / FormationViolation stay in 1.6 [J16E §5.1] [J16E §5.2]
ERROR_CODES_16 = frozenset({
    "NotImplemented", "NotSupported", "InternalError", "ProtocolError", "SecurityError", "FormationViolation",
    "PropertyConstraintViolation", "OccurenceConstraintViolation", "TypeConstraintViolation", "GenericError"})

OP_CONT, OP_TEXT, OP_BIN, OP_CLOSE, OP_PING, OP_PONG = 0x0, 0x1, 0x2, 0x8, 0x9, 0xA
MAX_HEADER = 16384


class WSError(Exception):
    pass


class HandshakeError(WSError):
    def __init__(self, message: str, status: int | None = None):
        super().__init__(message)
        self.status = status


class SubprotocolRejected(HandshakeError):
    """Server completed the handshake without Sec-WebSocket-Protocol: no subprotocol agreed [J16 §3.2]."""


class ConnectionClosed(WSError):
    pass


class CallTimeout(Exception):
    pass


# --------------------------------------------------------------------------------------------------------------------
# helpers
def connection_url(endpoint: str, identity: str) -> str:
    """Endpoint URL + '/' + percent-encoded identity [J16 §3.1.1].

    Tool behaviour: a trailing '/' of the endpoint is dropped first, so that 'ws://h/ocpp/' does not give '//'.
    """
    parts = urlsplit(endpoint)
    if parts.scheme not in ("ws", "wss"):
        raise ValueError(f"endpoint must use ws:// or wss:// [J16 §3.1.1]: {endpoint}")
    if not identity:
        raise ValueError("empty charge point identity")
    return endpoint.rstrip("/") + "/" + quote(identity, safe="")


def accept_key(key: str) -> str:
    # SHA-1 tylko jako funkcja uzgadniania Sec-WebSocket-Accept wymagana przez RFC 6455, nie jako zabezpieczenie.
    digest = hashlib.sha1((key + WS_GUID).encode("ascii"), usedforsecurity=False).digest()  # nosec B324  # nosemgrep
    return base64.b64encode(digest).decode("ascii")


def basic_auth_header(identity: str, password: bytes) -> str:
    """'Basic base64(identity:password)'; username = identity [SWP4 A00.FR.204] [J16 §6.2.2]."""
    return "Basic " + base64.b64encode(identity.encode("utf-8") + b":" + password).decode("ascii")


def encode_frame(opcode: int, payload: bytes, mask: bool) -> bytes:
    head = bytes([0x80 | opcode])
    n = len(payload)
    mbit = 0x80 if mask else 0
    if n < 126:
        head += bytes([mbit | n])
    elif n < 65536:
        head += bytes([mbit | 126]) + struct.pack("!H", n)
    else:
        head += bytes([mbit | 127]) + struct.pack("!Q", n)
    if not mask:
        return head + payload
    key = os.urandom(4)
    return head + key + bytes(b ^ key[i % 4] for i, b in enumerate(payload))


def _parse_frame(buf: bytearray):
    """Return (fin, opcode, payload, consumed, masked) or None when the buffer does not hold a whole frame."""
    if len(buf) < 2:
        return None
    b0, b1 = buf[0], buf[1]
    n = b1 & 0x7F
    pos = 2
    if n == 126:
        if len(buf) < 4:
            return None
        n = struct.unpack("!H", bytes(buf[2:4]))[0]
        pos = 4
    elif n == 127:
        if len(buf) < 10:
            return None
        n = struct.unpack("!Q", bytes(buf[2:10]))[0]
        pos = 10
    key = None
    if b1 & 0x80:
        if len(buf) < pos + 4:
            return None
        key = bytes(buf[pos:pos + 4])
        pos += 4
    if len(buf) < pos + n:
        return None
    data = bytes(buf[pos:pos + n])
    if key:
        data = bytes(b ^ key[i % 4] for i, b in enumerate(data))
    return bool(b0 & 0x80), b0 & 0x0F, data, pos + n, key is not None


# --------------------------------------------------------------------------------------------------------------------
# WebSocket connection (both sides)
class WebSocket:
    def __init__(self, sock: socket.socket, client: bool, subprotocol: str | None, leftover: bytes = b""):
        self.sock = sock
        self.client = client  # client frames are masked, server frames are not (RFC 6455)
        self.subprotocol = subprotocol
        self._buf = bytearray(leftover)
        self._frag: bytearray | None = None
        self._wlock = threading.Lock()
        self.closed = False

    def _send(self, opcode: int, payload: bytes) -> None:
        if self.closed:
            raise ConnectionClosed("connection closed")
        with self._wlock:
            try:
                self.sock.sendall(encode_frame(opcode, payload, self.client))
            except OSError as exc:
                self.closed = True
                raise ConnectionClosed(str(exc)) from exc

    def send_text(self, text: str) -> None:
        self._send(OP_TEXT, text.encode("utf-8"))

    def ping(self, data: bytes = b"") -> None:
        self._send(OP_PING, data)

    def recv_text(self, timeout: float | None) -> str | None:
        """Next text message; None when nothing arrived within `timeout` s. Answers pings with pongs."""
        deadline = None if timeout is None else time.monotonic() + timeout
        while True:
            frame = _parse_frame(self._buf)
            if frame is not None:
                fin, opcode, data, used, masked = frame
                del self._buf[:used]
                if masked == self.client:  # RFC 6455: client→server masked, server→client not
                    self.close(1002)
                    raise ConnectionClosed("frame masking does not match RFC 6455")
                if opcode == OP_PING:
                    self._send(OP_PONG, data)
                    continue
                if opcode == OP_PONG:
                    continue
                if opcode == OP_CLOSE:
                    if not self.closed:
                        try:
                            self._send(OP_CLOSE, data[:2])
                        except ConnectionClosed:
                            pass
                    self._shutdown()
                    raise ConnectionClosed("close frame received")
                if opcode == OP_TEXT:
                    if fin:
                        return data.decode("utf-8", errors="replace")
                    self._frag = bytearray(data)
                    continue
                if opcode == OP_CONT and self._frag is not None:
                    self._frag += data
                    if fin:
                        text = self._frag.decode("utf-8", errors="replace")
                        self._frag = None
                        return text
                    continue
                continue  # binary frames are not used by OCPP-J: ignored
            if self.closed:
                raise ConnectionClosed("connection closed")
            remaining = None if deadline is None else deadline - time.monotonic()
            if remaining is not None and remaining <= 0:
                return None
            try:
                self.sock.settimeout(remaining if remaining is None else max(remaining, 0.001))
                chunk = self.sock.recv(65536)
            except (socket.timeout, TimeoutError):
                return None
            except (OSError, ssl.SSLError) as exc:
                self._shutdown()
                raise ConnectionClosed(str(exc)) from exc
            if not chunk:
                self._shutdown()
                raise ConnectionClosed("peer closed the TCP connection")
            self._buf += chunk

    def close(self, code: int = 1000) -> None:
        if not self.closed:
            try:
                self._send(OP_CLOSE, struct.pack("!H", code))
            except ConnectionClosed:
                pass
        self._shutdown()

    def _shutdown(self) -> None:
        self.closed = True
        try:
            self.sock.close()
        except OSError:
            pass


def _read_http_head(sock: socket.socket, timeout: float) -> tuple[str, dict[str, str], bytes]:
    sock.settimeout(timeout)
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            raise HandshakeError("connection closed during the handshake")
        data += chunk
        if len(data) > MAX_HEADER:
            raise HandshakeError("handshake header too long")
    head, rest = data.split(b"\r\n\r\n", 1)
    lines = head.decode("latin-1").split("\r\n")
    headers: dict[str, str] = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return lines[0], headers, rest


def client_ssl_context(cafile: str | None = None) -> ssl.SSLContext:
    """TLS client context: certificate and host name check on, TLS 1.2 or higher [SWP4 A00.FR.312]."""
    ctx = ssl.create_default_context(cafile=cafile)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def connect(url: str, subprotocols=(SUBPROTOCOL_16,), timeout: float = 10.0, auth: tuple[str, bytes] | None = None,
            ssl_context: ssl.SSLContext | None = None) -> WebSocket:
    """Open a WebSocket to the connection URL and check the OCPP-J handshake rules [J16 §3.1] [J16 §3.2]."""
    parts = urlsplit(url)
    if parts.scheme not in ("ws", "wss"):
        raise HandshakeError(f"unsupported scheme {parts.scheme!r} (ws or wss) [J16 §3.1.1]")
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "wss" else 80)
    path = parts.path or "/"
    if parts.query:
        path += "?" + parts.query
    try:
        sock = socket.create_connection((host, port), timeout=timeout)
    except OSError as exc:
        raise HandshakeError(f"TCP connection to {host}:{port} failed: {exc}") from exc
    if parts.scheme == "wss":
        ctx = ssl_context or client_ssl_context()
        try:
            sock = ctx.wrap_socket(sock, server_hostname=host)
        except (ssl.SSLError, OSError) as exc:
            sock.close()
            raise HandshakeError(f"TLS handshake failed: {exc}") from exc
    key = base64.b64encode(os.urandom(16)).decode("ascii")
    host_header = host if parts.port is None else f"{host}:{parts.port}"
    lines = [f"GET {path} HTTP/1.1", f"Host: {host_header}", "Upgrade: websocket", "Connection: Upgrade",
             f"Sec-WebSocket-Key: {key}", "Sec-WebSocket-Version: 13",
             f"Sec-WebSocket-Protocol: {', '.join(subprotocols)}"]
    if auth is not None:
        lines.append("Authorization: " + basic_auth_header(auth[0], auth[1]))
    try:
        sock.sendall(("\r\n".join(lines) + "\r\n\r\n").encode("latin-1"))
        status_line, headers, rest = _read_http_head(sock, timeout)
    except (OSError, HandshakeError) as exc:
        sock.close()
        raise exc if isinstance(exc, HandshakeError) else HandshakeError(str(exc)) from exc
    fields = status_line.split(" ", 2)
    status = int(fields[1]) if len(fields) > 1 and fields[1].isdigit() else None
    if status != 101:
        sock.close()
        hint = " (unknown charge point identity [J16 §3.2])" if status == 404 else ""
        hint = " (authorization failed [SWP4 A00.FR.207])" if status == 401 else hint
        raise HandshakeError(f"HTTP {status} instead of 101{hint}: {status_line}", status)
    if headers.get("upgrade", "").lower() != "websocket" or "upgrade" not in headers.get("connection", "").lower():
        sock.close()
        raise HandshakeError("101 response without Upgrade: websocket / Connection: Upgrade (RFC 6455)", status)
    if headers.get("sec-websocket-accept") != accept_key(key):
        sock.close()
        raise HandshakeError("wrong Sec-WebSocket-Accept (RFC 6455)", status)
    chosen = headers.get("sec-websocket-protocol")
    if not chosen:
        sock.close()
        raise SubprotocolRejected("server answered without Sec-WebSocket-Protocol: no OCPP version agreed, the "
                                  "server MUST close the connection [J16 §3.2]", status)
    if chosen not in subprotocols:
        sock.close()
        raise HandshakeError(f"server selected subprotocol {chosen!r} that was not offered {list(subprotocols)} "
                             "(RFC 6455) [J16 §3.1.2]", status)
    sock.settimeout(None)
    return WebSocket(sock, client=True, subprotocol=chosen, leftover=rest)


# --------------------------------------------------------------------------------------------------------------------
# tiny server for tests (localhost)
class TinyServer:
    """Threaded WebSocket server for unit tests. `handler(ws, identity)` runs in a thread per connection.

    Options mimic CSMS behaviours from [J16 §3.2]: unknown identity → HTTP 404; no common subprotocol → 101 without
    Sec-WebSocket-Protocol and immediate close. `omit_subprotocol=True` simulates a non-conforming server that leaves
    the header out although it accepts. `passwords` enables Basic auth checks [SWP4 A00.FR.207] (401 on mismatch).
    """

    def __init__(self, handler: Callable[[WebSocket, str], None], subprotocols=(SUBPROTOCOL_16,),
                 known_ids: set[str] | None = None, passwords: dict[str, bytes] | None = None,
                 omit_subprotocol: bool = False, ssl_context: ssl.SSLContext | None = None, host: str = "127.0.0.1"):
        self.handler, self.subprotocols, self.known_ids = handler, tuple(subprotocols), known_ids
        self.passwords, self.omit_subprotocol, self.ssl_context = passwords, omit_subprotocol, ssl_context
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((host, 0))
        self.sock.listen(16)
        self.host, self.port = host, self.sock.getsockname()[1]
        self.requests: list[dict] = []  # handshake headers seen (for tests)
        self._stop = False
        self._threads: list[threading.Thread] = []

    @property
    def endpoint(self) -> str:
        return f"{'wss' if self.ssl_context else 'ws'}://{self.host}:{self.port}/ocpp"

    def start(self) -> "TinyServer":
        t = threading.Thread(target=self._accept_loop, daemon=True)
        t.start()
        self._threads.append(t)
        return self

    def stop(self) -> None:
        self._stop = True
        try:
            self.sock.close()
        except OSError:
            pass

    def _accept_loop(self) -> None:
        while not self._stop:
            try:
                conn, _ = self.sock.accept()
            except OSError:
                return
            t = threading.Thread(target=self._serve, args=(conn,), daemon=True)
            t.start()
            self._threads.append(t)

    def _serve(self, conn: socket.socket) -> None:
        try:
            if self.ssl_context:
                conn = self.ssl_context.wrap_socket(conn, server_side=True)
            request_line, headers, rest = _read_http_head(conn, 10)
            path = request_line.split(" ")[1] if len(request_line.split(" ")) > 1 else "/"
            identity = unquote(path.rstrip("/").rsplit("/", 1)[-1])
            self.requests.append({"path": path, "identity": identity, **headers})

            def reply(text: str) -> None:
                conn.sendall(text.encode("latin-1"))

            if self.known_ids is not None and identity not in self.known_ids:
                reply("HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\n\r\n")  # [J16 §3.2]
                conn.close()
                return
            if self.passwords is not None:
                expected = self.passwords.get(identity)
                if expected is None or headers.get("authorization") != basic_auth_header(identity, expected):
                    reply("HTTP/1.1 401 Unauthorized\r\nWWW-Authenticate: Basic\r\nContent-Length: 0\r\n\r\n")
                    conn.close()
                    return
            offered = [p.strip() for p in headers.get("sec-websocket-protocol", "").split(",") if p.strip()]
            chosen = next((p for p in offered if p in self.subprotocols), None)
            head = ("HTTP/1.1 101 Switching Protocols\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n"
                    f"Sec-WebSocket-Accept: {accept_key(headers.get('sec-websocket-key', ''))}\r\n")
            if chosen is None:  # MUST answer without the header and close [J16 §3.2]
                reply(head + "\r\n")
                WebSocket(conn, client=False, subprotocol=None).close(1002)
                return
            if self.omit_subprotocol:
                reply(head + "\r\n")
            else:
                reply(head + f"Sec-WebSocket-Protocol: {chosen}\r\n\r\n")
            ws = WebSocket(conn, client=False, subprotocol=chosen, leftover=rest)
            self.handler(ws, identity)
        except (OSError, WSError, ssl.SSLError):
            pass
        finally:
            try:
                conn.close()
            except OSError:
                pass


# --------------------------------------------------------------------------------------------------------------------
# OCPP-J RPC
def new_message_id() -> str:
    """UUID4 string (36 characters): unique across connections of the same identity [J16 §4.1.4] [J16E §3.1]."""
    return str(uuid.uuid4())


def dumps(frame) -> str:
    return json.dumps(frame, ensure_ascii=False, separators=(",", ":"))


class OcppJ:
    """OCPP-J RPC over one WebSocket.

    on_call(action, payload, message_id) → ("result", payload) | ("error", code, description) | None (no answer).
    log(direction, frame_text) gets every frame sent ("out") or received ("in").
    deviation(tag, text) gets every rule broken by the other side.
    """

    def __init__(self, ws: WebSocket, on_call, log: Callable[[str, str], None],
                 deviation: Callable[[str, str], None], timeout: float = 30.0):
        self.ws, self.on_call, self.log, self.deviation, self.timeout = ws, on_call, log, deviation, timeout
        self.outstanding: str | None = None
        self.sent_ids: set[str] = set()
        self.seen_call_ids: set[str] = set()

    # -- sending
    def _send(self, frame) -> None:
        text = dumps(frame)
        self.log("out", text)
        self.ws.send_text(text)

    def call(self, action: str, payload: dict, timeout: float | None = None, message_id: str | None = None):
        """Send a CALL and wait for its CALLRESULT / CALLERROR.

        Returns ("result", payload) or ("error", code, description, details). Raises CallTimeout or ConnectionClosed.
        Only one CALL may be outstanding [J16 §4.1.1].
        """
        if self.outstanding is not None:
            raise RuntimeError(f"CALL {self.outstanding} still outstanding: one CALL at a time [J16 §4.1.1]")
        mid = message_id or new_message_id()
        if len(mid) > MAX_MESSAGE_ID:
            raise ValueError("message id longer than 36 characters [J16 §4.1.4]")
        if mid in self.sent_ids:
            raise ValueError("message id reused for a new CALL [J16 §4.1.4] [J16E §3.1]")
        self.sent_ids.add(mid)
        self.outstanding = mid
        try:
            self._send([CALL, mid, action, payload])
            deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
            while True:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise CallTimeout(f"no response to {action} ({mid}) within the timeout")
                text = self.ws.recv_text(remaining)
                if text is None:
                    continue
                reply = self._handle_text(text, waiting_for=mid)
                if reply is not None:
                    return reply
        finally:
            self.outstanding = None

    def serve(self, duration: float) -> None:
        """Process incoming frames (CALLs from the other side) for `duration` seconds."""
        self.serve_until(duration, None)

    def serve_until(self, duration: float, stop: Callable[[], bool] | None) -> None:
        """Like serve(), but return as soon as stop() is true after a handled frame."""
        deadline = time.monotonic() + duration
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return
            text = self.ws.recv_text(remaining)
            if text is not None:
                self._handle_text(text, waiting_for=None)
                if stop is not None and stop():
                    return

    # -- receiving
    def _handle_text(self, text: str, waiting_for: str | None):
        self.log("in", text)
        try:
            frame = json.loads(text)
        except ValueError:
            self.deviation("[J16 §4.1.2]", f"frame is not valid JSON: {text[:80]}")
            return None
        if not isinstance(frame, list) or not frame or not isinstance(frame[0], int) or isinstance(frame[0], bool):
            self.deviation("[J16 §4.1.3]", f"frame is not an array starting with a message type number: {text[:80]}")
            return None
        mtype = frame[0]
        if mtype not in (CALL, CALLRESULT, CALLERROR):
            self.deviation("[J16 §4.1.3]", f"message type {mtype} is not 2/3/4 for OCPP 1.6: payload ignored")
            return None
        mid = frame[1] if len(frame) > 1 else None
        if not isinstance(mid, str):
            self.deviation("[J16 §4.1.4]", f"message id must be a string: {text[:80]}")
            return None
        if len(mid) > MAX_MESSAGE_ID:
            self.deviation("[J16 §4.1.4]", f"message id longer than 36 characters: {mid!r}")
        if mtype == CALL:
            self._incoming_call(frame, mid)
            return None
        if mtype == CALLRESULT:
            if len(frame) != 3:
                self.deviation("[J16 §4.2.2]", f"CALLRESULT must have 3 elements, has {len(frame)}")
            payload = frame[2] if len(frame) > 2 else {}
            if payload is None:
                self.deviation("[J16 §4.2.2]", "CALLRESULT payload null: good practice is {}")
                payload = {}
            elif not isinstance(payload, dict):
                self.deviation("[J16 §4.2.2]", "CALLRESULT payload must be a JSON object")
                payload = {}
            if mid != waiting_for:
                self.deviation("[J16 §4.1.4]", f"CALLRESULT with id {mid!r} that matches no outstanding CALL")
                return None
            return ("result", payload)
        # CALLERROR
        if len(frame) != 5:
            self.deviation("[J16 §4.2.3]", f"CALLERROR must have 5 elements, has {len(frame)}")
        code = frame[2] if len(frame) > 2 else None
        desc = frame[3] if len(frame) > 3 else None
        details = frame[4] if len(frame) > 4 else None
        if code not in ERROR_CODES_16:
            self.deviation("[J16 §4.2.3]", f"CALLERROR code {code!r} is not in the OCPP-J 1.6 error code table")
        if not isinstance(desc, str):
            self.deviation("[J16 §4.2.3]", "CALLERROR errorDescription must be a string (\"\" when empty)")
        if not isinstance(details, dict):
            self.deviation("[J16 §4.2.3]", "CALLERROR errorDetails must be a JSON object ({} when empty)")
        if mid != waiting_for:
            self.deviation("[J16 §4.1.4]", f"CALLERROR with id {mid!r} that matches no outstanding CALL")
            return None
        return ("error", code, desc, details)

    def _incoming_call(self, frame: list, mid: str) -> None:
        if len(frame) != 4 or not isinstance(frame[2], str):
            self.deviation("[J16 §4.2.1]", "CALL must have 4 elements: type, id, action, payload")
            self._send([CALLERROR, mid, "FormationViolation", "CALL must have 4 elements", {}])
            return
        if mid in self.seen_call_ids:
            self.deviation("[J16 §4.1.4]", f"CALL id {mid!r} reused by the Central System on this connection")
        self.seen_call_ids.add(mid)
        action, payload = frame[2], frame[3]
        if payload is None:
            self.deviation("[J16 §4.2.1]", f"{action}: payload null, good practice is {{}}")
            payload = {}
        if not isinstance(payload, dict):
            self._send([CALLERROR, mid, "FormationViolation", "payload must be a JSON object", {}])
            return
        try:
            answer = self.on_call(action, payload, mid)
        except Exception as exc:  # report, never crash the connection
            self._send([CALLERROR, mid, "InternalError", f"{type(exc).__name__}: {exc}"[:200], {}])
            return
        if answer is None:
            return
        if answer[0] == "result":
            self._send([CALLRESULT, mid, answer[1]])
        else:
            self._send([CALLERROR, mid, answer[1], answer[2] if len(answer) > 2 else "", {}])


if __name__ == "__main__":  # pragma: no cover
    import sys as _sys
    for _stream in (_sys.stdin, _sys.stdout, _sys.stderr):   # Windows: konsola/rura bywa w cp125x, a narzędzia mówią UTF-8
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    print(__doc__)
