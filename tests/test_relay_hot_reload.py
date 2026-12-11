"""Tests for C2: runtime hot-reload of RelayBridgeManager across pairing changes."""

from __future__ import annotations

import json
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from onlywhen.core.store import Store
from onlywhen.mail.actions import ActionTokenService
from onlywhen.relay import PAIRING_META_KEY
from onlywhen.server.app import serve_actions
from onlywhen.server.relay_bridge import RelayBridgeManager


def test_relay_bridge_manager_hot_reloads_and_stops_cleanly(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "onlywhen.sqlite3")
    started: list[Any] = []
    stopped: list[Any] = []

    class _FakeBridge:
        def __init__(self, pairing: dict[str, Any], **kwargs: Any) -> None:
            self.pairing = pairing
            self._ev = threading.Event()
            started.append(self)

        def stop(self) -> None:
            stopped.append(self)
            self._ev.set()

        def run_forever(self) -> None:
            self._ev.wait(5.0)

    monkeypatch.setattr("onlywhen.relay.RelayBridge", _FakeBridge)

    mgr = RelayBridgeManager(store, "http://127.0.0.1:19999", overview_interval_sec=60.0)
    assert mgr.sync() is False
    assert mgr.status()["running"] is False

    # 1. Start brain pairing at runtime
    store.put(
        PAIRING_META_KEY,
        {
            "room_id": "room_aaa",
            "secret": "sec_aaa",
            "relay_url": "https://relay.example.test",
            "role": "brain",
        },
    )
    assert mgr.sync() is True
    assert len(started) == 1
    assert mgr.status()["role"] == "brain"
    assert mgr.status()["room_id"] == "room_aaa"

    # Idempotent sync with same pairing does not restart bridge
    assert mgr.sync() is True
    assert len(started) == 1
    assert len(stopped) == 0

    # 2. Switch to companion pairing at runtime -> stops old bridge and starts new one
    store.put(
        PAIRING_META_KEY,
        {
            "room_id": "room_bbb",
            "secret": "sec_bbb",
            "relay_url": "https://relay.example.test",
            "role": "companion",
        },
    )
    assert mgr.sync() is True
    assert len(stopped) == 1
    assert len(started) == 2
    assert mgr.status()["role"] == "companion"
    assert mgr.status()["room_id"] == "room_bbb"

    # 3. Unpair at runtime -> stops bridge cleanly
    store.put(PAIRING_META_KEY, None)
    assert mgr.sync() is False
    assert len(stopped) == 2
    assert mgr.status()["running"] is False


def test_http_link_routes_trigger_relay_bridge_hot_reload(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "onlywhen.sqlite3")
    tokens = ActionTokenService(store, "http://127.0.0.1:0", "test-secret")
    events: list[tuple[str, str, str]] = []

    class _FakeBridge:
        def __init__(self, pairing: dict[str, Any], **kwargs: Any) -> None:
            self.pairing = pairing
            self._ev = threading.Event()
            events.append(("start", str(pairing.get("role")), str(pairing.get("room_id"))))

        def stop(self) -> None:
            events.append(("stop", str(self.pairing.get("role")), str(self.pairing.get("room_id"))))
            self._ev.set()

        def run_forever(self) -> None:
            self._ev.wait(5.0)

    monkeypatch.setattr("onlywhen.relay.RelayBridge", _FakeBridge)

    srv = serve_actions("127.0.0.1", 0, store, tokens, home=tmp_path)
    port = int(srv.server_address[1])
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    def _post(path: str, payload: dict[str, Any]) -> dict[str, Any]:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=json.dumps(payload).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            return json.loads(resp.read().decode("utf-8"))

    try:
        r1 = _post("/api/link/init", {"relay_url": "https://relay.example.test"})
        assert r1["ok"] is True
        assert srv._relay_manager.status()["running"] is True
        assert srv._relay_manager.status()["role"] == "brain"

        r2 = _post(
            "/api/link/join",
            {
                "room_id": "remote123456",
                "secret": "remote-secret",
                "relay_url": "https://relay.example.test",
            },
        )
        assert r2["ok"] is True
        assert srv._relay_manager.status()["role"] == "companion"
        assert srv._relay_manager.status()["room_id"] == "remote123456"

        # Disconnect restores local brain share pairing without restart
        r3 = _post("/api/link/disconnect", {})
        assert r3["ok"] is True
        assert srv._relay_manager.status()["role"] == "brain"
    finally:
        srv.shutdown()
        srv.server_close()
        t.join(timeout=2)
        time.sleep(0.05)

    assert events[0][0] == "start" and events[0][1] == "brain"
    assert any(ev[0] == "start" and ev[1] == "companion" and ev[2] == "remote123456" for ev in events)
    assert events[-1][0] == "stop"
