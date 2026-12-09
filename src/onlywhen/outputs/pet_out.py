"""Desktop Pet output surface & real-time SSE event broker (Codex v1/v2 spritesheet compatible)."""

from __future__ import annotations

import json
import queue
import threading
import time
from pathlib import Path
from typing import Any

from onlywhen.outputs.base import OutputMessage


def discover_codex_pets(pets_dir: Path | None = None) -> list[dict[str, Any]]:
    """Discover Codex-standard pet packages (``pet.json`` + ``spritesheet.webp``) in ``~/.codex/pets``."""
    base = pets_dir or (Path.home() / ".codex" / "pets")
    if not base.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for entry in sorted(base.iterdir()):
        if not entry.is_dir():
            continue
        meta_file = entry / "pet.json"
        if not meta_file.is_file():
            continue
        try:
            meta = json.loads(meta_file.read_text(encoding="utf-8", errors="replace"))
        except Exception:
            continue
        sprite_rel = str(meta.get("spritesheetPath") or "spritesheet.webp")
        sprite_path = (entry / sprite_rel).resolve()
        if not sprite_path.is_file():
            continue
        ver = int(meta.get("spriteVersionNumber") or 1)
        found.append(
            {
                "id": str(meta.get("id") or entry.name),
                "dir_name": entry.name,
                "displayName": str(meta.get("displayName") or entry.name),
                "description": str(meta.get("description") or ""),
                "spriteVersionNumber": 2 if ver == 2 else 1,
                "rows": 11 if ver == 2 else 9,
                "columns": 8,
                "sprite_path": str(sprite_path),
            }
        )
    return found


class PetEventBroker:
    """Thread-safe pub/sub broker pushing real-time pet states & speech bubbles over SSE."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue[dict[str, Any]]] = []
        self._last_state: dict[str, Any] = {
            "type": "state",
            "state": "idle",
            "mode": "silent",
            "ts": time.time(),
        }
        self._last_bubble: dict[str, Any] | None = None

    def subscribe(self) -> queue.Queue[dict[str, Any]]:
        q: queue.Queue[dict[str, Any]] = queue.Queue(maxsize=64)
        with self._lock:
            self._subscribers.append(q)
            q.put_nowait(dict(self._last_state))
            if self._last_bubble and (time.time() - float(self._last_bubble.get("ts", 0))) < 15:
                q.put_nowait(dict(self._last_bubble))
        return q

    def unsubscribe(self, q: queue.Queue[dict[str, Any]]) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)

    def publish(self, event: dict[str, Any]) -> None:
        payload = {"ts": time.time(), **event}
        with self._lock:
            if payload.get("type") == "state":
                self._last_state = payload
            elif payload.get("type") == "bubble":
                self._last_bubble = payload
            dead: list[queue.Queue[dict[str, Any]]] = []
            for q in self._subscribers:
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    dead.append(q)
            for q in dead:
                self._subscribers.remove(q)

    def set_state(self, state: str, *, mode: str | None = None, detail: str = "") -> None:
        ev: dict[str, Any] = {"type": "state", "state": state, "detail": detail}
        if mode is not None:
            ev["mode"] = mode
        else:
            ev["mode"] = self._last_state.get("mode", "silent")
        self.publish(ev)

    def say(
        self,
        text: str,
        *,
        title: str = "",
        state: str = "waving",
        urgency: str = "normal",
        ttl_sec: int = 12,
        report_id: str = "",
        quote: dict[str, Any] | None = None,
        msg_id: str = "",
    ) -> None:
        ev: dict[str, Any] = {
            "type": "bubble",
            "state": state,
            "title": title,
            "text": text[:400],
            "urgency": urgency,
            "ttl_sec": ttl_sec,
            "report_id": report_id,
        }
        if msg_id:
            ev["msg_id"] = msg_id
        if isinstance(quote, dict) and quote:
            ev["quote"] = quote
        self.publish(ev)


# Global default broker shared between Dispatcher, ActionServer SSE, and Relay
_DEFAULT_BROKER = PetEventBroker()


def get_pet_broker() -> PetEventBroker:
    return _DEFAULT_BROKER


class PetOutput:
    """First-class Desktop Pet output adapter with independent ON/OFF switch."""

    name = "pet"
    label = "Desktop Pet"
    default_enabled = True

    def __init__(
        self,
        broker: PetEventBroker | None = None,
        *,
        min_urgency: str = "normal",
    ) -> None:
        self.broker = broker or get_pet_broker()
        self.min_urgency = min_urgency

    def is_configured(self) -> bool:
        return True

    def send(self, msg: OutputMessage) -> str:
        # Concise 1-2 line bubble text suitable for a floating desktop pet
        snippet = " ".join((msg.text_body or msg.body_markdown or msg.subject).split())
        if len(snippet) > 120:
            snippet = snippet[:117].rstrip() + "…"
        self.broker.say(
            snippet or msg.subject,
            title=msg.subject,
            state="waving" if msg.urgency == "urgent" else "waiting",
            urgency=msg.urgency,
            ttl_sec=14 if msg.urgency == "urgent" else 10,
            report_id=msg.report_id,
        )
        return f"pet:{msg.report_id}"
