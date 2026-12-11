"""Seed realistic veteran-user data inside the isolated E2E Docker sandbox."""
from __future__ import annotations

import os
import time
from pathlib import Path

from onlywhen.core.store import Store


def main() -> None:
    home = Path(os.environ.get("ONLYWHEN_HOME", "/data/onlywhen-veteran"))
    home.mkdir(parents=True, exist_ok=True)
    mem_dir = home / "memories"
    mem_dir.mkdir(parents=True, exist_ok=True)

    # 1. Seed realistic long-term memory
    (mem_dir / "SECRETARY.md").write_text(
        "# 长期记忆\n\n"
        "- 习惯在工作日上午集中处理邮件，重要会议前希望提前 30 分钟提醒。\n"
        "- 周五下午 15:00 有产品周会（演示数据）。\n",
        encoding="utf-8",
    )

    # 2. Seed SQLite store using unified config path (<home>/userdata/onlywhen.sqlite3)
    from onlywhen.config import load_config

    cfg = load_config(home=home)
    cfg.paths.db_path.parent.mkdir(parents=True, exist_ok=True)
    store = Store(cfg.paths.db_path)
    now = time.time()

    # Veteran user has explicitly installed the optional WeChat plugin
    from onlywhen.harness.status_manager import update_harness_selection

    store.put("installed_plugins", ["wechat"])
    update_harness_selection(store, provider="codex")
    store.put(
        "sandbox_harnesses",
        {
            "codex": {
                "installed": True,
                "version": "codex-cli 0.147.0",
                "latest_version": "0.174.0",
                "account_label": "demo@example.com",
                "account_plan": "Plus",
                "default_model": "gpt-6.2-sol",
                "default_reasoning": "low",
                "models": [
                    {"id": "gpt-6.2-sol", "vision": True},
                    {"id": "gpt-6.1-sol", "vision": True},
                    {"id": "gpt-5.6-luna", "vision": False},
                ],
            },
            "opencode": {
                "installed": True,
                "default_model": "deepseek-v4.1-flash",
                "default_reasoning": "",
                "models": [
                    {"id": "deepseek-v4.1-flash", "vision": True},
                ],
            },
        },
    )

    store.put(
        "email_inboxes",
        [
            {
                "id": "inbox:primary",
                "label": "工作邮箱",
                "email": "work@example.com",
                "imap_host": "imap.example.com",
                "imap_port": 993,
                "enabled": True,
                "builtin": True,
            },
            {
                "id": "inbox:icloud_demo",
                "label": "个人邮箱",
                "email": "demo@icloud.com",
                "imap_host": "imap.mail.me.com",
                "imap_port": 993,
                "preset": "icloud",
                "enabled": True,
                "has_password": True,
            },
        ],
    )
    store.put(
        "email_targets",
        [
            {
                "id": "target:primary",
                "label": "默认提醒邮箱",
                "email": "notify@icloud.com",
                "smtp_host": "smtp.mail.me.com",
                "smtp_port": 587,
                "frequency": "urgent",
                "include_actions": True,
                "enabled": True,
                "builtin": True,
            }
        ],
    )
    store.put(
        "wechat_accounts",
        {
            "wx_work_demo": {
                "id": "wx_work_demo",
                "label": "工作号",
                "device": "sandbox-host",
                "status": "online",
                "last_seen": now,
                "count": 12,
            }
        },
    )
    # Mark local share relay configured so veteran persona exercises the ready share toggle
    from onlywhen.relay import PAIRING_META_KEY

    store.put(
        PAIRING_META_KEY,
        {
            "role": "brain",
            "room_id": "demo000011112222",
            "secret": "demo_secret_only_for_sandbox",
            "relay_url": "https://relay.sandbox.invalid",
            "direct_url": "http://127.0.0.1:18899",
        },
    )
    store.put("pet_mode", "silent")
    store.add_pet_message("pet", "上午好，今天有一封来自产品团队的紧急邮件需要确认。", title="OnlyWhen")
    store.add_pet_message("user", "收到，我下午两点处理。", title="你")

    # Seed realistic decisions (important / silent / archived)
    store.enqueue(
        "ev_demo_urgent_1",
        "email",
        {
            "sender": "Alex Chen",
            "subject": "Q4 版本发布时间确认",
            "text": "请今天下班前确认最终发布窗口，方便安排测试资源。",
        },
        now=now - 600,
    )
    store.record_decision(
        decision_id="dec_demo_urgent_1",
        ts=now - 590,
        trigger_kind="email",
        event_ids=["ev_demo_urgent_1"],
        report_id="rep_demo_1",
        decision="speak",
        reason="Alex 请求今天下班前确认 Q4 版本发布窗口",
        actions=[{"type": "reply", "label": "确认发布时间"}],
        message_subject="Q4 版本发布时间确认",
        model="sandbox-demo",
        elapsed_ms=120,
    )
    store.enqueue(
        "ev_demo_silent_1",
        "wechat",
        {
            "sender": "周末徒步群",
            "chat": "周末徒步群",
            "text": "大家周末去不去爬山呀？",
        },
        now=now - 1800,
    )
    store.record_decision(
        decision_id="dec_demo_silent_1",
        ts=now - 1790,
        trigger_kind="wechat",
        event_ids=["ev_demo_silent_1"],
        report_id="rep_demo_2",
        decision="silent",
        reason="周末徒步群闲聊爬山计划，无需立即打扰",
        actions=[],
        message_subject="周末徒步群",
        model="sandbox-demo",
        elapsed_ms=80,
    )
    print(f"[seed_veteran] Seeded veteran sandbox at {home}")


if __name__ == "__main__":
    main()
