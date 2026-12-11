"""Tests for plugin-owned Web UI and scoped plugin API protocol."""

from __future__ import annotations

from pathlib import Path

from onlywhen.core.store import Store
from onlywhen.plugins.base import plugin_metadata, plugin_ui_dir
from onlywhen.plugins.wechat import WeChatPlugin, record_wechat_account_seen, upsert_wechat_account


def test_wechat_plugin_exposes_ui_and_scoped_api(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite3")
    upsert_wechat_account(store, account_id="work", label="工作号", device="mac")
    record_wechat_account_seen(store, account_id="work", label="工作号", device="mac")
    plug = WeChatPlugin()

    ui_dir = plugin_ui_dir(plug)
    assert ui_dir is not None
    assert (ui_dir / "index.html").is_file()

    meta = plugin_metadata(plug, store=store, plugin_cfg={"enabled": True}, enabled=True)
    assert meta["name"] == "wechat"
    assert meta["has_ui"] is True
    assert meta["ui_url"] == "/plugins/wechat/ui/"
    assert meta["config_mode"] == "prompt"
    assert len(meta["accounts"]) == 1
    assert meta["accounts"][0]["id"] == "work"

    status, data = plug.handle_api(
        "config",
        "GET",
        {},
        {"store": store, "plugin_cfg": {}, "ingest_url": "http://127.0.0.1:18790/api/events/ingest"},
    )
    assert status == 200
    assert data["ok"] is True
    assert "SKILL.md" in data["setup_prompt"]
    assert "\n" not in data["setup_prompt"]
    assert data["local_skill_url"] == "/plugins/wechat/skill.md"
    skill_text = plug.get_skill_path().read_text(encoding="utf-8")
    assert "解码" in skill_text
    assert "plugin wechat doctor" in skill_text
    assert "plugin wechat import-key" in skill_text
    assert "plugin wechat register" in skill_text
    assert "plugin wechat verify" in skill_text
    assert data["accounts"][0]["label"] == "工作号"

    # Account CRUD via plugin API
    s2, d2 = plug.handle_api(
        "accounts/save", "POST", {"id": "personal", "label": "个人号", "device": "win"}, {"store": store}
    )
    assert s2 == 200 and d2["ok"] is True
    assert len(plug.get_accounts(store, {})) == 2

    s3, d3 = plug.handle_api("accounts/delete", "POST", {"id": "work"}, {"store": store})
    assert s3 == 200 and d3["ok"] is True
    remaining = plug.get_accounts(store, {})
    assert [a["id"] for a in remaining] == ["personal"]
