"""The judgment layer.

Deterministic code decides *whether there is something to consider*; this deep
module decides what to say, what to remember, and what to do next.  It may read
extra context via a 3-round read-only tool loop, while every write is executed
by validated code *after* the model emits its JSON decision envelope.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import time
import uuid
from typing import Any

from tomcat.agent.prompts import (
    HTML_MAIL_RULES,
    JUDGE_RULES,
    build_cert_prompt,
    build_digest_prompt,
    build_nap_prompt,
    build_proactive_prompt,
)
from tomcat.agent.runner import ModelRunner
from tomcat.config import Config
from tomcat.core.store import Store
from tomcat.scheduling.calendar_caldav import is_reminder_event
from tomcat.scheduling.reminders import ReminderService
from tomcat.scheduling.timers import TimerService

MUST_KINDS = frozenset({"mail", "nightly", "nap", "cert"})
MAX_TOOL_ROUNDS = 3
MAX_ACTIONS = 5
ALLOWED_ACTIONS = (
    "loop_add",
    "loop_close",
    "loop_snooze",
    "timer_create",
    "timer_update",
    "timer_cancel",
    "reminder_create",
)

SUBJECT_LINE_RE = re.compile(r"^\s*(?:主题|标题|subject)\s*[:：]\s*(.+?)\s*$", re.I)


def must_speak(events: list[dict[str, Any]]) -> bool:
    for event in events:
        if event["kind"] in MUST_KINDS:
            return True
        if event["kind"] == "upcoming" and is_reminder_event(event["data"]):
            return True
    return False


def event_digest_for_prompt(
    events: list[dict[str, Any]], *, per_body: int = 1000, max_items: int = 12
) -> list[dict[str, Any]]:
    slim: list[dict[str, Any]] = []
    for event in events:
        kind = event["kind"]
        data = dict(event["data"])
        if kind == "mail":
            items = [
                {
                    "from": item.get("from"),
                    "subject": item.get("subject"),
                    "date": item.get("date"),
                    "to": item.get("to"),
                    "attachments": item.get("attachments") or [],
                    "body": (item.get("body") or "")[:per_body],
                }
                for item in (data.get("items") or [])[:max_items]
            ]
            slim.append({"kind": kind, "account": data.get("account"), "items": items})
        else:
            slim.append({"kind": kind, "data": data})
    return slim


def derive_subject(events: list[dict[str, Any]], body: str = "", bot_name: str = "汤姆猫") -> str:
    mails = [i for e in events if e["kind"] == "mail" for i in e["data"].get("items", [])]
    if mails:
        if len(mails) == 1:
            return ("工作邮箱：" + (mails[0].get("subject") or "新邮件"))[:48]
        return f"工作邮箱：{len(mails)} 封新邮件"
    if any(e["kind"] == "nightly" for e in events):
        return "晚间小结"
    if any(e["kind"] == "nap" for e in events):
        return "午休后"
    if any(e["kind"] == "cert" for e in events):
        payload = next(e["data"] for e in events if e["kind"] == "cert")
        active = payload.get("active") or []
        if active:
            return ("今晚复习：" + active[0]["name"])[:48]
        nxt = payload.get("next_exam") or {}
        return f"距考试 {nxt.get('days_left', '')} 天"[:48]
    for event in events:
        if event["kind"] == "upcoming":
            summary = event["data"].get("summary") or "日程"
            return summary[:48] if is_reminder_event(event["data"]) else (summary + " 即将开始")[:48]
        if event["kind"] == "timer":
            return ("计时器：" + (event["data"].get("intent") or "到点"))[:48]
    plain = re.sub(r"<[^>]+>", " ", body or "").strip()
    first = plain.split("\n")[0].strip() if plain else ""
    return first[:24] or bot_name


def _loads_json_object(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw).rstrip("`").strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no json object")
    parsed = json.loads(raw[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("json root must be an object")
    return parsed


def _clean_subject(value: Any) -> str:
    text = str(value or "").strip().strip("《》“”\"'")
    text = re.sub(r"^(?:主题|标题|subject)\s*[:：]\s*", "", text, flags=re.I)
    return text[:60]


class Judge:
    """Deep decision module accepting explicit dependencies for full testability."""

    def __init__(
        self,
        config: Config,
        store: Store,
        runner: ModelRunner,
        timers: TimerService,
        reminders: ReminderService | None = None,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.runner = runner
        self.timers = timers
        self.reminders = reminders
        self.logger = logger

    def _iso(self, ts: float) -> str:
        return dt.datetime.fromtimestamp(ts, self.config.tz).isoformat(timespec="seconds")

    def read_memory_text(self, max_chars: int = 8000) -> str:
        path = self.config.secretary_memory_path
        if not path.is_file():
            return ""
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            return ""
        return "【秘书记忆】\n" + text[:max_chars]

    def _base_prompt(self, kinds: set[str]) -> str:
        p = self.config.persona
        if "nightly" in kinds:
            return build_digest_prompt(p)
        if "nap" in kinds:
            return build_nap_prompt(p)
        if "cert" in kinds:
            return build_cert_prompt(p)
        from tomcat.plugins import discover_plugins

        for plug in discover_plugins(plugins_dir=self.config.paths.plugins_dir):
            if plug.name in kinds:
                hint_fn = getattr(plug, "judge_prompt_hint", None)
                if callable(hint_fn):
                    hint = hint_fn(p)
                    if hint:
                        return str(hint)
        return build_proactive_prompt(p)

    def _system_prompt(self, events: list[dict[str, Any]]) -> str:
        kinds = {e["kind"] for e in events}
        parts = [
            self._base_prompt(kinds),
            JUDGE_RULES,
            HTML_MAIL_RULES,
            self.read_memory_text(8000),
        ]
        return "\n\n".join(part for part in parts if part)

    def _slim_loop(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "owner": row["owner"],
            "who": row["who"],
            "what": row["what"],
            "due": row["due"],
            "status": row["status"],
        }

    def _slim_interaction(self, row: dict[str, Any], chars: int = 300) -> dict[str, Any]:
        return {
            "ts": self._iso(row["ts"]),
            "channel": row["channel"],
            "direction": row["direction"],
            "subject": (row.get("subject") or "")[:120],
            "summary": (row.get("summary") or "")[:chars],
        }

    def build_situation(self, events: list[dict[str, Any]], now: dt.datetime) -> dict[str, Any]:
        recent = self.store.interactions_since(now.timestamp() - 2 * 86400, 24)
        decisions = [
            {
                "ts": self._iso(r["ts"]),
                "trigger": r["trigger_kind"],
                "decision": r["decision"],
                "reason": (r.get("reason") or "")[:200],
                "subject": r.get("message_subject") or "",
            }
            for r in reversed(self.store.recent_decisions(5))
        ]
        return {
            "now": now.isoformat(timespec="minutes"),
            "weekday": "一二三四五六日"[now.weekday()],
            "trigger": sorted({e["kind"] for e in events}),
            "events": event_digest_for_prompt(events, per_body=1000, max_items=12),
            "open_loops": [
                self._slim_loop(row)
                for row in self.store.loops(include_snoozed=False, now=now.timestamp())[:30]
            ],
            "recent": [self._slim_interaction(row) for row in recent],
            "last_decisions": decisions,
            "timers": self.timers.list(status="active", limit=20),
            "guardrails": {
                "must_speak": must_speak(events),
                "allowed_actions": list(ALLOWED_ACTIONS),
            },
            "profile": {"name": self.config.persona.bot_name},
        }

    def _run_read_tool(self, name: str, args: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
        ts = now.timestamp()
        try:
            if name == "search_history":
                query = str(args.get("query") or "").strip()
                days = max(1, min(int(args.get("days") or 14), 90))
                limit = max(1, min(int(args.get("limit") or 15), 30))
                since = ts - days * 86400
                rows = (
                    self.store.search_interactions(query, since=since, limit=limit)
                    if query
                    else self.store.interactions_since(since, limit=limit)
                )
                return {"ok": True, "data": [self._slim_interaction(r, 400) for r in rows]}
            if name == "recent_outbound":
                days = max(1, min(int(args.get("days") or 3), 30))
                limit = max(1, min(int(args.get("limit") or 15), 30))
                rows = self.store.recent_outbound(since=ts - days * 86400, limit=limit)
                return {
                    "ok": True,
                    "data": [
                        {
                            "ts": self._iso(r["ts"]),
                            "channel": r["channel"],
                            "subject": (r.get("subject") or "")[:120],
                            "summary": (r.get("summary") or "")[:400],
                        }
                        for r in reversed(rows)
                    ],
                }
            if name == "timer_list":
                status = args.get("status") or "active"
                return {"ok": True, "data": self.timers.list(status=status, limit=30)}
            return {"ok": False, "error": f"unknown tool: {name}"}
        except Exception as exc:
            return {"ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}

    def _tool_loop(
        self, system: str, packet: dict[str, Any], now: dt.datetime
    ) -> tuple[dict[str, Any] | None, int, str]:
        transcript = "情境包：\n" + json.dumps(packet, ensure_ascii=False)[:24000]
        rounds = 0
        for _ in range(MAX_TOOL_ROUNDS + 1):
            raw = self.runner.run(
                system,
                transcript + "\n\n请输出工具请求或最终决策信封。",
                budget=self.config.model.budget_sec,
            )
            try:
                data = _loads_json_object(raw)
            except Exception:
                repaired = self.runner.run(
                    system,
                    transcript
                    + "\n\n上一次输出不是合法 JSON。只输出一个 JSON 对象，要么是工具请求，要么是最终决策信封。",
                    budget=30,
                )
                try:
                    data = _loads_json_object(repaired)
                except Exception:
                    return None, rounds, "invalid_json"
            if data.get("tool") and not data.get("decision"):
                if rounds >= MAX_TOOL_ROUNDS:
                    return None, rounds, "tool_round_limit"
                name = str(data.get("tool"))
                raw_args = data.get("args")
                result = self._run_read_tool(name, raw_args if isinstance(raw_args, dict) else {}, now)
                transcript += (
                    "\n\n工具请求：" + json.dumps(data, ensure_ascii=False)
                    + "\n工具结果：" + json.dumps(result, ensure_ascii=False)[:8000]
                    + "\n\n请继续：还需要工具就再输出工具请求，否则输出最终决策信封。"
                )
                rounds += 1
                continue
            return data, rounds, ""
        return None, rounds, "tool_round_limit"

    def normalize(self, data: dict[str, Any], events: list[dict[str, Any]]) -> dict[str, Any]:
        if not isinstance(data, dict):
            raise ValueError("envelope must be an object")
        decision = str(data.get("decision") or "").strip().lower()
        message = data.get("message")
        html, subject = "", ""
        if isinstance(message, str):
            html = message.strip()
        elif isinstance(message, dict):
            html = str(message.get("html") or message.get("body") or "").strip()
            subject = _clean_subject(message.get("subject"))
        actions = data.get("actions") or []
        if not isinstance(actions, list):
            actions = []
        if decision not in ("speak", "silent", "act"):
            decision = "speak" if html else ("act" if actions else "silent")
        if decision == "act" and html:
            decision = "speak"
        if decision == "silent":
            html = ""
        reason = str(data.get("reason") or "").strip()[:500]
        if not subject:
            subject = derive_subject(events, html, self.config.persona.bot_name)
        return {
            "decision": decision,
            "reason": reason,
            "subject": subject,
            "html": html,
            "actions": actions[:MAX_ACTIONS],
        }

    def _execute_actions(
        self, actions: list[Any], now: dt.datetime
    ) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        for item in actions:
            if not isinstance(item, dict):
                results.append({"tool": "?", "ok": False, "error": "action must be an object"})
                continue
            name = str(item.get("tool") or "")
            args = item.get("args") if isinstance(item.get("args"), dict) else {}
            try:
                if name not in ALLOWED_ACTIONS:
                    raise ValueError(f"action not allowed: {name}")
                res = self._execute_one(name, args, now)
                results.append({"tool": name, "ok": True, "result": res})
            except Exception as exc:
                results.append(
                    {"tool": name, "ok": False, "error": f"{type(exc).__name__}: {str(exc)[:200]}"}
                )
        return results

    def _execute_one(self, name: str, args: dict[str, Any], now: dt.datetime) -> dict[str, Any]:
        ts = now.timestamp()
        if name == "loop_add":
            what = str(args.get("what") or "").strip()
            if not what:
                raise ValueError("loop_add.what is required")
            due = str(args.get("due") or "").strip()
            if due and not re.match(r"^\d{4}-\d{2}-\d{2}$", due):
                raise ValueError("due must be YYYY-MM-DD or empty")
            owner = str(args.get("owner") or "me")
            if owner not in ("me", "tom", "other"):
                owner = "me"
            key = self.store.upsert_loop(
                {
                    "owner": owner,
                    "who": str(args.get("who") or "")[:80],
                    "what": what[:300],
                    "due": due or None,
                    "source": "judge",
                },
                now=ts,
            )
            return {"id": key}
        if name == "loop_close":
            key = str(args.get("id") or "")
            with self.store.connect() as db:
                row = db.execute(
                    "SELECT id FROM open_loops WHERE id=? AND status='open'", (key,)
                ).fetchone()
            if not row:
                raise ValueError(f"open loop not found: {key}")
            self.store.close_loop(key, str(args.get("why") or "judge")[:200], now=ts)
            return {"id": key, "status": "closed"}
        if name == "loop_snooze":
            key = str(args.get("id") or "")
            hours = int(args.get("hours") or 24)
            if not 1 <= hours <= 168:
                raise ValueError("hours must be 1..168")
            with self.store.connect() as db:
                cur = db.execute(
                    "UPDATE open_loops SET snooze_until=?, updated=? WHERE id=? AND status='open'",
                    (ts + hours * 3600, ts, key),
                )
                if cur.rowcount == 0:
                    raise ValueError(f"open loop not found: {key}")
            return {"id": key, "snooze_hours": hours}
        if name == "timer_create":
            return self.timers.create(
                at=args.get("at"),
                repeat=str(args.get("repeat") or ""),
                intent=str(args.get("intent") or ""),
                reason=str(args.get("reason") or ""),
                created_by="judge",
                now=ts,
            )
        if name == "timer_update":
            return self.timers.update(
                str(args.get("id") or ""),
                now=ts,
                at=args.get("at"),
                repeat=args.get("repeat"),
                intent=args.get("intent"),
                reason=args.get("reason"),
                status=args.get("status"),
            )
        if name == "timer_cancel":
            return self.timers.cancel(str(args.get("id") or ""), now=ts)
        if name == "reminder_create":
            if self.reminders is None:
                raise RuntimeError("reminder service not configured")
            return self.reminders.create(
                title=str(args.get("title") or args.get("summary") or ""),
                at=str(args.get("at") or ""),
                note=str(args.get("note") or ""),
                lead_min=int(args.get("lead_min") or 15),
                now=now,
            )
        raise ValueError(f"unknown action: {name}")

    def _fallback_compose(self, events: list[dict[str, Any]], why: str) -> str:
        if self.logger:
            self.logger.warning("judge_fallback reason=%s", why)
        subject = derive_subject(events, "", self.config.persona.bot_name)
        prompt = (
            self._base_prompt({e["kind"] for e in events})
            + "\n\n第一行输出「主题：……」，空一行后输出正文 HTML。\n\n"
            + HTML_MAIL_RULES
        )
        try:
            raw = self.runner.run(
                prompt,
                json.dumps(event_digest_for_prompt(events), ensure_ascii=False)[:16000],
                budget=self.config.model.budget_sec,
            ).strip()
            if raw and raw != "[SILENT]":
                return raw
        except Exception as exc:
            if self.logger:
                self.logger.error("fallback_compose_failed: %s", exc)
        # Guaranteed non-silent fallback for must_speak events
        summary = json.dumps(event_digest_for_prompt(events, per_body=300, max_items=5), ensure_ascii=False)
        return f"主题：{subject}\n\n<p>收到需要关注的新事项，详情如下：</p><pre>{summary[:1200]}</pre>"

    def _log_decision(
        self,
        *,
        events: list[dict[str, Any]],
        envelope: dict[str, Any] | None,
        results: list[dict[str, Any]],
        elapsed_ms: int,
        trigger: str,
        now: dt.datetime,
        error: str = "",
    ) -> None:
        event_ids = [e["id"] for e in events]
        report_id = ""
        if event_ids:
            with self.store.connect() as db:
                row = db.execute("SELECT report_id FROM events WHERE id=?", (event_ids[0],)).fetchone()
                report_id = (row["report_id"] or "") if row else ""
        self.store.record_decision(
            decision_id="dec:" + uuid.uuid4().hex[:16],
            ts=now.timestamp(),
            trigger_kind=trigger,
            event_ids=event_ids,
            report_id=report_id,
            decision=(envelope or {}).get("decision", "error"),
            reason=(envelope or {}).get("reason", ""),
            actions=results,
            message_subject=(envelope or {}).get("subject", ""),
            model=self.config.model.model,
            elapsed_ms=elapsed_ms,
            error=error,
        )

    def decide(self, events: list[dict[str, Any]], *, now: dt.datetime | None = None) -> str:
        ref = now or dt.datetime.now(self.config.tz)
        started = time.monotonic()
        kinds = "+".join(sorted({e["kind"] for e in events}))
        system = self._system_prompt(events)
        packet = self.build_situation(events, ref)
        envelope_raw, _rounds, error = self._tool_loop(system, packet, ref)
        elapsed_ms = int((time.monotonic() - started) * 1000)

        if envelope_raw is None:
            self._log_decision(
                events=events, envelope=None, results=[], elapsed_ms=elapsed_ms,
                trigger=kinds, now=ref, error=error or "no_envelope",
            )
            return self._fallback_compose(events, error or "no_envelope")

        try:
            envelope = self.normalize(envelope_raw, events)
        except Exception as exc:
            self._log_decision(
                events=events, envelope=None, results=[], elapsed_ms=elapsed_ms,
                trigger=kinds, now=ref, error=f"normalize: {exc}",
            )
            return self._fallback_compose(events, "normalize")

        results = self._execute_actions(envelope["actions"], ref)
        if must_speak(events) and (envelope["decision"] == "silent" or not envelope["html"]):
            logged = dict(envelope)
            logged["decision"] = "forced_speak"
            self._log_decision(
                events=events, envelope=logged, results=results, elapsed_ms=elapsed_ms,
                trigger=kinds, now=ref, error="forced_speak",
            )
            return self._fallback_compose(events, "forced_speak")

        self._log_decision(
            events=events, envelope=envelope, results=results, elapsed_ms=elapsed_ms,
            trigger=kinds, now=ref, error=error,
        )
        if not envelope["html"]:
            return "[SILENT]"
        return f"主题：{envelope['subject'] or self.config.persona.bot_name}\n\n{envelope['html']}"

    def preview(self, events: list[dict[str, Any]], *, now: dt.datetime | None = None) -> dict[str, Any]:
        """Dry-run judgment without executing actions or writing to the decision log."""
        ref = now or dt.datetime.now(self.config.tz)
        started = time.monotonic()
        system = self._system_prompt(events)
        packet = self.build_situation(events, ref)
        envelope_raw, rounds, error = self._tool_loop(system, packet, ref)
        out: dict[str, Any] = {
            "ok": envelope_raw is not None,
            "error": error,
            "tool_rounds": rounds,
            "elapsed_ms": int((time.monotonic() - started) * 1000),
            "must_speak": must_speak(events),
        }
        if envelope_raw is not None:
            try:
                out["envelope"] = self.normalize(envelope_raw, events)
            except Exception as exc:
                out["ok"] = False
                out["error"] = f"normalize: {exc}"
        return out
