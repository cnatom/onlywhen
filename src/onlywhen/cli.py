"""Unified CLI entry point for OnlyWhen (``owhen`` / ``onlywhen``)."""

from __future__ import annotations

import argparse
import json
import sys
import threading
from collections.abc import Sequence
from typing import Any
from urllib.parse import parse_qs, urlencode, urlparse

from onlywhen.cli_parser import build_parser
from onlywhen.cli_plugins import cmd_plugin as _cmd_plugin
from onlywhen.cli_plugins import try_dispatch_dynamic_plugin_cli as _try_dispatch_dynamic_plugin_cli
from onlywhen.config import Config, load_config, resolve_home
from onlywhen.lifecycle import (
    get_status,
    set_autostart,
    start_background_server,
    stop_server,
    uninstall_onlywhen,
)
from onlywhen.mail.watch import MailWatcher
from onlywhen.runtime.orchestrator import Orchestrator
from onlywhen.server.app import serve_actions
from onlywhen.server.relay_bridge import RelayBridgeManager


def _dump(data: Any) -> None:
    if sys.stdout is None:
        return
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _run_foreground_server(args: argparse.Namespace, cfg: Config, orch: Orchestrator) -> int:
    from onlywhen.harness.shell_env import hydrate_process_path

    hydrate_process_path()
    bind_host = (getattr(args, "host", "") or "").strip() or cfg.mail.action_host
    bind_port = int(getattr(args, "port", 0) or 0) or cfg.mail.action_port
    server = serve_actions(
        bind_host,
        bind_port,
        orch.store,
        orch.tokens,
        reminders=orch.reminders,
        timers=orch.timers,
        memory_path=cfg.secretary_memory_path,
        state_dir=cfg.paths.state_dir,
        home=cfg.paths.home,
        tz=cfg.tz,
        switchboard=orch.switchboard,
        plugins=orch.plugins,
        config=cfg,
        logger=orch.logger,
    )
    local_base = f"http://127.0.0.1:{int(server.server_address[1])}"
    relay_mgr = getattr(server, "_relay_manager", None)
    if relay_mgr is not None:
        relay_mgr.sync()
    else:
        RelayBridgeManager(orch.store, local_base, logger=orch.logger).sync()
    orch.logger.info("action_server_listening %s/health", local_base)
    mail_stop = threading.Event()
    watcher = MailWatcher(cfg, orch.store, logger=orch.logger)

    def _poll_verified_mail() -> None:
        while not mail_stop.is_set():
            try:
                if watcher.poll_once(verified_only=True):
                    orch.run_once(spawn_dream=False)
            except Exception as exc:
                orch.logger.warning("verified_mail_poll_failed: %s", exc)
            mail_stop.wait(15)

    threading.Thread(target=_poll_verified_mail, name="verified-mail-watch", daemon=True).start()
    if args.desktop_owned:
        def _stop_on_desktop_exit() -> None:
            try:
                if sys.stdin is not None:
                    sys.stdin.read()
            finally:
                server.shutdown()

        threading.Thread(target=_stop_on_desktop_exit, daemon=True).start()
    try:
        with server:
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        mail_stop.set()
    return 0


def _cmd_start(args: argparse.Namespace, cfg: Config) -> int:
    if args.foreground or args.desktop_owned:
        return _run_foreground_server(args, cfg, Orchestrator(cfg))
    host = (args.host or "").strip() or cfg.mail.action_host
    port = int(args.port or 0) or cfg.mail.action_port
    res = start_background_server(cfg.paths.home, host=host, port=port)
    _dump(res)
    return 0 if res.get("ok") else 1


def _cmd_stop(cfg: Config) -> int:
    res = stop_server(cfg.paths.home)
    _dump(res)
    return 0 if res.get("ok") else 1


def _cmd_status(cfg: Config) -> int:
    from onlywhen.relay import get_pairing

    status = get_status(cfg.paths.home, default_port=cfg.mail.action_port)
    orch = Orchestrator(cfg)
    pairing = get_pairing(orch.store)
    status["paired"] = bool(pairing)
    if pairing:
        status["link_role"] = pairing.get("role", "")
        status["relay_url"] = pairing.get("relay_url", "")
    _dump(status)
    return 0


def _cmd_autostart(args: argparse.Namespace, cfg: Config) -> int:
    res = set_autostart(cfg.paths.home, enabled=(args.state == "on"))
    _dump(res)
    return 0 if res.get("ok") else 1


def _cmd_link(args: argparse.Namespace, cfg: Config) -> int:
    from onlywhen.relay import DEFAULT_RELAY_URL, init_pairing, join_pairing

    orch = Orchestrator(cfg)
    raw_uri = (args.uri or "").strip()
    if raw_uri:
        parsed = urlparse(raw_uri)
        qs = parse_qs(parsed.query)
        room = (qs.get("room") or [""])[0].strip()
        secret = (qs.get("secret") or [""])[0].strip()
        relay = (qs.get("relay") or [args.relay or DEFAULT_RELAY_URL])[0].strip()
        direct = (qs.get("direct") or [""])[0].strip()
        if not room or not secret:
            _dump({"ok": False, "error": "连接码格式无效，需要 onlywhen://link?room=...&secret=..."})
            return 1
        rec = join_pairing(orch.store, room_id=room, secret=secret, relay_url=relay, direct_url=direct, role="companion")
        _dump({"ok": True, "pairing": {k: v for k, v in rec.items() if k != "secret"}})
        return 0

    relay_url = (args.relay or "").strip() or DEFAULT_RELAY_URL
    rec = init_pairing(orch.store, relay_url=relay_url, role="brain")
    params = {"room": rec["room_id"], "secret": rec["secret"]}
    if rec.get("relay_url"):
        params["relay"] = rec["relay_url"]
    if rec.get("direct_url"):
        params["direct"] = rec["direct_url"]
    uri = "onlywhen://link?" + urlencode(params)
    _dump({"ok": True, "link_uri": uri, "room_id": rec["room_id"], "relay_url": rec.get("relay_url", "")})
    return 0


def _cmd_uninstall(args: argparse.Namespace) -> int:
    home = resolve_home(args.home)
    purge = bool(args.purge)
    if not args.yes and sys.stdin is not None and sys.stdin.isatty():
        if not purge:
            ans = input(f"是否同时删除本地数据与配置 ({home})？[y/N] ").strip().lower()
            purge = ans in ("y", "yes")
        confirm = input("确认卸载 OnlyWhen？[y/N] ").strip().lower()
        if confirm not in ("y", "yes"):
            _dump({"ok": False, "cancelled": True})
            return 0
    res = uninstall_onlywhen(home, purge=purge)
    _dump(res)
    return 0 if res.get("ok") else 1


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    dyn_rc = _try_dispatch_dynamic_plugin_cli(raw_argv)
    if dyn_rc is not None:
        return dyn_rc

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.cmd == "uninstall":
        return _cmd_uninstall(args)

    cfg = load_config(args.config, home=args.home)
    if args.cmd == "start":
        return _cmd_start(args, cfg)
    if args.cmd == "stop":
        return _cmd_stop(cfg)
    if args.cmd == "status":
        return _cmd_status(cfg)
    if args.cmd == "autostart":
        return _cmd_autostart(args, cfg)
    if args.cmd == "link":
        return _cmd_link(args, cfg)
    if args.cmd == "plugin":
        return _cmd_plugin(args, cfg, Orchestrator(cfg))
    return 1


if __name__ == "__main__":
    sys.exit(main())
