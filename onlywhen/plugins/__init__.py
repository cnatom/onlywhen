"""Plugin registry: built-in plugins, ``<home>/plugins/<id>/`` directory plugins, and entry points.

Install rule (the single source of truth, see :func:`requires_install`): every plugin listed in
``INSTALL_REQUIRED_PLUGINS`` ships inside the binary but stays *uninstalled* until the user installs
it; once uninstalled it must leave no trace in the sidebar, API, CLI, collection, or outputs.
"""

from __future__ import annotations

from collections.abc import Iterable
from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from onlywhen.plugins.base import CollectorPlugin
from onlywhen.plugins.github_inbox import GitHubInboxPlugin
from onlywhen.plugins.github_trending import GitHubTrendingPlugin
from onlywhen.plugins.rss_digest import RssDigestPlugin
from onlywhen.plugins.sdk import discover_user_plugins
from onlywhen.plugins.wechat import WeChatPlugin

BUILTIN_PLUGINS: tuple[CollectorPlugin, ...] = (
    RssDigestPlugin(),
    GitHubInboxPlugin(),
    GitHubTrendingPlugin(),
    WeChatPlugin(),
)

# Built-in channel plugins (own a sidebar entry + UI) that stay UNINSTALLED until installed.
OPTIONAL_CHANNEL_PLUGINS: frozenset[str] = frozenset({"wechat"})
# Built-in background collectors that stay UNINSTALLED until installed.
OPTIONAL_COLLECTOR_PLUGINS: frozenset[str] = frozenset({"rss_digest", "github_inbox", "github_trending"})
INSTALL_REQUIRED_PLUGINS: frozenset[str] = OPTIONAL_CHANNEL_PLUGINS | OPTIONAL_COLLECTOR_PLUGINS


def requires_install(plugin_id: str) -> bool:
    """True for built-in plugins that are inactive until explicitly installed."""
    return plugin_id in INSTALL_REQUIRED_PLUGINS


def get_installed_plugin_ids(store: Any | None) -> set[str]:
    """Return the set of explicitly installed plugin IDs recorded in ``store``.

    Databases created before install tracking existed have no ``installed_plugins`` key; for
    those, a WeChat account on record implies the WeChat plugin was in use.
    """
    if store is None:
        return set()
    raw = store.get("installed_plugins")
    if raw is None:
        wx_accounts = store.get("wechat_accounts")
        return {"wechat"} if isinstance(wx_accounts, dict) and wx_accounts else set()
    if not isinstance(raw, list):
        return set()
    return {str(x).strip() for x in raw if str(x).strip()}


def is_plugin_active(plugin_id: str, installed: Iterable[str]) -> bool:
    """A plugin is active unless it requires install and is not installed."""
    return not requires_install(plugin_id) or plugin_id in set(installed)


def active_plugins(plugins: Iterable[Any], store: Any | None) -> list[Any]:
    """Filter ``plugins`` down to the ones currently active for ``store``."""
    installed = get_installed_plugin_ids(store)
    return [p for p in plugins if is_plugin_active(str(getattr(p, "name", "")), installed)]


def plugin_outputs(plugins: Iterable[Any], config: Any, store: Any | None) -> list[Any]:
    """Output adapters contributed (via ``build_output``) by currently active plugins."""
    outputs = []
    for plugin in active_plugins(plugins, store):
        build = getattr(plugin, "build_output", None)
        if callable(build):
            adapter = build(config.plugins.get(plugin.name, {}))
            if adapter is not None:
                outputs.append(adapter)
    return outputs


def discover_plugins(*, plugins_dir: Path | None = None) -> list[CollectorPlugin]:
    """Return built-in plugins + user directory plugins + entry-point plugins."""
    plugins: list[CollectorPlugin] = list(BUILTIN_PLUGINS)
    seen = {p.name for p in plugins}
    for inst in discover_user_plugins(plugins_dir):
        if getattr(inst, "name", None) and inst.name not in seen:
            plugins.append(inst)
            seen.add(inst.name)
    for group in ("onlywhen.plugins", "onlywhen.plugins"):
        for ep in entry_points(group=group):
            try:
                loaded = ep.load()
                inst = loaded() if callable(loaded) else loaded
                if getattr(inst, "name", None) and inst.name not in seen:
                    plugins.append(inst)
                    seen.add(inst.name)
            except Exception:
                continue
    return plugins


__all__ = [
    "BUILTIN_PLUGINS",
    "INSTALL_REQUIRED_PLUGINS",
    "OPTIONAL_CHANNEL_PLUGINS",
    "OPTIONAL_COLLECTOR_PLUGINS",
    "CollectorPlugin",
    "GitHubInboxPlugin",
    "GitHubTrendingPlugin",
    "RssDigestPlugin",
    "WeChatPlugin",
    "active_plugins",
    "discover_plugins",
    "get_installed_plugin_ids",
    "is_plugin_active",
    "plugin_outputs",
    "requires_install",
]
