"""Tests for RFC 6455 stdlib WebSocket client, full-duplex WS RelayBridge, concurrent RPC, and remote AI streaming."""

from __future__ import annotations

import base64
import hashlib
import json
import socket
import struct
import threading
import time
from typing import Any

from onlywhen.core.store import Store
from onlywhen.relay import RelayBridge, RelayClient, RelayRPCTunnel, get_relay_transport_status
from onlywhen.relay_ws import WSClient

_WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"


def _ws_send_server_text(conn: socket.socket, text: str) -> None:
    payload = text.encode("utf-8")
    n = len(payload)
    header = bytearray([0x81])
    if n < 126:
        header.append(n)
    elif n < 65536:
        header.append(126)
        header.extend(struct.pack("!H", n))
    else:
        header.append(127)
        header.extend(struct.pack("!Q", n))
    conn.sendall(bytes(header) + payload)


def _ws_recv_client_frame(conn: socket.socket) -> tuple[int, bytes] | None:
    def _exact(k: int) -> bytes | None:
        buf = bytearray()
        while len(buf) < k:
            chunk = conn.recv(k - len(buf))
            if not chunk:
                return None
            buf.extend(chunk)
        return bytes(buf)

    h = _exact(2)
    if h is None:
        return None
    opcode = h[0] & 0x0F
    masked = bool(h[1] & 0x80)
    length = h[1] & 0x7F
    if length == 126:
        raw_len = _exact(2)
        if raw_len is None:
            return None
        (length,) = struct.unpack("!H", raw_len)
    elif length == 127:
        raw_len = _exact(8)
        if raw_len is None:
            return None
        (length,) = struct.unpack("!Q", raw_len)
    mask_key = _exact(4) if masked else b""
    if masked and mask_key is None:
        return None
    payload = _exact(length) if length else b""
    if payload is None:
        return None
    if masked and mask_key:
        payload = bytes(b ^ mask_key[i % 4] for i, b in enumerate(payload))
    return opcode, payload


class _MockWSRelayServer:
    """Minimal RFC 6455 Durable-Object-like relay server for deterministic local tests."""

    def __init__(self) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(16)
        self.port = self._sock.getsockname()[1]
        self.base_url = f"http://127.0.0.1:{self.port}"
        self._stop = False
        self._lock = threading.Lock()
        self._clients: dict[socket.socket, tuple[str, threading.Lock]] = {}
        self._thread = threading.Thread(target=self._accept_loop, daemon=True)
        self._thread.start()

    def _peer_counts(self) -> dict[str, int]:
        brain = sum(1 for role, _ in self._clients.values() if role == "brain")
        companion = sum(1 for role, _ in self._clients.values() if role == "companion")
        return {"brain": brain, "companion": companion}

    def _broadcast_peers(self) -> None:
        with self._lock:
            peers = self._peer_counts()
            targets = list(self._clients.items())
        frame = json.dumps({"type": "peer_state", "peers": peers})
        for conn, (_role, wlock) in targets:
            try:
                with wlock:
                    _ws_send_server_text(conn, frame)
            except Exception:
                pass

    def _accept_loop(self) -> None:
        self._sock.settimeout(0.2)
        while not self._stop:
            try:
                conn, _ = self._sock.accept()
            except TimeoutError:
                continue
            except OSError:
                break
            threading.Thread(target=self._handle_conn, args=(conn,), daemon=True).start()

    def _handle_conn(self, conn: socket.socket) -> None:
        wlock = threading.Lock()
        try:
            conn.settimeout(5.0)
            req = b""
            while b"\r\n\r\n" not in req:
                chunk = conn.recv(4096)
                if not chunk:
                    return
                req += chunk
            lines = req.decode("iso-8859-1").split("\r\n")
            path = lines[0].split(" ")[1]
            role = "brain" if "role=brain" in path else "companion"
            key = ""
            for line in lines[1:]:
                if line.lower().startswith("sec-websocket-key:"):
                    key = line.split(":", 1)[1].strip()
            accept = base64.b64encode(hashlib.sha1((key + _WS_GUID).encode("ascii")).digest()).decode("ascii")
            resp = (
                "HTTP/1.1 101 Switching Protocols\r\n"
                "Upgrade: websocket\r\n"
                "Connection: Upgrade\r\n"
                f"Sec-WebSocket-Accept: {accept}\r\n\r\n"
            )
            conn.sendall(resp.encode("ascii"))
            with self._lock:
                self._clients[conn] = (role, wlock)
                peers = self._peer_counts()
            with wlock:
                _ws_send_server_text(conn, json.dumps({"type": "welcome", "role": role, "peers": peers}))
            self._broadcast_peers()

            conn.settimeout(None)
            while not self._stop:
                frame = _ws_recv_client_frame(conn)
                if frame is None:
                    break
                opcode, payload = frame
                if opcode == 0x8:
                    break
                if opcode != 0x1:
                    continue
                msg = json.loads(payload.decode("utf-8"))
                if msg.get("type") == "ping":
                    with self._lock:
                        peers = self._peer_counts()
                    with wlock:
                        _ws_send_server_text(conn, json.dumps({"type": "pong", "peers": peers}))
                    continue
                if msg.get("envelope"):
                    ch = str(msg.get("channel") or "")
                    target_role = "brain" if ch == "events" else "companion"
                    out = json.dumps({"type": "envelope", "channel": ch, "envelope": msg["envelope"]})
                    with self._lock:
                        targets = [
                            (c, wl)
                            for c, (r, wl) in self._clients.items()
                            if c is not conn and r == target_role
                        ]
                    for tc, twl in targets:
                        try:
                            with twl:
                                _ws_send_server_text(tc, out)
                        except Exception:
                            pass
        except Exception:
            pass
        finally:
            with self._lock:
                self._clients.pop(conn, None)
            try:
                conn.close()
            except Exception:
                pass
            self._broadcast_peers()

    def close(self) -> None:
        self._stop = True
        with self._lock:
            conns = list(self._clients.keys())
            self._clients.clear()
        for c in conns:
            try:
                c.close()
            except Exception:
                pass
        try:
            self._sock.close()
        except Exception:
            pass


def test_ws_client_roundtrip_and_ping_pong() -> None:
    srv = _MockWSRelayServer()
    try:
        ws = WSClient.connect(f"ws://127.0.0.1:{srv.port}/room/testroom1234/ws?role=companion", timeout=5.0)
        try:
            first = json.loads(ws.recv_text(timeout=3.0) or "{}")
            assert first.get("type") == "welcome"
            assert first.get("role") == "companion"
            ws.send_text('{"type":"ping"}')
            pong_seen = False
            for _ in range(4):
                raw = ws.recv_text(timeout=3.0)
                if raw and json.loads(raw).get("type") == "pong":
                    pong_seen = True
                    break
            assert pong_seen
        finally:
            ws.close()
    finally:
        srv.close()


def test_ws_relay_bridge_concurrent_rpc_and_streaming() -> None:
    srv = _MockWSRelayServer()
    room_id = "roomws0011223344"
    secret = "super-secret-e2ee-key-123456"
    brain_pairing = {"room_id": room_id, "secret": secret, "relay_url": srv.base_url, "role": "brain"}
    comp_pairing = {"room_id": room_id, "secret": secret, "relay_url": srv.base_url, "role": "companion"}

    tunnel = RelayRPCTunnel()
    received_deltas: list[str] = []
    received_bubbles: list[str] = []
    delta_done = threading.Event()
    bubble_done = threading.Event()
    peer_online_ev = threading.Event()

    def _brain_on_event(payload: dict[str, Any]) -> None:
        if payload.get("_rpc") == "req":
            req_id = payload["req_id"]
            path = payload["path"]

            def _worker() -> None:
                if path == "/api/slow":
                    time.sleep(0.35)
                elif path == "/api/pet/reply":
                    RelayClient(brain_pairing).send_via_relay("pet", {"type": "chat_delta", "text": "正在思考..."})
                    RelayClient(brain_pairing).send_via_relay("pet", {"type": "bubble", "text": "你好！远端秒回"})
                RelayClient(brain_pairing).send_via_relay(
                    "pet",
                    {"_rpc": "res", "req_id": req_id, "status": 200, "body": {"ok": True, "path": path}},
                )

            threading.Thread(target=_worker, daemon=True).start()

    def _comp_on_pet(payload: dict[str, Any]) -> None:
        if payload.get("_rpc") == "res":
            tunnel.resolve(str(payload.get("req_id") or ""), payload)
            return
        if payload.get("type") == "chat_delta":
            received_deltas.append(str(payload.get("text") or ""))
            delta_done.set()
        elif payload.get("type") == "bubble":
            received_bubbles.append(str(payload.get("text") or ""))
            bubble_done.set()

    def _comp_on_peer(peers: dict[str, int]) -> None:
        if peers.get("brain", 0) > 0:
            peer_online_ev.set()

    brain_bridge = RelayBridge(brain_pairing, on_event=_brain_on_event)
    comp_bridge = RelayBridge(comp_pairing, on_pet=_comp_on_pet, on_peer_state=_comp_on_peer)
    t_brain = threading.Thread(target=brain_bridge.run_forever, daemon=True)
    t_comp = threading.Thread(target=comp_bridge.run_forever, daemon=True)
    t_brain.start()
    t_comp.start()
    try:
        assert peer_online_ev.wait(timeout=4.0), "companion should detect brain online via WS presence"
        st = get_relay_transport_status(comp_pairing)
        assert st["transport"] == "ws"
        assert st["peer_online"] is True

        # Verify concurrent RPC (fast call must finish BEFORE slow call — zero Head-of-Line blocking)
        order: list[str] = []

        def _call_slow() -> None:
            r = tunnel.call(RelayClient(comp_pairing), "POST", "/api/slow", {}, timeout=5.0)
            assert r and r["status"] == 200
            order.append("slow")

        def _call_fast() -> None:
            time.sleep(0.05)
            r = tunnel.call(RelayClient(comp_pairing), "POST", "/api/fast", {}, timeout=5.0)
            assert r and r["status"] == 200
            order.append("fast")

        ts = threading.Thread(target=_call_slow)
        tf = threading.Thread(target=_call_fast)
        ts.start()
        tf.start()
        ts.join(timeout=5.0)
        tf.join(timeout=5.0)
        assert order == ["fast", "slow"], f"expected non-blocking concurrency, got {order}"

        # Verify remote pet reply RPC + live chat_delta + final bubble over WSS
        rep = tunnel.call(RelayClient(comp_pairing), "POST", "/api/pet/reply", {"text": "你好"}, timeout=5.0)
        assert rep and rep["status"] == 200 and rep["body"]["ok"] is True
        assert delta_done.wait(timeout=3.0)
        assert bubble_done.wait(timeout=3.0)
        assert received_deltas == ["正在思考..."]
        assert received_bubbles == ["你好！远端秒回"]
    finally:
        comp_bridge.stop()
        brain_bridge.stop()
        srv.close()


def test_proxy_remote_rpc_fast_fails_when_ws_peer_offline(tmp_path: Any) -> None:
    from onlywhen.mail.actions import ActionTokenService
    from onlywhen.server.context import ServerContext

    srv = _MockWSRelayServer()
    room_id = "roomoffline998877"
    secret = "secret-offline-check-999"
    comp_pairing = {"room_id": room_id, "secret": secret, "relay_url": srv.base_url, "role": "companion"}

    store = Store(tmp_path / "onlywhen.sqlite3")
    store.put("link_pairing", comp_pairing)
    ctx = ServerContext(store, ActionTokenService("tok-secret"))

    connected_ev = threading.Event()
    comp_bridge = RelayBridge(comp_pairing, on_peer_state=lambda _p: connected_ev.set())
    threading.Thread(target=comp_bridge.run_forever, daemon=True).start()
    try:
        assert connected_ev.wait(timeout=4.0)
        t0 = time.monotonic()
        res = ctx.proxy_remote_rpc("POST", "/api/pet/mode", {"mode": "companion"}, timeout=10.0)
        elapsed = time.monotonic() - t0
        assert res is not None
        code, body = res
        assert code == 503
        assert body.get("ok") is False
        assert elapsed < 1.5, f"expected fast-fail when remote peer is offline, took {elapsed:.2f}s"
        # Verify hosts payload is strictly fail-closed when remote peer is offline
        hosts_payload = ctx.build_hosts_payload()
        rem_host = next(h for h in hosts_payload["hosts"] if h["id"] != "local")
        assert rem_host["online"] is False
    finally:
        comp_bridge.stop()
        srv.close()

    # Disconnected status must also be strictly fail-closed booleans
    st_off = get_relay_transport_status(comp_pairing)
    assert st_off["connected"] is False
    assert st_off["peer_online"] is False


def test_probe_marks_zombie_peer_unreachable_and_recovers_on_traffic(tmp_path: Any) -> None:
    from onlywhen.mail.actions import ActionTokenService
    from onlywhen.server.context import ServerContext

    srv = _MockWSRelayServer()
    room_id = "roomzombie123456"
    secret = "secret-zombie-check-123"
    brain_pairing = {"room_id": room_id, "secret": secret, "relay_url": srv.base_url, "role": "brain"}
    comp_pairing = {"room_id": room_id, "secret": secret, "relay_url": srv.base_url, "role": "companion"}

    store = Store(tmp_path / "onlywhen.sqlite3")
    store.put("link_pairing", comp_pairing)
    ctx = ServerContext(store, ActionTokenService("tok-secret"))

    peer_events: list[dict[str, int]] = []
    online_ev = threading.Event()
    offline_ev = threading.Event()
    recovered_ev = threading.Event()

    def _on_peer(peers: dict[str, int]) -> None:
        peer_events.append(dict(peers))
        if peers.get("brain", 0) > 0:
            if not online_ev.is_set():
                online_ev.set()
            elif offline_ev.is_set():
                recovered_ev.set()
        elif online_ev.is_set():
            offline_ev.set()

    # Brain connects but ignores RPCs (simulates half-open zombie socket on relay)
    brain_bridge = RelayBridge(brain_pairing, on_event=lambda _ev: None)
    comp_bridge = RelayBridge(comp_pairing, on_pet=lambda _p: None, on_peer_state=_on_peer)
    threading.Thread(target=brain_bridge.run_forever, daemon=True).start()
    threading.Thread(target=comp_bridge.run_forever, daemon=True).start()
    try:
        assert online_ev.wait(timeout=4.0)
        assert get_relay_transport_status(comp_pairing)["peer_online"] is True

        probe_res = ctx.probe_remote_peer(timeout=0.35)
        assert probe_res == {"peer_online": False, "probed": True}
        assert offline_ev.wait(timeout=2.0)
        assert get_relay_transport_status(comp_pairing)["peer_online"] is False

        # Stale relay pong with unchanged brain count must not resurrect online status
        comp_bridge._handle_peers({"brain": 1, "companion": 1})
        assert get_relay_transport_status(comp_pairing)["peer_online"] is False

        # Real encrypted traffic from brain immediately restores online status
        RelayClient(brain_pairing).send_via_relay("pet", {"type": "focus", "focus": {}})
        assert recovered_ev.wait(timeout=4.0)
        assert get_relay_transport_status(comp_pairing)["peer_online"] is True
    finally:
        comp_bridge.stop()
        brain_bridge.stop()
        srv.close()
