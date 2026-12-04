"""Local HTTP callback server for one-click email action buttons."""

from __future__ import annotations

import html
import json
import logging
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tomcat.core.store import Store
from tomcat.mail.actions import ActionTokenService
from tomcat.scheduling.reminders import ReminderService


def render_page(title: str, detail: str, *, ok: bool = True) -> bytes:
    accent = "#0a66c2" if ok else "#b91c1c"
    body = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title></head>"
        '<body style="margin:0;padding:24px;background:#f5f6f8;'
        "font-family:-apple-system,'PingFang SC',sans-serif;\">"
        '<div style="max-width:480px;margin:32px auto;background:#fff;border:1px solid #e5e7eb;'
        f'border-radius:14px;padding:24px;border-top:4px solid {accent};">'
        f'<h2 style="margin:0 0 12px;font-size:19px;color:#111827;">{html.escape(title)}</h2>'
        f'<p style="margin:0;font-size:15px;line-height:1.6;color:#374151;">{html.escape(detail)}</p>'
        "</div></body></html>"
    )
    return body.encode("utf-8")


def execute_action(
    store: Store,
    action: str,
    payload: dict[str, Any],
    *,
    reminders: ReminderService | None = None,
) -> tuple[bool, str, str | None]:
    """Execute a validated action.  Returns ``(ok, message, redirect_url)``."""
    if action == "open_source":
        url = str(payload.get("url") or "")
        if not url.startswith("https://"):
            return False, "无效的跳转链接", None
        return True, "正在跳转…", url
    if action == "close_loop":
        loop_id = str(payload.get("loop") or "")
        closed = store.close_loop(loop_id, "email_button")
        return (True, f"已关闭闭环 {loop_id}", None) if closed else (False, f"未找到闭环 {loop_id}", None)
    if action == "snooze_loop":
        loop_id = str(payload.get("loop") or "")
        hours = int(payload.get("hours") or 24)
        snoozed = store.snooze_loop(loop_id, hours)
        return (
            (True, f"已将闭环 {loop_id} 延后 {hours} 小时", None)
            if snoozed
            else (False, f"未找到闭环 {loop_id}", None)
        )
    if action == "undo_calendar":
        if reminders is None:
            return False, "未配置日历服务", None
        uid = str(payload.get("uid") or "")
        date = str(payload.get("date") or "")
        reminders.cancel(uid=uid, date=date)
        return True, f"已撤销日历提醒 {uid}", None
    if action == "test":
        return True, "测试动作执行成功", None
    return False, f"未知动作：{action}", None


def make_handler(
    store: Store,
    tokens: ActionTokenService,
    *,
    reminders: ReminderService | None = None,
    logger: logging.Logger | None = None,
) -> type[BaseHTTPRequestHandler]:
    class ActionHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            if logger:
                logger.info("action_http " + fmt, *args)

        def _send(self, status: int, content: bytes, content_type: str = "text/html; charset=utf-8") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/health":
                self._send(200, json.dumps({"ok": True}).encode("utf-8"), "application/json")
                return
            if not path.startswith("/a/"):
                self._send(404, render_page("未找到页面", "路径无效。", ok=False))
                return
            token = path[3:].strip("/")
            ok, status, record = tokens.consume(token)
            if not ok or record is None:
                reasons = {
                    "not_found": "链接无效或不存在。",
                    "already_used": "该按钮已经点过，不能重复执行。",
                    "expired": "该按钮已过期。",
                }
                self._send(410, render_page("无法执行", reasons.get(status, status), ok=False))
                return
            exec_ok, msg, redirect = execute_action(
                store, record["action"], record["payload"], reminders=reminders
            )
            if redirect:
                self.send_response(302)
                self.send_header("Location", redirect)
                self.end_headers()
                return
            self._send(200 if exec_ok else 400, render_page("已完成" if exec_ok else "执行失败", msg, ok=exec_ok))

    return ActionHandler


def serve_actions(
    host: str,
    port: int,
    store: Store,
    tokens: ActionTokenService,
    *,
    reminders: ReminderService | None = None,
    logger: logging.Logger | None = None,
) -> ThreadingHTTPServer:
    handler = make_handler(store, tokens, reminders=reminders, logger=logger)
    return ThreadingHTTPServer((host, port), handler)
