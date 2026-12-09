"""Report dispatcher: deterministic rendering vs. Judge, action buttons, and Output Switchboard delivery."""

from __future__ import annotations

import datetime as dt
import logging

from onlywhen.agent.judge import Judge, derive_subject, must_speak
from onlywhen.config import Config
from onlywhen.core.models import SINGLETON_EVENT_KINDS
from onlywhen.core.store import Store
from onlywhen.mail.actions import ActionTokenService, inject_buttons, parse_actions
from onlywhen.mail.render import email_html, html_to_text, split_subject
from onlywhen.mail.transport import MailTransport
from onlywhen.outputs.base import OutputAdapter, OutputMessage
from onlywhen.outputs.email_out import EmailOutput
from onlywhen.outputs.html_feed import HtmlFeedOutput
from onlywhen.outputs.pet_out import PetOutput
from onlywhen.outputs.switchboard import OutputSwitchboard, PluginOutputProvider
from onlywhen.outputs.telegram import TelegramOutput
from onlywhen.outputs.webhook import WebhookOutput
from onlywhen.plugins.hooks import PluginHooks

AMBIGUOUS_PARK_SEC = 7 * 86400
RETRY_BACKOFF_SEC = 300


def build_default_switchboard(
    config: Config,
    store: Store,
    mail: MailTransport,
    *,
    plugin_outputs: PluginOutputProvider | None = None,
    logger: logging.Logger | None = None,
) -> OutputSwitchboard:
    """Assemble the core switchable outputs; installed plugins contribute more via ``plugin_outputs``."""
    html_cfg = config.outputs.get("html")
    pet_cfg = config.outputs.get("pet")
    email_cfg = config.outputs.get("email")
    tg_cfg = config.outputs.get("telegram")
    wh_cfg = config.outputs.get("webhook")

    adapters: list[OutputAdapter] = [
        HtmlFeedOutput(
            config.paths.state_dir,
            tz=config.tz,
            min_urgency=html_cfg.min_urgency if html_cfg else "all",
            max_items=html_cfg.max_items if html_cfg else 200,
        ),
        PetOutput(
            min_urgency=pet_cfg.min_urgency if pet_cfg else "normal",
        ),
        EmailOutput(
            mail,
            config.mail,
            min_urgency=email_cfg.min_urgency if email_cfg else "normal",
        ),
        TelegramOutput(
            config.channels,
            min_urgency=tg_cfg.min_urgency if tg_cfg else "normal",
        ),
        WebhookOutput(
            url=wh_cfg.url if wh_cfg else "",
            headers=wh_cfg.headers if wh_cfg else None,
            min_urgency=wh_cfg.min_urgency if wh_cfg else "normal",
        ),
    ]
    return OutputSwitchboard(config, store, adapters, plugin_outputs=plugin_outputs, logger=logger)


class Dispatcher:
    def __init__(
        self,
        config: Config,
        store: Store,
        judge: Judge,
        mail: MailTransport,
        tokens: ActionTokenService,
        *,
        hooks: PluginHooks | None = None,
        switchboard: OutputSwitchboard | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.judge = judge
        self.mail = mail
        self.tokens = tokens
        self.hooks = hooks if hooks is not None else PluginHooks()
        self.singleton_kinds = SINGLETON_EVENT_KINDS | self.hooks.singleton_kinds
        self.logger = logger
        self.switchboard = switchboard or build_default_switchboard(config, store, mail, logger=logger)

    def dispatch_one(self, *, now: dt.datetime | None = None) -> tuple[bool, bool]:
        """Process one pending report.  Returns ``(had_work, delivered_message)``."""
        ref = now or dt.datetime.now(self.config.tz)
        ts = ref.timestamp()
        report, events = self.store.next_report(now=ts, singleton_kinds=self.singleton_kinds)
        if not report or not events:
            return False, False

        rep_id = report["id"]
        subject = report.get("subject") or ""
        body = report.get("body") or ""

        if not body:
            det = self.hooks.render(events)
            if det is not None:
                subject, body = det
            else:
                raw = self.judge.decide(events, now=ref)
                if raw.strip() == "[SILENT]":
                    self.store.update_report(rep_id, body="[SILENT]", done=1)
                    return True, False
                parsed_subj, parsed_body = split_subject(raw)
                subject = parsed_subj or derive_subject(
                    events, parsed_body, self.config.persona.bot_name, hooks=self.hooks
                )
                body = parsed_body
            self.store.update_report(rep_id, subject=subject, body=body)

        clean_body, actions = parse_actions(body)
        speak = must_speak(events, self.hooks.must_speak_kinds)
        if not speak and len(actions) < 3:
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

        urgency = "urgent" if speak else "normal"
        msg = OutputMessage(
            report_id=rep_id,
            subject=subject,
            body_markdown=clean_body,
            html_body=final_html,
            text_body=plain_text,
            urgency=urgency,
            timestamp=ts,
            events=events,
            actions=actions,
        )

        # Never re-deliver to an output that already succeeded on a previous (retried) attempt.
        already_sent = set(report.get("receipts") or {})
        if report.get("email_receipt"):
            already_sent.add("email")

        deliveries = self.switchboard.dispatch(msg, already_sent=already_sent)

        # Persist receipts & preserve exact email retry / DeliveryUnknown semantics
        email_ambiguous = False
        email_failed = False
        delivered_outputs: list[tuple[str, str]] = []
        for res in deliveries:
            if res.delivered and res.receipt:
                delivered_outputs.append((res.output_name, res.receipt))
                if res.output_name == "email":
                    self.store.update_report(rep_id, email_receipt=res.receipt)
                else:
                    self.store.add_report_receipt(rep_id, res.output_name, res.receipt)
            elif not res.delivered and res.output_name == "email" and res.error:
                if res.ambiguous:
                    email_ambiguous = True
                else:
                    email_failed = True

        if email_ambiguous:
            self.store.update_report(
                rep_id,
                attempts=int(report.get("attempts") or 0) + 1,
                retry_at=ts + AMBIGUOUS_PARK_SEC,
            )
            return True, False

        if email_failed:
            attempts = int(report.get("attempts") or 0) + 1
            self.store.update_report(
                rep_id,
                attempts=attempts,
                retry_at=ts + RETRY_BACKOFF_SEC * min(attempts, 6),
            )
            return True, False

        self.store.update_report(rep_id, done=1)
        primary_channel = delivered_outputs[0][0] if delivered_outputs else "none"
        primary_receipt = delivered_outputs[0][1] if delivered_outputs else ""
        self.store.add_interaction(
            f"out:{rep_id}",
            primary_channel,
            "out",
            ts,
            subject=subject,
            summary=plain_text[:500],
            thread_key=str(primary_receipt),
        )
        return True, bool(delivered_outputs)

    def dispatch_all(self, *, max_reports: int = 10, now: dt.datetime | None = None) -> int:
        delivered = 0
        for _ in range(max_reports):
            had_work, sent = self.dispatch_one(now=now)
            if sent:
                delivered += 1
            if not had_work:
                break
        return delivered
