"""Plugin seam for collectors, channels, and plugin-owned UI panels.

Third-party developers can ship an OnlyWhen plugin package exposing an entry
point under ``onlywhen.plugins`` (or legacy ``onlywhen.plugins``).  A plugin can
provide:
  - Declarative config (``config_mode = "form" | "prompt" | "custom"``)
  - Live account instances (``get_accounts``)
  - Its own static web UI directory (``get_ui_dir`` -> mounted at
    ``/plugins/<name>/ui/``)
  - Its own scoped API handler (``handle_api`` -> mounted at
    ``/api/plugins/<name>/<action>``)
"""

from __future__ import annotations

import datetime as dt
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from onlywhen.core.store import Store


@runtime_checkable
class CollectorPlugin(Protocol):
    name: str
    deterministic_kinds: frozenset[str]

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool: ...

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int: ...

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None: ...


def plugin_ui_dir(plugin: Any) -> Path | None:
    """Return the plugin's static UI directory if it provides a custom UI panel."""
    getter = getattr(plugin, "get_ui_dir", None)
    if callable(getter):
        res = getter()
        if isinstance(res, (str, Path)):
            p = Path(res).resolve()
            if p.is_dir() and (p / "index.html").is_file():
                return p
    return None


def plugin_metadata(
    plugin: Any,
    *,
    store: Store,
    plugin_cfg: dict[str, Any],
    enabled: bool,
    accounts_override: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Serialize a plugin into the generic descriptor consumed by the desktop host."""
    name = str(getattr(plugin, "name", ""))
    ui_dir = plugin_ui_dir(plugin)
    accounts: list[dict[str, Any]] = []
    if accounts_override is not None:
        accounts = list(accounts_override)
    else:
        acct_fn = getattr(plugin, "get_accounts", None)
        if callable(acct_fn):
            try:
                accounts = list(acct_fn(store, plugin_cfg) or [])
            except Exception:
                accounts = []
    return {
        "name": name,
        "label": str(getattr(plugin, "label", "") or name),
        "subtitle": str(getattr(plugin, "subtitle", "") or ""),
        "tier": str(getattr(plugin, "tier", "3RD-PARTY")),
        "directions": list(getattr(plugin, "directions", ("INPUT",))),
        "config_mode": str(getattr(plugin, "config_mode", "form")),
        "has_ui": ui_dir is not None,
        "ui_url": f"/plugins/{name}/ui/" if ui_dir is not None else "",
        "accounts": accounts,
        "enabled": enabled,
        "uninstallable": name != "email",
    }
