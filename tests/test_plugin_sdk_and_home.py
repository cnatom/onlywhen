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
    monkeypatch.delenv("ONLYWHEN_HOME", raising=False)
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


def test_wechat_delete_and_uninstall_fail_closed_and_never_resurrect(tmp_path: Path) -> None:
    from onlywhen.plugins.wechat import (
        WeChatPlugin,
        delete_wechat_account,
        is_wechat_account_enabled,
        list_wechat_accounts,
        record_wechat_account_seen,
        upsert_wechat_account,
    )

    store = Store(tmp_path / "onlywhen.sqlite3")
    plug = WeChatPlugin()

    # Unregistered account must be rejected (fail-closed allowlist)
    assert is_wechat_account_enabled(store, "work") is False
    assert plug.on_event_ingest({"account": "work", "text": "hi"}, store=store, now=1.0) is False
    assert list_wechat_accounts(store) == []

    # Register -> accepted; delete -> hard-deleted & rejected & never resurrected by ingest
    upsert_wechat_account(store, account_id="work", label="工作号", device="mac")
    assert plug.on_event_ingest({"account": "work", "text": "hi"}, store=store, now=2.0) is True
    delete_wechat_account(store, "work")
    assert list_wechat_accounts(store) == []
    assert is_wechat_account_enabled(store, "work") is False
    assert plug.on_event_ingest({"account": "work", "text": "after delete"}, store=store, now=3.0) is False
    assert record_wechat_account_seen(store, account_id="work", label="工作号", device="mac") is None
    assert list_wechat_accounts(store) == []

    # Uninstall cleans all WeChat accounts via on_uninstall hook
    upsert_wechat_account(store, account_id="personal", label="个人号", device="mac")
    code, resp = uninstall_marketplace_plugin("wechat", store=store, plugin_instance=plug)
    assert code == 200 and resp["ok"]
    assert list_wechat_accounts(store) == []
    assert store.get("wechat_accounts") == {}


def test_sdk_validator_rejects_missing_on_uninstall_and_browser_dialogs(tmp_path: Path) -> None:
    work = tmp_path / "bad_plugins"
    work.mkdir()
    created = scaffold_plugin("Bad Demo", work, display_name="坏插件")

    # 1. Inject window.confirm into UI -> must fail validation
    ui_html = created / "ui" / "index.html"
    orig_html = ui_html.read_text(encoding="utf-8")
    ui_html.write_text(orig_html + "<script>window.confirm('x')</script>", encoding="utf-8")
    ok, errors, _ = validate_plugin_dir(created, strict=True)
    assert not ok
    assert any("window.confirm" in e for e in errors)
    ui_html.write_text(orig_html, encoding="utf-8")

    # 2. Remove on_uninstall from plugin.py -> must fail validation
    py_file = created / "plugin.py"
    py_src = py_file.read_text(encoding="utf-8")
    py_file.write_text(py_src.replace("def on_uninstall", "def _disabled_uninstall"), encoding="utf-8")
    ok2, errors2, _ = validate_plugin_dir(created, strict=True)
    assert not ok2
    assert any("on_uninstall" in e for e in errors2)


def test_no_blocking_browser_dialogs_in_frontend_and_plugins() -> None:
    import re

    root = Path(__file__).resolve().parents[1]
    pat = re.compile(r"\bwindow\.(?:confirm|alert|prompt)\s*\(")
    scan_roots = [root / "desktop" / "src", root / "src" / "onlywhen" / "plugins"]
    offenders: list[str] = []
    for base in scan_roots:
        for f in sorted(base.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in (".ts", ".tsx", ".js", ".mjs", ".html"):
                continue
            if pat.search(f.read_text(encoding="utf-8", errors="replace")):
                offenders.append(str(f.relative_to(root)))
    assert offenders == [], f"Forbidden blocking browser dialogs found: {offenders}"


def test_npm_global_install_recovers_from_eexist_conflict(tmp_path: Path, monkeypatch) -> None:
    import subprocess

    from onlywhen.harness import installer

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

    monkeypatch.setattr(installer, "ensure_node", lambda progress=None: ("npm.cmd", tmp_path / "node"))
    monkeypatch.setattr(installer, "resolve_npm_registry", lambda: "https://registry.npmjs.org")
    monkeypatch.setattr(installer, "tools_root", lambda home=None: tmp_path / "tools")
    monkeypatch.setattr(installer.subprocess, "run", fake_run)
    rc, out = installer._install_via_managed_npm("opencode-ai", engine_name="opencode", upgrade=True)
    assert rc == 0
    assert "added 1 package" in out
    assert len(calls) == 3
    assert calls[0][0] == "npm.cmd" and "opencode-ai@latest" in calls[0]
    assert "uninstall" in calls[1] and "@opencode/cli" in calls[1]
    assert "--force" in calls[2] and "opencode-ai@latest" in calls[2]


def test_wechat_cli_doctor_only_probes_plugin_keys_and_uninstall_wipes_runtime(tmp_path: Path, capsys) -> None:
    import types

    from onlywhen.core.store import Store
    from onlywhen.plugins.wechat import WeChatPlugin
    from onlywhen.plugins.wechat.cli import cli_doctor, cli_import_key
    from onlywhen.plugins.wechat.reader import normalize_key_payload

    home = tmp_path / "home"
    store = Store(home / "userdata" / "onlywhen.sqlite3")
    cfg = types.SimpleNamespace(plugins={})
    wx = WeChatPlugin()

    # Decoy key outside plugins/wechat/keys must NEVER be probed by doctor
    decoy_key = tmp_path / "external_keymap.json"
    salt_hex = "a" * 32
    key_hex = "b" * 64
    decoy_key.write_text(json.dumps({"keys": {"msg": {"salt": salt_hex, "enc_key": key_hex}}}), encoding="utf-8")
    assert normalize_key_payload(json.loads(decoy_key.read_text(encoding="utf-8"))) == {salt_hex: key_hex}

    ctx = {"home": home, "store": store, "config": cfg, "server": None}
    rc = cli_doctor(types.SimpleNamespace(), ctx)
    assert rc == 0
    doc = json.loads(capsys.readouterr().out)
    assert doc["plugin_keys"] == []
    assert doc["next_step"] == "need_key_extraction"

    # Import key into plugins/wechat/keys/personal.json
    rc2 = cli_import_key(types.SimpleNamespace(account="personal", src=str(decoy_key), db_dir=""), ctx)
    assert rc2 == 0
    imp = json.loads(capsys.readouterr().out)
    assert imp["ok"] is True
    assert imp["entries"] == 1
    key_dest = home / "plugins" / "wechat" / "keys" / "personal.json"
    assert key_dest.is_file()

    # Doctor now sees only the plugin-managed key
    rc3 = cli_doctor(types.SimpleNamespace(), ctx)
    assert rc3 == 0
    doc2 = json.loads(capsys.readouterr().out)
    assert len(doc2["plugin_keys"]) == 1
    assert doc2["plugin_keys"][0]["account"] == "personal"

    # Create a dummy runtime cursor file and verify on_uninstall wipes both keys/ and runtime/
    rt_file = home / "plugins" / "wechat" / "runtime" / "state_personal.json"
    rt_file.parent.mkdir(parents=True, exist_ok=True)
    rt_file.write_text("{}", encoding="utf-8")
    wx.on_uninstall(store)
    assert not key_dest.exists()
    assert not rt_file.exists()
    assert store.get("wechat_accounts") == {}
