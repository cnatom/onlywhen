"""Backward-compatibility facade for the OnlyWhen HTTP control-plane server.

The full implementation now lives in ``tomcat.server`` (composed of ``http``,
``context``, ``app``, and focused domain modules under ``tomcat.server.routes``).
"""

from __future__ import annotations

from tomcat.server.app import (
    _ReusableHTTPServer,
    discover_running_server,
    execute_action,
    is_direct_localhost,
    make_handler,
    render_page,
    serve_actions,
)

_is_direct_localhost = is_direct_localhost

__all__ = [
    "_ReusableHTTPServer",
    "_is_direct_localhost",
    "discover_running_server",
    "execute_action",
    "is_direct_localhost",
    "make_handler",
    "render_page",
    "serve_actions",
]
