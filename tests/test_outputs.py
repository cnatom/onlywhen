"""Tests for the Independent-Toggle Output Switchboard and HTML Feed output."""

from __future__ import annotations

import datetime as dt
from pathlib import Path

from onlywhen.agent.judge import Judge
from onlywhen.agent.runner import FakeRunner
from onlywhen.config import Config, OutputToggleConfig
from onlywhen.core.store import Store
from onlywhen.mail.actions import ActionTokenService
from onlywhen.mail.transport import MemoryMailTransport
from onlywhen.outputs.base import OutputMessage
from onlywhen.outputs.email_out import EmailOutput
from onlywhen.outputs.html_feed import HtmlFeedOutput
from onlywhen.outputs.switchboard import OutputSwitchboard
from onlywhen.runtime.dispatcher import Dispatcher
from onlywhen.scheduling.timers import TimerService


def test_independent_output_switches_and_html_feed(tmp_path: Path) -> None:
    cfg = Config.for_testing(
        tmp_path,
        outputs={
            "html": OutputToggleConfig(enabled=True, min_urgency="all"),
            "email": OutputToggleConfig(enabled=False, min_urgency="normal"),
        },
    )
    store = Store(cfg.paths.db_path)
    mail = MemoryMailTransport()
    html_out = HtmlFeedOutput(cfg.paths.state_dir, tz=cfg.tz)
    email_out = EmailOutput(mail, cfg.mail)
    sb = OutputSwitchboard(cfg, store, [html_out, email_out])

    msg = OutputMessage(
        report_id="rep-1",
        subject="Important Update",
        body_markdown="Body text",
        html_body="<p>Body text</p>",
        text_body="Body text",
        urgency="normal",
        timestamp=1700000000.0,
    )
    deliveries = sb.dispatch(msg)
    by_name = {d.output_name: d for d in deliveries}

    assert by_name["html"].delivered is True
    assert by_name["email"].delivered is False
    assert by_name["email"].skipped_reason == "disabled"
    assert len(mail.sent) == 0
    assert html_out.html_path.is_file()
    assert "Important Update" in html_out.html_path.read_text(encoding="utf-8")

    # Toggle email ON at runtime and html OFF at runtime
    sb.set_enabled("email", True)
    sb.set_enabled("html", False)
    deliveries2 = sb.dispatch(msg)
    by_name2 = {d.output_name: d for d in deliveries2}
    assert by_name2["html"].skipped_reason == "disabled"
    assert by_name2["email"].delivered is True
    assert len(mail.sent) == 1


def test_dispatcher_delivers_via_html_even_when_email_disabled(tmp_path: Path) -> None:
    cfg = Config.for_testing(
        tmp_path,
        outputs={"email": OutputToggleConfig(enabled=False), "html": OutputToggleConfig(enabled=True)},
    )
    store = Store(cfg.paths.db_path)
    import json

    envelope = json.dumps(
        {
            "decision": "speak",
            "reason": "breaking signal",
            "message": {"subject": "Signal Arrived", "body": "Something genuinely important happened."},
        }
    )
    runner = FakeRunner(responses=[envelope])
    mail = MemoryMailTransport()
    timers = TimerService(store, cfg.tz)
    judge = Judge(cfg, store, runner, timers)
    tokens = ActionTokenService(store, base_url="http://127.0.0.1:8788")
    disp = Dispatcher(cfg, store, judge, mail, tokens)

    now = dt.datetime(2026, 12, 5, 10, 0, tzinfo=cfg.tz)
    store.enqueue("ev:1", "rss", {"title": "Breaking"}, now=now.timestamp())
    had_work, delivered = disp.dispatch_one(now=now)

    assert had_work is True
    assert delivered is True
    assert len(mail.sent) == 0
    assert (cfg.paths.state_dir / "feed.html").is_file()
    assert "Signal Arrived" in (cfg.paths.state_dir / "feed.html").read_text(encoding="utf-8")
