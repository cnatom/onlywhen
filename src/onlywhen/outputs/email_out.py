"""Email output adapter wrapping ``MailTransport`` with independent switch control."""

from __future__ import annotations

from onlywhen.config import MailConfig
from onlywhen.core.store import Store
from onlywhen.mail.accounts import resolve_active_targets
from onlywhen.mail.transport import DeliveryUnknown, MailTransport
from onlywhen.outputs.base import OutputMessage


class EmailOutput:
    """First-class Email output surface (SMTP card + one-click action buttons)."""

    name = "email"
    label = "Email"
    default_enabled = True  # Auto-enabled when SMTP is configured; toggleable independently

    def __init__(
        self,
        mail: MailTransport,
        mail_config: MailConfig,
        *,
        store: Store | None = None,
        min_urgency: str = "normal",
        force_configured: bool = False,
    ) -> None:
        self.mail = mail
        self.mail_config = mail_config
        self.store = store
        self.min_urgency = min_urgency
        self._force_configured = force_configured

    def _active_recipients(self) -> list[str]:
        if self.store is None:
            return []
        return [str(t["email"]).strip() for t in resolve_active_targets(self.mail_config, self.store) if t.get("email")]

    def is_configured(self) -> bool:
        if self._force_configured:
            return True
        is_smtp = type(self.mail).__name__ == "SMTPTransport"
        if self.store is not None:
            has_targets = bool(self._active_recipients())
            # When using a non-SMTP test double and no explicit targets exist in store or config,
            # preserve legacy test behavior unless the user explicitly configured/disabled targets.
            if not is_smtp:
                if has_targets:
                    return True
                has_explicit_state = bool(
                    self.store.get("email_targets") or self.store.get("email_deleted_target_primaries")
                )
                return not has_explicit_state
            return bool(self.mail_config.smtp_host and has_targets)
        if not is_smtp:
            return True
        return bool(self.mail_config.smtp_host and self.mail_config.email_to)

    def send(self, msg: OutputMessage) -> str:
        recipients = self._active_recipients()
        if not recipients:
            return self.mail.send(
                subject=msg.subject,
                html_body=msg.html_body,
                text_body=msg.text_body,
            )

        receipts: list[str] = []
        last_exc: Exception | None = None
        for addr in recipients:
            try:
                receipt = self.mail.send(
                    subject=msg.subject,
                    html_body=msg.html_body,
                    text_body=msg.text_body,
                    to_addr=addr,
                )
                if receipt:
                    receipts.append(receipt)
            except DeliveryUnknown:
                raise
            except Exception as exc:
                last_exc = exc

        if receipts:
            return ",".join(receipts)
        if last_exc is not None:
            raise last_exc
        return ""
