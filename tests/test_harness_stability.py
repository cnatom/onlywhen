"""Regression tests for process PATH hydration, fingerprint version cache, and HarnessStatusManager."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from onlywhen.config import load_config
from onlywhen.core.store import Store
from onlywhen.harness import shell_env, versions
from onlywhen.harness.status_manager import (
    HarnessStatusManager,
    read_harness_selection,
    update_harness_selection,
)


def test_shell_env_sentinel_extraction_and_path_merge(monkeypatch: Any) -> None:
    raw = "Welcome to zsh!\n__OWHEN_ENV_PATH_START__/Users/me/.opencode/bin:/opt/homebrew/bin__OWHEN_ENV_PATH_END__\nbye"
    assert shell_env._extract_sentinel_value(raw) == "/Users/me/.opencode/bin:/opt/homebrew/bin"

    merged = shell_env._merge_path_entries("/a:/b:/a", "/b:/c", sep=":")
    assert merged == "/a:/b:/c"

    monkeypatch.setenv("ONLYWHEN_SANDBOX_MODE", "1")
    monkeypatch.setenv("PATH", "/usr/bin:/bin")
    assert shell_env.hydrate_process_path(force=True) == "/usr/bin:/bin"


def test_probe_version_cached_uses_file_fingerprint(tmp_path: Path, monkeypatch: Any) -> None:
    fake_bin = tmp_path / "opencode"
    fake_bin.write_text("#!/bin/sh\necho 1.2.3\n", encoding="utf-8")
    versions.invalidate_version_cache()

    calls = 0

    def _fake_probe(binary: str, *args: Any, **kwargs: Any) -> str:
        nonlocal calls
        calls += 1
        return f"v1.0.{calls}"

    monkeypatch.setattr("onlywhen.harness.base.probe_version", _fake_probe)
    assert versions.probe_version_cached(str(fake_bin)) == "v1.0.1"
    # Second call with unchanged file must hit cache (0 extra subprocesses)
    assert versions.probe_version_cached(str(fake_bin)) == "v1.0.1"
    assert calls == 1

    # Mutate file content/size -> fingerprint changes -> re-probes once
    fake_bin.write_text("#!/bin/sh\necho 2.0.0 # updated\n", encoding="utf-8")
    os.utime(fake_bin, (fake_bin.stat().st_atime + 5, fake_bin.stat().st_mtime + 5))
    assert versions.probe_version_cached(str(fake_bin)) == "v1.0.2"
    assert calls == 2


def test_status_manager_caches_probes_guards_active_and_validates_reasoning(
    tmp_path: Path, monkeypatch: Any
) -> None:
    monkeypatch.delenv("ONLYWHEN_SANDBOX_MODE", raising=False)
    store = Store(tmp_path / "onlywhen.sqlite3")
    # Simulate stale override pointing to an uninstalled engine ("hermes")
    store.put("harness_selection", {"provider": "hermes", "models": {}, "reasoning": {"codex": "invalid-level"}})
    cache_path = tmp_path / "harness_status_cache.json"

    mgr = HarnessStatusManager(store, cache_path=cache_path, ttl_sec=60.0)
    probe_calls: list[str] = []

    def _fake_probe(name: str, cfg_obj: Any, *, force_models: bool = False) -> dict[str, Any]:
        probe_calls.append(name)
        if name == "codex":
            return {
                "info": {
                    "name": "codex",
                    "label": "Codex",
                    "installed": True,
                    "authenticated": True,
                    "binary_path": "/usr/local/bin/codex",
                    "version": "0.174.0",
                    "detail": "Logged in",
                },
                "disc": {
                    "models": [
                        {"id": "gpt-6.1-sol", "vision": True, "reasoning_levels": ["low", "medium", "high"]}
                    ],
                    "default_model": "gpt-6.1-sol",
                    "default_reasoning": "low",
                    "health_error": "",
                },
                "upd_info": {"current_version": "0.174.0", "latest_version": "", "update_available": False},
                "acct_info": {"account_label": "user@example.com", "account_plan": "Plus"},
                "probed_at": 1.0,
            }
        if name == "opencode":
            return {
                "info": {
                    "name": "opencode",
                    "label": "OpenCode",
                    "installed": True,
                    "authenticated": True,
                    "binary_path": "/Users/me/.opencode/bin/opencode",
                    "version": "1.2.0",
                    "detail": "Configured",
                },
                "disc": {
                    "models": [{"id": "opencode-go/deepseek-v4.1-flash", "vision": False}],
                    "default_model": "opencode-go/deepseek-v4.1-flash",
                    "default_reasoning": "",
                    "health_error": "",
                },
                "upd_info": {"current_version": "1.2.0", "latest_version": "", "update_available": False},
                "acct_info": {"account_label": "", "account_plan": ""},
                "probed_at": 1.0,
            }
        return {
            "info": {"name": name, "label": name, "installed": False, "authenticated": False, "version": "", "detail": ""},
            "disc": {"models": [], "default_model": "", "default_reasoning": "", "health_error": ""},
            "upd_info": {"current_version": "", "latest_version": "", "update_available": False},
            "acct_info": {"account_label": "", "account_plan": ""},
            "probed_at": 1.0,
        }

    monkeypatch.setattr(mgr, "_probe_single_engine", _fake_probe)
    cfg = load_config(home=tmp_path)

    # First call performs initial probe
    snap1 = mgr.get_snapshot(cfg)
    assert len(probe_calls) == 5
    # Guard: uninstalled "hermes" must fall back to ready "codex"
    assert snap1["active"] == "codex"
    codex_entry = next(x for x in snap1["harnesses"] if x["name"] == "codex")
    # Invalid reasoning level "invalid-level" must be clamped to "low"
    assert codex_entry["reasoning"] == "low"
    assert cache_path.is_file()

    # Switching provider/model must NOT trigger any new probe calls (0 subprocesses)
    probe_calls.clear()
    update_harness_selection(store, provider="opencode", engine_name="opencode", model="opencode-go/deepseek-v4.1-flash")
    sel = read_harness_selection(store)
    assert sel["provider"] == "opencode"
    assert (store.get("harness_selection") or {}).get("provider") == "opencode"

    snap2 = mgr.get_snapshot(cfg)
    assert probe_calls == []
    assert snap2["active"] == "opencode"
    assert snap2["active_model"] == "opencode-go/deepseek-v4.1-flash"

    # Targeted refresh probes ONLY the target engine
    mgr.get_snapshot(cfg, refresh=True, target_engine="opencode")
    assert probe_calls == ["opencode"]

    # New manager instance cold-boots from disk cache without blocking
    mgr2 = HarnessStatusManager(store, cache_path=cache_path, ttl_sec=60.0)
    assert "codex" in mgr2._probes and "opencode" in mgr2._probes


def test_sync_system_proxy_env_follows_os_toggle_and_preserves_loopback(monkeypatch: Any) -> None:
    monkeypatch.delenv("ONLYWHEN_SANDBOX_MODE", raising=False)
    for k in ("http_proxy", "https_proxy", "all_proxy", "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "no_proxy"):
        monkeypatch.delenv(k, raising=False)
    shell_env._MANAGED_PROXY_KEYS.clear()

    # 1. OS system proxy turned ON
    monkeypatch.setattr(
        shell_env,
        "read_os_system_proxies",
        lambda: {"http": "http://127.0.0.1:7897", "https": "http://127.0.0.1:7897", "socks": "http://127.0.0.1:7897"},
    )
    applied = shell_env.sync_system_proxy_env()
    assert applied["https_proxy"] == "http://127.0.0.1:7897"
    assert applied["all_proxy"] == "socks5://127.0.0.1:7897"
    assert os.environ["HTTPS_PROXY"] == "http://127.0.0.1:7897"
    assert "127.0.0.1" in os.environ["NO_PROXY"]
    assert "localhost" in os.environ["no_proxy"]

    # 2. OS system proxy turned OFF -> managed vars are automatically cleared
    monkeypatch.setattr(shell_env, "read_os_system_proxies", lambda: {})
    shell_env.sync_system_proxy_env()
    assert "HTTPS_PROXY" not in os.environ
    assert "all_proxy" not in os.environ


def test_pet_message_persists_engine_model_without_polluting_quote(tmp_path: Path) -> None:
    store = Store(tmp_path / "onlywhen.sqlite3")
    saved = store.add_pet_message(
        "pet",
        "你好呀",
        title="OnlyWhen",
        engine_label="Codex",
        model="gpt-6.2-sol",
    )
    assert saved["engine_label"] == "Codex"
    assert saved["model"] == "gpt-6.2-sol"
    assert saved["quote"] is None

    loaded = store.list_pet_messages(limit=5)
    assert len(loaded) == 1
    assert loaded[0]["engine_label"] == "Codex"
    assert loaded[0]["model"] == "gpt-6.2-sol"
    assert loaded[0]["quote"] is None


def test_claude_stream_delta_parser() -> None:
    from onlywhen.harness.claude import _extract_claude_stream_delta

    line = '{"type":"stream_event","event":{"type":"content_block_delta","delta":{"type":"text_delta","text":"你好"}}}'
    assert _extract_claude_stream_delta(line) == "你好"
    assert _extract_claude_stream_delta('{"type":"result","result":"done"}') == ""


def test_codex_app_server_client_streams_deltas_with_mock_server(tmp_path: Path) -> None:
    import sys

    from onlywhen.harness.codex_app_server import CodexAppServerClient

    fake_codex = tmp_path / "fake_codex"
    fake_codex.write_text(
        f"""#!{sys.executable}
import json, sys

for raw in sys.stdin:
    msg = json.loads(raw)
    method = msg.get("method")
    rid = msg.get("id")
    if method == "initialize":
        print(json.dumps({{"id": rid, "result": {{"userAgent": "mock"}}}}), flush=True)
    elif method == "thread/start":
        print(json.dumps({{"id": rid, "result": {{"thread": {{"id": "thr_1"}}}}}}), flush=True)
    elif method == "turn/start":
        print(json.dumps({{"id": rid, "result": {{"turn": {{"id": "turn_1"}}}}}}), flush=True)
        for ch in ("你", "好", "呀"):
            print(json.dumps({{"method": "item/agentMessage/delta", "params": {{"threadId": "thr_1", "delta": ch}}}}), flush=True)
        print(json.dumps({{"method": "turn/completed", "params": {{"threadId": "thr_1", "turn": {{"id": "turn_1", "status": "completed"}}}}}}), flush=True)
""",
        encoding="utf-8",
    )
    fake_codex.chmod(0o755)

    client = CodexAppServerClient(str(fake_codex))
    seen: list[str] = []
    try:
        out = client.run_turn("hi", model="gpt-6.2-sol", effort="low", timeout=15, on_delta=seen.append)
        assert out == "你好呀"
        assert seen == ["你", "好", "呀"]
        # Second turn reuses warm process and cached thread
        seen2: list[str] = []
        out2 = client.run_turn("again", model="gpt-6.2-sol", effort="low", timeout=15, on_delta=seen2.append)
        assert out2 == "你好呀"
        assert seen2 == ["你", "好", "呀"]
    finally:
        client.close()


def test_hermes_stream_delta_and_noise_filtering() -> None:
    from onlywhen.harness.hermes import _extract_hermes_stream_delta, _extract_hermes_text

    assert _extract_hermes_stream_delta('{"type":"text","text":"你好"}') == "你好"
    assert _extract_hermes_stream_delta('{"type":"result","text":"你好世界"}') == ""
    assert _extract_hermes_stream_delta("Session: local-abc123") == ""
    assert _extract_hermes_stream_delta("session_id: local-abc123") == ""

    raw = "\n".join(
        [
            '{"type":"system","subtype":"init"}',
            "Session: local-abc123",
            '{"type":"text","text":"你好，"}',
            '{"type":"text","text":"世界"}',
            '{"type":"result","text":"你好，世界"}',
            "session_id: local-abc123",
        ]
    )
    assert _extract_hermes_text(raw) == "你好，世界"


def test_opencode_server_client_streams_sse_with_mock_http() -> None:
    import json
    import threading
    from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

    from onlywhen.harness.opencode_server import OpenCodeServerClient

    sse_ready = threading.Event()
    sse_queue: list[dict[str, Any]] = []
    sse_cond = threading.Condition()
    seen_model: list[dict[str, Any]] = []

    class _MockOpenCodeHandler(BaseHTTPRequestHandler):
        def log_message(self, format: str, *args: Any) -> None:
            return

        def do_GET(self) -> None:
            if self.path == "/api/info":
                body = json.dumps({"version": "2.4.3"}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/api/event":
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.end_headers()
                self.wfile.write(b'data: {"type":"server.connected"}\n\n')
                self.wfile.flush()
                sse_ready.set()
                idx = 0
                while True:
                    with sse_cond:
                        while idx >= len(sse_queue):
                            if not sse_cond.wait(timeout=1.0):
                                return
                        ev = sse_queue[idx]
                        idx += 1
                    if ev.get("_stop"):
                        return
                    self.wfile.write(f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode())
                    self.wfile.flush()

        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length") or "0")
            raw = self.rfile.read(length).decode("utf-8") if length else "{}"
            payload = json.loads(raw) if raw else {}
            if self.path == "/api/session":
                body = json.dumps({"data": {"id": "ses_mock_1"}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/api/session/ses_mock_1/model":
                seen_model.append(payload)
                self.send_response(204)
                self.end_headers()
                return
            if self.path == "/api/session/ses_mock_1/prompt":
                body = json.dumps({"data": {"id": "msg_1"}}).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                with sse_cond:
                    for ch in ("早", "上", "好"):
                        sse_queue.append(
                            {"type": "session.text.delta", "data": {"sessionID": "ses_mock_1", "delta": ch}}
                        )
                    sse_queue.append({"type": "session.execution.succeeded", "data": {"sessionID": "ses_mock_1"}})
                    sse_cond.notify_all()
                return

    srv = ThreadingHTTPServer(("127.0.0.1", 0), _MockOpenCodeHandler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    client = OpenCodeServerClient("opencode", external_url=f"http://127.0.0.1:{port}")
    deltas: list[str] = []
    try:
        out = client.run_turn(
            "hi",
            model="opencode-go/deepseek-v4.1-flash",
            timeout=15,
            on_delta=deltas.append,
        )
        assert out == "早上好"
        assert deltas == ["早", "上", "好"]
        assert seen_model == [{"model": {"providerID": "opencode-go", "id": "deepseek-v4.1-flash"}}]
    finally:
        with sse_cond:
            sse_queue.append({"_stop": True})
            sse_cond.notify_all()
        client.close()
        srv.shutdown()
        srv.server_close()




