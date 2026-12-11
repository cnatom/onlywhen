"""Plugin registry: built-in plugins + third-party ``onlywhen.plugins`` entry-point discovery."""

from __future__ import annotations

from importlib.metadata import entry_points
from pathlib import Path
from typing import Any

from onlywhen.plugins.base import CollectorPlugin
from onlywhen.plugins.cert import CertPlugin
from onlywhen.plugins.github_inbox import GitHubInboxPlugin
from onlywhen.plugins.github_trending import GitHubTrendingPlugin
from onlywhen.plugins.rss_digest import RssDigestPlugin
from onlywhen.plugins.sdk import discover_user_plugins
from onlywhen.plugins.wangda import WangdaPlugin
from onlywhen.plugins.wechat import WeChatPlugin

BUILTIN_PLUGINS: tuple[CollectorPlugin, ...] = (
    RssDigestPlugin(),
    GitHubInboxPlugin(),
    GitHubTrendingPlugin(),
    WangdaPlugin(),
    CertPlugin(),
    WeChatPlugin(),
)

# Optional channel plugins that ship bundled in the repo/binary for offline install,
# but remain UNINSTALLED by default until the user explicitly installs them.
OPTIONAL_CHANNEL_PLUGINS: frozenset[str] = frozenset({"wechat"})
PRIVATE_SCHEDULER_PLUGINS: frozenset[str] = frozenset(
    {"rss_digest", "github_inbox", "github_trending", "wangda", "cert"}
)


def get_installed_plugin_ids(store: Any | None) -> set[str]:
    """Return the set of explicitly installed plugin IDs from ``store``."""
    if store is None:
        return set()
    raw = store.get("installed_plugins")
    if not isinstance(raw, list):
        return set()
    return {str(x).strip() for x in raw if str(x).strip()}


def discover_plugins(*, plugins_dir: Path | None = None) -> list[CollectorPlugin]:
    """Return built-in plugins + user directory plugins + entry-point plugins."""
    plugins: list[CollectorPlugin] = list(BUILTIN_PLUGINS)
    seen = {p.name for p in plugins}
    for inst in discover_user_plugins(plugins_dir):
        if getattr(inst, "name", None) and inst.name not in seen:
            plugins.append(inst)
            seen.add(inst.name)
    for ep in entry_points(group="onlywhen.plugins"):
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
    "OPTIONAL_CHANNEL_PLUGINS",
    "PRIVATE_SCHEDULER_PLUGINS",
    "CertPlugin",
    "CollectorPlugin",
    "GitHubInboxPlugin",
    "GitHubTrendingPlugin",
    "RssDigestPlugin",
    "WangdaPlugin",
    "WeChatPlugin",
    "discover_plugins",
    "get_installed_plugin_ids",
]
