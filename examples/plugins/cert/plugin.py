"""Daily certification exam study reminder plugin (routed through Judge)."""

from __future__ import annotations

import datetime as dt
from typing import Any


class Plugin:
    name = "cert"
    deterministic_kinds: frozenset[str] = frozenset()
    must_speak_kinds = frozenset({"cert"})

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        return bool(plugin_cfg.get("enabled", False) and plugin_cfg.get("exams"))

    def collect(self, store: Any, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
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

    def judge_prompt_hint(self, persona: Any) -> str:
        return (
            f"你在给{persona.user_name}写每天固定的考证复习提醒。\n"
            "数据里 active 是今天正在复习的科目，next_exam 是最近一场考试，都带距考试天数和今晚的 focus。\n"
            "用 1–2 句话说清：今天复习哪门、距考试还有多少天、今晚的最小动作是什么。不列清单、不喊口号。\n"
            "如果 next_exam 的天数小于等于 7，末尾加一句该办的事（预约、打印准考证、看考场），只按数据说，不要编造。\n"
            "如果某门 days_left 为 0，改成考试提醒，说清几点、考什么、带证件。总长不超过 120 字。"
        )

    def derive_subject(self, events: list[dict[str, Any]]) -> str | None:
        payload = next((e["data"] for e in events if e["kind"] == "cert"), None)
        if payload is None:
            return None
        active = payload.get("active") or []
        if active:
            return "今晚复习：" + str(active[0]["name"])
        nxt = payload.get("next_exam") or {}
        return f"距考试 {nxt.get('days_left', '')} 天"
