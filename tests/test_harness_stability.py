"""Regression tests for process PATH hydration, fingerprint version cache, and HarnessStatusManager."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

from tomcat.config import load_config
from tomcat.core.store import Store
from tomcat.harness import shell_env, versions
from tomcat.harness.status_manager import (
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

    monkeypatch.setattr("tomcat.harness.base.probe_version", _fake_probe)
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
    store.put("harness_override", "hermes")
    store.put("harness_reasoning", {"codex": "invalid-level"})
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
    assert store.get("harness_override") == "opencode"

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


