"""WeChat local memory DB patrol plugin (routed through Judge for signal filtering)."""

from __future__ import annotations

import datetime as dt
import sqlite3
from pathlib import Path
from typing import Any

from tomcat.core.store import Store

SIGNAL_WORDS = (
    "明天", "后天", "今天", "今晚", "下周", "本周", "截止", "ddl", "deadline",
    "会议", "开会", "评审", "汇报", "提交", "审批", "报销", "出差", "请假",
    "提醒", "帮我", "麻烦", "尽快", "确认", "回复", "发我", "地址", "几点",
    "安排", "约", "材料", "签字", "盖章", "合同", "付款", "发票", "体检", "考试",
)


class WeChatPlugin:
    name = "wechat"
    deterministic_kinds: frozenset[str] = frozenset()

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        return bool(plugin_cfg.get("enabled", False) and plugin_cfg.get("db_path"))

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        db_path = Path(str(plugin_cfg["db_path"])).expanduser()
        if not db_path.is_file():
            return 0
        last_ts = float(store.get("wechat_last_ts", 0) or (now.timestamp() - 3600))
        con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
        con.row_factory = sqlite3.Row
        try:
            rows = con.execute(
                "SELECT id, ts, chat, sender, content FROM messages WHERE ts>? ORDER BY ts LIMIT 100",
                (last_ts,),
            ).fetchall()
        except sqlite3.OperationalError:
            return 0
        finally:
            con.close()
        if not rows:
            return 0
        max_ts = max(float(r["ts"]) for r in rows)
        signals = [
            {
                "chat": r["chat"],
                "sender": r["sender"],
                "content": str(r["content"] or "")[:300],
                "ts": r["ts"],
            }
            for r in rows
            if any(w in str(r["content"] or "").lower() for w in SIGNAL_WORDS)
        ]
        store.put("wechat_last_ts", max_ts)
        if not signals:
            return 0
        event_id = f"wechat:{int(max_ts)}"
        added = store.enqueue(event_id, "wechat", {"messages": signals[:20]}, now=now.timestamp())
        return 1 if added else 0

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        return None  # Routed through Judge
