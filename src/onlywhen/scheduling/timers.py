"""Agent-managed SQLite timers.

One OS-level scheduler wakes OnlyWhen every 5 minutes; all finer-grained
scheduling lives in SQLite rows so prompt-injected input can never create an
OS scheduled task.
"""

from __future__ import annotations

import datetime as dt
import json
import re
import time
import uuid
from typing import Any

from onlywhen.core.store import Store

MAX_ACTIVE = 200
MAX_HORIZON_DAYS = 365
MIN_EVERY_MIN = 15

WEEKDAYS = {
    "mon": 0, "tue": 1, "wed": 2, "thu": 3, "fri": 4, "sat": 5, "sun": 6,
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
    "一": 0, "二": 1, "三": 2, "四": 3, "五": 4, "六": 5, "日": 6,
    "1": 0, "2": 1, "3": 2, "4": 3, "5": 4, "6": 5, "7": 6,
}


class TimerError(ValueError):
    pass


def parse_repeat(repeat: str) -> tuple[str, Any]:
    text = (repeat or "").strip().lower()
    if text in ("", "once", "one", "单次"):
        return ("once", None)
    match = re.match(r"^(daily|每天|每日)\s+(\d{1,2}):(\d{2})$", text)
    if match:
        return ("daily", (int(match.group(2)), int(match.group(3))))
    match = re.match(r"^(weekdays|工作日)\s+(\d{1,2}):(\d{2})$", text)
    if match:
        return ("weekdays", (int(match.group(2)), int(match.group(3))))
    match = re.match(r"^(weekly|每周)\s*([a-z一二三四五六日0-9]+)\s+(\d{1,2}):(\d{2})$", text)
    if match:
        day = WEEKDAYS.get(match.group(2))
        if day is None:
            raise TimerError("unknown weekday: " + match.group(2))
        return ("weekly", (day, int(match.group(3)), int(match.group(4))))
    match = re.match(r"^(every|每)\s*(\d+)\s*(m|min|分钟|h|小时)$", text)
    if match:
        value, unit = int(match.group(2)), match.group(3)
        minutes = value if unit.startswith(("m", "分")) else value * 60
        if minutes < MIN_EVERY_MIN:
            raise TimerError(f"recurring interval must be >= {MIN_EVERY_MIN} minutes")
        return ("every", minutes)
    raise TimerError("unsupported repeat: " + repeat)


class TimerService:
    """Deep module managing SQLite timers and idempotent due-timer collection."""

    def __init__(self, store: Store, tz: dt.timezone = dt.timezone(dt.timedelta(hours=8))) -> None:
        self.store = store
        self.tz = tz

    def _iso(self, ts: float) -> str:
        return dt.datetime.fromtimestamp(ts, self.tz).isoformat(timespec="minutes")

    def parse_at(self, value: str) -> float:
        text = (value or "").strip().replace("/", "-")
        if "T" in text:
            text = text.replace("T", " ")
        if not re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}", text):
            raise TimerError("time must look like YYYY-MM-DD HH:MM")
        try:
            when = dt.datetime.strptime(text[:16], "%Y-%m-%d %H:%M").replace(tzinfo=self.tz)
        except ValueError as exc:
            raise TimerError(f"invalid time: {value}") from exc
        return when.timestamp()

    def next_after(self, repeat: str, after: float) -> float | None:
        kind, spec = parse_repeat(repeat)
        if kind == "once":
            return None
        if kind == "every":
            return after + spec * 60
        base = dt.datetime.fromtimestamp(after, self.tz)
        if kind in ("daily", "weekdays"):
            hour, minute = spec
            candidate = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            for _ in range(10):
                if candidate.timestamp() <= after:
                    candidate += dt.timedelta(days=1)
                    continue
                if kind == "weekdays" and candidate.weekday() >= 5:
                    candidate += dt.timedelta(days=1)
                    continue
                return candidate.timestamp()
            raise TimerError("cannot find next daily occurrence")
        if kind == "weekly":
            day, hour, minute = spec
            candidate = base.replace(hour=hour, minute=minute, second=0, microsecond=0)
            for _ in range(15):
                if candidate.weekday() != day or candidate.timestamp() <= after:
                    candidate += dt.timedelta(days=1)
                    continue
                return candidate.timestamp()
            raise TimerError("cannot find next weekly occurrence")
        raise TimerError("unsupported repeat")

    def _validate_window(self, ts: float, now: float) -> None:
        if ts <= now + 30:
            raise TimerError("timer must be in the future")
        if ts > now + MAX_HORIZON_DAYS * 86400:
            raise TimerError(f"timer is more than {MAX_HORIZON_DAYS} days away")

    def _active_count(self, exclude: str | None = None) -> int:
        with self.store.connect() as db:
            if exclude:
                row = db.execute(
                    "SELECT COUNT(*) FROM timers WHERE status='active' AND id!=?", (exclude,)
                ).fetchone()
            else:
                row = db.execute("SELECT COUNT(*) FROM timers WHERE status='active'").fetchone()
        return int(row[0])

    def create(
        self,
        *,
        at: str | None = None,
        repeat: str = "",
        intent: str = "",
        reason: str = "",
        created_by: str = "agent",
        max_fires: int | None = None,
        grace_sec: int = 7200,
        now: float | None = None,
    ) -> dict[str, Any]:
        ts = time.time() if now is None else now
        intent = (intent or "").strip()
        if not intent:
            raise TimerError("intent is required")
        if len(intent) > 500:
            raise TimerError("intent is too long")
        kind, _ = parse_repeat(repeat)
        if at:
            next_at = self.parse_at(at)
            if next_at <= ts and kind != "once":
                nxt = self.next_after(repeat, ts)
                if nxt is None:
                    raise TimerError("timer must be in the future")
                next_at = nxt
            self._validate_window(next_at, ts)
        else:
            if kind == "once":
                raise TimerError("one-off timer needs an explicit time")
            nxt = self.next_after(repeat or "daily 09:00", ts)
            if nxt is None:
                raise TimerError("one-off timer needs an explicit time")
            next_at = nxt
            self._validate_window(next_at, ts)
        if self._active_count() >= MAX_ACTIVE:
            raise TimerError(f"too many active timers (max {MAX_ACTIVE})")
        timer_id = "timer:" + uuid.uuid4().hex[:12]
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO timers(id,created,updated,next_at,repeat_rule,action,payload,reason,"
                "created_by,status,last_fired,fires,max_fires,grace_sec) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    timer_id, ts, ts, next_at, repeat or "once", "agent_turn",
                    intent, (reason or "")[:300], created_by, "active", 0, 0,
                    max_fires, int(grace_sec),
                ),
            )
        return {"id": timer_id, "next_at": self._iso(next_at), "repeat": repeat or "once"}

    def update(self, timer_id: str, *, now: float | None = None, **fields: Any) -> dict[str, Any]:
        allowed = {"next_at", "repeat_rule", "payload", "reason", "status", "max_fires", "grace_sec"}
        values: dict[str, Any] = {}
        ts = time.time() if now is None else now
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM timers WHERE id=?", (timer_id,)).fetchone()
            if not row:
                raise TimerError("timer not found")
            if fields.get("at"):
                parsed = self.parse_at(fields["at"])
                self._validate_window(parsed, ts)
                values["next_at"] = parsed
            if fields.get("repeat") is not None:
                parse_repeat(fields["repeat"])
                values["repeat_rule"] = fields["repeat"] or "once"
                if not fields.get("at"):
                    nxt = self.next_after(values["repeat_rule"], ts)
                    if nxt is None:
                        raise TimerError("one-off timer needs an explicit time")
                    self._validate_window(nxt, ts)
                    values["next_at"] = nxt
            if fields.get("intent") is not None:
                intent = str(fields["intent"]).strip()
                if not intent:
                    raise TimerError("intent is required")
                values["payload"] = intent[:500]
            if fields.get("reason") is not None:
                values["reason"] = str(fields["reason"])[:300]
            if fields.get("status") is not None:
                status = str(fields["status"])
                if status not in ("active", "paused", "cancelled", "done"):
                    raise TimerError("invalid status")
                values["status"] = status
                if status == "active" and row["next_at"] <= ts:
                    nxt = self.next_after(row["repeat_rule"], ts)
                    if nxt:
                        values["next_at"] = nxt
            if fields.get("max_fires") is not None:
                values["max_fires"] = int(fields["max_fires"])
            if fields.get("grace_sec") is not None:
                values["grace_sec"] = int(fields["grace_sec"])
            if not values.keys() <= allowed:
                raise TimerError("invalid timer fields")
            values["updated"] = ts
            cols = ",".join(f"{k}=?" for k in values)
            db.execute(f"UPDATE timers SET {cols} WHERE id=?", (*values.values(), timer_id))
        return self.list(status=None, limit=1, timer_id=timer_id)[0]

    def cancel(self, timer_id: str, *, now: float | None = None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        with self.store.connect() as db:
            cur = db.execute(
                "UPDATE timers SET status='cancelled', updated=? WHERE id=? AND status!='cancelled'",
                (ts, timer_id),
            )
            if cur.rowcount == 0:
                raise TimerError("timer not found or already cancelled")
        return {"id": timer_id, "status": "cancelled"}

    def list(
        self,
        *,
        status: str | None = None,
        limit: int = 50,
        timer_id: str | None = None,
    ) -> list[dict[str, Any]]:
        with self.store.connect() as db:
            if timer_id:
                rows = db.execute("SELECT * FROM timers WHERE id=?", (timer_id,)).fetchall()
            elif status:
                rows = db.execute(
                    "SELECT * FROM timers WHERE status=? ORDER BY next_at LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = db.execute(
                    "SELECT * FROM timers ORDER BY CASE status WHEN 'active' THEN 0 ELSE 1 END, "
                    "next_at LIMIT ?",
                    (limit,),
                ).fetchall()
        out = []
        for row in rows:
            item = dict(row)
            item["next_at_iso"] = self._iso(item["next_at"]) if item.get("next_at") else ""
            out.append(item)
        return out

    def collect(self, *, now: float | None = None) -> int:
        """Enqueue due timers idempotently.  Returns count of newly enqueued events."""
        ts = time.time() if now is None else now
        added = 0
        with self.store.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            rows = db.execute(
                "SELECT * FROM timers WHERE status='active' AND next_at<=? ORDER BY next_at LIMIT 20",
                (ts,),
            ).fetchall()
            for row in rows:
                scheduled = float(row["next_at"])
                late = ts - scheduled
                repeat = row["repeat_rule"] or "once"
                missed = late > int(row["grace_sec"] or 7200)
                seen = db.execute(
                    "SELECT 1 FROM timer_runs WHERE timer_id=? AND scheduled_at=?",
                    (row["id"], scheduled),
                ).fetchone()
                if seen:
                    nxt = self.next_after(repeat, ts)
                    if nxt:
                        db.execute(
                            "UPDATE timers SET next_at=?, updated=? WHERE id=?",
                            (nxt, ts, row["id"]),
                        )
                    else:
                        db.execute(
                            "UPDATE timers SET status='done', updated=? WHERE id=?",
                            (ts, row["id"]),
                        )
                    continue
                fires = int(row["fires"] or 0) + 1
                max_fires = row["max_fires"]
                done = repeat in ("", "once") or (max_fires is not None and fires >= int(max_fires))
                if missed and repeat not in ("", "once"):
                    db.execute(
                        "INSERT INTO timer_runs(timer_id,scheduled_at,fired_at,status) "
                        "VALUES (?,?,?,'missed')",
                        (row["id"], scheduled, ts),
                    )
                    nxt = self.next_after(repeat, ts)
                    if nxt:
                        db.execute(
                            "UPDATE timers SET next_at=?, last_fired=?, fires=?, updated=? WHERE id=?",
                            (nxt, ts, fires, ts, row["id"]),
                        )
                    else:
                        db.execute(
                            "UPDATE timers SET status='done', last_fired=?, fires=?, updated=? WHERE id=?",
                            (ts, fires, ts, row["id"]),
                        )
                    continue
                event_id = f"timer:{row['id']}:{int(scheduled)}"
                payload = {
                    "timer_id": row["id"],
                    "intent": row["payload"],
                    "reason": row["reason"],
                    "scheduled_at": self._iso(scheduled),
                    "fired_at": self._iso(ts),
                    "missed": bool(missed),
                    "late_minutes": int(late // 60),
                }
                db.execute(
                    "INSERT OR IGNORE INTO events VALUES (?,?,?,?,NULL)",
                    (event_id, "timer", json.dumps(payload, ensure_ascii=False), ts),
                )
                db.execute(
                    "INSERT INTO timer_runs(timer_id,scheduled_at,fired_at,status,event_id) "
                    "VALUES (?,?,?,'fired',?)",
                    (row["id"], scheduled, ts, event_id),
                )
                if done:
                    db.execute(
                        "UPDATE timers SET status='done', last_fired=?, fires=?, updated=? WHERE id=?",
                        (ts, fires, ts, row["id"]),
                    )
                else:
                    nxt = self.next_after(repeat, ts) or (scheduled + 86400)
                    db.execute(
                        "UPDATE timers SET next_at=?, last_fired=?, fires=?, updated=? WHERE id=?",
                        (nxt, ts, fires, ts, row["id"]),
                    )
                added += 1
        return added
