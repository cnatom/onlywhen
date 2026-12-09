"""Zero-config 30-second interactive sandbox (``owhen demo``).

Requires zero API keys, zero SMTP/IMAP accounts, and zero OS services.  Seeds
realistic events, runs the real ``Orchestrator`` + ``Judge`` + ``Dispatcher``
with a deterministic ``DemoRunner``, captures the rendered mobile HTML email
cards, and opens the local ``/ui`` console so new users can click live buttons.
"""

from __future__ import annotations

import datetime as dt
import json
import tempfile
import webbrowser
from pathlib import Path
from typing import Any

from onlywhen.agent.runner import FakeRunner
from onlywhen.config import CalendarConfig, Config, MailConfig, PersonaConfig
from onlywhen.mail.transport import MemoryMailTransport
from onlywhen.runtime.orchestrator import Orchestrator
from onlywhen.scheduling.calendar_caldav import MemoryCalendarProvider
from onlywhen.server.app import serve_actions


def build_demo_environment(
    work_dir: Path,
    *,
    base_url: str = "http://127.0.0.1:8799",
) -> tuple[Orchestrator, MemoryMailTransport]:
    """Populate an isolated sandbox with realistic loops, timers, memory, and demo emails."""
    cfg = Config.for_testing(
        work_dir,
        persona=PersonaConfig(user_name="Alex", bot_name="OnlyWhen", city="San Francisco", host_name="demo-sandbox", lang="en"),
        mail=MailConfig(actions_base_url=base_url, action_host="127.0.0.1", action_port=8799),
        calendar=CalendarConfig(enabled=True, reminder_lead_min=15),
    )
    cfg.secretary_memory_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.secretary_memory_path.write_text(
        "- Prefers concise, silence-first email briefs without small talk (2026-12-01)\n"
        "- Sarah leads the Q4 API migration and sends weekly checkpoints on Fridays (2026-12-02)\n"
        "- Do not interrupt for casual lunch or social group chats (2026-12-03)\n",
        encoding="utf-8",
    )

    now = dt.datetime.now(cfg.tz).replace(hour=9, minute=0, second=0, microsecond=0)
    cal = MemoryCalendarProvider()
    mail = MemoryMailTransport()

    # Pre-seed an open loop so action buttons reference a real loop id
    tmp_orch = Orchestrator(cfg, runner=FakeRunner([]), mail=mail, calendar=cal, plugins=())
    loop_id = tmp_orch.store.upsert_loop(
        {
            "owner": "me",
            "who": "Sarah Chen",
            "what": "Review Q4 API rollout checklist & sign off",
            "due": (now + dt.timedelta(days=1)).strftime("%Y-%m-%d"),
            "source": "demo",
        },
        now=now.timestamp(),
    )
    tmp_orch.timers.create(
        at=(now + dt.timedelta(hours=3)).strftime("%Y-%m-%d %H:%M"),
        repeat="once",
        intent="Follow up with Sarah if the rollout checklist is still open",
        reason="Auto-scheduled by Judgment Layer",
        created_by="judge",
        now=now.timestamp(),
    )

    # Deterministic DemoRunner handles 3 realistic scenarios:
    # 1) Urgent work email -> speak + action buttons (Done / Snooze / Open Source)
    # 2) Noisy group chat  -> silent (demonstrates Silence-First!)
    # 3) RSS tech release  -> speak + subtle "Too Noisy" feedback button
    def _demo_decide(_system: str, user_text: str) -> str:
        if '"trigger": ["mail"]' in user_text:
            html = (
                '<div style="max-width:640px;width:100%;margin:0 auto;background:#ffffff;'
                'border:1px solid #e5e7eb;border-radius:14px;padding:24px;'
                "font-family:-apple-system,'PingFang SC',sans-serif;\">"
                '<div style="font-size:12px;color:#6b7280;margin-bottom:6px;">Work Inbox · 10:28 · Sarah Chen</div>'
                '<h2 style="margin:0 0 8px;font-size:19px;font-weight:600;color:#111827;">Q4 API Rollout Needs Your Sign-Off</h2>'
                '<p style="margin:0 0 14px;font-size:14px;color:#6b7280;">Staging passed load tests; release window opens tomorrow at 09:00.</p>'
                '<hr style="border:0;border-top:1px solid #eceef2;margin:0 0 14px;">'
                '<ul style="margin:0 0 14px;padding-left:18px;font-size:15px;line-height:1.7;color:#1f2937;">'
                "<li><strong>Zero regressions</strong> across 120k req/min soak test.</li>"
                "<li>Waiting on <strong>your approval</strong> before cutting the release tag.</li>"
                "</ul>"
                '<div style="padding:12px 14px;border-radius:8px;border-left:3px solid #0a66c2;background:#f5f8ff;font-size:14px;">'
                "Click <strong>Done</strong> once approved, or <strong>Snooze 24h</strong> to defer."
                "</div></div>\n"
                f'<!--ACTIONS: [{{"label":"Done","action":"close_loop","payload":{{"loop":"{loop_id}"}}}},'
                f'{{"label":"Snooze 24h","action":"snooze_loop","payload":{{"loop":"{loop_id}","hours":24}}}},'
                '{"label":"Open PR","action":"open_source","payload":{"url":"https://github.com/cnatom/onlywhen"}}] -->'
            )
            return json.dumps(
                {
                    "decision": "speak",
                    "reason": "Actionable work email blocking tomorrow's release window.",
                    "message": {"subject": "Sign off Q4 API rollout", "html": html},
                    "actions": [],
                }
            )
        if '"trigger": ["wechat"]' in user_text and "ramen" in user_text:
            return json.dumps(
                {
                    "decision": "silent",
                    "reason": "Casual lunch banter in group chat; user memory says not to interrupt for social chatter.",
                    "message": None,
                    "actions": [],
                }
            )
        html = (
            '<div style="max-width:640px;width:100%;margin:0 auto;background:#ffffff;'
            'border:1px solid #e5e7eb;border-radius:14px;padding:24px;'
            "font-family:-apple-system,'PingFang SC',sans-serif;\">"
            '<div style="font-size:12px;color:#6b7280;margin-bottom:6px;">WeChat · Ops Group</div>'
            '<h2 style="margin:0 0 8px;font-size:19px;font-weight:600;color:#111827;">Contract Sign-Off Moved to 17:00 Today</h2>'
            '<p style="margin:0;font-size:15px;line-height:1.7;color:#1f2937;">David flagged an earlier signing deadline today. Click <em>Too Noisy</em> below if you prefer fewer alerts from this group.</p>'
            "</div>"
        )
        return json.dumps(
            {
                "decision": "speak",
                "reason": "Hard 17:00 deadline from WeChat Ops Group requiring explicit confirmation.",
                "message": {"subject": "Contract sign-off moved to 17:00", "html": html},
                "actions": [],
            }
        )

    orch = Orchestrator(
        cfg,
        store=tmp_orch.store,
        runner=FakeRunner(handler=_demo_decide),
        mail=mail,
        calendar=cal,
        plugins=(),
    )

    # Enqueue 3 demo events as separate ticks so demo stays decoupled from plugin hooks
    orch.store.enqueue(
        "mail:demo-1",
        "mail",
        {
            "account": "work",
            "items": [
                {
                    "from": "Sarah Chen <sarah@example.com>",
                    "subject": "Q4 API rollout sign-off",
                    "body": "Staging soak test passed with zero regressions. Need your sign-off before tomorrow 09:00.",
                }
            ],
        },
        now=now.timestamp(),
    )
    orch.run_once(now=now, spawn_dream=False)

    orch.store.enqueue(
        "wechat:demo-2",
        "wechat",
        {"messages": [{"chat": "Team", "sender": "Mike", "content": "Haha anyone up for ramen at lunch?"}]},
        now=now.timestamp() + 1,
    )
    orch.run_once(now=now, spawn_dream=False)

    orch.store.enqueue(
        "wechat:demo-3",
        "wechat",
        {"messages": [{"chat": "Ops Group", "sender": "David", "content": "Contract sign-off moved up to 17:00 today — need your confirmation."}]},
        now=now.timestamp() + 2,
    )
    orch.run_once(now=now, spawn_dream=False)
    return orch, mail


def run_demo(*, port: int = 8799, open_browser: bool = True) -> dict[str, Any]:
    with tempfile.TemporaryDirectory(prefix="onlywhen-demo-") as tmp:
        base_url = f"http://127.0.0.1:{port}"
        orch, mail = build_demo_environment(Path(tmp), base_url=base_url)
        server = serve_actions(
            "127.0.0.1",
            port,
            orch.store,
            orch.tokens,
            reminders=orch.reminders,
            timers=orch.timers,
            memory_path=orch.config.secretary_memory_path,
            state_dir=orch.config.paths.state_dir,
            home=orch.config.paths.home,
            tz=orch.config.tz,
            demo_inbox=mail.sent,
            switchboard=orch.switchboard,
            plugins=orch.plugins,
            config=orch.config,
        )
        actual_port = server.server_address[1]
        url = f"http://127.0.0.1:{actual_port}/ui"
        print(f"\n● OnlyWhen Interactive Demo running at {url}")
        print(f"  • Seeded {len(mail.sent)} delivered cards (HTML Feed + Email) + 1 silent decision + open loops + Dream memory")
        print("  • Press Ctrl+C to stop (all demo data lives in a temporary directory)\n")
        if open_browser:
            try:
                webbrowser.open(url)
            except Exception:
                pass
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
        return {"ok": True, "url": url, "emails": len(mail.sent)}
