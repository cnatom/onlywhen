"""Telegram Bot API output (zero external dependencies)."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from onlywhen.config import ChannelsConfig
from onlywhen.mail.render import plain_for_chat
from onlywhen.outputs.base import OutputMessage


class TelegramOutput:
    """Sends the plain-text body of a signal to one Telegram chat (optionally a forum thread)."""

    name = "telegram"
    label = "Telegram"
    default_enabled = True  # Active only when configured AND the switch is ON

    def __init__(self, config: ChannelsConfig, *, min_urgency: str = "normal") -> None:
        self.config = config
        self.min_urgency = min_urgency

    def is_configured(self) -> bool:
        return bool(self.config.telegram_token and self.config.telegram_chat)

    def send(self, msg: OutputMessage) -> str:
        if not self.is_configured():
            raise RuntimeError("Telegram output is not configured")
        url = f"https://api.telegram.org/bot{self.config.telegram_token}/sendMessage"
        if msg.subject:
            body_text = f"【{msg.subject}】\n{plain_for_chat(msg.text_body, limit=3400)}"
        else:
            body_text = plain_for_chat(msg.text_body, limit=3500)
        payload: dict[str, Any] = {
            "chat_id": self.config.telegram_chat,
            "text": body_text,
            "disable_web_page_preview": True,
        }
        if self.config.telegram_thread:
            payload["message_thread_id"] = self.config.telegram_thread

        proxy = self.config.telegram_proxy
        opener = (
            urllib.request.build_opener(urllib.request.ProxyHandler({"https": proxy, "http": proxy}))
            if proxy
            else urllib.request.build_opener()
        )
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with opener.open(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not data.get("ok"):
            raise RuntimeError(f"Telegram API error: {data}")
        return str(data["result"]["message_id"])
