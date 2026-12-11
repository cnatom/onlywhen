"""Tests for dual-channel ReminderService."""

from __future__ import annotations

import datetime as dt

import pytest

from onlywhen.core.store import Store
from onlywhen.scheduling.calendar_caldav import MemoryCalendarProvider
from onlywhen.scheduling.reminders import ReminderError, ReminderService


def test_create_dedupe_and_cancel_reminder(
    store: Store,
    calendar: MemoryCalendarProvider,
    reminders: ReminderService,
    fixed_now: dt.datetime,
) -> None:
    store.put("calendar_snapshot", [{"summary": "old"}])
    store.put("next_calendar_check", fixed_now.timestamp() + 3600)

    r1 = reminders.create(title="下班带医保卡", at="2026-12-04 18:00", note="一楼拿", lead_min=15, now=fixed_now)
    assert r1["exists"] is False
    assert r1["email_at"].endswith("17:45+08:00")
    assert store.get("calendar_snapshot") is None
    assert store.get("next_calendar_check") is None

    # Duplicate returns exists=True
    r2 = reminders.create(title="下班带医保卡", at="2026-12-04 18:00", lead_min=15, now=fixed_now)
    assert r2["exists"] is True
    assert r2["uid"] == r1["uid"]

    # Cancel removes it
    res = reminders.cancel(uid=r1["uid"], date="2026-12-04")
    assert res["deleted"] is True


def test_reject_past_reminder_and_invalid_lead(reminders: ReminderService, fixed_now: dt.datetime) -> None:
    with pytest.raises(ReminderError):
        reminders.create(title="已过期", at="2026-12-04 14:00", now=fixed_now)
    with pytest.raises(ReminderError):
        reminders.create(title="提前量非法", at="2026-12-04 18:00", lead_min=2000, now=fixed_now)
