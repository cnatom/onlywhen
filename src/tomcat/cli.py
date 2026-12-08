"""Unified CLI entry point for Tom Cat (``tomcat <command>``)."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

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

    # action-server (Headless JSON/SSE API for OnlyWhen Tauri Desktop App & signed email buttons)
    p_as = sub.add_parser("action-server", help="Run local Headless API & SSE server for OnlyWhen Desktop")
    p_as.add_argument("--host", default="", help="Override bind host (e.g. 0.0.0.0)")
    p_as.add_argument("--port", type=int, default=0, help="Override bind port (e.g. 18790)")

    # link (zero-Tailscale remote pairing & E2EE relay)
    p_link = sub.add_parser("link", help="Pair two machines (Brain + Companion/Pet) without Tailscale or open ports")
    l_sub = p_link.add_subparsers(dest="link_cmd", required=True)
    l_init = l_sub.add_parser("init", help="Generate pairing credentials on the Brain machine")
    l_init.add_argument("--relay", default="", help="Cloudflare Worker or self-hosted Relay URL")
    l_init.add_argument("--direct", default="", help="Optional direct HTTPS tunnel URL")
    l_join = l_sub.add_parser("join", help="Pair this Companion machine using Brain credentials")
    l_join.add_argument("--room", required=True, help="Room ID from `owhen link init`")
    l_join.add_argument("--secret", required=True, help="Shared E2EE secret from `owhen link init`")
    l_join.add_argument("--relay", default="", help="Relay URL")
    l_join.add_argument("--direct", default="", help="Optional direct HTTPS URL")
    l_sub.add_parser("status", help="Show current remote pairing status")

    # harness (external agent harness connector)
    p_har = sub.add_parser("harness", help="Detect or switch external agent harnesses (Codex, OpenCode, Hermes, Claude)")
    h_sub = p_har.add_subparsers(dest="harness_cmd", required=True)
    h_sub.add_parser("list", help="Detect installed harnesses and show active connection")
    h_use = h_sub.add_parser("use", help="Select active harness provider (codex, opencode, hermes, claude, direct-api, auto)")
    h_use.add_argument("provider", help="Harness name: codex | opencode | hermes | claude | direct-api | auto")

    # output (independent switchboard for all outputs)
    p_out = sub.add_parser("output", help="Manage independent ON/OFF switches for every output surface")
    o_sub = p_out.add_subparsers(dest="output_cmd", required=True)
    o_sub.add_parser("list", help="List all output surfaces and their independent switch states")
    o_en = o_sub.add_parser("enable", help="Turn an output surface ON")
    o_en.add_argument("name", help="Output name (html, email, telegram, weixin, webhook)")
    o_dis = o_sub.add_parser("disable", help="Turn an output surface OFF")
    o_dis.add_argument("name", help="Output name (html, email, telegram, weixin, webhook)")
    o_test = o_sub.add_parser("test", help="Send a test signal through a specific output surface")
    o_test.add_argument("name", help="Output name (html, email, telegram, weixin, webhook)")

    # service (cross-platform background service installer)
    p_svc = sub.add_parser("service", help="Install, inspect, or remove OS background services")
    s_sub = p_svc.add_subparsers(dest="service_cmd", required=True)
    s_inst = s_sub.add_parser("install", help="Install OS scheduled tasks / LaunchAgents / systemd units")
    s_inst.add_argument("--dry-run", action="store_true", help="Preview generated service configs without installing")
    s_sub.add_parser("uninstall", help="Remove installed OS services")
    s_sub.add_parser("status", help="Show OS service status")

    # plugin (Plugin Lifecycle, SDK & Dynamic Plugin CLI Dispatch)
    p_plg = sub.add_parser("plugin", help="Manage OnlyWhen plugins or invoke an installed plugin's CLI")
    plg_sub = p_plg.add_subparsers(dest="plugin_cmd", required=True)
    plg_sub.add_parser("list", help="List all installed OnlyWhen plugins")
    plg_inst = plg_sub.add_parser("install", help="Install a plugin by catalog ID, local dir, or github:owner/repo")
    plg_inst.add_argument("target", help="Catalog ID (e.g. wechat), local plugin directory, or github:owner/repo[@tag]")
    plg_uninst = plg_sub.add_parser("uninstall", help="Uninstall a plugin cleanly")
    plg_uninst.add_argument("plugin_id", help="Plugin ID to uninstall")
    plg_init = plg_sub.add_parser("init", help="Scaffold a new standards-compliant OnlyWhen plugin")
    plg_init.add_argument("plugin_id", help="Plugin ID (normalized to lowercase hyphen-case)")
    plg_init.add_argument("--dir", default=".", help="Parent directory where <plugin_id>/ will be created")
    plg_init.add_argument("--name", default="", help="Human-readable display name")
    plg_val = plg_sub.add_parser("validate", help="Validate a plugin directory against the OnlyWhen plugin contract")
    plg_val.add_argument("path", help="Path to plugin directory")
    plg_val.add_argument("--strict", action="store_true", help="Enable release-grade validation checks")
    plg_pub = plg_sub.add_parser("publish-info", help="Generate a marketplace.json PR entry with sha256 checksum")
    plg_pub.add_argument("path", help="Path to plugin directory")
    plg_pub.add_argument("--repo", default="", help="GitHub repository URL")
    plg_pub.add_argument("--tag", default="", help="Release git tag (e.g. v0.1.0)")

    # doctor
    p_doc = sub.add_parser("doctor", help="Inspect config, DB, plugins, health, and live connectivity")
    p_doc.add_argument("--verify", action="store_true", help="Test live connectivity to Model API, SMTP, IMAP, CalDAV")
    p_doc.add_argument("--send-welcome", action="store_true", help="Send a welcome card email with a live test button")

    return parser


def _try_dispatch_dynamic_plugin_cli(argv_list: list[str]) -> int | None:
    """Handle ``owhen [--home DIR] [--config FILE] plugin <plugin_id> <subcmd> ...`` dynamically."""
    reserved = {"list", "install", "uninstall", "init", "validate", "publish-info", "-h", "--help"}
    home_arg: str | None = None
    cfg_arg: str | None = None
    idx = 0
    while idx < len(argv_list):
        tok = argv_list[idx]
        if tok == "--home" and idx + 1 < len(argv_list):
            home_arg = argv_list[idx + 1]
            idx += 2
            continue
        if tok == "--config" and idx + 1 < len(argv_list):
            cfg_arg = argv_list[idx + 1]
            idx += 2
            continue
        if tok == "plugin" and idx + 1 < len(argv_list):
            pid = argv_list[idx + 1]
            if pid in reserved or pid.startswith("-"):
                return None
            rest = argv_list[idx + 2 :]
            cfg = load_config(cfg_arg, home=home_arg)
            from tomcat.core.store import Store
            from tomcat.mail.action_server import discover_running_server
            from tomcat.plugins import (
                OPTIONAL_CHANNEL_PLUGINS,
                PRIVATE_SCHEDULER_PLUGINS,
                discover_plugins,
                get_installed_plugin_ids,
            )

            store = Store(cfg.paths.db_path)
            installed = get_installed_plugin_ids(store)
            if (pid in OPTIONAL_CHANNEL_PLUGINS or pid in PRIVATE_SCHEDULER_PLUGINS) and pid not in installed:
                _dump({"ok": False, "error": f"插件「{pid}」尚未安装，请先运行 owhen plugin install {pid}"})
                return 1
            plug = next(
                (p for p in discover_plugins(plugins_dir=cfg.paths.plugins_dir) if getattr(p, "name", "") == pid),
                None,
            )
            if plug is None:
                _dump({"ok": False, "error": f"未找到已安装插件：{pid}"})
                return 1
            reg_fn = getattr(plug, "register_cli", None)
            if not callable(reg_fn):
                _dump({"ok": False, "error": f"插件「{pid}」未提供 CLI 子命令"})
                return 1
            pp = argparse.ArgumentParser(prog=f"owhen plugin {pid}")
            psub = pp.add_subparsers(dest="plugin_action", required=True)
            reg_fn(psub)
            pargs = pp.parse_args(rest)
            handler = getattr(pargs, "plugin_handler", None)
            if not callable(handler):
                _dump({"ok": False, "error": f"插件「{pid}」子命令未绑定处理器"})
                return 1
            ctx = {
                "config": cfg,
                "home": cfg.paths.home,
                "store": store,
                "server": discover_running_server(cfg.paths.home),
            }
            return int(handler(pargs, ctx) or 0)
        break
    return None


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
        from tomcat.config import resolve_home

        home = resolve_home(args.home)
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

    if args.cmd == "harness":
        from tomcat.harness.registry import BUILT_IN_HARNESSES, normalize_harness_name, summarize_harnesses

        if args.harness_cmd == "list":
            active_ov = orch.store.get("harness_override")
            _dump(
                {
                    "ok": True,
                    **summarize_harnesses(
                        cfg,
                        active_override=str(active_ov) if isinstance(active_ov, str) and active_ov else None,
                    ),
                }
            )
            return 0
        if args.harness_cmd == "use":
            norm = normalize_harness_name(args.provider)
            if norm != "auto" and norm not in BUILT_IN_HARNESSES:
                _dump({"ok": False, "error": f"Unknown harness {args.provider!r}. Expected: auto, {', '.join(BUILT_IN_HARNESSES)}"})
                return 1
            orch.store.put("harness_override", norm)
            _dump({"ok": True, "active": norm})
            return 0

    if args.cmd == "output":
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
            import datetime as dt

            from tomcat.outputs.base import OutputMessage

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

    if args.cmd == "link":
        from tomcat.relay import get_pairing, init_pairing, join_pairing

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

    if args.cmd == "action-server":
        import threading
        import urllib.request

        from tomcat.outputs.pet_out import get_pet_broker
        from tomcat.relay import RelayBridge, get_pairing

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
        local_base = f"http://127.0.0.1:{bind_port}"
        pairing = get_pairing(orch.store)
        if pairing and pairing.get("relay_url"):
            def _on_remote_event(ev_payload: dict[str, Any]) -> None:
                if ev_payload.get("_rpc") == "req":
                    from tomcat.relay import RelayClient as _RC

                    req_id = str(ev_payload.get("req_id") or "")
                    method = str(ev_payload.get("method") or "GET").upper()
                    rpath = str(ev_payload.get("path") or "/api/overview")
                    rbody = ev_payload.get("body")
                    data_bytes = (
                        json.dumps(rbody if isinstance(rbody, dict) else {}, ensure_ascii=False).encode("utf-8")
                        if method != "GET"
                        else None
                    )
                    headers = {"Content-Type": "application/json"} if data_bytes is not None else {}
                    req = urllib.request.Request(f"{local_base}{rpath}", data=data_bytes, headers=headers, method=method)
                    status_code = 200
                    resp_obj: Any = {}
                    try:
                        with urllib.request.urlopen(req, timeout=15) as r:
                            status_code = int(getattr(r, "status", 200))
                            raw = r.read().decode("utf-8", errors="replace")
                            try:
                                resp_obj = json.loads(raw)
                            except Exception:
                                resp_obj = {"raw": raw}
                    except Exception as exc:
                        status_code = 500
                        resp_obj = {"ok": False, "error": str(exc)}
                    try:
                        _RC(pairing).send_via_relay(
                            "pet",
                            {"_rpc": "res", "req_id": req_id, "status": status_code, "body": resp_obj},
                        )
                    except Exception:
                        pass
                    return
                ctrl_routes = {
                    "pet_mode": "/api/pet/mode",
                    "pet_focus": "/api/pet/focus",
                    "pet_reply": "/api/pet/reply",
                    "decision_ack": "/api/decisions/ack",
                    "decision_unack": "/api/decisions/unack",
                    "decision_delete": "/api/decisions/delete",
                    "decision_to_loop": "/api/decisions/to-loop",
                    "loop_close": "/api/loops/close",
                    "loop_reopen": "/api/loops/reopen",
                    "loop_delete": "/api/loops/delete",
                    "loop_snooze": "/api/loops/snooze",
                    "wechat_account_save": "/api/plugins/wechat/accounts/save",
                    "wechat_account_delete": "/api/plugins/wechat/accounts/delete",
                    "harness_use": "/api/harnesses/use",
                    "harness_model": "/api/harnesses/model",
                    "harness_visibility": "/api/harnesses/visibility",
                    "harness_refresh": "/api/harnesses/refresh",
                    "email_inbox_save": "/api/channels/email/inboxes/save",
                    "email_inbox_toggle": "/api/channels/email/inboxes/toggle",
                    "email_inbox_delete": "/api/channels/email/inboxes/delete",
                    "email_target_save": "/api/channels/email/targets/save",
                    "email_target_toggle": "/api/channels/email/targets/toggle",
                    "email_target_delete": "/api/channels/email/targets/delete",
                }
                ctrl = str(ev_payload.get("_control") or "")
                endpoint = ctrl_routes.get(ctrl, "/api/events/ingest")
                req = urllib.request.Request(
                    f"{local_base}{endpoint}",
                    data=json.dumps(ev_payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    urllib.request.urlopen(req, timeout=10).read()
                except Exception:
                    pass

            def _on_remote_pet(pet_payload: dict[str, Any]) -> None:
                if pet_payload.get("_rpc") == "res":
                    from tomcat.relay import get_rpc_tunnel

                    get_rpc_tunnel().resolve(str(pet_payload.get("req_id") or ""), pet_payload)
                    return
                ptype = pet_payload.get("type")
                if ptype == "sync_overview":
                    orch.store.put("remote_overview", pet_payload.get("data") or {})
                elif ptype == "focus":
                    snap = orch.store.get("remote_overview")
                    if isinstance(snap, dict):
                        snap["focus"] = pet_payload.get("focus") or {}
                        orch.store.put("remote_overview", snap)
                    get_pet_broker().publish(pet_payload)
                elif ptype == "bubble":
                    txt = str(pet_payload.get("text") or "").strip()
                    if txt:
                        orch.store.add_pet_message(
                            "pet",
                            txt,
                            title=str(pet_payload.get("title") or "OnlyWhen"),
                            quote=pet_payload.get("quote") if isinstance(pet_payload.get("quote"), dict) else None,
                            msg_id=str(pet_payload.get("msg_id") or "").strip() or None,
                        )
                    get_pet_broker().publish(pet_payload)
                else:
                    get_pet_broker().publish(pet_payload)

            bridge = RelayBridge(
                pairing,
                on_event=_on_remote_event,
                on_pet=_on_remote_pet,
                logger=orch.logger,
            )
            threading.Thread(target=bridge.run_forever, daemon=True).start()
            if pairing.get("role") == "brain":
                def _push_overview_loop() -> None:
                    import time as _t

                    from tomcat.relay import RelayClient

                    client = RelayClient(pairing, timeout=15)
                    while True:
                        try:
                            with urllib.request.urlopen(f"{local_base}/api/overview", timeout=5) as resp:
                                snap = json.loads(resp.read().decode("utf-8"))
                            client.send_via_relay(
                                "pet",
                                {
                                    "type": "sync_overview",
                                    "data": {
                                        "loops": snap.get("loops") or [],
                                        "closed_loops": snap.get("closed_loops") or [],
                                        "decisions": (snap.get("decisions") or [])[:30],
                                        "memory": (snap.get("memory") or "")[:6000],
                                        "focus": snap.get("focus") or {},
                                        "channels": snap.get("channels") or {},
                                        "pet_messages": (snap.get("pet_messages") or [])[-60:],
                                        "harnesses": snap.get("harnesses"),
                                    },
                                },
                            )
                        except Exception:
                            pass
                        _t.sleep(15)

                threading.Thread(target=_push_overview_loop, daemon=True).start()
            orch.logger.info("relay_bridge_started role=%s relay=%s", pairing.get("role"), pairing.get("relay_url"))

        orch.logger.info("action_server_listening %s/health", local_base)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        return 0

    if args.cmd == "plugin":
        from tomcat.plugins import (
            OPTIONAL_CHANNEL_PLUGINS,
            PRIVATE_SCHEDULER_PLUGINS,
            discover_plugins,
            get_installed_plugin_ids,
        )
        from tomcat.plugins.catalog import install_marketplace_plugin, uninstall_marketplace_plugin
        from tomcat.plugins.sdk import build_publish_info, scaffold_plugin, validate_plugin_dir

        if args.plugin_cmd == "list":
            installed_ids = get_installed_plugin_ids(orch.store)
            items = [
                {
                    "name": "email",
                    "directions": ["INPUT", "OUTPUT"],
                    "tier": "OFFICIAL",
                    "installed": True,
                    "uninstallable": False,
                    "input_enabled": bool(cfg.mail.imap_host and cfg.mail.imap_user),
                    "output_enabled": orch.switchboard.is_enabled("email"),
                },
            ]
            for p in discover_plugins(plugins_dir=cfg.paths.plugins_dir):
                if (p.name in OPTIONAL_CHANNEL_PLUGINS or p.name in PRIVATE_SCHEDULER_PLUGINS) and p.name not in installed_ids:
                    continue
                items.append(
                    {
                        "name": p.name,
                        "label": getattr(p, "label", p.name),
                        "directions": list(getattr(p, "directions", ("INPUT",))),
                        "tier": getattr(p, "tier", "COMMUNITY"),
                        "installed": True,
                        "uninstallable": True,
                        "input_enabled": p.is_enabled(cfg.plugins.get(p.name, {})),
                    }
                )
            _dump({"ok": True, "plugins": items})
            return 0
        if args.plugin_cmd == "install":
            target = str(args.target or "").strip()
            is_pkg_or_path = (
                target.startswith(("github:", "https://", "http://", "./", "../", "/", "~"))
                or Path(target).expanduser().is_dir()
            )
            code, resp = install_marketplace_plugin(
                "" if is_pkg_or_path else target,
                package=target if is_pkg_or_path else "",
                store=orch.store,
                plugins_dir=cfg.paths.plugins_dir,
            )
            _dump(resp)
            return 0 if code == 200 else 1
        if args.plugin_cmd == "uninstall":
            pid = str(args.plugin_id or "").strip()
            plug = next(
                (p for p in discover_plugins(plugins_dir=cfg.paths.plugins_dir) if getattr(p, "name", "") == pid),
                None,
            )
            code, resp = uninstall_marketplace_plugin(
                pid, store=orch.store, plugins_dir=cfg.paths.plugins_dir, plugin_instance=plug
            )
            _dump(resp)
            return 0 if code == 200 else 1
        if args.plugin_cmd == "init":
            try:
                created = scaffold_plugin(args.plugin_id, Path(args.dir), display_name=args.name)
                _dump({"ok": True, "path": str(created), "id": created.name})
                return 0
            except Exception as exc:
                _dump({"ok": False, "error": str(exc)})
                return 1
        if args.plugin_cmd == "validate":
            ok, errors, manifest = validate_plugin_dir(Path(args.path), strict=bool(args.strict))
            _dump({"ok": ok, "id": manifest.get("id", ""), "errors": errors})
            return 0 if ok else 1
        if args.plugin_cmd == "publish-info":
            try:
                info = build_publish_info(Path(args.path), repo=args.repo, tag=args.tag)
                _dump({"ok": True, "entry": info})
                return 0
            except Exception as exc:
                _dump({"ok": False, "error": str(exc)})
                return 1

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
