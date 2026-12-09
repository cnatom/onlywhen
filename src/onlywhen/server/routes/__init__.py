"""Domain route modules registered on the OnlyWhen HTTP Router."""

from __future__ import annotations

from onlywhen.server.context import ServerContext
from onlywhen.server.http import Router
from onlywhen.server.routes import channels, feed, harnesses, hosts, pet, plugins, system


def register_all_routes(router: Router, ctx: ServerContext) -> None:
    """Register every domain route module in deterministic precedence order."""
    system.register(router, ctx)
    plugins.register(router, ctx)
    pet.register(router, ctx)
    harnesses.register(router, ctx)
    channels.register(router, ctx)
    feed.register(router, ctx)
    hosts.register(router, ctx)
