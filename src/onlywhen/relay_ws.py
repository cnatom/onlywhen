"""Zero-dependency RFC 6455 WebSocket client built on Python stdlib (socket + ssl)."""

from __future__ import annotations

import base64
import hashlib
import os
import select
import socket
import ssl
import struct
import threading
import time
import urllib.request
from urllib.parse import urlparse

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"

OP_CONT = 0x0
OP_TEXT = 0x1
OP_BIN = 0x2
OP_CLOSE = 0x8
OP_PING = 0x9
OP_PONG = 0xA


class WebSocketError(RuntimeError):
    """Base error for RFC 6455 WebSocket client."""


class WebSocketHandshakeError(WebSocketError):
    """Raised when the HTTP 101 Switching Protocols handshake fails."""

    def __init__(self, status_code: int, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code


class WebSocketClosedError(WebSocketError):
    """Raised when the peer closes the WebSocket connection."""


def _resolve_http_proxy(host: str, use_tls: bool) -> tuple[str, int] | None:
    if host in ("127.0.0.1", "localhost", "::1") or urllib.request.proxy_bypass(host):
        return None
    proxies = urllib.request.getproxies()
    raw = proxies.get("https" if use_tls else "http") or proxies.get("http") or ""
    if not raw:
        return None
    if "://" not in raw:
        raw = f"http://{raw}"
    p = urlparse(raw)
    if p.scheme.lower() not in ("http", "https") or not p.hostname:
        return None
    return p.hostname, int(p.port or (443 if p.scheme.lower() == "https" else 80))


def _open_tcp_or_proxy(host: str, port: int, *, use_tls: bool, timeout: float) -> socket.socket:
    proxy = _resolve_http_proxy(host, use_tls)
    if proxy is None:
        return socket.create_connection((host, port), timeout=timeout)
    proxy_host, proxy_port = proxy
    sock = socket.create_connection((proxy_host, proxy_port), timeout=timeout)
    try:
        connect_req = f"CONNECT {host}:{port} HTTP/1.1\r\nHost: {host}:{port}\r\n\r\n".encode("ascii")
        sock.sendall(connect_req)
        buf = bytearray()
        while b"\r\n\r\n" not in buf:
            chunk = sock.recv(4096)
            if not chunk:
                raise WebSocketError("HTTP proxy closed connection during CONNECT")
            buf.extend(chunk)
            if len(buf) > 16384:
                raise WebSocketError("HTTP proxy CONNECT response too large")
        status_line = bytes(buf[: buf.index(b"\r\n")]).decode("iso-8859-1", errors="replace")
        parts = status_line.split(" ", 2)
        if len(parts) < 2 or not parts[1].startswith("2"):
            raise WebSocketError(f"HTTP proxy CONNECT failed: {status_line}")
        return sock
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        raise


def _mask_bytes(payload: bytes, mask_key: bytes) -> bytes:
    if not payload:
        return b""
    n = len(payload)
    # Fast chunked XOR using 4-byte repeating key
    repeated = (mask_key * ((n // 4) + 1))[:n]
    return bytes(a ^ b for a, b in zip(payload, repeated, strict=True))


def _create_tls_context() -> ssl.SSLContext:
    """Create a TLS context that trusts both the OS CA store and certifi's Mozilla bundle.

    On fresh Day-0 Windows installations, Windows has not yet lazily downloaded
    intermediate/root CAs like Let's Encrypt ISRG Root X1 into its system store,
    so Python's default OpenSSL context alone fails TLS verification.
    """
    ctx = ssl.create_default_context()
    try:
        import certifi

        cafile = certifi.where()
        if cafile and os.path.isfile(cafile):
            ctx.load_verify_locations(cafile=cafile)
    except Exception:
        pass
    return ctx


class WSClient:
    """Thread-safe RFC 6455 WebSocket client supporting ws:// and wss://."""

    def __init__(self, sock: socket.socket, *, initial_buf: bytes = b"") -> None:
        self._sock = sock
        self._buf = bytearray(initial_buf)
        self._io_lock = threading.Lock()
        self._closed = False

    @classmethod
    def connect(
        cls,
        url: str,
        *,
        headers: dict[str, str] | None = None,
        timeout: float = 10.0,
    ) -> WSClient:
        parsed = urlparse(url)
        scheme = parsed.scheme.lower()
        if scheme not in ("ws", "wss", "http", "https"):
            raise WebSocketError(f"Unsupported WebSocket URL scheme: {scheme!r}")
        use_tls = scheme in ("wss", "https")
        host = parsed.hostname
        if not host:
            raise WebSocketError(f"Missing host in WebSocket URL: {url!r}")
        port = parsed.port or (443 if use_tls else 80)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        raw_sock = _open_tcp_or_proxy(host, port, use_tls=use_tls, timeout=timeout)
        raw_sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        if use_tls:
            ssl_ctx = _create_tls_context()
            sock: socket.socket = ssl_ctx.wrap_socket(raw_sock, server_hostname=host)
        else:
            sock = raw_sock

        try:
            key = base64.b64encode(os.urandom(16)).decode("ascii")
            host_header = host if (use_tls and port == 443) or (not use_tls and port == 80) else f"{host}:{port}"
            req_lines = [
                f"GET {path} HTTP/1.1",
                f"Host: {host_header}",
                "Upgrade: websocket",
                "Connection: Upgrade",
                f"Sec-WebSocket-Key: {key}",
                "Sec-WebSocket-Version: 13",
                "User-Agent: OnlyWhen/0.3",
            ]
            for k, v in (headers or {}).items():
                req_lines.append(f"{k}: {v}")
            req_lines.append("")
            req_lines.append("")
            sock.sendall("\r\n".join(req_lines).encode("ascii"))

            buf = bytearray()
            while b"\r\n\r\n" not in buf:
                chunk = sock.recv(4096)
                if not chunk:
                    raise WebSocketHandshakeError(0, "Connection closed during WebSocket handshake")
                buf.extend(chunk)
                if len(buf) > 65536:
                    raise WebSocketHandshakeError(0, "WebSocket handshake response headers too large")

            sep = buf.index(b"\r\n\r\n")
            head_raw = bytes(buf[:sep]).decode("iso-8859-1", errors="replace")
            remainder = bytes(buf[sep + 4 :])
            lines = head_raw.split("\r\n")
            status_line = lines[0] if lines else ""
            parts = status_line.split(" ", 2)
            status_code = int(parts[1]) if len(parts) >= 2 and parts[1].isdigit() else 0
            if status_code != 101:
                raise WebSocketHandshakeError(status_code, f"WebSocket handshake failed: {status_line}")

            resp_headers: dict[str, str] = {}
            for line in lines[1:]:
                if ":" in line:
                    hk, hv = line.split(":", 1)
                    resp_headers[hk.strip().lower()] = hv.strip()

            expected_accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
            actual_accept = resp_headers.get("sec-websocket-accept", "")
            if actual_accept != expected_accept:
                raise WebSocketHandshakeError(101, "Invalid Sec-WebSocket-Accept header")

            return cls(sock, initial_buf=remainder)
        except Exception:
            try:
                sock.close()
            except Exception:
                pass
            raise

    @property
    def closed(self) -> bool:
        return self._closed

    def _send_frame(self, opcode: int, payload: bytes) -> None:
        if self._closed:
            raise WebSocketClosedError("WebSocket is closed")
        mask_key = os.urandom(4)
        masked = _mask_bytes(payload, mask_key)
        length = len(payload)
        header = bytearray()
        header.append(0x80 | (opcode & 0x0F))
        if length < 126:
            header.append(0x80 | length)
        elif length < 65536:
            header.append(0x80 | 126)
            header.extend(struct.pack("!H", length))
        else:
            header.append(0x80 | 127)
            header.extend(struct.pack("!Q", length))
        header.extend(mask_key)
        frame = bytes(header) + masked
        with self._io_lock:
            if self._closed:
                raise WebSocketClosedError("WebSocket is closed")
            self._sock.settimeout(10.0)
            self._sock.sendall(frame)

    def send_text(self, text: str) -> None:
        self._send_frame(OP_TEXT, text.encode("utf-8"))

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            with self._io_lock:
                try:
                    mask_key = os.urandom(4)
                    self._sock.settimeout(1.0)
                    self._sock.sendall(bytes([0x80 | OP_CLOSE, 0x80]) + mask_key)
                except Exception:
                    pass
                try:
                    self._sock.shutdown(socket.SHUT_RDWR)
                except Exception:
                    pass
                self._sock.close()
        except Exception:
            pass

    def _read_exact(self, n: int, timeout: float | None) -> bytes:
        deadline = (time.monotonic() + timeout) if timeout is not None else None
        while len(self._buf) < n:
            if self._closed:
                raise WebSocketClosedError("WebSocket is closed")
            has_ssl_pending = isinstance(self._sock, ssl.SSLSocket) and self._sock.pending() > 0
            if not has_ssl_pending:
                wait_s = 0.05
                if deadline is not None:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        raise TimeoutError("WebSocket recv timed out")
                    wait_s = min(wait_s, rem)
                try:
                    readable, _, _ = select.select([self._sock], [], [], wait_s)
                except (OSError, ValueError) as exc:
                    self._closed = True
                    raise WebSocketClosedError("WebSocket socket closed") from exc
                if not readable:
                    continue
            with self._io_lock:
                if self._closed:
                    raise WebSocketClosedError("WebSocket is closed")
                self._sock.settimeout(2.0)
                try:
                    chunk = self._sock.recv(max(4096, n - len(self._buf)))
                except ssl.SSLWantReadError:
                    continue
                except TimeoutError:
                    continue
            if not chunk:
                self._closed = True
                raise WebSocketClosedError("Peer closed WebSocket connection")
            self._buf.extend(chunk)
        out = bytes(self._buf[:n])
        del self._buf[:n]
        return out

    def _read_frame(self, timeout: float | None) -> tuple[bool, int, bytes]:
        b1, b2 = self._read_exact(2, timeout)
        fin = bool(b1 & 0x80)
        opcode = b1 & 0x0F
        masked = bool(b2 & 0x80)
        length = b2 & 0x7F
        if length == 126:
            (length,) = struct.unpack("!H", self._read_exact(2, timeout))
        elif length == 127:
            (length,) = struct.unpack("!Q", self._read_exact(8, timeout))
        mask_key = self._read_exact(4, timeout) if masked else b""
        payload = self._read_exact(length, timeout) if length else b""
        if masked:
            payload = _mask_bytes(payload, mask_key)
        return fin, opcode, payload

    def recv_text(self, *, timeout: float | None = 30.0) -> str | None:
        """Receive next complete text message. Returns None on timeout; raises WebSocketClosedError on close."""
        fragments: list[bytes] = []
        frag_opcode: int | None = None
        while True:
            try:
                fin, opcode, payload = self._read_frame(timeout)
            except TimeoutError:
                if not fragments:
                    return None
                continue

            if opcode == OP_PING:
                try:
                    self._send_frame(OP_PONG, payload[:125])
                except Exception:
                    pass
                continue
            if opcode == OP_PONG:
                continue
            if opcode == OP_CLOSE:
                self.close()
                raise WebSocketClosedError("Received WebSocket CLOSE frame")

            if opcode in (OP_TEXT, OP_BIN):
                if fin:
                    return payload.decode("utf-8", errors="replace")
                frag_opcode = opcode
                fragments = [payload]
                continue
            if opcode == OP_CONT and frag_opcode is not None:
                fragments.append(payload)
                if fin:
                    data = b"".join(fragments)
                    return data.decode("utf-8", errors="replace")
                continue
