"""Diagnostics, live connectivity verification (``doctor --verify``), and welcome handshake mail."""

from __future__ import annotations

import datetime as dt
import imaplib
import smtplib
from typing import Any

from onlywhen.agent.runner import ModelRunner
from onlywhen.channels.base import Notifier
from onlywhen.config import Config
from onlywhen.core.store import Store
from onlywhen.mail.actions import ActionTokenService, inject_buttons
from onlywhen.mail.guard import check_health
from onlywhen.mail.render import email_html, html_to_text
from onlywhen.mail.transport import MailTransport
from onlywhen.plugins.base import CollectorPlugin
from onlywhen.scheduling.calendar_caldav import CalendarProvider


def _probe_model(config: Config, runner: ModelRunner) -> dict[str, Any]:
    harness_name = getattr(runner, "name", "")
    if harness_name and harness_name != "direct-api":
        detect_fn = getattr(runner, "detect", None)
        if callable(detect_fn):
            info = detect_fn()
            if not info.installed:
                return {"ok": False, "skipped": True, "harness": harness_name, "detail": info.detail}
            if not info.authenticated:
                return {"ok": False, "skipped": True, "harness": harness_name, "detail": info.detail}
    elif not config.model.api_key and (config.harness.provider or "direct-api") == "direct-api":
        return {"ok": False, "skipped": True, "harness": harness_name or "direct-api", "detail": f"missing env {config.model.api_key_env}"}
    fallback_name = harness_name or config.harness.provider or "direct-api"
    try:
        reply = runner.run("Reply with OK only.", "ping", budget=30)
        return {"ok": True, "harness": fallback_name, "detail": reply.strip()[:60]}
    except Exception as exc:
        return {"ok": False, "harness": fallback_name, "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}


def _probe_smtp(config: Config) -> dict[str, Any]:
    mcfg = config.mail
    if not mcfg.smtp_host or not mcfg.smtp_user:
        return {"ok": False, "skipped": True, "detail": "smtp_host or smtp_user not configured"}
    try:
        if mcfg.smtp_ssl:
            conn: smtplib.SMTP = smtplib.SMTP_SSL(mcfg.smtp_host, mcfg.smtp_port, timeout=15)
        else:
            conn = smtplib.SMTP(mcfg.smtp_host, mcfg.smtp_port, timeout=15)
            conn.starttls()
        try:
            if mcfg.smtp_password:
                conn.login(mcfg.smtp_user, mcfg.smtp_password)
            conn.noop()
        finally:
            try:
                conn.quit()
            except Exception:
                pass
        return {"ok": True, "detail": f"{mcfg.smtp_host}:{mcfg.smtp_port}"}
    except Exception as exc:
        return {"ok": False, "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}


def _probe_imap(config: Config) -> dict[str, Any]:
    mcfg = config.mail
    if not mcfg.imap_host or not mcfg.imap_user or not mcfg.imap_password:
        return {"ok": False, "skipped": True, "detail": "IMAP watcher not configured"}
    try:
        conn = imaplib.IMAP4_SSL(mcfg.imap_host, mcfg.imap_port, timeout=15)
        try:
            conn.login(mcfg.imap_user, mcfg.imap_password)
            conn.select("INBOX", readonly=True)
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return {"ok": True, "detail": f"{mcfg.imap_host}:{mcfg.imap_port}"}
    except Exception as exc:
        return {"ok": False, "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}


def _probe_calendar(config: Config, calendar: CalendarProvider | None) -> dict[str, Any]:
    if not config.calendar.enabled or calendar is None:
        return {"ok": False, "skipped": True, "detail": "calendar disabled"}
    try:
        now = dt.datetime.now(config.tz)
        events = calendar.fetch_events(now, now + dt.timedelta(days=1))
        return {"ok": True, "detail": f"fetched {len(events)} upcoming event(s)"}
    except Exception as exc:
        return {"ok": False, "detail": f"{type(exc).__name__}: {str(exc)[:200]}"}


def run_doctor(
    config: Config,
    store: Store,
    *,
    runner: ModelRunner | None = None,
    calendar: CalendarProvider | None = None,
    plugins: list[CollectorPlugin] | None = None,
    notifiers: list[Notifier] | None = None,
    verify: bool = False,
) -> dict[str, Any]:
    report: dict[str, Any] = {
        "home": str(config.paths.home),
        "db_path": str(config.paths.db_path),
        "db_exists": config.paths.db_path.is_file(),
        "model_backend": config.harness.provider or "direct-api",
        "model_name": config.model.model,
        "api_key_set": bool(config.model.api_key),
        "calendar_enabled": config.calendar.enabled,
        "enabled_plugins": [
            p.name for p in (plugins or []) if p.is_enabled(config.plugins.get(p.name, {}))
        ],
        "channels": {n.name: n.is_configured() for n in (notifiers or [])},
        "health": check_health(config),
        "update": store.get("update_last_status"),
    }
    if verify:
        report["verify"] = {
            "model": _probe_model(config, runner) if runner is not None else {"ok": False, "skipped": True},
            "smtp": _probe_smtp(config),
            "imap": _probe_imap(config),
            "calendar": _probe_calendar(config, calendar),
        }
    return report


def send_welcome_email(
    config: Config,
    mail: MailTransport,
    tokens: ActionTokenService,
) -> dict[str, Any]:
    """Send a first-run handshake card with a live one-click verification button."""
    p = config.persona
    card = (
        '<div style="max-width:640px;width:100%;margin:0 auto;background:#ffffff;'
        'border:1px solid #e5e7eb;border-radius:14px;padding:24px;'
        "font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;\">"
        f'<div style="font-size:12px;color:#6b7280;margin-bottom:6px;">{p.bot_name} · 初次握手验证</div>'
        f'<h2 style="margin:0 0 8px;font-size:20px;font-weight:600;color:#111827;">你好，{p.user_name}，我已经就位</h2>'
        '<p style="margin:0 0 16px;font-size:14px;color:#6b7280;">收到这封邮件说明你的发信通道已经打通。</p>'
        '<hr style="border:0;border-top:1px solid #eceef2;margin:0 0 16px;">'
        '<p style="margin:0 0 12px;font-size:15px;line-height:1.7;color:#1f2937;">'
        '接下来我会在后台每 5 分钟安静巡检一次：<strong>没事不打扰</strong>，'
        '有新邮件、到期提醒或需要你拍板的事时，再发一张这样的简报卡片给你。'
        "</p>"
        '<div style="padding:12px 14px;border-radius:8px;border-left:3px solid #0a66c2;background:#f5f8ff;'
        'font-size:14px;line-height:1.6;color:#1f2937;margin:16px 0;">'
        "点击下方按钮即可验证一键交互链路；本机访问 "
        f"<strong>http://{config.mail.action_host}:{config.mail.action_port}/ui</strong> "
        "可随时查看闭环、计时器、决策日志与秘书记忆。"
        "</div>"
        '<div style="font-size:12px;color:#6b7280;margin-top:16px;">直接回复这封邮件即可开始对话。</div>'
        "</div>"
    )
    doc = email_html(card)
    btn_html, btn_plain = tokens.render_buttons(
        [{"label": "点我验证按钮", "action": "test", "payload": {"source": "welcome"}}]
    )
    final_html = inject_buttons(doc, btn_html)
    plain = html_to_text(doc) + (f"\n\n{btn_plain}" if btn_plain else "")
    subject = f"{p.bot_name}已就位：初次握手验证"
    msg_id = mail.send(subject=subject, html_body=final_html, text_body=plain)
    return {"ok": True, "subject": subject, "message_id": msg_id}
