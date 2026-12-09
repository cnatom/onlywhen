"""Argument parser definition for the OnlyWhen CLI (`owhen` / `onlywhen` / `tomcat`)."""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="owhen",
        description="OnlyWhen — The silence-first AI secretary that interrupts you only when it actually matters.",
    )
    parser.add_argument("--config", help="Path to config.toml")
    parser.add_argument("--home", help="Override ONLYWHEN_HOME / TOMCAT_HOME directory")
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("run", help="Run one locked tick (cron entry point)")

    p_demo = sub.add_parser("demo", help="Launch a zero-config interactive sandbox with simulated emails & /ui")
    p_demo.add_argument("--port", type=int, default=8799, help="Local port for demo server (default: 8799)")
    p_demo.add_argument("--no-browser", action="store_true", help="Do not auto-open the web browser")

    p_init = sub.add_parser("init", help="Interactive first-run setup wizard")
    p_init.add_argument("--non-interactive", action="store_true", help="Write default config without prompting")
    p_init.add_argument("--force", action="store_true", help="Overwrite existing config.toml")

    p_upd = sub.add_parser("update", help="Check or apply updates from GitHub")
    p_upd.add_argument("--check", action="store_true", help="Only check for updates without pulling")
    p_upd.add_argument("--no-reinstall", action="store_true", help="Skip package reinstall after git pull")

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

    p_dream = sub.add_parser("dream", help="Memory consolidation")
    d_sub = p_dream.add_subparsers(dest="dream_cmd", required=True)
    d_sub.add_parser("status", help="Show Dream readiness and stats")
    d_run = d_sub.add_parser("run", help="Run Dream consolidation")
    d_run.add_argument("--force", action="store_true")

    p_prev = sub.add_parser("judge-preview", help="Dry-run judgment on a JSON events file")
    p_prev.add_argument("events_file")

    p_watch = sub.add_parser("watch", help="Run IMAP inbox + reply watchers")
    p_watch.add_argument("--once", action="store_true")
    p_watch.add_argument("--interval", type=int, default=30)
    p_watch.add_argument("--only-inbox", action="store_true", help="Only watch primary inbox")
    p_watch.add_argument("--only-reply", action="store_true", help="Only watch reply mailbox")

    p_as = sub.add_parser("action-server", help="Run local Headless API & SSE server for OnlyWhen Desktop")
    p_as.add_argument("--host", default="", help="Override bind host (e.g. 0.0.0.0)")
    p_as.add_argument("--port", type=int, default=0, help="Override bind port (e.g. 18790)")
    p_as.add_argument("--desktop-owned", action="store_true", help=argparse.SUPPRESS)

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

    p_har = sub.add_parser(
        "harness", help="Detect or switch external agent harnesses (Codex, OpenCode, Hermes, Claude)"
    )
    h_sub = p_har.add_subparsers(dest="harness_cmd", required=True)
    h_sub.add_parser("list", help="Detect installed harnesses and show active connection")
    h_use = h_sub.add_parser(
        "use", help="Select active harness provider (codex, opencode, hermes, claude, direct-api, auto)"
    )
    h_use.add_argument("provider", help="Harness name: codex | opencode | hermes | claude | direct-api | auto")

    p_out = sub.add_parser("output", help="Manage independent ON/OFF switches for every output surface")
    o_sub = p_out.add_subparsers(dest="output_cmd", required=True)
    o_sub.add_parser("list", help="List all output surfaces and their independent switch states")
    o_en = o_sub.add_parser("enable", help="Turn an output surface ON")
    o_en.add_argument("name", help="Output name (html, email, telegram, weixin, webhook)")
    o_dis = o_sub.add_parser("disable", help="Turn an output surface OFF")
    o_dis.add_argument("name", help="Output name (html, email, telegram, weixin, webhook)")
    o_test = o_sub.add_parser("test", help="Send a test signal through a specific output surface")
    o_test.add_argument("name", help="Output name (html, email, telegram, weixin, webhook)")

    p_svc = sub.add_parser("service", help="Install, inspect, or remove OS background services")
    s_sub = p_svc.add_subparsers(dest="service_cmd", required=True)
    s_inst = s_sub.add_parser("install", help="Install OS scheduled tasks / LaunchAgents / systemd units")
    s_inst.add_argument("--dry-run", action="store_true", help="Preview generated service configs without installing")
    s_sub.add_parser("uninstall", help="Remove installed OS services")
    s_sub.add_parser("status", help="Show OS service status")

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

    p_doc = sub.add_parser("doctor", help="Inspect config, DB, plugins, health, and live connectivity")
    p_doc.add_argument("--verify", action="store_true", help="Test live connectivity to Model API, SMTP, IMAP, CalDAV")
    p_doc.add_argument("--send-welcome", action="store_true", help="Send a welcome card email with a live test button")

    return parser
