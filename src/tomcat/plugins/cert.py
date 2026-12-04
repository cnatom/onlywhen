"""Daily certification exam study reminder plugin (routed through Judge)."""

from __future__ import annotations

import datetime as dt
from typing import Any

from tomcat.core.store import Store


class CertPlugin:
    name = "cert"
    deterministic_kinds: frozenset[str] = frozenset()

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        return bool(plugin_cfg.get("enabled", False) and plugin_cfg.get("exams"))

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        target_hhmm = str(plugin_cfg.get("time") or "19:30")
        today = now.strftime("%Y-%m-%d")
        if now.strftime("%H:%M") < target_hhmm:
            return 0
        if store.get("cert_last_day") == today:
            return 0
        exams_out: list[dict[str, Any]] = []
        for exam in plugin_cfg.get("exams") or []:
            try:
                exam_date = dt.date.fromisoformat(str(exam["date"]))
            except Exception:
                continue
            days_left = (exam_date - now.date()).days
            if days_left < 0:
                continue
            exams_out.append(
                {
                    "name": str(exam.get("name") or ""),
                    "date": str(exam["date"]),
                    "exam_time": str(exam.get("exam_time") or ""),
                    "days_left": days_left,
                    "focus": str(exam.get("focus") or ""),
                }
            )
        if not exams_out:
            return 0
        exams_out.sort(key=lambda e: e["days_left"])
        payload = {"date": today, "active": exams_out[:2], "next_exam": exams_out[0]}
        added = store.enqueue(f"cert:{today}", "cert", payload, now=now.timestamp())
        store.put("cert_last_day", today)
        return 1 if added else 0

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        return None  # Routed through Judge (must_speak)
