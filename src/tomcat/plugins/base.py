"""Plugin seam for personal collectors and deterministic renderers.

All personal workflows (GitHub Trending, Wangda course progress, Cert exam
reminders, WeChat group patrol) implement ``CollectorPlugin`` and are toggled
via ``[plugins.<name>]`` in ``config.toml``.  The core engine never imports
personal business logic directly.
"""

from __future__ import annotations

import datetime as dt
from typing import Any, Protocol

from tomcat.core.store import Store


class CollectorPlugin(Protocol):
    name: str
    deterministic_kinds: frozenset[str]

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool: ...

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int: ...

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None: ...
