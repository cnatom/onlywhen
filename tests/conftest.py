"""Shared pytest fixtures for Tom Cat tests."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

import pytest

from tomcat.config import CalendarConfig, Config
from tomcat.core.store import Store
from tomcat.mail.transport import MemoryMailTransport
from tomcat.scheduling.calendar_caldav import MemoryCalendarProvider
from tomcat.scheduling.reminders import ReminderService
from tomcat.scheduling.timers import TimerService

TZ = dt.timezone(dt.timedelta(hours=8))


@pytest.fixture
def fixed_now() -> dt.datetime:
    return dt.datetime(2026, 12, 4, 15, 0, tzinfo=TZ)


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    return Config.for_testing(tmp_path, calendar=CalendarConfig(enabled=True))


@pytest.fixture
def store(cfg: Config) -> Store:
    return Store(cfg.paths.db_path)


@pytest.fixture
def timers(store: Store, cfg: Config) -> TimerService:
    return TimerService(store, cfg.tz)


@pytest.fixture
def calendar() -> MemoryCalendarProvider:
    return MemoryCalendarProvider()


@pytest.fixture
def reminders(store: Store, calendar: MemoryCalendarProvider, cfg: Config) -> ReminderService:
    return ReminderService(store, calendar, tz=cfg.tz)


@pytest.fixture
def mail() -> MemoryMailTransport:
    return MemoryMailTransport()
