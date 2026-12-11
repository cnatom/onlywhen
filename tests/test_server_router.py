"""Unit tests for the modular HTTP Router, security boundaries, Store atomicity, and preview routes."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from onlywhen.core.store import SCHEMA_VERSION, Store
from onlywhen.mail.actions import ActionTokenService
from onlywhen.server.app import execute_action, serve_actions
from onlywhen.server.http import _is_allowed_cors_origin


def test_cors_origin_exact_host_matching() -> None:
    assert _is_allowed_cors_origin("http://localhost:1420") is True
    assert _is_allowed_cors_origin("http://127.0.0.1:18790") is True
    assert _is_allowed_cors_origin("tauri://localhost") is True
    assert _is_allowed_cors_origin("http://tauri.localhost") is True
    assert _is_allowed_cors_origin("http://localhost.evil.com") is False
    assert _is_allowed_cors_origin("https://127.0.0.1.attacker.test") is False
    assert _is_allowed_cors_origin("javascript:alert(1)") is False


def test_store_schema_version_and_atomic_update_meta(tmp_path: Path) -> None:
    store = Store(tmp_path / "atomic.sqlite3")
    assert store.schema_version() == SCHEMA_VERSION

    errors: list[Exception] = []

    def _worker(idx: int) -> None:
        try:
            store.update_meta("cfg", lambda cur: {**(cur or {}), f"k{idx}": idx}, default={})
        except Exception as exc:
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(i,)) for i in range(12)]
    for th in threads:
        th.start()
    for th in threads:
        th.join()

    assert not errors
    final = store.get("cfg")
    assert len(final) == 12
    assert all(final[f"k{i}"] == i for i in range(12))


def test_undo_calendar_reports_missing_reminder(tmp_path: Path) -> None:
    class _MissingReminderSvc:
        def cancel(self, *, uid: str, date: str) -> dict[str, object]:
            return {"uid": uid, "date": date, "deleted": False}

    store = Store(tmp_path / "rem.sqlite3")
    ok, msg, _ = execute_action(store, "undo_calendar", {"uid": "u1", "date": "2026-12-08"}, reminders=_MissingReminderSvc())  # type: ignore[arg-type]
    assert ok is False
    assert "u1" in msg


def test_router_serves_health_previews_and_rejects_bad_payloads(tmp_path: Path) -> None:
    store = Store(tmp_path / "test.sqlite3")
    tokens = ActionTokenService(store, "http://127.0.0.1")
    srv = serve_actions("127.0.0.1", 0, store, tokens, home=tmp_path)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=3) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8")) == {"ok": True}

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/channels/email/preview", timeout=3) as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")
            assert "OnlyWhen" in resp.read().decode("utf-8")

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/outputs/html/preview", timeout=3) as resp:
            assert resp.status == 200
            assert "text/html" in resp.headers.get("Content-Type", "")

        # Non-object JSON rejected with 400
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/loops",
                data=b"[1, 2, 3]",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=3)
            raise AssertionError("Expected 400 for non-object JSON")
        except urllib.error.HTTPError as err:
            assert err.code == 400

        # Oversized body rejected with 413
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/loops",
                data=b'{"what":"' + (b"a" * 300_000) + b'"}',
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=3)
            raise AssertionError("Expected 413 for oversized JSON body")
        except urllib.error.HTTPError as err:
            assert err.code == 413

        # Unknown endpoint rejected with 404
        try:
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/api/does-not-exist",
                data=b"{}",
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            urllib.request.urlopen(req, timeout=3)
            raise AssertionError("Expected 404 for unknown API endpoint")
        except urllib.error.HTTPError as err:
            assert err.code == 404
            payload = json.loads(err.read().decode("utf-8"))
            assert payload["ok"] is False
    finally:
        srv.shutdown()
        srv.server_close()


def test_runtime_port_and_qa_regression_fixes(tmp_path: Path) -> None:
    """Verify runtime port derivation, email validation/dedupe/tombstone, host probe, and pet error humanization."""
    import json
    import threading
    import urllib.error
    import urllib.request

    from onlywhen.core.store import Store
    from onlywhen.mail.actions import ActionTokenService
    from onlywhen.server.app import serve_actions
    from onlywhen.server.routes.pet import _humanize_pet_error

    store = Store(tmp_path / "onlywhen.sqlite3")
    tokens = ActionTokenService(store, "test-secret")
    srv = serve_actions("127.0.0.1", 0, store, tokens, home=tmp_path)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"

    def _req(path: str, payload: dict | None = None) -> tuple[int, dict]:
        data = json.dumps(payload).encode("utf-8") if payload is not None else None
        req = urllib.request.Request(
            f"{base}{path}",
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    try:
        # 1. Runtime port derivation in /api/channels/config (must use actual bound port, not 18790)
        code, cfg = _req("/api/channels/config")
        assert code == 200
        assert f":{port}" in cfg["link"]["lan_url"]

        # 2. Invalid reminder email rejected with 400
        code, bad_tg = _req("/api/channels/email/targets/save", {"email": "not-an-email"})
        assert code == 400 and bad_tg["ok"] is False

        # 3. Valid reminder email saved, duplicate rejected with 400
        code, ok_tg = _req("/api/channels/email/targets/save", {"email": "qa@example.com"})
        assert code == 200 and ok_tg["ok"] is True
        code, dup_tg = _req("/api/channels/email/targets/save", {"email": "QA@example.com"})
        assert code == 400 and dup_tg["ok"] is False

        # 4. Unreachable direct host rejected before saving or switching
        code, bad_host = _req("/api/hosts/add", {"direct_url": "http://127.0.0.1:1", "name": "Dead"})
        assert code == 400 and bad_host["ok"] is False
        _, hosts = _req("/api/hosts")
        assert hosts["active_host_id"] == "local"
        assert all(h["name"] != "Dead" for h in hosts["hosts"])

        # 5. Humanized pet error contains no raw HarnessError jargon
        geo_msg = _humanize_pet_error(RuntimeError("OpenCode exited with 1: This model is not available in your country"))
        assert "地区" in geo_msg and "HarnessError" not in geo_msg and "exited with 1" not in geo_msg
    finally:
        srv.shutdown()
        srv.server_close()


def test_hosts_rename_and_link_uri(tmp_path: Path) -> None:
    """Renaming local/remote hosts persists and saved relay hosts expose a copyable link_uri."""
    import json
    import threading
    import urllib.error
    import urllib.request
    from urllib.parse import parse_qs, urlparse

    from onlywhen.core.store import Store
    from onlywhen.mail.actions import ActionTokenService
    from onlywhen.server.app import serve_actions

    store = Store(tmp_path / "hosts.sqlite3")
    tokens = ActionTokenService(store, "test-secret")
    srv = serve_actions("127.0.0.1", 0, store, tokens, home=tmp_path)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()

    def _req(path: str, data: dict | None = None) -> tuple[int, dict]:
        raw = json.dumps(data).encode("utf-8") if data is not None else None
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}{path}",
            data=raw,
            headers={"Content-Type": "application/json"} if raw is not None else {},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=5) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            return e.code, json.loads(e.read().decode("utf-8"))

    try:
        # 1. Rename local host
        code, res = _req("/api/hosts/rename", {"id": "local", "name": "MacBook Pro"})
        assert code == 200 and res["ok"] is True
        assert res["active_host_name"] == "MacBook Pro"
        assert res["hosts"][0]["name"] == "MacBook Pro"

        # 2. Add relay host and verify link_uri is reconstructed for reuse
        link_uri = "onlywhen://link?room=a83be81234567890&secret=sec_abc123&relay=https%3A%2F%2Frelay.example.com"
        code, added = _req("/api/hosts/add", {"link_uri": link_uri, "name": "办公室电脑", "activate": False})
        assert code == 200 and added["ok"] is True
        remote = next(h for h in added["hosts"] if h["id"] != "local")
        assert remote["name"] == "办公室电脑"
        parsed = parse_qs(urlparse(remote["link_uri"]).query)
        assert parsed["room"] == ["a83be81234567890"]
        assert parsed["secret"] == ["sec_abc123"]
        assert parsed["relay"] == ["https://relay.example.com"]

        # 3. Rename remote host and verify persistence
        code, renamed = _req("/api/hosts/rename", {"id": remote["id"], "name": "实验室主机"})
        assert code == 200 and renamed["ok"] is True
        updated = next(h for h in renamed["hosts"] if h["id"] == remote["id"])
        assert updated["name"] == "实验室主机"
        assert updated["link_uri"] == remote["link_uri"]

        # 4. Validation: empty name -> 400, unknown id -> 404
        code, _ = _req("/api/hosts/rename", {"id": "local", "name": "   "})
        assert code == 400
        code, _ = _req("/api/hosts/rename", {"id": "host:missing", "name": "Nope"})
        assert code == 404
    finally:
        srv.shutdown()
        srv.server_close()
