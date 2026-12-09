"""Mail transport seam: SMTP adapter with DeliveryUnknown semantics + MemoryMailTransport."""

from __future__ import annotations

import email.utils
import smtplib
from email.header import Header
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Protocol

from onlywhen.config import MailConfig
from onlywhen.mail.render import html_to_text


class DeliveryUnknown(RuntimeError):
    """Raised when SMTP fails after DATA transmission so retry must not double-send blindly."""


class MailTransport(Protocol):
    def send(
        self,
        *,
        subject: str,
        html_body: str,
        text_body: str = "",
        to_addr: str | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
    ) -> str: ...


class MemoryMailTransport:
    """In-memory adapter capturing sent emails for unit and integration tests."""

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    def send(
        self,
        *,
        subject: str,
        html_body: str,
        text_body: str = "",
        to_addr: str | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
    ) -> str:
        msg_id = email.utils.make_msgid(domain="onlywhen.test")
        self.sent.append(
            {
                "message_id": msg_id,
                "subject": subject,
                "html": html_body,
                "text": text_body or html_to_text(html_body),
                "to": to_addr or "",
                "in_reply_to": in_reply_to,
                "references": references,
            }
        )
        return msg_id


class SMTPTransport:
    """Standard-library SMTP/SMTPS mail sender."""

    def __init__(self, config: MailConfig, bot_name: str = "汤姆猫") -> None:
        self.config = config
        self.bot_name = bot_name

    def send(
        self,
        *,
        subject: str,
        html_body: str,
        text_body: str = "",
        to_addr: str | None = None,
        in_reply_to: str | None = None,
        references: str | None = None,
    ) -> str:
        recipient = to_addr or self.config.email_to
        sender = self.config.bot_from or self.config.smtp_user
        if not self.config.smtp_host or not sender or not recipient:
            raise RuntimeError("SMTP transport is not configured")

        msg = MIMEMultipart("alternative")
        msg_id = email.utils.make_msgid()
        msg["Message-ID"] = msg_id
        msg["From"] = email.utils.formataddr((str(Header(self.bot_name, "utf-8")), sender))
        msg["To"] = recipient
        msg["Subject"] = str(Header(subject, "utf-8"))
        msg["Date"] = email.utils.formatdate(localtime=True)
        if in_reply_to:
            msg["In-Reply-To"] = in_reply_to
        if references:
            msg["References"] = references

        plain = text_body or html_to_text(html_body)
        msg.attach(MIMEText(plain, "plain", "utf-8"))
        msg.attach(MIMEText(html_body, "html", "utf-8"))

        raw = msg.as_string()
        if self.config.smtp_ssl:
            conn: smtplib.SMTP = smtplib.SMTP_SSL(self.config.smtp_host, self.config.smtp_port, timeout=30)
        else:
            conn = smtplib.SMTP(self.config.smtp_host, self.config.smtp_port, timeout=30)
            conn.starttls()
        try:
            if self.config.smtp_user and self.config.smtp_password:
                conn.login(self.config.smtp_user, self.config.smtp_password)
            try:
                conn.sendmail(sender, [recipient], raw.encode("utf-8"))
            except (smtplib.SMTPServerDisconnected, TimeoutError) as exc:
                raise DeliveryUnknown(f"ambiguous SMTP termination: {exc}") from exc
        finally:
            try:
                conn.quit()
            except Exception:
                pass
        return msg_id
