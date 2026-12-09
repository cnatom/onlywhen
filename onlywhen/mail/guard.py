"""Process guard for mail watcher and local action server heartbeats."""

from __future__ import annotations

import logging
import socket
import time
from pathlib import Path

from onlywhen.config import Config


def heartbeat_age(path: Path, *, now: float | None = None) -> float | None:
    if not path.is_file():
        return None
    try:
        ts = float(path.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        ts = path.stat().st_mtime
    ref = time.time() if now is None else now
    return max(0.0, ref - ts)


def port_alive(host: str, port: int, timeout: float = 1.0) -> bool:
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def check_health(config: Config, *, max_heartbeat_age: float = 600.0) -> dict[str, object]:
    watch_age = heartbeat_age(config.paths.state_dir / "mail_watch.heartbeat")
    reply_age = heartbeat_age(config.paths.state_dir / "mail_reply.heartbeat")
    action_up = port_alive(config.mail.action_host, config.mail.action_port)
    return {
        "watch_heartbeat_age_sec": round(watch_age, 1) if watch_age is not None else None,
        "watch_healthy": watch_age is not None and watch_age <= max_heartbeat_age,
        "reply_heartbeat_age_sec": round(reply_age, 1) if reply_age is not None else None,
        "action_server_up": action_up,
    }


def guard_tick(config: Config, *, logger: logging.Logger | None = None) -> dict[str, object]:
    """Non-intrusive health check invoked at the start of ``run_once``."""
    status = check_health(config)
    if logger and config.mail.imap_host and not status["watch_healthy"]:
        logger.warning("mail_watch_heartbeat_stale status=%s", status)
    return status
