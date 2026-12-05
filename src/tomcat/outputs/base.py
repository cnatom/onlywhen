"""Output Switchboard base types: unified message, delivery receipt, and OutputAdapter seam."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol

_URGENCY_RANK = {"all": 0, "normal": 1, "urgent": 2}


def urgency_meets(msg_urgency: str, min_urgency: str) -> bool:
    return _URGENCY_RANK.get(msg_urgency, 1) >= _URGENCY_RANK.get(min_urgency, 1)


@dataclass(frozen=True)
class OutputMessage:
    """Normalized human-facing payload routed through the Output Switchboard."""

    report_id: str
    subject: str
    body_markdown: str
    html_body: str
    text_body: str
    urgency: str = "normal"  # "normal" | "urgent"
    timestamp: float = 0.0
    events: list[dict[str, Any]] = field(default_factory=list)
    actions: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class OutputDelivery:
    """Outcome of attempting to deliver an ``OutputMessage`` to one OutputAdapter."""

    output_name: str
    delivered: bool
    skipped_reason: str = ""
    receipt: str = ""
    error: str = ""
    ambiguous: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "output_name": self.output_name,
            "delivered": self.delivered,
            "skipped_reason": self.skipped_reason,
            "receipt": self.receipt,
            "error": self.error,
            "ambiguous": self.ambiguous,
        }


class OutputAdapter(Protocol):
    """First-class human-facing output surface (HTML Feed, Email, IM, Webhook, etc.)."""

    name: str
    label: str
    default_enabled: bool
    min_urgency: str

    def is_configured(self) -> bool: ...

    def send(self, msg: OutputMessage) -> str: ...
