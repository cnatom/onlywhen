"""Unit tests for the modular HTTP Router, security boundaries, Store atomicity, and preview routes."""

from __future__ import annotations

import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from tomcat.core.store import SCHEMA_VERSION, Store
from tomcat.mail.actions import ActionTokenService
from tomcat.server.app import execute_action, serve_actions
from tomcat.server.http import _is_allowed_cors_origin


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
