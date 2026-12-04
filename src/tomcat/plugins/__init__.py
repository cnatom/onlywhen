"""Plugin registry and built-in personal plugins."""

from __future__ import annotations

from tomcat.plugins.base import CollectorPlugin
from tomcat.plugins.cert import CertPlugin
from tomcat.plugins.github_trending import GitHubTrendingPlugin
from tomcat.plugins.wangda import WangdaPlugin
from tomcat.plugins.wechat import WeChatPlugin

BUILTIN_PLUGINS: tuple[CollectorPlugin, ...] = (
    GitHubTrendingPlugin(),
    WangdaPlugin(),
    CertPlugin(),
    WeChatPlugin(),
)

__all__ = [
    "BUILTIN_PLUGINS",
    "CertPlugin",
    "CollectorPlugin",
    "GitHubTrendingPlugin",
    "WangdaPlugin",
    "WeChatPlugin",
]
