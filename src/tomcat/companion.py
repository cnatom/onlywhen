"""Focused-chat real-time companion tracker & message debouncer.

In ``companion`` (实时) mode, the desktop pet acts as a sidekick for the chat
window the user is *actively* conversing in — instead of firing on every noisy
group chat.

A chat becomes the active focus automatically when:
  1. The user sends a message in that chat (``is_self=True``), OR
  2. The ingest payload declares ``active_chat`` matching the message's chat, OR
  3. The user explicitly pins a focus chat via ``/api/pet/focus``.

Focus stays active for ``focus_ttl_sec`` (default 10 minutes) and refreshes on
every new turn in that chat.  Rapid bursts of messages in the focused chat are
coalesced over a short debounce window (default 2.0s) so the sidekick reacts
once with full conversational context rather than spamming multiple bubbles.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from typing import Any


class CompanionEngine:
    """Thread-safe active-chat focus tracker and debounce coalescer."""

    def __init__(
        self,
        *,
        focus_ttl_sec: float = 600.0,
        debounce_sec: float = 2.0,
        history_size: int = 8,
    ) -> None:
        self.focus_ttl_sec = focus_ttl_sec
        self.debounce_sec = debounce_sec
        self._history_size = history_size
        self._lock = threading.Lock()
        self._focus_chat: str = ""
        self._focus_until: float = 0.0
        self._paused: bool = False
        self._histories: dict[str, deque[dict[str, Any]]] = {}
        self._pending: dict[str, list[dict[str, Any]]] = {}
        self._timers: dict[str, threading.Timer] = {}

    def get_status(self, now: float | None = None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        with self._lock:
            active = self._focus_chat if (self._focus_chat and ts < self._focus_until and not self._paused) else ""
            return {
                "focus_chat": active,
                "paused": self._paused,
                "expires_in": max(0, int(self._focus_until - ts)) if active else 0,
            }

    def set_focus(self, chat: str, *, paused: bool = False, now: float | None = None) -> dict[str, Any]:
        ts = time.time() if now is None else now
        with self._lock:
            self._paused = paused
            cleaned = chat.strip()
            if cleaned and not paused:
                self._focus_chat = cleaned
                self._focus_until = ts + self.focus_ttl_sec
            elif not cleaned:
                self._focus_chat = ""
                self._focus_until = 0.0
        return self.get_status(now=ts)

    def should_react(self, event: dict[str, Any], *, now: float | None = None) -> tuple[bool, str]:
        """Update focus state from an incoming event and return ``(should_react, chat_key)``."""
        ts = time.time() if now is None else now
        chat = str(event.get("chat") or event.get("sender") or "").strip()
        active_chat = str(event.get("active_chat") or "").strip()
        is_self = bool(event.get("is_self"))
        urgent = bool(event.get("urgent"))

        with self._lock:
            if chat:
                hist = self._histories.setdefault(chat, deque(maxlen=self._history_size))
                hist.append(
                    {
                        "sender": "我" if is_self else (str(event.get("sender") or chat) or "对方"),
                        "is_self": is_self,
                        "text": str(event.get("text") or "")[:300],
                        "ts": ts,
                    }
                )

            if urgent:
                return True, chat or "提醒"

            if self._paused or not chat:
                return False, chat

            # Explicit foreground window match from OS bridge
            if active_chat:
                if active_chat == chat:
                    self._focus_chat = chat
                    self._focus_until = ts + self.focus_ttl_sec
                    return True, chat
                # Foreground is a different chat window: stay quiet for background groups
                return False, chat

            # Zero-permission auto-focus: user just spoke in this chat
            if is_self:
                self._focus_chat = chat
                self._focus_until = ts + self.focus_ttl_sec
                return True, chat

            # Incoming message in the currently focused chat
            if self._focus_chat == chat and ts < self._focus_until:
                self._focus_until = ts + self.focus_ttl_sec
                return True, chat

            return False, chat

    def get_recent_context(self, chat: str) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._histories.get(chat, ()))

    def submit_debounced(
        self,
        chat: str,
        event: dict[str, Any],
        callback: Callable[[str, list[dict[str, Any]], list[dict[str, Any]]], None],
    ) -> None:
        """Coalesce rapid messages in ``chat`` over ``debounce_sec`` before invoking ``callback``."""
        if self.debounce_sec <= 0:
            callback(chat, [event], self.get_recent_context(chat))
            return

        def _flush() -> None:
            with self._lock:
                batch = self._pending.pop(chat, [])
                self._timers.pop(chat, None)
                ctx = list(self._histories.get(chat, ()))
            if batch:
                callback(chat, batch, ctx)

        with self._lock:
            self._pending.setdefault(chat, []).append(event)
            old = self._timers.pop(chat, None)
            if old is not None:
                old.cancel()
            t = threading.Timer(self.debounce_sec, _flush)
            t.daemon = True
            self._timers[chat] = t
            t.start()
