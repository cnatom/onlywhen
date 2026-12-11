"""HTTP Control Plane server assembly, lifecycle, and live instance discovery."""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from onlywhen.core.store import Store
from onlywhen.mail.actions import ActionTokenService
from onlywhen.scheduling.reminders import ReminderService
from onlywhen.scheduling.timers import TimerService
from onlywhen.server.context import ServerContext
from onlywhen.server.http import Request, Router, is_direct_localhost, render_page
from onlywhen.server.routes import register_all_routes
from onlywhen.server.routes.system import execute_action

__all__ = [
    "discover_running_server",
    "execute_action",
    "is_direct_localhost",
    "make_handler",
    "render_page",
    "serve_actions",
]


def make_handler(
    store: Store,
    tokens: ActionTokenService,
    *,
    reminders: ReminderService | None = None,
    timers: TimerService | None = None,
    memory_path: Path | None = None,
    state_dir: Path | None = None,
    home: Path | None = None,
    tz: dt.timezone = dt.timezone(dt.timedelta(hours=8)),
    demo_inbox: list[dict[str, Any]] | None = None,
    switchboard: Any | None = None,
    plugins: Any | None = None,
    config: Any | None = None,
    logger: logging.Logger | None = None,
    server_host: str | None = None,
    server_port: int | None = None,
) -> type[BaseHTTPRequestHandler]:
    ctx = ServerContext(
        store,
        tokens,
        reminders=reminders,
        timers=timers,
        memory_path=memory_path,
        state_dir=state_dir,
        home=home,
        tz=tz,
        demo_inbox=demo_inbox,
        switchboard=switchboard,
        plugins=plugins,
        config=config,
        logger=logger,
        server_host=server_host,
        server_port=server_port,
    )
    router = Router(store)
    register_all_routes(router, ctx)

    class ActionHandler(BaseHTTPRequestHandler):
        _ctx = ctx

        def log_message(self, fmt: str, *args: Any) -> None:
            if logger:
                logger.info("action_http " + fmt, *args)

        def do_OPTIONS(self) -> None:
            Request(self, "OPTIONS").send_no_content()

        def do_GET(self) -> None:
            router.dispatch(Request(self, "GET"))

        def do_POST(self) -> None:
            router.dispatch(Request(self, "POST"))

    return ActionHandler


class _ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    _runtime_file: Path | None = None
    _relay_manager: Any = None

    def server_close(self) -> None:
        mgr = getattr(self, "_relay_manager", None)
        if mgr is not None:
            try:
                mgr.stop()
            except Exception:
                pass
        rf = getattr(self, "_runtime_file", None)
        if rf is not None:
            try:
                if rf.is_file():
                    data = json.loads(rf.read_text(encoding="utf-8"))
                    if data.get("pid") == os.getpid():
                        rf.unlink(missing_ok=True)
            except Exception:
                pass
        super().server_close()


def discover_running_server(home: Path | None = None) -> dict[str, Any] | None:
    """Discover a live OnlyWhen server from ``<home>/runtime.json`` (or fallback 18790 for default home)."""
    from onlywhen.config import DEFAULT_ONLYWHEN_HOME, resolve_home

    h = resolve_home(home)
    candidates: list[dict[str, Any]] = []
    rf = h / "runtime.json"
    if rf.is_file():
        try:
            data = json.loads(rf.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("base_url"):
                candidates.append(data)
        except Exception:
            pass
    if h == DEFAULT_ONLYWHEN_HOME.resolve():
        candidates.append({"base_url": "http://127.0.0.1:18790", "port": 18790, "host": "127.0.0.1"})
    for cand in candidates:
        base = str(cand.get("base_url") or "").rstrip("/")
        if not base:
            continue
        try:
            req = urllib.request.Request(f"{base}/health", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status == 200:
                    return {**cand, "base_url": base}
        except Exception:
            continue
    return None


def serve_actions(
    host: str,
    port: int,
    store: Store,
    tokens: ActionTokenService,
    *,
    reminders: ReminderService | None = None,
    timers: TimerService | None = None,
    memory_path: Path | None = None,
    state_dir: Path | None = None,
    home: Path | None = None,
    tz: dt.timezone = dt.timezone(dt.timedelta(hours=8)),
    demo_inbox: list[dict[str, Any]] | None = None,
    switchboard: Any | None = None,
    plugins: Any | None = None,
    config: Any | None = None,
    logger: logging.Logger | None = None,
) -> ThreadingHTTPServer:
    handler = make_handler(
        store,
        tokens,
        reminders=reminders,
        timers=timers,
        memory_path=memory_path,
        state_dir=state_dir,
        home=home,
        tz=tz,
        demo_inbox=demo_inbox,
        switchboard=switchboard,
        plugins=plugins,
        config=config,
        logger=logger,
        server_host=host,
        server_port=port,
    )
    srv = _ReusableHTTPServer((host, port), handler)
    actual_port = int(srv.server_address[1])
    if hasattr(handler, "_ctx"):
        from onlywhen.server.relay_bridge import RelayBridgeManager

        handler._ctx.server_port = actual_port
        mgr = RelayBridgeManager(store, f"http://127.0.0.1:{actual_port}", logger=logger)
        handler._ctx.relay_manager = mgr
        srv._relay_manager = mgr
    if home is not None:
        try:
            rf = Path(home) / "runtime.json"
            rf.parent.mkdir(parents=True, exist_ok=True)
            rf.write_text(
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "host": host,
                        "port": actual_port,
                        "base_url": f"http://127.0.0.1:{actual_port}",
                        "home": str(Path(home).resolve()),
                        "started_at": int(time.time()),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            srv._runtime_file = rf
        except Exception as exc:
            if logger is not None:
                logger.warning("runtime_json_write_failed path=%s: %s", rf, exc)
    return srv
