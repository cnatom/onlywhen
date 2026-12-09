"""Email output adapter wrapping ``MailTransport`` with independent switch control."""

from __future__ import annotations

from onlywhen.config import MailConfig
from onlywhen.mail.transport import MailTransport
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
        min_urgency: str = "normal",
        force_configured: bool = False,
    ) -> None:
        self.mail = mail
        self.mail_config = mail_config
        self.min_urgency = min_urgency
        self._force_configured = force_configured

    def is_configured(self) -> bool:
        if self._force_configured:
            return True
        # Non-SMTP test doubles (e.g. FakeMailTransport) are always considered configured.
        if type(self.mail).__name__ != "SMTPTransport":
            return True
        return bool(self.mail_config.smtp_host and self.mail_config.email_to)

    def send(self, msg: OutputMessage) -> str:
        return self.mail.send(
            subject=msg.subject,
            html_body=msg.html_body,
            text_body=msg.text_body,
        )
