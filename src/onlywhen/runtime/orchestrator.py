"""Main tick orchestrator implementing the 10-step ``run_once`` lifecycle."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Sequence
from typing import Any

from onlywhen.agent.converse import ConversationEngine
from onlywhen.agent.dream import DreamCycle
from onlywhen.agent.judge import Judge
from onlywhen.agent.runner import ModelRunner
from onlywhen.channels.base import Notifier
from onlywhen.channels.telegram import TelegramNotifier
from onlywhen.channels.weixin import WeixinNotifier
from onlywhen.config import Config
from onlywhen.core.lock import ProcessLock
from onlywhen.core.store import Store
from onlywhen.harness.registry import resolve_harness
from onlywhen.logging import get_logger
from onlywhen.mail.actions import ActionTokenService
from onlywhen.mail.guard import guard_tick
from onlywhen.mail.transport import MailTransport, SMTPTransport
from onlywhen.outputs.switchboard import OutputSwitchboard
from onlywhen.plugins import discover_plugins
from onlywhen.plugins.base import CollectorPlugin
from onlywhen.runtime.dispatcher import Dispatcher, build_default_switchboard
from onlywhen.scheduling.calendar_caldav import CalDAVCalendarProvider, CalendarProvider, is_reminder_event
from onlywhen.scheduling.reminders import ReminderService
from onlywhen.scheduling.timers import TimerService
from onlywhen.updater import maybe_check_on_tick


def collect_due_gates(
    config: Config,
    store: Store,
    *,
    calendar: CalendarProvider | None = None,
    now: dt.datetime | None = None,
    logger: logging.Logger | None = None,
) -> int:
    """Enqueue time-gated events: upcoming calendar/reminders, nap, nightly, loop slots."""
    ref = now or dt.datetime.now(config.tz)
    ts = ref.timestamp()
    today = ref.strftime("%Y-%m-%d")
    hhmm = ref.strftime("%H:%M")
    added = 0

    # 1. Calendar snapshot refresh + upcoming event / reminder gate
    if calendar is not None and config.calendar.enabled:
        next_check = float(store.get("next_calendar_check", 0) or 0)
        snapshot = store.get("calendar_snapshot")
        if not isinstance(snapshot, list) or ts >= next_check:
            try:
                start = ref.replace(hour=0, minute=0, second=0, microsecond=0)
                end = start + dt.timedelta(days=2)
                snapshot = calendar.fetch_events(start, end)
                store.put("calendar_snapshot", snapshot)
                store.put("next_calendar_check", ts + config.calendar.poll_sec)
            except Exception as exc:
                if logger:
                    logger.warning("calendar_fetch_failed: %s", exc)
                snapshot = snapshot if isinstance(snapshot, list) else []

        for item in snapshot or []:
            if not isinstance(item, dict) or item.get("all_day"):
                continue
            try:
                ev_start = dt.datetime.fromisoformat(str(item["start"]))
                if ev_start.tzinfo is None:
                    ev_start = ev_start.replace(tzinfo=config.tz)
            except Exception:
                continue
            lead_min = int(item.get("lead_min") or config.calendar.reminder_lead_min)
            mins_until = (ev_start - ref).total_seconds() / 60.0
            if 0 <= mins_until <= lead_min:
                ev_key = f"upcoming:{item.get('uid') or item.get('summary')}:{item['start']}"
                payload = dict(item)
                payload["minutes_until"] = int(round(mins_until))
                payload["is_reminder"] = is_reminder_event(item)
                if store.enqueue(ev_key, "upcoming", payload, now=ts):
                    added += 1

    # 2. Weekday nap gate
    if ref.weekday() < 5 and config.schedule.nap_time and hhmm >= config.schedule.nap_time:
        if store.get("nap_last_day") != today:
            if store.enqueue(f"nap:{today}", "nap", {"date": today}, now=ts):
                added += 1
            store.put("nap_last_day", today)

    # 3. Nightly digest gate
    if config.schedule.nightly_time and hhmm >= config.schedule.nightly_time:
        if store.get("nightly_last_day") != today:
            if store.enqueue(f"nightly:{today}", "nightly", {"date": today}, now=ts):
                added += 1
            store.put("nightly_last_day", today)

    # 4. Open-loop check slots
    for slot in config.schedule.loop_slots:
        if hhmm >= slot:
            meta_key = f"loop_slot:{today}:{slot}"
            if not store.get(meta_key):
                if store.loops(include_snoozed=False, now=ts):
                    if store.enqueue(f"loops:{today}:{slot}", "loops", {"date": today, "slot": slot}, now=ts):
                        added += 1
                store.put(meta_key, True)

    return added


class Orchestrator:
    """Assembles all subsystems and executes a single locked ``run_once`` cycle."""

    def __init__(
        self,
        config: Config,
        *,
        store: Store | None = None,
        runner: ModelRunner | None = None,
        mail: MailTransport | None = None,
        calendar: CalendarProvider | None = None,
        notifiers: Sequence[Notifier] | None = None,
        plugins: Sequence[CollectorPlugin] | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.logger = logger or get_logger("onlywhen", config.paths.log_file)
        self.store = store or Store(config.paths.db_path)
        from onlywhen.harness.status_manager import read_harness_selection

        runtime_harness = read_harness_selection(self.store).get("provider") or ""
        override_str = runtime_harness or None
        self.runner = runner or resolve_harness(config, role="judge", override_provider=override_str)
        self.dream_runner = runner or resolve_harness(config, role="dream", override_provider=override_str)
        self.mail = mail or SMTPTransport(config.mail, config.persona.bot_name)
        self.calendar = calendar or (
            CalDAVCalendarProvider(config.calendar, config.tz, home=config.paths.home)
            if config.calendar.enabled
            else None
        )
        self.timers = TimerService(self.store, config.tz)
        self.reminders = (
            ReminderService(self.store, self.calendar, tz=config.tz, logger=self.logger)
            if self.calendar is not None
            else None
        )
        self.tokens = ActionTokenService(self.store, base_url=config.mail.actions_base_url)
        self.plugins = list(discover_plugins() if plugins is None else plugins)
        self.notifiers = list(
            (TelegramNotifier(config.channels), WeixinNotifier(config.channels))
            if notifiers is None
            else notifiers
        )
        self.switchboard: OutputSwitchboard = build_default_switchboard(
            config, self.store, self.mail, notifiers=self.notifiers, logger=self.logger
        )
        self.judge = Judge(
            config, self.store, self.runner, self.timers, self.reminders, logger=self.logger
        )
        self.dispatcher = Dispatcher(
            config,
            self.store,
            self.judge,
            self.mail,
            self.tokens,
            notifiers=self.notifiers,
            plugins=self.plugins,
            switchboard=self.switchboard,
            logger=self.logger,
        )
        self.converse = ConversationEngine(
            config,
            self.store,
            self.runner,
            send_reply=self._send_reply_email,
            logger=self.logger,
        )
        self.dream = DreamCycle(config, self.store, self.dream_runner, logger=self.logger)
        self.lock = ProcessLock(config.paths.state_dir / "run_once.lock")

    def _send_reply_email(self, reply_data: dict[str, Any], body: str) -> str:
        from onlywhen.mail.render import email_html

        subject = str(reply_data.get("subject") or self.config.persona.bot_name)
        if not subject.lower().startswith("re:"):
            subject = "Re: " + subject
        return self.mail.send(
            subject=subject,
            html_body=email_html(body),
            in_reply_to=reply_data.get("message_id"),
            references=reply_data.get("in_reply_to") or reply_data.get("message_id"),
        )

    def run_once(
        self,
        *,
        now: dt.datetime | None = None,
        spawn_dream: bool = True,
    ) -> dict[str, Any]:
        ref = now or dt.datetime.now(self.config.tz)
        with self.lock.acquire() as acquired:
            if not acquired:
                return {"ok": True, "skipped": True, "reason": "locked"}

            guard_tick(self.config, logger=self.logger)
            due_added = collect_due_gates(
                self.config, self.store, calendar=self.calendar, now=ref, logger=self.logger
            )
            timer_added = self.timers.collect(now=ref.timestamp())

            plugin_added = 0
            input_overrides = self.store.get("input_switches")
            input_map = input_overrides if isinstance(input_overrides, dict) else {}
            for plugin in self.plugins:
                p_cfg = self.config.plugins.get(plugin.name, {})
                if plugin.name in input_map:
                    if not bool(input_map[plugin.name]):
                        continue
                elif not plugin.is_enabled(p_cfg):
                    continue
                try:
                    plugin_added += plugin.collect(self.store, ref, p_cfg)
                except Exception as exc:
                    self.logger.warning("plugin_collect_failed plugin=%s err=%s", plugin.name, exc)

            delivered = self.dispatcher.dispatch_all(now=ref)
            replied = self.converse.drain_replies()

            dream_spawned = False
            if spawn_dream and delivered == 0 and replied == 0:
                dream_spawned = self.dream.maybe_spawn(now=ref)

            if spawn_dream:
                maybe_check_on_tick(self.config, self.store, now=ref.timestamp(), logger=self.logger)

            return {
                "ok": True,
                "due_added": due_added,
                "timer_added": timer_added,
                "plugin_added": plugin_added,
                "delivered": delivered,
                "replied": replied,
                "dream_spawned": dream_spawned,
            }
