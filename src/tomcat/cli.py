"""Unified CLI entry point for Tom Cat (``tomcat <command>``)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from tomcat.bench import run_benchmark
from tomcat.config import load_config
from tomcat.demo import run_demo
from tomcat.doctor import run_doctor, send_welcome_email
from tomcat.mail.action_server import serve_actions
from tomcat.mail.reply import ReplyWatcher
from tomcat.mail.watch import MailWatcher
from tomcat.onboarding import run_onboarding
from tomcat.runtime.orchestrator import Orchestrator
from tomcat.service import install_services, service_status, uninstall_services
from tomcat.updater import apply_update, check_for_updates, find_repo_root


def _dump(data: Any) -> None:
    if sys.stdout is None:
        return
    print(json.dumps(data, ensure_ascii=False, indent=2))


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="owhen",
        description="OnlyWhen — The silence-first AI secretary that interrupts you only when it actually matters.",
    )
    parser.add_argument("--config", help="Path to config.toml")
    parser.add_argument("--home", help="Override TOMCAT_HOME directory")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("run", help="Run one locked tick (cron entry point)")

    # demo (zero-config 30s interactive sandbox)
    p_demo = sub.add_parser("demo", help="Launch a zero-config interactive sandbox with simulated emails & /ui")
    p_demo.add_argument("--port", type=int, default=8799, help="Local port for demo server (default: 8799)")
    p_demo.add_argument("--no-browser", action="store_true", help="Do not auto-open the web browser")

    # init (first-run interactive onboarding)
    p_init = sub.add_parser("init", help="Interactive first-run setup wizard")
    p_init.add_argument("--non-interactive", action="store_true", help="Write default config without prompting")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing config.toml")

    # update (sync with GitHub)
    p_upd = sub.add_parser("update", help="Check or apply updates from GitHub")
    p_upd.add_argument("--check", action="store_true", help="Only check for updates without pulling")
    p_upd.add_argument("--no-reinstall", action="store_true", help="Skip package reinstall after git pull")

    # timer subcommands
    p_timer = sub.add_parser("timer", help="Manage SQLite timers")
    t_sub = p_timer.add_subparsers(dest="timer_cmd", required=True)
    t_list = t_sub.add_parser("list", help="List timers")
    t_list.add_argument("--status", default=None)
    t_add = t_sub.add_parser("add", help="Create a timer")
    t_add.add_argument("--at", default=None, help="YYYY-MM-DD HH:MM")
    t_add.add_argument("--repeat", default="once")
    t_add.add_argument("--intent", required=True)
    t_add.add_argument("--reason", default="")
    t_upd = t_sub.add_parser("update", help="Update a timer")
    t_upd.add_argument("id")
    t_upd.add_argument("--at", default=None)
    t_upd.add_argument("--repeat", default=None)
    t_upd.add_argument("--intent", default=None)
    t_upd.add_argument("--status", default=None)
    t_can = t_sub.add_parser("cancel", help="Cancel a timer")
    t_can.add_argument("id")

    # remind subcommands
    p_rem = sub.add_parser("remind", help="Manage dual-channel reminders")
    r_sub = p_rem.add_subparsers(dest="remind_cmd", required=True)
    r_add = r_sub.add_parser("add", help="Create a calendar + email reminder")
    r_add.add_argument("--at", required=True, help="YYYY-MM-DD HH:MM")
    r_add.add_argument("--title", required=True)
    r_add.add_argument("--note", default="")
    r_add.add_argument("--lead", type=int, default=15)
    r_can = r_sub.add_parser("cancel", help="Delete a reminder by UID and date")
    r_can.add_argument("--uid", required=True)
    r_can.add_argument("--date", required=True)

    # dream subcommands
    p_dream = sub.add_parser("dream", help="Memory consolidation")
    d_sub = p_dream.add_subparsers(dest="dream_cmd", required=True)
    d_sub.add_parser("status", help="Show Dream readiness and stats")
    d_run = d_sub.add_parser("run", help="Run Dream consolidation")
    d_run.add_argument("--force", action="store_true")

    # judge-preview
    p_prev = sub.add_parser("judge-preview", help="Dry-run judgment on a JSON events file")
    p_prev.add_argument("events_file")

    # watch
    p_watch = sub.add_parser("watch", help="Run IMAP inbox + reply watchers")
    p_watch.add_argument("--once", action="store_true")
    p_watch.add_argument("--interval", type=int, default=30)
    p_watch.add_argument("--only-inbox", action="store_true", help="Only watch primary inbox")
    p_watch.add_argument("--only-reply", action="store_true", help="Only watch reply mailbox")

    # setup (browser 3-input setup wizard)
    p_setup = sub.add_parser("setup", help="Open the 3-input browser Setup Wizard at /ui#setup")
    p_setup.add_argument("--no-browser", action="store_true", help="Do not auto-open browser")

    # action-server
    sub.add_parser("action-server", help="Run local HTTP callback server & /ui dashboard")

    # service (cross-platform background service installer)
    p_svc = sub.add_parser("service", help="Install, inspect, or remove OS background services")
    s_sub = p_svc.add_subparsers(dest="service_cmd", required=True)
    s_inst = s_sub.add_parser("install", help="Install OS scheduled tasks / LaunchAgents / systemd units")
    s_inst.add_argument("--dry-run", action="store_true", help="Preview generated service configs without installing")
    s_sub.add_parser("uninstall", help="Remove installed OS services")
    s_sub.add_parser("status", help="Show OS service status")

    # bench (Silence-First Judgment Benchmark)
    p_bench = sub.add_parser("bench", help="Run the 10-case Silence-First judgment benchmark against your LLM")
    p_bench.add_argument("--dry-run", action="store_true", help="Run deterministic offline baseline without API calls")

    # plugin (Plugin Marketplace CLI)
    p_plg = sub.add_parser("plugin", help="List or install built-in and third-party OnlyWhen plugins")
    plg_sub = p_plg.add_subparsers(dest="plugin_cmd", required=True)
    plg_sub.add_parser("list", help="List all discovered built-in and third-party plugins")
    plg_inst = plg_sub.add_parser("install", help="Install a third-party plugin package via uv/pip")
    plg_inst.add_argument("package", help="PyPI package name or git+https://... URL")

    # doctor
    p_doc = sub.add_parser("doctor", help="Inspect config, DB, plugins, health, and live connectivity")
    p_doc.add_argument("--verify", action="store_true", help="Test live connectivity to Model API, SMTP, IMAP, CalDAV")
    p_doc.add_argument("--send-welcome", action="store_true", help="Send a welcome card email with a live test button")

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.cmd == "demo":
        run_demo(port=args.port, open_browser=not args.no_browser)
        return 0

    if args.cmd == "init":
        home = Path(args.home) if args.home else Path.cwd()
        res = run_onboarding(home, non_interactive=args.non_interactive, force=args.force)
        if args.non_interactive:
            _dump(res)
        return 0 if res.get("ok") else 1

    cfg = load_config(args.config, home=args.home)

    if args.cmd == "update":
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

    orch = Orchestrator(cfg)

    if args.cmd == "run":
        _dump(orch.run_once())
        return 0

    if args.cmd == "timer":
        if args.timer_cmd == "list":
            _dump(orch.timers.list(status=args.status))
        elif args.timer_cmd == "add":
            _dump(
                orch.timers.create(
                    at=args.at, repeat=args.repeat, intent=args.intent,
                    reason=args.reason, created_by="cli",
                )
            )
        elif args.timer_cmd == "update":
            fields = {
                k: v
                for k, v in (
                    ("at", args.at), ("repeat", args.repeat),
                    ("intent", args.intent), ("status", args.status),
                )
                if v is not None
            }
            _dump(orch.timers.update(args.id, **fields))
        elif args.timer_cmd == "cancel":
            _dump(orch.timers.cancel(args.id))
        return 0

    if args.cmd == "remind":
        if orch.reminders is None:
            _dump({"ok": False, "error": "calendar is not enabled in config"})
            return 1
        if args.remind_cmd == "add":
            _dump(orch.reminders.create(title=args.title, at=args.at, note=args.note, lead_min=args.lead))
        elif args.remind_cmd == "cancel":
            _dump(orch.reminders.cancel(uid=args.uid, date=args.date))
        return 0

    if args.cmd == "dream":
        if args.dream_cmd == "status":
            _dump(orch.dream.status())
        elif args.dream_cmd == "run":
            _dump(orch.dream.run(force=args.force))
        return 0

    if args.cmd == "judge-preview":
        events = json.loads(Path(args.events_file).read_text(encoding="utf-8"))
        _dump(orch.judge.preview(events))
        return 0

    if args.cmd == "watch":
        import time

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
        return 0

    if args.cmd == "service":
        if args.service_cmd == "install":
            res = install_services(cfg.paths.home, dry_run=args.dry_run)
        elif args.service_cmd == "uninstall":
            res = uninstall_services()
        else:
            res = service_status()
        _dump(res)
        return 0 if res.get("ok") else 1

    if args.cmd in ("action-server", "setup"):
        import webbrowser

        server = serve_actions(
            cfg.mail.action_host,
            cfg.mail.action_port,
            orch.store,
            orch.tokens,
            reminders=orch.reminders,
            timers=orch.timers,
            memory_path=cfg.secretary_memory_path,
            state_dir=cfg.paths.state_dir,
            home=cfg.paths.home,
            tz=cfg.tz,
            logger=orch.logger,
        )
        url = f"http://{cfg.mail.action_host}:{cfg.mail.action_port}/ui"
        if args.cmd == "setup":
            url += "#setup"
            if not args.no_browser:
                try:
                    webbrowser.open(url)
                except Exception:
                    pass
        orch.logger.info("action_server_listening %s", url)
        if sys.stdout is not None and args.cmd == "setup":
            print(f"\n🐱 Tom Cat Setup Wizard running at {url}\n   Press Ctrl+C when finished.\n")
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0

    if args.cmd == "plugin":
        import shutil
        import subprocess

        if args.plugin_cmd == "list":
            items = [
                {
                    "name": p.name,
                    "enabled": p.is_enabled(cfg.plugins.get(p.name, {})),
                    "deterministic": bool(p.deterministic_kinds),
                }
                for p in orch.plugins
            ]
            _dump({"ok": True, "plugins": items})
            return 0
        if args.plugin_cmd == "install":
            uv_bin = shutil.which("uv")
            cmd = (
                [uv_bin, "pip", "install", "--python", sys.executable, args.package]
                if uv_bin
                else [sys.executable, "-m", "pip", "install", args.package]
            )
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            _dump(
                {
                    "ok": proc.returncode == 0,
                    "package": args.package,
                    "output": (proc.stdout or proc.stderr).strip()[-600:],
                }
            )
            return 0 if proc.returncode == 0 else 1

    if args.cmd == "bench":
        res = run_benchmark(
            None if args.dry_run else orch.runner,
            dry_run=args.dry_run,
            model_name=cfg.model.model,
        )
        _dump(res)
        return 0

    if args.cmd == "doctor":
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

    return 1


if __name__ == "__main__":
    sys.exit(main())
