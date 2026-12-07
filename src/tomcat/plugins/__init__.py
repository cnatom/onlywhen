"""Plugin registry: built-in plugins + third-party ``tomcat.plugins`` entry-point discovery."""

from __future__ import annotations

from importlib.metadata import entry_points

from tomcat.plugins.base import CollectorPlugin
from tomcat.plugins.cert import CertPlugin
from tomcat.plugins.github_inbox import GitHubInboxPlugin
from tomcat.plugins.github_trending import GitHubTrendingPlugin
from tomcat.plugins.rss_digest import RssDigestPlugin
from tomcat.plugins.wangda import WangdaPlugin
from tomcat.plugins.wechat import WeChatPlugin

BUILTIN_PLUGINS: tuple[CollectorPlugin, ...] = (
    RssDigestPlugin(),
    GitHubInboxPlugin(),
    GitHubTrendingPlugin(),
    WangdaPlugin(),
    CertPlugin(),
    WeChatPlugin(),
)


def discover_plugins() -> list[CollectorPlugin]:
    """Return built-in plugins plus any installed ``onlywhen.plugins`` / ``tomcat.plugins`` entry points."""
    plugins: list[CollectorPlugin] = list(BUILTIN_PLUGINS)
    seen = {p.name for p in plugins}
    for group in ("onlywhen.plugins", "tomcat.plugins"):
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
    "CertPlugin",
    "CollectorPlugin",
    "GitHubInboxPlugin",
    "GitHubTrendingPlugin",
    "RssDigestPlugin",
    "WangdaPlugin",
    "WeChatPlugin",
    "discover_plugins",
]
