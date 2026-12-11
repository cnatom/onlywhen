"""Tests for self-update manifest checking, atomic source upgrades, and ``owhen update`` CLI."""

from __future__ import annotations

import hashlib
import io
import json
import zipfile
from pathlib import Path
from unittest import mock

import pytest

from onlywhen import cli, updater


def _make_zip_bytes(files: dict[str, str]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


def _setup_managed_home(tmp_path: Path, *, commit: str = "11111111") -> Path:
    home = tmp_path / "ow_home"
    (home / "src").mkdir(parents=True)
    (home / "src" / "pyproject.toml").write_text('[project]\nname = "onlywhen"\nversion = "0.3.0"\n', encoding="utf-8")
    (home / "src" / ".onlywhen-commit").write_text(commit + "\n", encoding="utf-8")
    py = home / "venv" / "bin" / "python"
    py.parent.mkdir(parents=True)
    py.write_text("#!/bin/sh\n", encoding="utf-8")
    return home


def test_check_for_update_detects_semver_and_commit_changes(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ONLYWHEN_SANDBOX_MODE", raising=False)
    updater._CHECK_CACHE.clear()
    home = _setup_managed_home(tmp_path, commit="aaaa1111")

    # Newer semver
    monkeypatch.setattr(
        updater,
        "_fetch_manifest",
        lambda _u="": {
            "version": "0.3.1",
            "commit": "bbbb2222",
            "notes": "Bug fixes",
            "source_zip": {"url": "https://example.test/onlywhen.zip", "sha256": "abc"},
        },
    )
    res = updater.check_for_update(home, force=True)
    assert res["ok"] is True
    assert res["install_mode"] == "managed"
    assert res["can_self_update"] is True
    assert res["update_available"] is True
    assert res["latest_version"] == "0.3.1"

    # Same semver, different commit -> update available
    monkeypatch.setattr(
        updater,
        "_fetch_manifest",
        lambda _u="": {"version": updater.__version__, "commit": "cccc3333"},
    )
    res_commit = updater.check_for_update(home, force=True)
    assert res_commit["update_available"] is True

    # Same semver, same commit -> up to date
    monkeypatch.setattr(
        updater,
        "_fetch_manifest",
        lambda _u="": {"version": updater.__version__, "commit": "aaaa1111"},
    )
    res_same = updater.check_for_update(home, force=True)
    assert res_same["update_available"] is False


def test_apply_self_update_atomic_swap_and_rollback(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.delenv("ONLYWHEN_SANDBOX_MODE", raising=False)
    updater._CHECK_CACHE.clear()
    home = _setup_managed_home(tmp_path, commit="aaaa1111")
    (home / "src" / "marker.txt").write_text("old", encoding="utf-8")

    payload = _make_zip_bytes(
        {
            "onlywhen-main/pyproject.toml": '[project]\nname = "onlywhen"\nversion = "0.3.1"\n',
            "onlywhen-main/marker.txt": "new",
        }
    )
    sha = hashlib.sha256(payload).hexdigest()

    monkeypatch.setattr(
        updater,
        "_fetch_manifest",
        lambda _u="": {
            "version": "0.3.1",
            "commit": "deadbeef",
            "source_zip": {"url": "https://example.test/onlywhen.zip", "sha256": sha},
        },
    )

    def _fake_download(_url: str, dest: Path, *, expected_sha256: str = "", timeout: float = 60.0) -> str:
        dest.write_bytes(payload)
        actual = hashlib.sha256(payload).hexdigest()
        if expected_sha256 and actual != expected_sha256:
            raise RuntimeError("SHA256 mismatch")
        return actual

    monkeypatch.setattr(updater, "_download_with_sha256", _fake_download)

    # 1. Reinstall failure rolls back cleanly to old src
    monkeypatch.setattr(updater, "_reinstall_package", mock.Mock(side_effect=RuntimeError("pip boom")))
    failed = updater.apply_self_update(home, restart=False)
    assert failed["ok"] is False
    assert "pip boom" in failed["error"]
    assert (home / "src" / "marker.txt").read_text(encoding="utf-8") == "old"
    assert not (home / ".src_prev").exists()

    # 2. Successful swap writes new files and commit marker
    reinstall_calls: list[bool] = []
    monkeypatch.setattr(updater, "_reinstall_package", lambda _py, _src, *, sync_deps: reinstall_calls.append(sync_deps))
    ok = updater.apply_self_update(home, restart=False)
    assert ok["ok"] is True
    assert ok["updated"] is True
    assert reinstall_calls == [True]
    assert (home / "src" / "marker.txt").read_text(encoding="utf-8") == "new"
    assert (home / "src" / ".onlywhen-commit").read_text(encoding="utf-8").strip() == "deadbeef"


def test_safe_extract_zip_blocks_zipslip(tmp_path: Path) -> None:
    bad_zip = tmp_path / "bad.zip"
    bad_zip.write_bytes(_make_zip_bytes({"../evil.txt": "pwn"}))
    with pytest.raises(RuntimeError, match="非法压缩包路径"):
        updater._safe_extract_zip(bad_zip, tmp_path / "out")


def test_cli_update_check_json(monkeypatch, tmp_path: Path, capsys) -> None:
    monkeypatch.setenv("ONLYWHEN_SANDBOX_MODE", "1")
    rc = cli.main(["--home", str(tmp_path), "--json", "update", "--check"])
    assert rc == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    assert out["update_available"] is False


def test_http_system_update_route(monkeypatch, tmp_path: Path) -> None:
    import threading
    import urllib.request
    from http.server import ThreadingHTTPServer

    from onlywhen.config import Config
    from onlywhen.core.store import Store
    from onlywhen.mail.actions import ActionTokenService
    from onlywhen.server.app import make_handler

    monkeypatch.setenv("ONLYWHEN_SANDBOX_MODE", "1")
    cfg = Config.for_testing(tmp_path)
    store = Store(cfg.paths.db_path)
    handler = make_handler(store, ActionTokenService("test-secret"), home=tmp_path, config=cfg)
    srv = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    port = srv.server_address[1]
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/system/update?force=1", timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read().decode("utf-8"))
            assert data["ok"] is True
            assert data["current_version"] == updater.__version__
    finally:
        srv.shutdown()
        srv.server_close()
