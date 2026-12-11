"""Wangda online-course progress monitor plugin (deterministic card renderer)."""

from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from typing import Any

from onlywhen.core.store import Store


class WangdaPlugin:
    name = "wangda"
    deterministic_kinds = frozenset({"wangda"})

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        return bool(plugin_cfg.get("enabled", False) and plugin_cfg.get("state_dir"))

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        state_file = Path(str(plugin_cfg["state_dir"])).expanduser() / "status.json"
        if not state_file.is_file():
            return 0
        try:
            data = json.loads(state_file.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            return 0
        ping_min = max(15, int(plugin_cfg.get("ping_min") or 60))
        last_ts = float(store.get("wangda_last_notify", 0) or 0)
        status = str(data.get("status") or "")
        if status not in ("stalled", "error", "done") and (now.timestamp() - last_ts) < ping_min * 60:
            return 0
        if status not in ("stalled", "error", "done"):
            return 0
        event_id = f"wangda:{status}:{now.strftime('%Y%m%d%H')}"
        added = store.enqueue(event_id, "wangda", data, now=now.timestamp())
        if added:
            store.put("wangda_last_notify", now.timestamp())
        return 1 if added else 0

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        ev = next((e for e in events if e["kind"] == "wangda"), None)
        if not ev:
            return None
        data = ev["data"]
        status = html.escape(str(data.get("status") or "unknown"))
        course = html.escape(str(data.get("course") or "当前课程"))
        remaining = data.get("remaining_hours")
        detail = html.escape(str(data.get("message") or ""))
        card = (
            '<div style="max-width:640px;width:100%;margin:0 auto;background:#ffffff;'
            'border:1px solid #e5e7eb;border-radius:14px;padding:24px;'
            "font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;\">"
            f'<div style="font-size:12px;color:#6b7280;margin-bottom:6px;">网大刷课监控 · {status}</div>'
            f'<h2 style="margin:0 0 12px;font-size:19px;font-weight:600;color:#111827;">{course}</h2>'
            + (f'<p style="margin:0 0 8px;font-size:15px;color:#1f2937;">剩余学时：{html.escape(str(remaining))} 小时</p>' if remaining is not None else "")
            + (f'<p style="margin:0;font-size:14px;color:#374151;">{detail}</p>' if detail else "")
            + "</div>"
        )
        return f"网大刷课：{data.get('status', '状态更新')}", card
