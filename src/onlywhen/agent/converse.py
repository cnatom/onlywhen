"""Conversational reply engine: turns user email replies into multi-turn dialogue."""

from __future__ import annotations

import logging
import os
import subprocess
import time
from collections.abc import Callable
from typing import Any

from onlywhen.agent.prompts import build_email_converse_system, build_email_converse_user
from onlywhen.agent.runner import ModelRunner
from onlywhen.config import Config
from onlywhen.core.store import Store


class ConversationEngine:
    def __init__(
        self,
        config: Config,
        store: Store,
        runner: ModelRunner,
        *,
        send_reply: Callable[[dict[str, Any], str], str | None],
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.runner = runner
        self.send_reply = send_reply
        self.logger = logger

    def answer(self, reply_event: dict[str, Any]) -> str:
        data = reply_event["data"]
        user_msg = str(data.get("body") or "").strip()
        subject = str(data.get("subject") or "")
        original = str(data.get("original_body") or "")[:1500]
        p = self.config.persona

        system = build_email_converse_system(p)
        user_text = build_email_converse_user(subject=subject, original=original, user_msg=user_msg)

        if self.config.model.converse_cmd:
            kw: dict[str, Any] = {"creationflags": 0x08000000} if os.name == "nt" else {}
            proc = subprocess.run(
                [*self.config.model.converse_cmd, user_text],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(60, self.config.model.budget_sec),
                **kw,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                return proc.stdout.strip()

        return self.runner.run(system, user_text, budget=self.config.model.budget_sec).strip()

    def drain_replies(self) -> int:
        handled = 0
        for ev in self.store.pending_replies():
            try:
                reply_body = self.answer(ev)
                receipt = self.send_reply(ev["data"], reply_body)
                self.store.mark_event_handled(ev["id"], receipt or "replied")
                self.store.add_interaction(
                    f"reply:{ev['id']}",
                    "email",
                    "out",
                    time.time(),
                    subject=ev["data"].get("subject", ""),
                    summary=reply_body[:500],
                    thread_key=ev["data"].get("message_id", ""),
                )
                handled += 1
            except Exception as exc:
                if self.logger:
                    self.logger.error("drain_reply_failed id=%s err=%s", ev["id"], exc)
        return handled
