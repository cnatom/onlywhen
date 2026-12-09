"""Tests for unified ~/.onlywhen home, plugin isolation/uninstall, dynamic plugin CLI, and SDK."""

from __future__ import annotations

import json
from pathlib import Path

from onlywhen.cli import main as cli_main
from onlywhen.config import load_config, resolve_home
from onlywhen.core.store import Store
from onlywhen.plugins.catalog import (
    install_marketplace_plugin,
    list_marketplace,
    uninstall_marketplace_plugin,
)
from onlywhen.plugins.sdk import build_publish_info, scaffold_plugin, validate_plugin_dir


def test_resolve_home_defaults_to_dot_onlywhen(monkeypatch) -> None:
    monkeypatch.delenv("ONLYWHEN_HOME", raising=False)
    monkeypatch.delenv("TOMCAT_HOME", raising=False)
    assert resolve_home() == (Path.home() / ".onlywhen").resolve()


def test_modern_db_path_uses_userdata(tmp_path: Path) -> None:
    cfg = load_config(home=tmp_path)
    assert cfg.paths.db_path == tmp_path / "userdata" / "onlywhen.sqlite3"
    assert cfg.paths.plugins_dir == tmp_path / "plugins"
    assert cfg.paths.runtime_file == tmp_path / "runtime.json"


def test_wechat_uninstalled_by_default_and_full_lifecycle(tmp_path: Path, capsys) -> None:
    cfg = load_config(home=tmp_path)
    store = Store(cfg.paths.db_path)

    # 1. Default Day-0: wechat is NOT installed
    mkt = list_marketplace(installed_ids=set(), enabled_ids=set())
    wx = next(x for x in mkt if x["id"] == "wechat")
    assert wx["installed"] is False
    assert wx["uninstallable"] is True

    # Dynamic CLI rejects uninstalled plugin
    rc = cli_main(["--home", str(tmp_path), "plugin", "wechat", "doctor"])
    assert rc == 1
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is False

    # 2. Install wechat -> dynamic CLI works (doctor / register / verify)
    rc = cli_main(["--home", str(tmp_path), "plugin", "install", "wechat"])
    assert rc == 0
    capsys.readouterr()

    rc = cli_main(["--home", str(tmp_path), "plugin", "wechat", "register", "--id", "work", "--label", "工作号"])
    assert rc == 0
    capsys.readouterr()

    rc = cli_main(["--home", str(tmp_path), "plugin", "wechat", "verify", "--account", "work"])
    assert rc == 0
    ver = json.loads(capsys.readouterr().out)
    assert ver["ok"] is True
    assert ver["account"]["label"] == "工作号"

    # 3. Uninstall wechat -> CLI disappears again
    rc = cli_main(["--home", str(tmp_path), "plugin", "uninstall", "wechat"])
    assert rc == 0
    capsys.readouterr()

    rc = cli_main(["--home", str(tmp_path), "plugin", "wechat", "doctor"])
    assert rc == 1
    assert store.get("installed_plugins") == []


def test_plugin_sdk_scaffold_validate_install_publish_uninstall(tmp_path: Path) -> None:
    work = tmp_path / "dev"
    work.mkdir()
    created = scaffold_plugin("Feishu Bot", work, display_name="飞书")
    assert created.name == "feishu-bot"

    ok, errors, manifest = validate_plugin_dir(created, strict=True)
    assert ok, errors
    assert manifest["id"] == "feishu-bot"

    pub = build_publish_info(created, repo="https://github.com/demo/onlywhen-plugin-feishu", tag="v0.1.0")
    assert pub["id"] == "feishu-bot"
    assert len(pub["source"]["sha256"]) == 64

    home = tmp_path / "home"
    cfg = load_config(home=home)
    store = Store(cfg.paths.db_path)
    code, resp = install_marketplace_plugin("", package=str(created), store=store, plugins_dir=cfg.paths.plugins_dir)
    assert code == 200 and resp["ok"]
    assert (cfg.paths.plugins_dir / "feishu-bot" / "plugin.json").is_file()

    code, resp = uninstall_marketplace_plugin("feishu-bot", store=store, plugins_dir=cfg.paths.plugins_dir)
    assert code == 200 and resp["ok"]
    assert not (cfg.paths.plugins_dir / "feishu-bot").exists()


def test_wechat_account_pause_persists_and_blocks_ingest(tmp_path: Path) -> None:
    from onlywhen.plugins.wechat import (
        WeChatPlugin,
        is_wechat_account_enabled,
        list_wechat_accounts,
        record_wechat_account_seen,
        upsert_wechat_account,
    )

    store = Store(tmp_path / "onlywhen.sqlite3")
    upsert_wechat_account(store, account_id="work", label="工作号", device="mac", enabled=True)
    assert list_wechat_accounts(store)[0]["enabled"] is True

    # Pause account
    upsert_wechat_account(store, account_id="work", label="工作号", enabled=False)
    assert is_wechat_account_enabled(store, "work") is False
    assert list_wechat_accounts(store)[0]["enabled"] is False

    # Incoming seen update must NOT overwrite enabled=False
    record_wechat_account_seen(store, account_id="work", label="工作号", device="mac")
    assert list_wechat_accounts(store)[0]["enabled"] is False

    # Plugin on_event_ingest must return False so action_server ignores the event
    plug = WeChatPlugin()
    assert plug.on_event_ingest({"account": "work", "text": "hello"}, store=store, now=1.0) is False

    # Re-enable -> ingest accepted again
    upsert_wechat_account(store, account_id="work", enabled=True)
    assert plug.on_event_ingest({"account": "work", "text": "hello"}, store=store, now=2.0) is True


def test_npm_global_install_recovers_from_eexist_conflict(monkeypatch) -> None:
    import subprocess

    from onlywhen.harness import catalog

    calls: list[list[str]] = []

    def fake_run(cmd, **_kwargs):
        calls.append(list(cmd))
        if len(calls) == 1:
            return subprocess.CompletedProcess(
                cmd,
                1,
                stdout=b"",
                stderr=b"npm error EEXIST: file already exists\nnpm error File exists: C:\\nodejs\\opencode",
            )
        return subprocess.CompletedProcess(cmd, 0, stdout=b"added 1 package", stderr=b"")

    monkeypatch.setattr(catalog.subprocess, "run", fake_run)
    rc, out = catalog._run_npm_global_install(
        ["npm.cmd", "install", "-g", "opencode-ai@latest"],
        engine_name="opencode",
    )
    assert rc == 0
    assert "added 1 package" in out
    assert calls == [
        ["npm.cmd", "install", "-g", "opencode-ai@latest"],
        ["npm.cmd", "uninstall", "-g", "@opencode/cli"],
        ["npm.cmd", "install", "-g", "--force", "opencode-ai@latest"],
    ]
