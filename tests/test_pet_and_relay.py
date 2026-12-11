"""Tests for Desktop Pet (Codex v1/v2 spec), real-time ingest, and E2EE Relay pairing."""

from __future__ import annotations

import json
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from onlywhen.core.store import Store
from onlywhen.mail.actions import ActionTokenService
from onlywhen.outputs.base import OutputMessage
from onlywhen.outputs.pet_out import PetEventBroker, PetOutput, discover_codex_pets
from onlywhen.plugins.wechat import WeChatPlugin, upsert_wechat_account
from onlywhen.relay import get_pairing, init_pairing, join_pairing, open_envelope, seal_envelope
from onlywhen.server.app import serve_actions


def test_discover_codex_pets_v1_and_v2(tmp_path: Path) -> None:
    amu = tmp_path / "amu"
    amu.mkdir()
    (amu / "pet.json").write_text(
        json.dumps(
            {
                "id": "amu",
                "displayName": "阿沐",
                "spriteVersionNumber": 2,
                "spritesheetPath": "spritesheet.webp",
            }
        ),
        encoding="utf-8",
    )
    (amu / "spritesheet.webp").write_bytes(b"RIFFfakewebp")

    pets = discover_codex_pets(tmp_path)
    assert len(pets) == 1
    assert pets[0]["id"] == "amu"
    assert pets[0]["rows"] == 11
    assert pets[0]["columns"] == 8


def test_pet_output_and_broker_publish() -> None:
    broker = PetEventBroker()
    q = broker.subscribe()
    init_ev = q.get(timeout=1)
    assert init_ev["type"] == "state"

    out = PetOutput(broker=broker)
    msg = OutputMessage(
        report_id="rep-pet-1",
        subject="Contract Deadline",
        body_markdown="Deadline moved to 17:00 today.",
        html_body="<p>Deadline moved to 17:00 today.</p>",
        text_body="Deadline moved to 17:00 today.",
        urgency="urgent",
        timestamp=1700000000.0,
    )
    receipt = out.send(msg)
    assert receipt == "pet:rep-pet-1"
    ev = q.get(timeout=1)
    assert ev["type"] == "bubble"
    assert ev["title"] == "Contract Deadline"
    assert "17:00" in ev["text"]


def test_e2ee_envelope_seal_open_and_tamper_detection(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.sqlite3")
    rec = init_pairing(store, relay_url="https://relay.example.workers.dev")
    assert len(rec["code"]) == 6
    assert get_pairing(store)["room_id"] == rec["room_id"]

    env = seal_envelope({"source": "wechat", "text": "合同签字提前到 17:00"}, rec["secret"])
    assert "17:00" not in json.dumps(env)

    opened = open_envelope(env, rec["secret"])
    assert opened["text"] == "合同签字提前到 17:00"

    with pytest.raises(ValueError):
        open_envelope(env, "wrong-secret")

    store2 = Store(tmp_path / "companion.sqlite3")
    joined = join_pairing(store2, room_id=rec["room_id"], secret=rec["secret"], relay_url=rec["relay_url"])
    assert joined["role"] == "companion"


def test_realtime_ingest_and_pet_endpoints(tmp_path: Path) -> None:
    store = Store(tmp_path / "rt.sqlite3")
    store.put("installed_plugins", ["wechat"])
    upsert_wechat_account(store, account_id="default", label="默认号")
    rec = init_pairing(store, direct_url="https://actions.example.com")
    tokens = ActionTokenService(store, base_url="http://127.0.0.1:0")
    server = serve_actions("127.0.0.1", 0, store, tokens, home=tmp_path)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        # 1. /api/pet/pets returns JSON (HTML /pet & /ui Web UI removed for native Tauri desktop app)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/pet/pets", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True
            assert data["mode"] == "silent"

        # 2. Remote request via X-Forwarded-For without Bearer token is rejected (401)
        req_unauth = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/events/ingest",
            data=json.dumps({"source": "wechat", "text": "hi"}).encode("utf-8"),
            headers={"Content-Type": "application/json", "X-Forwarded-For": "203.0.113.5"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as exc_info:
            urllib.request.urlopen(req_unauth, timeout=5)
        assert exc_info.value.code == 401

        # 3. Remote request WITH valid Bearer token succeeds and persists event
        req_auth = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/events/ingest",
            data=json.dumps(
                {"source": "wechat", "sender": "Ops", "text": "Contract at 17:00", "urgent": True}
            ).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "X-Forwarded-For": "203.0.113.5",
                "Authorization": f"Bearer {rec['secret']}",
            },
            method="POST",
        )
        with urllib.request.urlopen(req_auth, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True
            assert data["enqueued"] is True
    finally:
        server.shutdown()
        server.server_close()


def test_wechat_urgent_mentions_respect_quiet_mode_dnd_and_input_switch(tmp_path: Path) -> None:
    store = Store(tmp_path / "rt.sqlite3")
    store.put("installed_plugins", ["wechat"])
    upsert_wechat_account(store, account_id="work", label="工作号")
    server = serve_actions(
        "127.0.0.1", 0, store, ActionTokenService(store, base_url="http://127.0.0.1"),
        home=tmp_path, plugins=[WeChatPlugin()],
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]

    def ingest(key: str, text: str) -> dict:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/events/ingest",
            data=json.dumps({"source": "wechat", "account": "work", "ev_key": key, "text": text}).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    text = "紧急 @我：支付故障，请马上确认"
    try:
        assert not ingest("noise", "@我 不紧急，晚点再说")["reacted"]
        store.put("pet_dnd_until", time.time() + 60)
        result = ingest("dnd", text)
        assert result["enqueued"] and not result["reacted"]
        store.put("pet_dnd_until", 0)
        store.put("input_switches", {"wechat": False})
        assert ingest("paused", text)["ignored"]
        store.put("input_switches", {"wechat": True})
        result = ingest("urgent", text)
        assert result["reacted"] and result["pet_mode"] == "silent"
        assert not ingest("urgent", text)["reacted"]
        deadline = time.monotonic() + 2
        while not store.recent_decisions() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert [(d["decision"], d["reason"]) for d in store.recent_decisions()] == [("speak", text)]
    finally:
        server.shutdown()
        server.server_close()


def test_companion_chatter_does_not_pollute_pending_signals_while_urgent_does(tmp_path: Path) -> None:
    store = Store(tmp_path / "rt.sqlite3")
    store.put("installed_plugins", ["wechat"])
    upsert_wechat_account(store, account_id="work", label="工作号")
    store.put("pet_mode", "companion")
    server = serve_actions(
        "127.0.0.1", 0, store, ActionTokenService(store, base_url="http://127.0.0.1"),
        home=tmp_path, plugins=[WeChatPlugin()],
    )
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    port = server.server_address[1]

    def ingest(key: str, text: str, *, urgent: bool = False, is_self: bool = False) -> dict:
        request = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/events/ingest",
            data=json.dumps(
                {
                    "source": "wechat",
                    "account": "work",
                    "chat": "李虎",
                    "sender": "我" if is_self else "李虎",
                    "ev_key": key,
                    "text": text,
                    "urgent": urgent,
                    "is_self": is_self,
                    "no_ai": True,
                }
            ).encode(),
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)

    try:
        # Establish active chat focus with an outgoing user message first.
        ingest("focus-0", "在吗", is_self=True)

        # 1. Casual chatter in companion mode: pet reacts in chat/bubble, NOT pending signals.
        casual = ingest("casual-1", "最近不知道他怎么回事")
        assert casual["reacted"] is True and casual["pet_mode"] == "companion"
        deadline = time.monotonic() + 3.5
        while not store.list_pet_messages() and time.monotonic() < deadline:
            time.sleep(0.05)
        assert len(store.list_pet_messages()) == 1
        assert store.recent_decisions() == []

        # 2. Urgent message in companion mode: still creates a pending speak signal.
        urg_text = "紧急 @我：线上支付异常，立刻处理"
        urg = ingest("urgent-1", urg_text, urgent=True)
        assert urg["reacted"] is True
        deadline = time.monotonic() + 2.0
        while not store.recent_decisions() and time.monotonic() < deadline:
            time.sleep(0.02)
        assert [(d["decision"], d["reason"]) for d in store.recent_decisions()] == [("speak", urg_text)]
    finally:
        server.shutdown()
        server.server_close()
