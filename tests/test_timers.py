"""Tests for SQLite TimerService: repeat rules, validation, grace_sec, idempotency."""

from __future__ import annotations

import datetime as dt

import pytest

from onlywhen.core.store import Store
from onlywhen.scheduling.timers import TimerError, TimerService

TZ = dt.timezone(dt.timedelta(hours=8))


def test_once_timer_create_collect_idempotent(store: Store, timers: TimerService) -> None:
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=TZ)
    created = timers.create(
        at="2026-12-04 15:30",
        repeat="once",
        intent="检查反馈",
        reason="跟进",
        now=now.timestamp(),
    )
    assert created["id"].startswith("timer:")
    assert len(timers.list(status="active")) == 1

    # Not due yet
    assert timers.collect(now=(now + dt.timedelta(minutes=10)).timestamp()) == 0
    # Due now
    fire_ts = (now + dt.timedelta(minutes=31)).timestamp()
    assert timers.collect(now=fire_ts) == 1
    # Re-collecting does not double-fire
    assert timers.collect(now=fire_ts + 5) == 0
    assert timers.list(status="active") == []
    assert timers.list(status="done")[0]["fires"] == 1


def test_recurring_timer_advances_and_skips_missed(timers: TimerService) -> None:
    now = dt.datetime(2026, 12, 4, 9, 0, tzinfo=TZ)
    created = timers.create(
        at="2026-12-04 10:00",
        repeat="daily 10:00",
        intent="每日检查",
        grace_sec=1800,
        now=now.timestamp(),
    )
    # Missed by 3 hours (> grace_sec): recurring skips instead of firing late
    late = dt.datetime(2026, 12, 4, 13, 0, tzinfo=TZ)
    assert timers.collect(now=late.timestamp()) == 0
    row = timers.list(timer_id=created["id"])[0]
    assert row["status"] == "active"
    assert row["next_at_iso"].startswith("2026-12-05T10:00")


def test_validation_rejects_past_and_short_every(timers: TimerService) -> None:
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=TZ).timestamp()
    with pytest.raises(TimerError):
        timers.create(at="2026-12-04 14:00", repeat="once", intent="过期", now=now)
    with pytest.raises(TimerError):
        timers.create(repeat="every 5m", intent="太频繁", now=now)


def test_update_and_cancel_timer(timers: TimerService) -> None:
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=TZ).timestamp()
    created = timers.create(at="2026-12-05 10:00", intent="初始", now=now)
    updated = timers.update(created["id"], at="2026-12-05 11:00", intent="更新后", now=now)
    assert updated["payload"] == "更新后"
    assert updated["next_at_iso"].startswith("2026-12-05T11:00")

    cancelled = timers.cancel(created["id"], now=now)
    assert cancelled["status"] == "cancelled"
