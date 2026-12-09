"""WeChat output owned by the optional ``wechat`` plugin.

Delivery is delegated to a user-configured external sender CLI, invoked as
``<sender_cmd...> <chat> <message>``. Configure it under ``[plugins.wechat]``::

    [plugins.wechat]
    chat = "文件传输助手"
    sender_cmd = ["wx-send"]
"""

from __future__ import annotations

import os
import subprocess
from typing import Any

from onlywhen.mail.render import plain_for_chat
from onlywhen.outputs.base import OutputMessage


class WeChatOutput:
    # The switch / receipt key stays "weixin" so existing user switches keep working.
    name = "weixin"
    label = "微信"
    plugin = "wechat"
    default_enabled = True  # Active only when configured AND the switch is ON

    def __init__(self, plugin_cfg: dict[str, Any], *, min_urgency: str = "normal") -> None:
        self.chat = str(plugin_cfg.get("chat") or "")
        raw_cmd = plugin_cfg.get("sender_cmd") or []
        self.sender_cmd = [str(x) for x in raw_cmd] if isinstance(raw_cmd, list) else []
        self.min_urgency = min_urgency

    def is_configured(self) -> bool:
        return bool(self.chat and self.sender_cmd)

    def send(self, msg: OutputMessage) -> str:
        if not self.is_configured():
            raise RuntimeError("WeChat output is not configured")
        body = plain_for_chat(msg.text_body, limit=1800)
        text = f"【{msg.subject}】\n{body}" if msg.subject else body
        kw: dict[str, Any] = {"creationflags": 0x08000000} if os.name == "nt" else {}
        proc = subprocess.run(
            [*self.sender_cmd, self.chat, text],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=30,
            **kw,
        )
        if proc.returncode != 0:
            raise RuntimeError(f"wechat sender failed: {(proc.stderr or proc.stdout)[:300]}")
        return (proc.stdout or "sent").strip()[:120]
