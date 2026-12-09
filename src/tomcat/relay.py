"""Zero-Tailscale remote pairing & end-to-end encrypted Relay client (Python stdlib only).

Supports two modes behind one unified pairing record:
  1. **Direct mode**: Outbound HTTPS/SSE to an existing tunnel or LAN URL (e.g. Cloudflare Tunnel)
     using ``Authorization: Bearer <secret>``.
  2. **Relay mode**: Both machines make outbound-only HTTPS requests to a blind Relay
     (such as the bundled Cloudflare Worker in ``relay/cloudflare-worker/``).  Payloads are
     sealed with Encrypt-then-MAC (SHA-256 CTR keystream + HMAC-SHA256) before leaving the host.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import time
import urllib.request
from typing import Any

from tomcat.core.store import Store

PAIRING_META_KEY = "link_pairing"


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


class RelayClient:
    """Outbound-only E2EE client for pushing/polling events across NAT without Tailscale."""

    def __init__(self, pairing: dict[str, Any], *, timeout: int = 20) -> None:
        self.room_id = str(pairing["room_id"])
        self.secret = str(pairing["secret"])
        self.relay_url = str(pairing.get("relay_url") or "").rstrip("/")
        self.direct_url = str(pairing.get("direct_url") or "").rstrip("/")
        self.timeout = timeout

    def send_via_relay(self, channel: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not self.relay_url:
            raise RuntimeError("relay_url is not configured")
        env = seal_envelope({"channel": channel, "payload": payload, "ts": time.time()}, self.secret)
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
    """Background outbound-only E2EE poller bridging Brain <-> Companion via the blind Relay."""

    def __init__(
        self,
        pairing: dict[str, Any],
        *,
        on_event: Any = None,
        on_pet: Any = None,
        poll_interval: float = 0.5,
        logger: Any = None,
    ) -> None:
        self.pairing = pairing
        self.role = str(pairing.get("role") or "brain")
        self.client = RelayClient(pairing, timeout=15)
        self.on_event = on_event
        self.on_pet = on_pet
        self.poll_interval = max(0.5, poll_interval)
        self.logger = logger
        self._stop = False
        self._stop_event = self._make_stop_event()
        self._cursor = 0

    @staticmethod
    def _make_stop_event() -> Any:
        import threading

        return threading.Event()

    def stop(self) -> None:
        self._stop = True
        self._stop_event.set()

    def run_forever(self) -> None:
        channel = "events" if self.role == "brain" else "pet"
        while not self._stop and not self._stop_event.is_set():
            try:
                self._cursor, items = self.client.poll_via_relay(channel, since=self._cursor)
                for item in items:
                    if self._stop or self._stop_event.is_set():
                        break
                    payload = item.get("payload")
                    if not isinstance(payload, dict):
                        continue
                    if channel == "events" and callable(self.on_event):
                        self.on_event(payload)
                    elif channel == "pet" and callable(self.on_pet):
                        self.on_pet(payload)
            except Exception as exc:
                if self.logger:
                    self.logger.debug("relay_poll_error role=%s err=%s", self.role, exc)
            self._stop_event.wait(self.poll_interval)


class RelayRPCTunnel:
    """Stateless transparent HTTP-over-E2EE-Relay tunnel for paired clients."""

    def __init__(self) -> None:
        import threading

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
        import threading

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
