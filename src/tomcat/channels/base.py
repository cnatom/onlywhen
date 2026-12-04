"""Notification mirror seam for secondary chat channels (Telegram, Weixin, etc.)."""

from __future__ import annotations

from typing import Protocol


class Notifier(Protocol):
    name: str

    def is_configured(self) -> bool: ...

    def send(self, subject: str, text: str) -> str: ...
