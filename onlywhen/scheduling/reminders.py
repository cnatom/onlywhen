"""Dual-channel reminder service: calendar event + existing email upcoming gate.

Writing a ``提醒：…`` event to the calendar is the single source of truth:
  1. iPhone/Mac calendar pops at ``VALARM`` (``lead_min`` before start).
  2. Clearing ``calendar_snapshot`` lets the next tick rebuild silently without
     emitting a spurious "schedule changed" alert; the normal ``upcoming`` gate
     then sends the email at ``lead_min`` before start.
"""

from __future__ import annotations

import datetime as dt
import logging
from typing import Any

from onlywhen.core.store import Store
from onlywhen.scheduling.calendar_caldav import CalendarProvider


class ReminderError(RuntimeError):
    pass


class ReminderService:
    def __init__(
        self,
        store: Store,
        calendar: CalendarProvider,
        *,
        tz: dt.timezone = dt.timezone(dt.timedelta(hours=8)),
        logger: logging.Logger | None = None,
    ) -> None:
        self.store = store
        self.calendar = calendar
        self.tz = tz
        self.logger = logger

    def create(
        self,
        *,
        title: str,
        at: str,
        note: str = "",
        lead_min: int = 15,
        now: dt.datetime | None = None,
    ) -> dict[str, Any]:
        clean = str(title or "").strip()
        if not clean:
            raise ReminderError("title is required")
        try:
            start = dt.datetime.strptime(
                str(at).strip().replace("T", " ")[:16], "%Y-%m-%d %H:%M"
            ).replace(tzinfo=self.tz)
        except ValueError as exc:
            raise ReminderError(f"invalid time format: {at}") from exc
        lead = int(lead_min or 15)
        if not 1 <= lead <= 1440:
            raise ReminderError("lead_min must be 1..1440")
        ref = now or dt.datetime.now(self.tz)
        if start <= ref:
            raise ReminderError("reminder time must be in the future")
        try:
            result = self.calendar.create_reminder(title=clean, start=start, note=note, lead_min=lead)
        except Exception as exc:
            if self.logger:
                self.logger.warning("reminder_calendar_failed %s: %s", type(exc).__name__, str(exc)[:300])
            raise ReminderError(str(exc)) from exc
        self.store.delete_meta("calendar_snapshot", "next_calendar_check")
        email_at = start - dt.timedelta(minutes=lead)
        return {
            "uid": result.get("uid"),
            "start": result.get("start") or start.isoformat(timespec="minutes"),
            "lead_min": lead,
            "email_at": email_at.isoformat(timespec="minutes"),
            "exists": bool(result.get("exists")),
            "verified": bool(result.get("readback_start")),
            "url": result.get("url") or "",
        }

    def cancel(self, *, uid: str, date: str) -> dict[str, Any]:
        result = self.calendar.delete_reminder(uid=uid, date=date)
        self.store.delete_meta("calendar_snapshot", "next_calendar_check")
        return result
