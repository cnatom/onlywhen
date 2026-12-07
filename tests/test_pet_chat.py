"""Tests for bidirectional Pet Chat persistence and generic quote metadata."""

from __future__ import annotations

from pathlib import Path

from tomcat.core.store import Store


def test_pet_messages_store_with_quote_metadata(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite3")

    quote = {
        "source": "wechat",
        "source_label": "微信",
        "context": "评审群",
        "sender": "张三",
        "snippet": "明天上午 10:00 的评审提前到 9:30 了",
        "account": "工作号",
    }
    m1 = store.add_pet_message(
        "pet",
        "明天评审提前半小时到 9:30 了，要我帮你记成待办吗？",
        title="评审群 · 工作号",
        quote=quote,
        ts=1000.0,
    )
    m2 = store.add_pet_message("user", "帮我记成待办吧", ts=1005.0, msg_id="u-1")
    # Idempotent duplicate insert should not create a second row
    store.add_pet_message("user", "帮我记成待办吧", ts=1005.0, msg_id="u-1")
    m3 = store.add_pet_message("pet", "好的，已经帮你记好了。", ts=1006.0)

    history = store.list_pet_messages(limit=20)
    assert [m["id"] for m in history] == [m1["id"], m2["id"], m3["id"]]
    assert history[0]["quote"]["source_label"] == "微信"
    assert history[0]["quote"]["sender"] == "张三"
    assert history[1]["role"] == "user"
    assert history[1]["quote"] is None
    assert history[2]["text"] == "好的，已经帮你记好了。"


def test_loop_archive_restore_and_permanent_delete(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.sqlite3")
    lid = store.upsert_loop({"owner": "me", "who": "张三", "what": "确认合同", "due": None, "source": "wechat"})
    assert len(store.loops()) == 1
    assert store.close_loop(lid, "dashboard") is True
    assert len(store.loops()) == 0
    assert [x["id"] for x in store.list_closed_loops()] == [lid]

    assert store.reopen_loop(lid) is True
    assert [x["id"] for x in store.loops()] == [lid]
    assert store.list_closed_loops() == []

    assert store.close_loop(lid, "dashboard") is True
    assert store.delete_loop(lid) is True
    assert store.list_closed_loops() == []


def test_plugin_marketplace_catalog_and_install(tmp_path: Path) -> None:
    from tomcat.plugins.catalog import install_marketplace_plugin, list_marketplace

    store = Store(tmp_path / "state.sqlite3")
    items = list_marketplace(installed_ids={"email", "wechat"}, enabled_ids={"wechat"})
    assert any(x["id"] == "feishu" and not x["installed"] for x in items)

    code, resp = install_marketplace_plugin("feishu", store=store)
    assert code == 200 and resp["ok"] is True
    assert "feishu" in (store.get("installed_plugins") or [])


def test_engine_vision_detection_and_pet_message_images(tmp_path: Path) -> None:
    from tomcat.harness.catalog import describe_model_type, infer_model_vision

    assert infer_model_vision("qwen-vl-max") is True
    assert infer_model_vision("gpt-4o-mini") is True
    assert infer_model_vision("deepseek-v4.1-flash") is False
    vis, mtype, _ = describe_model_type("qwen-vl-max")
    assert vis is True and "看图" in mtype

    store = Store(tmp_path / "state.sqlite3")
    saved = store.add_pet_message("user", "看看这张图", images=["/api/media/img_1.jpg"])
    assert saved["images"] == ["/api/media/img_1.jpg"]
    listed = store.list_pet_messages(limit=5)
    assert listed[0]["images"] == ["/api/media/img_1.jpg"]
