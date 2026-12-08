"""Mail transport, rendering, watchers, and lazy compatibility exports."""

from __future__ import annotations

from typing import Any

__all__ = ["execute_action", "serve_actions"]


def __getattr__(name: str) -> Any:
    if name in ("execute_action", "serve_actions"):
        from tomcat.mail import action_server

        return getattr(action_server, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
