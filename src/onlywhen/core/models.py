"""Core domain dataclasses shared across Tom Cat modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SENT_FOLLOWUP_SOURCE = "sent_followup"

# Core event kinds that are never merged into a multi-event report.
# Plugins add their own via ``singleton_kinds`` (see ``onlywhen.plugins.hooks``).
SINGLETON_EVENT_KINDS = frozenset({"mail", "weekly", "timer"})


@dataclass
class Event:
    id: str
    kind: str
    data: dict[str, Any]
    created: float = 0.0
    report_id: str | None = None


@dataclass
class Report:
    id: str
    body: str | None = None
    subject: str | None = None
    email_receipt: str | None = None
    receipts: dict[str, str] = field(default_factory=dict)
    done: int = 0
    attempts: int = 0
    retry_at: float = 0.0
    created: float = 0.0


@dataclass
class OpenLoop:
    id: str
    owner: str
    who: str = ""
    what: str = ""
    due: str = ""
    source: str = ""
    status: str = "open"
    created: float = 0.0
    updated: float = 0.0
    closed_at: float | None = None
    snooze_until: float | None = None


@dataclass
class TimerRecord:
    id: str
    created: float
    updated: float
    next_at: float
    repeat_rule: str
    action: str
    payload: dict[str, Any]
    reason: str = ""
    created_by: str = "agent"
    status: str = "active"
    last_fired: float = 0.0
    fires: int = 0
    max_fires: int | None = None
    grace_sec: int = 7200


@dataclass
class DecisionOutcome:
    decision: str  # "speak" | "silent" | "act"
    reason: str = ""
    subject: str = ""
    html: str = ""
    actions: list[dict[str, Any]] = field(default_factory=list)
    action_results: list[dict[str, Any]] = field(default_factory=list)
    elapsed_ms: int = 0
    error: str = ""
