"""Tests for self-hosted ~/.onlywhen/tools/ runtime, async harness install, and OpenCode free model selection."""

from __future__ import annotations

import subprocess
from pathlib import Path

from onlywhen.harness import installer, managed_tools


def test_tools_bin_dirs_contained_under_onlywhen_home(tmp_path: Path) -> None:
    dirs = managed_tools.tools_bin_dirs(tmp_path)
    root = str((tmp_path / "tools").resolve())
    assert any(d.startswith(root) for d in dirs)
    assert str((tmp_path / "tools" / "bin").resolve()) in dirs


def test_hermes_uses_uv_tool_instead_of_sys_pip() -> None:
    meta = installer.CLI_ENGINE_META["hermes"]
    assert meta["installer_type"] == "uv_tool"
    assert meta["package"] == "hermes-agent"


def test_pick_opencode_free_model_prefers_live_free_models(monkeypatch) -> None:
    sample_stdout = (
        b"openai/gpt-5\n"
        b"anthropic/claude-sonnet-4\n"
        b"opencode/big-pickle\n"
        b"opencode/deepseek-v4.1-flash-free\n"
    )

    def _fake_run(*_args, **_kwargs):
        return subprocess.CompletedProcess(args=["opencode", "models"], returncode=0, stdout=sample_stdout, stderr=b"")

    monkeypatch.setattr(subprocess, "run", _fake_run)
    picked = managed_tools.pick_opencode_free_model("/usr/local/bin/opencode")
    assert picked == "opencode/deepseek-v4.1-flash-free"


def test_install_cli_engine_sandbox_returns_done(monkeypatch) -> None:
    monkeypatch.setenv("ONLYWHEN_SANDBOX_MODE", "1")
    code, resp = installer.install_cli_engine("opencode")
    assert code == 200
    assert resp["ok"] is True
    assert resp["status"] == "done"
