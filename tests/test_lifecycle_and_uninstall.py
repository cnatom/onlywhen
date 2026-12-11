"""Tests for minimal 7-command CLI, lifecycle autostart, and zero-residue uninstall."""

from __future__ import annotations

from pathlib import Path

from onlywhen.cli_parser import build_parser
from onlywhen.lifecycle import (
    external_footprint_paths,
    is_autostart_enabled,
    set_autostart,
    uninstall_onlywhen,
)


def test_cli_exposes_only_7_core_commands() -> None:
    parser = build_parser()
    sub_actions = [a for a in parser._actions if getattr(a, "choices", None)]
    assert sub_actions, "expected top-level subcommands"
    cmds = set(sub_actions[0].choices.keys())
    assert cmds == {"start", "stop", "status", "autostart", "link", "plugin", "uninstall"}


def test_external_footprint_registry_and_zero_residue_uninstall(tmp_path: Path, monkeypatch) -> None:
    fake_user_home = tmp_path / "userhome"
    fake_user_home.mkdir()
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_user_home))
    monkeypatch.setenv("APPDATA", str(fake_user_home / "AppData" / "Roaming"))
    monkeypatch.setenv("LOCALAPPDATA", str(fake_user_home / "AppData" / "Local"))

    ow_home = fake_user_home / ".onlywhen"
    for sub in ("userdata", "plugins/wechat", "tools/bin", "tools/node", "tools/npm-global", "venv", "src"):
        (ow_home / sub).mkdir(parents=True, exist_ok=True)
    (ow_home / "userdata" / "onlywhen.sqlite3").write_text("db", encoding="utf-8")
    (ow_home / "tools" / "bin" / "opencode").write_text("bin", encoding="utf-8")

    # Simulate Linux autostart + CLI shim
    monkeypatch.setattr("onlywhen.lifecycle.shutil.which", lambda _name: None)
    res_on = set_autostart(ow_home, True, target_os="linux", owhen_cmd=["/usr/bin/owhen"])
    assert res_on["ok"] is True and res_on["autostart"] is True
    assert is_autostart_enabled(ow_home, target_os="linux") is True

    shim = external_footprint_paths(ow_home, target_os="linux")["cli_shims"][0]
    shim.parent.mkdir(parents=True, exist_ok=True)
    shim.write_text("#!/bin/sh\n", encoding="utf-8")

    # Default uninstall preserves userdata while removing runtime/tools/autostart/shim
    res_keep = uninstall_onlywhen(ow_home, purge=False, target_os="linux")
    assert res_keep["ok"] is True
    assert res_keep["data_preserved"] is True
    assert not (ow_home / "tools").exists()
    assert not (ow_home / "venv").exists()
    assert not shim.exists()
    assert is_autostart_enabled(ow_home, target_os="linux") is False
    assert (ow_home / "userdata" / "onlywhen.sqlite3").is_file()

    # Purge uninstall leaves ZERO residue
    res_purge = uninstall_onlywhen(ow_home, purge=True, target_os="linux")
    assert res_purge["ok"] is True
    assert not ow_home.exists()
    for group_paths in external_footprint_paths(ow_home, target_os="linux").values():
        for p in group_paths:
            assert not p.exists()


def test_cli_human_and_json_output(tmp_path: Path, capsys) -> None:
    import json

    from onlywhen.cli import main as cli_main

    assert cli_main(["--home", str(tmp_path), "status"]) == 0
    human = capsys.readouterr().out
    assert "OnlyWhen" in human
    assert not human.lstrip().startswith("{")

    assert cli_main(["--home", str(tmp_path), "--json", "status"]) == 0
    raw = json.loads(capsys.readouterr().out)
    assert raw["ok"] is True
    assert raw["home"] == str(tmp_path.resolve())


def test_windows_hidden_popen_never_uses_detached_process() -> None:
    import subprocess

    from onlywhen.lifecycle import _windows_hidden_popen_kwargs

    kw = _windows_hidden_popen_kwargs()
    detached = getattr(subprocess, "DETACHED_PROCESS", 0x00000008)
    assert (kw["creationflags"] & detached) == 0
