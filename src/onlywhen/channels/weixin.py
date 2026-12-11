"""Weixin channel mirror adapter (delegates to a configured external sender CLI)."""

from __future__ import annotations

import os
import subprocess
from typing import Any

from onlywhen.config import ChannelsConfig
from onlywhen.mail.render import plain_for_chat


class WeixinNotifier:
    name = "weixin"

    def __init__(self, config: ChannelsConfig) -> None:
        self.config = config

    def is_configured(self) -> bool:
        return bool(self.config.weixin_chat and self.config.weixin_sender_cmd)

    def send(self, subject: str, text: str) -> str:
        if not self.is_configured():
            raise RuntimeError("Weixin notifier is not configured")
        msg = f"【{subject}】\n{plain_for_chat(text, limit=1800)}" if subject else plain_for_chat(text, limit=1800)
        kw: dict[str, Any] = {"creationflags": 0x08000000} if os.name == "nt" else {}
        proc = subprocess.run(
            [*self.config.weixin_sender_cmd, self.config.weixin_chat, msg],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            **kw,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"weixin sender failed: {(proc.stderr or proc.stdout)[:300]}")
        return (proc.stdout or "sent").strip()[:120]
