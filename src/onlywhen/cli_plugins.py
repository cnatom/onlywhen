"""Plugin subcommand handlers and dynamic plugin CLI dispatcher for OnlyWhen."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from onlywhen.config import Config, load_config
from onlywhen.runtime.orchestrator import Orchestrator
from onlywhen.server.app import discover_running_server


def _dump(data: Any) -> None:
    if sys.stdout is None:
        return
    print(json.dumps(data, ensure_ascii=False, indent=2))


def try_dispatch_dynamic_plugin_cli(argv_list: list[str]) -> int | None:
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
            from onlywhen.core.store import Store
            from onlywhen.plugins import (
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


def cmd_plugin(args: argparse.Namespace, cfg: Config, orch: Orchestrator) -> int:
    from onlywhen.plugins import (
        OPTIONAL_CHANNEL_PLUGINS,
        PRIVATE_SCHEDULER_PLUGINS,
        discover_plugins,
        get_installed_plugin_ids,
    )
    from onlywhen.plugins.catalog import install_marketplace_plugin, uninstall_marketplace_plugin
    from onlywhen.plugins.sdk import build_publish_info, scaffold_plugin, validate_plugin_dir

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
    return 1
