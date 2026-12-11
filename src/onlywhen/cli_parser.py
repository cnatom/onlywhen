"""Argument parser definition for the OnlyWhen CLI (``owhen`` / ``onlywhen``).

Keep the public CLI minimal (7 core commands):
  start | stop | status | autostart | link | plugin | uninstall
"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="owhen",
        description="OnlyWhen — The silence-first AI secretary.",
    )
    parser.add_argument("--config", help="Path to config.toml")
    parser.add_argument("--home", help="Override ONLYWHEN_HOME directory")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_start = sub.add_parser("start", help="Start OnlyWhen background service")
    p_start.add_argument("--foreground", action="store_true", help="Run server in the foreground")
    p_start.add_argument("--host", default="", help="Override bind host (default: 127.0.0.1)")
    p_start.add_argument("--port", type=int, default=0, help="Override bind port (default: 18790)")
    p_start.add_argument("--desktop-owned", action="store_true", help=argparse.SUPPRESS)

    sub.add_parser("stop", help="Stop OnlyWhen background service")
    sub.add_parser("status", help="Show service, autostart, engine, and link status")

    p_auto = sub.add_parser("autostart", help="Enable or disable logon autostart")
    p_auto.add_argument("state", choices=("on", "off"), help="Turn autostart on or off")

    p_link = sub.add_parser("link", help="Show local link code or pair with a remote link code")
    p_link.add_argument("uri", nargs="?", default="", help="Optional onlywhen://link?... URI to pair with")
    p_link.add_argument("--relay", default="", help="Optional custom relay URL")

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
    plg_pub.add_argument("--tag", default="", help="Release git tag (e.g. v0.1.0)")

    p_un = sub.add_parser("uninstall", help="Uninstall OnlyWhen cleanly")
    p_un.add_argument("--purge", action="store_true", help="Also delete local data & config (~/.onlywhen)")
    p_un.add_argument("--yes", "-y", action="store_true", help="Skip confirmation prompts")

    return parser
