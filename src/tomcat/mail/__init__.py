"""Mail subsystem: rendering, action tokens, action HTTP server, SMTP/IMAP, guard."""

from tomcat.mail.action_server import execute_action, serve_actions
from tomcat.mail.actions import ActionTokenService, inject_buttons, parse_actions
from tomcat.mail.guard import check_health, guard_tick
from tomcat.mail.render import (
    email_html,
    html_document,
    html_to_text,
    looks_like_html,
    markdown_to_html,
    plain_for_chat,
    sanitize_html,
    split_subject,
    strip_ansi,
)
from tomcat.mail.reply import ReplyWatcher, strip_quoted
from tomcat.mail.sent_followups import extract_commitments, ingest_sent_message
from tomcat.mail.transport import DeliveryUnknown, MailTransport, MemoryMailTransport, SMTPTransport
from tomcat.mail.watch import MailWatcher

__all__ = [
    "ActionTokenService",
    "DeliveryUnknown",
    "MailTransport",
    "MailWatcher",
    "MemoryMailTransport",
    "ReplyWatcher",
    "SMTPTransport",
    "check_health",
    "email_html",
    "execute_action",
    "extract_commitments",
    "guard_tick",
    "html_document",
    "html_to_text",
    "ingest_sent_message",
    "inject_buttons",
    "looks_like_html",
    "markdown_to_html",
    "parse_actions",
    "plain_for_chat",
    "sanitize_html",
    "serve_actions",
    "split_subject",
    "strip_ansi",
    "strip_quoted",
]
