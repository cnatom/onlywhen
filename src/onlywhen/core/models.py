"""Core domain constants shared across OnlyWhen modules."""

from __future__ import annotations

SENT_FOLLOWUP_SOURCE = "sent_followup"

# Core event kinds that are never merged into a multi-event report.
SINGLETON_EVENT_KINDS = frozenset({"mail", "weekly", "timer"})

