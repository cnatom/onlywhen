"""End-to-end tests for Orchestrator.run_once() and CLI."""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

from onlywhen.agent.runner import FakeRunner
from onlywhen.cli import main as cli_main
from onlywhen.config import CalendarConfig, Config
from onlywhen.mail.transport import MemoryMailTransport
from onlywhen.runtime.orchestrator import Orchestrator
from onlywhen.scheduling.calendar_caldav import MemoryCalendarProvider

TZ = dt.timezone(dt.timedelta(hours=8))


def test_orchestrator_end_to_end_dual_reminder_and_mail_delivery(tmp_path: Path) -> None:
    now = dt.datetime(2026, 12, 4, 17, 46, tzinfo=TZ)
    cfg = Config.for_testing(tmp_path, calendar=CalendarConfig(enabled=True, reminder_lead_min=15))
    cal = MemoryCalendarProvider()
    mail = MemoryMailTransport()
    runner = FakeRunner(
        [
            json.dumps(
                {
                    "decision": "speak",
                    "reason": "14分钟后提醒事项",
                    "message": {"subject": "14分钟后带医保卡", "html": "<p>18:00 记得带医保卡。</p>"},
                    "actions": [],
                },
                ensure_ascii=False,
            )
        ]
    )
    orch = Orchestrator(cfg, runner=runner, mail=mail, calendar=cal, notifiers=(), plugins=())

    # Create a dual-channel reminder at 18:00 with 15m lead -> due at 17:45
    assert orch.reminders is not None
    orch.reminders.create(
        title="带医保卡",
        at="2026-12-04 18:00",
        lead_min=15,
        now=dt.datetime(2026, 12, 4, 17, 0, tzinfo=TZ),
    )

    res = orch.run_once(now=now, spawn_dream=False)
    assert res["ok"] is True
    assert res["due_added"] >= 1
    assert res["delivered"] == 1
    assert len(mail.sent) == 1
    assert "医保卡" in mail.sent[0]["subject"]


def test_cli_doctor_and_timer_roundtrip(tmp_path: Path, capsys) -> None:
    assert cli_main(["--home", str(tmp_path), "doctor"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["home"] == str(tmp_path.resolve())

    assert cli_main(["--home", str(tmp_path), "timer", "add", "--at", "2027-01-01 09:00", "--intent", "新年检查"]) == 0
    created = json.loads(capsys.readouterr().out)
    assert created["id"].startswith("timer:")

    assert cli_main(["--home", str(tmp_path), "timer", "list"]) == 0
    items = json.loads(capsys.readouterr().out)
    assert len(items) == 1

    assert cli_main(["--home", str(tmp_path), "timer", "cancel", created["id"]]) == 0
    cancelled = json.loads(capsys.readouterr().out)
    assert cancelled["status"] == "cancelled"
