"""Unified CLI entry point for OnlyWhen (``owhen`` / ``onlywhen``)."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from onlywhen.cli_parser import build_parser
from onlywhen.cli_plugins import cmd_plugin as _cmd_plugin
from onlywhen.cli_plugins import try_dispatch_dynamic_plugin_cli as _try_dispatch_dynamic_plugin_cli
from onlywhen.config import Config, load_config, resolve_home
from onlywhen.demo import run_demo
from onlywhen.doctor import run_doctor, send_welcome_email
from onlywhen.mail.reply import ReplyWatcher
from onlywhen.mail.watch import MailWatcher
from onlywhen.onboarding import run_onboarding
from onlywhen.runtime.orchestrator import Orchestrator
from onlywhen.server.app import serve_actions
from onlywhen.server.relay_bridge import RelayBridgeManager
from onlywhen.service import install_services, service_status, uninstall_services
from onlywhen.updater import apply_update, check_for_updates, find_repo_root


def _dump(data: Any) -> None:
    if sys.stdout is None:
        return
    print(json.dumps(data, ensure_ascii=False, indent=2))


# ------------------------------------------------------------------
# Subcommand Handlers
# ------------------------------------------------------------------


def _cmd_update(args: argparse.Namespace, cfg: Config) -> int:
    repo_dir = find_repo_root(cfg.paths.home) or find_repo_root(Path(__file__).resolve())
    if repo_dir is None:
        _dump({"ok": False, "error": "not running from a git clone"})
        return 1
    if args.check:
        res = check_for_updates(repo_dir, remote=cfg.update.remote, branch=cfg.update.branch)
    else:
        res = apply_update(
            repo_dir,
            remote=cfg.update.remote,
            branch=cfg.update.branch,
            reinstall=not args.no_reinstall,
        )
    _dump(res)
    return 0 if res.get("ok") else 1


def _cmd_run(_args: argparse.Namespace, _cfg: Config, orch: Orchestrator) -> int:
    _dump(orch.run_once())
    return 0


def _cmd_timer(args: argparse.Namespace, _cfg: Config, orch: Orchestrator) -> int:
    if args.timer_cmd == "list":
        _dump(orch.timers.list(status=args.status))
    elif args.timer_cmd == "add":
        _dump(
            orch.timers.create(
                at=args.at, repeat=args.repeat, intent=args.intent, reason=args.reason, created_by="cli"
            )
        )
    elif args.timer_cmd == "update":
        fields = {
            k: v
            for k, v in (("at", args.at), ("repeat", args.repeat), ("intent", args.intent), ("status", args.status))
            if v is not None
        }
        _dump(orch.timers.update(args.id, **fields))
    elif args.timer_cmd == "cancel":
        _dump(orch.timers.cancel(args.id))
    return 0


def _cmd_remind(args: argparse.Namespace, _cfg: Config, orch: Orchestrator) -> int:
    if orch.reminders is None:
        _dump({"ok": False, "error": "calendar is not enabled in config"})
        return 1
    if args.remind_cmd == "add":
        _dump(orch.reminders.create(title=args.title, at=args.at, note=args.note, lead_min=args.lead))
    elif args.remind_cmd == "cancel":
        _dump(orch.reminders.cancel(uid=args.uid, date=args.date))
    return 0


def _cmd_dream(args: argparse.Namespace, _cfg: Config, orch: Orchestrator) -> int:
    if args.dream_cmd == "status":
        _dump(orch.dream.status())
    elif args.dream_cmd == "run":
        _dump(orch.dream.run(force=args.force))
    return 0


def _cmd_judge_preview(args: argparse.Namespace, _cfg: Config, orch: Orchestrator) -> int:
    events = json.loads(Path(args.events_file).read_text(encoding="utf-8"))
    _dump(orch.judge.preview(events))
    return 0


def _cmd_watch(args: argparse.Namespace, cfg: Config, orch: Orchestrator) -> int:
    watcher = MailWatcher(cfg, orch.store, logger=orch.logger)
    reply_watcher = ReplyWatcher(cfg, orch.store, logger=orch.logger)
    run_inbox = not args.only_reply
    run_reply = not args.only_inbox
    if args.once:
        inbox_added = watcher.poll_once() if run_inbox else 0
        reply_added = reply_watcher.poll_once() if run_reply else 0
        _dump({"inbox_added": inbox_added, "reply_added": reply_added})
        return 0
    while True:
        if run_inbox:
            try:
                watcher.poll_once()
            except Exception as exc:
                orch.logger.error("mail_watch_error: %s", exc)
        if run_reply:
            try:
                reply_watcher.poll_once()
            except Exception as exc:
                orch.logger.error("mail_reply_error: %s", exc)
        time.sleep(max(5, args.interval))


def _cmd_service(args: argparse.Namespace, cfg: Config, _orch: Orchestrator) -> int:
    if args.service_cmd == "install":
        res = install_services(cfg.paths.home, dry_run=args.dry_run)
    elif args.service_cmd == "uninstall":
        res = uninstall_services()
    else:
        res = service_status()
    _dump(res)
    return 0 if res.get("ok") else 1


def _cmd_harness(args: argparse.Namespace, cfg: Config, orch: Orchestrator) -> int:
    from onlywhen.harness.registry import BUILT_IN_HARNESSES, normalize_harness_name, summarize_harnesses
    from onlywhen.harness.status_manager import read_harness_selection, update_harness_selection

    if args.harness_cmd == "list":
        active_ov = read_harness_selection(orch.store).get("provider") or ""
        _dump(
            {
                "ok": True,
                **summarize_harnesses(
                    cfg,
                    active_override=active_ov or None,
                ),
            }
        )
        return 0
    if args.harness_cmd == "use":
        norm = normalize_harness_name(args.provider)
        if norm != "auto" and norm not in BUILT_IN_HARNESSES:
            _dump({"ok": False, "error": f"Unknown harness {args.provider!r}. Expected: auto, {', '.join(BUILT_IN_HARNESSES)}"})
            return 1
        update_harness_selection(orch.store, provider=norm)
        _dump({"ok": True, "active": norm})
        return 0
    return 1


def _cmd_output(args: argparse.Namespace, cfg: Config, orch: Orchestrator) -> int:
    if args.output_cmd == "list":
        _dump({"ok": True, "outputs": orch.switchboard.list_outputs()})
        return 0
    if args.output_cmd in ("enable", "disable"):
        try:
            state = orch.switchboard.set_enabled(args.name, args.output_cmd == "enable")
            _dump({"ok": True, "output": state})
            return 0
        except KeyError as exc:
            _dump({"ok": False, "error": str(exc)})
            return 1
    if args.output_cmd == "test":
        from onlywhen.outputs.base import OutputMessage

        adapter = orch.switchboard.adapters.get(args.name)
        if adapter is None:
            _dump({"ok": False, "error": f"Unknown output: {args.name}"})
            return 1
        if not adapter.is_configured():
            _dump({"ok": False, "error": f"Output {args.name!r} is not configured"})
            return 1
        now_ts = dt.datetime.now(cfg.tz).timestamp()
        msg = OutputMessage(
            report_id=f"test-{int(now_ts)}",
            subject="OnlyWhen Test Signal",
            body_markdown="This is a live test signal from OnlyWhen.",
            html_body="<p>This is a live test signal from <strong>OnlyWhen</strong>.</p>",
            text_body="This is a live test signal from OnlyWhen.",
            urgency="urgent",
            timestamp=now_ts,
        )
        try:
            receipt = adapter.send(msg)
            _dump({"ok": True, "output": args.name, "receipt": receipt})
            return 0
        except Exception as exc:
            _dump({"ok": False, "output": args.name, "error": f"{type(exc).__name__}: {exc}"})
            return 1
    return 1


def _cmd_link(args: argparse.Namespace, _cfg: Config, orch: Orchestrator) -> int:
    from onlywhen.relay import get_pairing, init_pairing, join_pairing

    if args.link_cmd == "init":
        rec = init_pairing(orch.store, relay_url=args.relay, direct_url=args.direct, role="brain")
        join_cmd = f"owhen link join --room {rec['room_id']} --secret {rec['secret']}"
        if rec["relay_url"]:
            join_cmd += f" --relay {rec['relay_url']}"
        if rec["direct_url"]:
            join_cmd += f" --direct {rec['direct_url']}"
        _dump({"ok": True, "pairing": rec, "join_command": join_cmd})
        return 0
    if args.link_cmd == "join":
        rec = join_pairing(
            orch.store,
            room_id=args.room,
            secret=args.secret,
            relay_url=args.relay,
            direct_url=args.direct,
            role="companion",
        )
        _dump({"ok": True, "pairing": {k: v for k, v in rec.items() if k != "secret"}})
        return 0
    if args.link_cmd == "status":
        rec = get_pairing(orch.store)
        if not rec:
            _dump({"ok": True, "paired": False})
        else:
            _dump({"ok": True, "paired": True, **{k: v for k, v in rec.items() if k != "secret"}})
        return 0
    return 1


def _cmd_action_server(args: argparse.Namespace, cfg: Config, orch: Orchestrator) -> int:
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


def _cmd_doctor(args: argparse.Namespace, cfg: Config, orch: Orchestrator) -> int:
    out = run_doctor(
        cfg,
        orch.store,
        runner=orch.runner,
        calendar=orch.calendar,
        plugins=orch.plugins,
        notifiers=orch.notifiers,
        verify=args.verify,
    )
    if args.send_welcome:
        out["welcome_email"] = send_welcome_email(cfg, orch.mail, orch.tokens)
    _dump(out)
    return 0


_ORCH_COMMANDS: dict[str, Callable[[argparse.Namespace, Config, Orchestrator], int]] = {
    "run": _cmd_run,
    "timer": _cmd_timer,
    "remind": _cmd_remind,
    "dream": _cmd_dream,
    "judge-preview": _cmd_judge_preview,
    "watch": _cmd_watch,
    "service": _cmd_service,
    "harness": _cmd_harness,
    "output": _cmd_output,
    "link": _cmd_link,
    "action-server": _cmd_action_server,
    "plugin": _cmd_plugin,
    "doctor": _cmd_doctor,
}


def main(argv: Sequence[str] | None = None) -> int:
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    dyn_rc = _try_dispatch_dynamic_plugin_cli(raw_argv)
    if dyn_rc is not None:
        return dyn_rc

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.cmd == "demo":
        run_demo(port=args.port, open_browser=not args.no_browser)
        return 0

    if args.cmd == "init":
        home = resolve_home(args.home)
        res = run_onboarding(home, non_interactive=args.non_interactive, force=args.force)
        if args.non_interactive:
            _dump(res)
        return 0 if res.get("ok") else 1

    cfg = load_config(args.config, home=args.home)
    if args.cmd == "update":
        return _cmd_update(args, cfg)

    handler = _ORCH_COMMANDS.get(args.cmd)
    if handler is None:
        return 1
    return handler(args, cfg, Orchestrator(cfg))


if __name__ == "__main__":
    sys.exit(main())
