"""Zero-Tailscale remote pairing & end-to-end encrypted Relay client (Python stdlib only).

Supports two modes behind one unified pairing record:
  1. **Direct mode**: Outbound HTTPS/SSE to an existing tunnel or LAN URL (e.g. Cloudflare Tunnel)
     using ``Authorization: Bearer <secret>``.
  2. **Relay mode**: Both machines maintain a single persistent full-duplex WebSocket
     (``/room/<id>/ws?role=brain|companion``) to a blind Cloudflare Durable Object Relay,
     with automatic fallback to HTTP polling when connected to an older relay.
     Payloads are sealed with Encrypt-then-MAC (SHA-256 CTR keystream + HMAC-SHA256)
     before leaving the host.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import urllib.request
from typing import Any

from tomcat.core.store import Store
from tomcat.relay_ws import WebSocketClosedError, WebSocketError, WebSocketHandshakeError, WSClient

PAIRING_META_KEY = "link_pairing"
DEFAULT_RELAY_URL = os.environ.get("ONLYWHEN_DEFAULT_RELAY_URL", "https://onlywhen-relay.atengmu.top").strip().rstrip("/")


def _derive_keys(secret: str, nonce: bytes) -> tuple[bytes, bytes]:
    enc_key = hashlib.sha256(b"onlywhen-enc:" + secret.encode("utf-8") + nonce).digest()
    mac_key = hashlib.sha256(b"onlywhen-mac:" + secret.encode("utf-8") + nonce).digest()
    return enc_key, mac_key


def _keystream(enc_key: bytes, nonce: bytes, length: int) -> bytes:
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hashlib.sha256(enc_key + nonce + counter.to_bytes(4, "big")).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def seal_envelope(payload: dict[str, Any], secret: str) -> dict[str, str]:
    """Encrypt and authenticate a JSON payload using only Python stdlib primitives."""
    plaintext = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    nonce = os.urandom(16)
    enc_key, mac_key = _derive_keys(secret, nonce)
    ks = _keystream(enc_key, nonce, len(plaintext))
    ct = bytes(a ^ b for a, b in zip(plaintext, ks, strict=True))
    mac = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    return {
        "v": "1",
        "n": base64.urlsafe_b64encode(nonce).decode("ascii"),
        "c": base64.urlsafe_b64encode(ct).decode("ascii"),
        "m": base64.urlsafe_b64encode(mac).decode("ascii"),
    }


def open_envelope(envelope: dict[str, Any], secret: str) -> dict[str, Any]:
    """Verify MAC and decrypt an envelope sealed by ``seal_envelope``."""
    nonce = base64.urlsafe_b64decode(str(envelope["n"]))
    ct = base64.urlsafe_b64decode(str(envelope["c"]))
    mac = base64.urlsafe_b64decode(str(envelope["m"]))
    enc_key, mac_key = _derive_keys(secret, nonce)
    expected = hmac.new(mac_key, nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(mac, expected):
        raise ValueError("Envelope authentication failed (wrong secret or tampered payload)")
    ks = _keystream(enc_key, nonce, len(ct))
    pt = bytes(a ^ b for a, b in zip(ct, ks, strict=True))
    parsed = json.loads(pt.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Decrypted payload must be a JSON object")
    return parsed


def init_pairing(
    store: Store,
    *,
    relay_url: str = "",
    direct_url: str = "",
    role: str = "brain",
) -> dict[str, Any]:
    """Generate and persist a new pairing record on this machine."""
    room_id = secrets.token_hex(8)
    secret = secrets.token_urlsafe(32)
    code = f"{secrets.randbelow(1_000_000):06d}"
    record = {
        "room_id": room_id,
        "secret": secret,
        "code": code,
        "role": role,
        "relay_url": relay_url.rstrip("/"),
        "direct_url": direct_url.rstrip("/"),
        "created_at": time.time(),
    }
    store.put(PAIRING_META_KEY, record)
    return record


def join_pairing(
    store: Store,
    *,
    room_id: str,
    secret: str,
    relay_url: str = "",
    direct_url: str = "",
    role: str = "companion",
) -> dict[str, Any]:
    """Persist pairing credentials on the companion machine (e.g. Mac running OnlyWhen Pet)."""
    record = {
        "room_id": room_id.strip(),
        "secret": secret.strip(),
        "role": role,
        "relay_url": relay_url.rstrip("/"),
        "direct_url": direct_url.rstrip("/"),
        "joined_at": time.time(),
    }
    store.put(PAIRING_META_KEY, record)
    return record


def get_pairing(store: Store) -> dict[str, Any] | None:
    raw = store.get(PAIRING_META_KEY)
    return dict(raw) if isinstance(raw, dict) and raw.get("secret") else None


# ---------------------------------------------------------------------------
# Active persistent WebSocket transport registry (zero-handshake reuse)
# ---------------------------------------------------------------------------

_ACTIVE_BRIDGES_LOCK = threading.Lock()
_ACTIVE_BRIDGES: dict[tuple[str, str, str], RelayBridge] = {}


def _bridge_key(relay_url: str, room_id: str, role: str) -> tuple[str, str, str]:
    return (relay_url.rstrip("/"), room_id.strip(), (role or "brain").strip())


def _register_active_bridge(bridge: RelayBridge) -> None:
    key = _bridge_key(bridge.client.relay_url, bridge.client.room_id, bridge.role)
    with _ACTIVE_BRIDGES_LOCK:
        _ACTIVE_BRIDGES[key] = bridge


def _unregister_active_bridge(bridge: RelayBridge) -> None:
    key = _bridge_key(bridge.client.relay_url, bridge.client.room_id, bridge.role)
    with _ACTIVE_BRIDGES_LOCK:
        if _ACTIVE_BRIDGES.get(key) is bridge:
            _ACTIVE_BRIDGES.pop(key, None)


def get_active_bridge(relay_url: str, room_id: str, role: str = "") -> RelayBridge | None:
    r_url = relay_url.rstrip("/")
    r_id = room_id.strip()
    with _ACTIVE_BRIDGES_LOCK:
        if role:
            return _ACTIVE_BRIDGES.get(_bridge_key(r_url, r_id, role))
        for (u, rid, _role), br in _ACTIVE_BRIDGES.items():
            if u == r_url and rid == r_id:
                return br
        return None


def get_relay_transport_status(pairing: dict[str, Any] | None) -> dict[str, Any]:
    """Return live transport mode and remote peer presence for a pairing record."""
    if not isinstance(pairing, dict):
        return {"connected": False, "transport": "none", "peer_online": None}
    relay_url = str(pairing.get("relay_url") or "").rstrip("/")
    room_id = str(pairing.get("room_id") or "").strip()
    role = str(pairing.get("role") or "").strip()
    if not relay_url or not room_id:
        return {"connected": False, "transport": "none", "peer_online": None}
    bridge = get_active_bridge(relay_url, room_id, role)
    if bridge is None:
        return {"connected": False, "transport": "disconnected", "peer_online": None}
    return bridge.transport_status()


def _http_to_ws_url(relay_url: str, room_id: str, role: str) -> str:
    base = relay_url.rstrip("/")
    if base.startswith("https://"):
        ws_base = "wss://" + base[len("https://") :]
    elif base.startswith("http://"):
        ws_base = "ws://" + base[len("http://") :]
    else:
        ws_base = base
    return f"{ws_base}/room/{room_id}/ws?role={role}"


class RelayClient:
    """Outbound-only E2EE client reusing the active persistent WebSocket when available."""

    def __init__(self, pairing: dict[str, Any], *, timeout: int = 20) -> None:
        self.room_id = str(pairing["room_id"])
        self.secret = str(pairing["secret"])
        self.role = str(pairing.get("role") or "").strip()
        self.relay_url = str(pairing.get("relay_url") or "").rstrip("/")
        self.direct_url = str(pairing.get("direct_url") or "").rstrip("/")
        self.timeout = timeout

    def send_via_relay(self, channel: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.relay_url:
            raise RuntimeError("relay_url is not configured")
        env = seal_envelope({"channel": channel, "payload": payload, "ts": time.time()}, self.secret)

        # Fast path: reuse the already-open persistent WebSocket (0 extra TLS handshakes, instant push).
        bridge = get_active_bridge(self.relay_url, self.room_id, self.role)
        if bridge is not None and bridge.try_send_ws(channel, env):
            return {"ok": True, "transport": "ws"}

        # Fallback path: HTTP POST /send
        url = f"{self.relay_url}/room/{self.room_id}/send"
        req = urllib.request.Request(
            url,
            data=json.dumps({"channel": channel, "envelope": env}).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "OnlyWhen/0.3"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))

    def poll_via_relay(self, channel: str, *, since: int = 0) -> tuple[int, list[dict[str, Any]]]:
        if not self.relay_url:
            raise RuntimeError("relay_url is not configured")
        url = f"{self.relay_url}/room/{self.room_id}/poll?channel={channel}&since={since}"
        req = urllib.request.Request(url, headers={"User-Agent": "OnlyWhen/0.3"}, method="GET")
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        cursor = int(data.get("cursor") or since)
        decoded: list[dict[str, Any]] = []
        for item in data.get("items") or []:
            env = item.get("envelope")
            if isinstance(env, dict):
                decoded.append(open_envelope(env, self.secret))
        return cursor, decoded

    def send_direct_event(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.direct_url:
            raise RuntimeError("direct_url is not configured")
        url = f"{self.direct_url}/api/events/ingest"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "User-Agent": "OnlyWhen/0.3",
                "Authorization": f"Bearer {self.secret}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))


class RelayBridge:
    """Persistent full-duplex WebSocket bridge (with HTTP polling fallback) between Brain <-> Companion."""

    def __init__(
        self,
        pairing: dict[str, Any],
        *,
        on_event: Any = None,
        on_pet: Any = None,
        on_peer_state: Any = None,
        poll_interval: float = 0.5,
        logger: Any = None,
    ) -> None:
        self.pairing = pairing
        self.role = str(pairing.get("role") or "brain")
        self.client = RelayClient(pairing, timeout=15)
        self.on_event = on_event
        self.on_pet = on_pet
        self.on_peer_state = on_peer_state
        self.poll_interval = max(0.5, poll_interval)
        self.logger = logger
        self._stop = False
        self._stop_event = threading.Event()
        self._cursor = 0
        self._ws_lock = threading.Lock()
        self._ws: WSClient | None = None
        self._transport = "connecting"
        self._peers: dict[str, int] = {}
        self._last_peer_update = 0.0

    def transport_status(self) -> dict[str, Any]:
        other_role = "companion" if self.role == "brain" else "brain"
        with self._ws_lock:
            ws_up = self._ws is not None and not self._ws.closed
            transport = "ws" if ws_up else self._transport
            peers = dict(self._peers)
            has_presence = self._last_peer_update > 0
        peer_online = (peers.get(other_role, 0) > 0) if (ws_up and has_presence) else None
        return {
            "connected": ws_up or transport == "http_poll",
            "transport": transport,
            "peer_online": peer_online,
            "peers": peers,
        }

    def try_send_ws(self, channel: str, envelope: dict[str, str]) -> bool:
        with self._ws_lock:
            ws = self._ws
        if ws is None or ws.closed:
            return False
        try:
            ws.send_text(json.dumps({"channel": channel, "envelope": envelope}, separators=(",", ":")))
            return True
        except Exception:
            self._drop_ws(ws)
            return False

    def _drop_ws(self, ws: WSClient | None) -> None:
        with self._ws_lock:
            if ws is not None and self._ws is ws:
                self._ws = None
                self._transport = "reconnecting"
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass

    def stop(self) -> None:
        self._stop = True
        self._stop_event.set()
        with self._ws_lock:
            ws = self._ws
            self._ws = None
            self._transport = "stopped"
        if ws is not None:
            try:
                ws.close()
            except Exception:
                pass
        _unregister_active_bridge(self)

    def _dispatch_decrypted(self, expected_channel: str, item: dict[str, Any]) -> None:
        payload = item.get("payload")
        if not isinstance(payload, dict):
            return
        if expected_channel == "events" and callable(self.on_event):
            self.on_event(payload)
        elif expected_channel == "pet" and callable(self.on_pet):
            self.on_pet(payload)

    def _handle_peers(self, peers: Any) -> None:
        if not isinstance(peers, dict):
            return
        clean = {
            "brain": int(peers.get("brain") or 0),
            "companion": int(peers.get("companion") or 0),
        }
        with self._ws_lock:
            changed = clean != self._peers or self._last_peer_update == 0.0
            self._peers = clean
            self._last_peer_update = time.time()
        if changed and callable(self.on_peer_state):
            try:
                self.on_peer_state(clean)
            except Exception:
                pass

    def _run_ws_session(self, expected_channel: str) -> None:
        ws_url = _http_to_ws_url(self.client.relay_url, self.client.room_id, self.role)
        ws = WSClient.connect(ws_url, timeout=10.0)
        with self._ws_lock:
            self._ws = ws
            self._transport = "ws"
        if self.logger:
            self.logger.info("relay_ws_connected role=%s room=%s", self.role, self.client.room_id[:6])

        last_ping = time.monotonic()
        try:
            while not self._stop and not self._stop_event.is_set():
                now_mono = time.monotonic()
                if now_mono - last_ping >= 25.0:
                    ws.send_text('{"type":"ping"}')
                    last_ping = now_mono
                raw = ws.recv_text(timeout=5.0)
                if raw is None:
                    continue
                try:
                    frame = json.loads(raw)
                except Exception:
                    continue
                if not isinstance(frame, dict):
                    continue
                ftype = frame.get("type")
                if ftype in ("welcome", "peer_state", "pong"):
                    self._handle_peers(frame.get("peers"))
                    continue
                if ftype == "envelope":
                    if frame.get("channel") != expected_channel:
                        continue
                    env = frame.get("envelope")
                    if isinstance(env, dict):
                        try:
                            opened = open_envelope(env, self.client.secret)
                        except Exception as exc:
                            if self.logger:
                                self.logger.debug("relay_ws_decrypt_error role=%s err=%s", self.role, exc)
                            continue
                        self._dispatch_decrypted(expected_channel, opened)
        finally:
            self._drop_ws(ws)

    def _run_http_poll_window(self, expected_channel: str, duration_sec: float = 15.0) -> None:
        """Fallback short-polling window used only when the relay does not support WebSocket."""
        with self._ws_lock:
            self._transport = "http_poll"
        deadline = time.monotonic() + duration_sec
        while not self._stop and not self._stop_event.is_set() and time.monotonic() < deadline:
            try:
                self._cursor, items = self.client.poll_via_relay(expected_channel, since=self._cursor)
                for item in items:
                    if self._stop or self._stop_event.is_set():
                        break
                    self._dispatch_decrypted(expected_channel, item)
            except Exception as exc:
                if self.logger:
                    self.logger.debug("relay_poll_error role=%s err=%s", self.role, exc)
            self._stop_event.wait(self.poll_interval)

    def run_forever(self) -> None:
        expected_channel = "events" if self.role == "brain" else "pet"
        _register_active_bridge(self)
        backoff = 0.5
        try:
            while not self._stop and not self._stop_event.is_set():
                try:
                    self._run_ws_session(expected_channel)
                    backoff = 0.5
                except WebSocketHandshakeError as exc:
                    if self.logger:
                        self.logger.debug(
                            "relay_ws_unsupported_fallback role=%s status=%s err=%s",
                            self.role,
                            exc.status_code,
                            exc,
                        )
                    # Older Worker without /ws support: fall back to HTTP polling briefly, then re-probe WS.
                    self._run_http_poll_window(expected_channel, duration_sec=15.0)
                    backoff = 1.0
                except (WebSocketClosedError, WebSocketError, OSError) as exc:
                    if self.logger:
                        self.logger.debug("relay_ws_disconnected role=%s err=%s", self.role, exc)
                    self._stop_event.wait(backoff)
                    backoff = min(backoff * 2.0, 5.0)
                except Exception as exc:
                    if self.logger:
                        self.logger.debug("relay_bridge_error role=%s err=%s", self.role, exc)
                    self._stop_event.wait(backoff)
                    backoff = min(backoff * 2.0, 5.0)
        finally:
            _unregister_active_bridge(self)


class RelayRPCTunnel:
    """Stateless transparent HTTP-over-E2EE-Relay tunnel for paired clients."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._pending: dict[str, tuple[threading.Event, dict[str, Any]]] = {}

    def call(
        self,
        client: RelayClient,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 12.0,
    ) -> dict[str, Any] | None:
        req_id = f"rpc_{secrets.token_hex(6)}"
        ev = threading.Event()
        box: dict[str, Any] = {}
        with self._lock:
            self._pending[req_id] = (ev, box)
        try:
            client.send_via_relay(
                "events",
                {
                    "_rpc": "req",
                    "req_id": req_id,
                    "method": method.upper(),
                    "path": path,
                    "body": body or {},
                },
            )
            if ev.wait(timeout=timeout):
                return box.get("resp")
            return None
        finally:
            with self._lock:
                self._pending.pop(req_id, None)

    def resolve(self, req_id: str, resp: dict[str, Any]) -> None:
        with self._lock:
            item = self._pending.get(req_id)
        if item:
            ev, box = item
            box["resp"] = resp
            ev.set()


_RPC_TUNNEL = RelayRPCTunnel()


def get_rpc_tunnel() -> RelayRPCTunnel:
    return _RPC_TUNNEL


def clear_pairing(store: Store) -> None:
    store.put(PAIRING_META_KEY, None)
    store.put("remote_overview", None)


def detect_lan_url(port: int = 18790) -> str:
    import socket

    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.connect(("8.8.8.8", 80))
        ip = sock.getsockname()[0]
        sock.close()
        if ip and not ip.startswith("127."):
            return f"http://{ip}:{port}"
    except Exception:
        pass
    return f"http://127.0.0.1:{port}"
