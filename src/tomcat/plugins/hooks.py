"""Aggregated optional plugin hooks consumed by the core runtime.

Core modules (``agent.judge``, ``runtime.dispatcher``, ``core.store``) must never name a
specific plugin. Instead, each plugin may declare any of these optional members and the
core asks :class:`PluginHooks` for the union / first answer:

==========================  =================================================================
Member                      Meaning
==========================  =================================================================
``deterministic_kinds``     Event kinds the plugin renders itself via ``render(events)``.
``singleton_kinds``         Event kinds that must never be batched with other events.
``must_speak_kinds``        Event kinds that always reach the user (never judged silent).
``judge_prompt_hint(p)``    Base system prompt for events of this plugin's kind.
``derive_subject(events)``  Short subject line for a report of this plugin's events.
``build_output(cfg)``       Optional ``OutputAdapter`` this plugin contributes (e.g. WeChat).
==========================  =================================================================
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import Any


def _kinds(plugins: Iterable[Any], attr: str) -> frozenset[str]:
    out: set[str] = set()
    for plugin in plugins:
        out.update(str(k) for k in (getattr(plugin, attr, None) or ()))
    return frozenset(out)


class PluginHooks:
    """Read-only view over the optional hooks of a fixed set of active plugins."""

    def __init__(self, plugins: Sequence[Any] = ()) -> None:
        self.plugins = list(plugins)
        self.singleton_kinds = _kinds(self.plugins, "singleton_kinds")
        self.must_speak_kinds = _kinds(self.plugins, "must_speak_kinds")

    def owner_of(self, kinds: Iterable[str]) -> list[Any]:
        """Plugins whose name or declared kinds intersect ``kinds``."""
        wanted = set(kinds)
        owners = []
        for plugin in self.plugins:
            declared = {str(getattr(plugin, "name", ""))}
            for attr in ("deterministic_kinds", "singleton_kinds", "must_speak_kinds", "event_kinds"):
                declared.update(str(k) for k in (getattr(plugin, attr, None) or ()))
            if declared & wanted:
                owners.append(plugin)
        return owners

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        kinds = {e["kind"] for e in events}
        for plugin in self.plugins:
            if kinds & set(getattr(plugin, "deterministic_kinds", None) or ()):
                rendered = plugin.render(events)
                if rendered is not None:
                    return rendered
        return None

    def prompt_hint(self, kinds: Iterable[str], persona: Any) -> str | None:
        for plugin in self.owner_of(kinds):
            hint_fn = getattr(plugin, "judge_prompt_hint", None)
            if callable(hint_fn):
                hint = hint_fn(persona)
                if hint:
                    return str(hint)
        return None

    def subject(self, events: list[dict[str, Any]]) -> str | None:
        for plugin in self.owner_of({e["kind"] for e in events}):
            subject_fn = getattr(plugin, "derive_subject", None)
            if callable(subject_fn):
                subject = subject_fn(events)
                if subject:
                    return str(subject)
        return None
