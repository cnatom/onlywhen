"""Telegram Bot API mirror adapter (zero external dependencies)."""

from __future__ import annotations

import json
import urllib.request
from typing import Any

from onlywhen.config import ChannelsConfig
from onlywhen.mail.render import plain_for_chat


class TelegramNotifier:
    name = "telegram"

    def __init__(self, config: ChannelsConfig) -> None:
        self.config = config

    def is_configured(self) -> bool:
        return bool(self.config.telegram_token and self.config.telegram_chat)

    def send(self, subject: str, text: str) -> str:
        if not self.is_configured():
            raise RuntimeError("Telegram notifier is not configured")
        url = f"https://api.telegram.org/bot{self.config.telegram_token}/sendMessage"
        body_text = f"【{subject}】\n{plain_for_chat(text, limit=3400)}" if subject else plain_for_chat(text, limit=3500)
        payload: dict[str, Any] = {
            "chat_id": self.config.telegram_chat,
            "text": body_text,
            "disable_web_page_preview": True,
        }
        if self.config.telegram_thread:
            payload["message_thread_id"] = self.config.telegram_thread

        opener = (
            urllib.request.build_opener(
                urllib.request.ProxyHandler({"https": self.config.telegram_proxy, "http": self.config.telegram_proxy})
            )
            if self.config.telegram_proxy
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
