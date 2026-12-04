"""Report dispatcher: deterministic plugin rendering vs. Judge, email buttons, delivery & mirrors."""

from __future__ import annotations

import datetime as dt
import logging
from collections.abc import Sequence
from typing import Any

from tomcat.agent.judge import Judge, derive_subject, must_speak
from tomcat.channels.base import Notifier
from tomcat.config import Config
from tomcat.core.store import Store
from tomcat.mail.actions import ActionTokenService, inject_buttons, parse_actions
from tomcat.mail.render import email_html, html_to_text, split_subject
from tomcat.mail.transport import DeliveryUnknown, MailTransport
from tomcat.plugins.base import CollectorPlugin

AMBIGUOUS_PARK_SEC = 7 * 86400
RETRY_BACKOFF_SEC = 300


class Dispatcher:
    def __init__(
        self,
        config: Config,
        store: Store,
        judge: Judge,
        mail: MailTransport,
        tokens: ActionTokenService,
        *,
        notifiers: Sequence[Notifier] = (),
        plugins: Sequence[CollectorPlugin] = (),
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.judge = judge
        self.mail = mail
        self.tokens = tokens
        self.notifiers = list(notifiers)
        self.plugins = list(plugins)
        self.logger = logger

    def _try_deterministic(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        kinds = {e["kind"] for e in events}
        for plugin in self.plugins:
            if kinds & plugin.deterministic_kinds:
                rendered = plugin.render(events)
                if rendered is not None:
                    return rendered
        return None

    def dispatch_one(self, *, now: dt.datetime | None = None) -> tuple[bool, bool]:
        """Process one pending report.  Returns ``(had_work, delivered_message)``."""
        ref = now or dt.datetime.now(self.config.tz)
        ts = ref.timestamp()
        report, events = self.store.next_report(now=ts)
        if not report or not events:
            return False, False

        rep_id = report["id"]
        subject = report.get("subject") or ""
        body = report.get("body") or ""

        if not body:
            det = self._try_deterministic(events)
            if det is not None:
                subject, body = det
            else:
                raw = self.judge.decide(events, now=ref)
                if raw.strip() == "[SILENT]":
                    self.store.update_report(rep_id, body="[SILENT]", done=1)
                    return True, False
                parsed_subj, parsed_body = split_subject(raw)
                subject = parsed_subj or derive_subject(events, parsed_body, self.config.persona.bot_name)
                body = parsed_body
            self.store.update_report(rep_id, subject=subject, body=body)

        clean_body, actions = parse_actions(body)
        if not must_speak(events) and len(actions) < 3:
            latest = self.store.recent_decisions(1)
            if latest and latest[0].get("id"):
                actions.append(
                    {
                        "label": "这次不用提醒",
                        "action": "feedback",
                        "payload": {"decision_id": latest[0]["id"], "vote": "noisy"},
                    }
                )
        doc_html = email_html(clean_body)
        btn_html, btn_plain = self.tokens.render_buttons(actions, now=ts)
        final_html = inject_buttons(doc_html, btn_html)
        plain_text = html_to_text(doc_html) + (f"\n\n{btn_plain}" if btn_plain else "")

        receipt = report.get("email_receipt")
        if not receipt:
            try:
                receipt = self.mail.send(subject=subject, html_body=final_html, text_body=plain_text)
                self.store.update_report(rep_id, email_receipt=receipt)
            except DeliveryUnknown as exc:
                if self.logger:
                    self.logger.error("delivery_unknown report=%s err=%s", rep_id, exc)
                self.store.update_report(
                    rep_id,
                    attempts=int(report.get("attempts") or 0) + 1,
                    retry_at=ts + AMBIGUOUS_PARK_SEC,
                )
                return True, False
            except Exception as exc:
                attempts = int(report.get("attempts") or 0) + 1
                if self.logger:
                    self.logger.warning("mail_send_failed report=%s attempt=%d err=%s", rep_id, attempts, exc)
                self.store.update_report(
                    rep_id,
                    attempts=attempts,
                    retry_at=ts + RETRY_BACKOFF_SEC * min(attempts, 6),
                )
                return True, False

        # Mirror to secondary channels (best-effort)
        for notifier in self.notifiers:
            if not notifier.is_configured():
                continue
            field = f"{notifier.name}_receipt"
            if field in ("telegram_receipt", "weixin_receipt") and not report.get(field):
                try:
                    n_receipt = notifier.send(subject, plain_text)
                    self.store.update_report(rep_id, **{field: n_receipt})
                except Exception as exc:
                    if self.logger:
                        self.logger.warning("mirror_failed channel=%s err=%s", notifier.name, exc)

        self.store.update_report(rep_id, done=1)
        self.store.add_interaction(
            f"out:{rep_id}",
            "email",
            "out",
            ts,
            subject=subject,
            summary=plain_text[:500],
            thread_key=str(receipt),
        )
        return True, True

    def dispatch_all(self, *, max_reports: int = 10, now: dt.datetime | None = None) -> int:
        delivered = 0
        for _ in range(max_reports):
            had_work, sent = self.dispatch_one(now=now)
            if sent:
                delivered += 1
            if not had_work:
                break
        return delivered
