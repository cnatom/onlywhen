"""Deterministic CLI subcommands for the WeChat plugin (`owhen plugin wechat ...`)."""

from __future__ import annotations

import json
import platform
import shutil
import time
import urllib.request
from pathlib import Path
from typing import Any

from onlywhen.plugins.wechat.accounts import (
    list_plugin_keys,
    list_wechat_accounts,
    plugin_keys_dir,
    upsert_wechat_account,
)
from onlywhen.plugins.wechat.reader import (
    discover_wechat_account_dirs,
    import_key_file,
    probe_wechat_source,
)


def register_wechat_cli(plugin: Any, subparsers: Any) -> None:
    p_doc = subparsers.add_parser("doctor", help="Inspect OS, WeChat dirs, plugin keys, and registered accounts")
    p_doc.set_defaults(plugin_handler=cli_doctor)

    p_imp = subparsers.add_parser("import-key", help="Validate and import a WeChat key JSON into plugins/wechat/keys")
    p_imp.add_argument("--account", required=True, help="Account ID (e.g. personal, work)")
    p_imp.add_argument("--from", dest="src", required=True, help="Path to extracted key JSON file")
    p_imp.add_argument("--db-dir", default="", help="Optional WeChat account dir to immediately test decryption")
    p_imp.set_defaults(plugin_handler=cli_import_key)

    p_reg = subparsers.add_parser("register", help="Register a WeChat account and start the built-in watcher")
    p_reg.add_argument("--id", required=True, help="Account ID (e.g. work, personal)")
    p_reg.add_argument("--label", default="", help="Display name (e.g. 工作号)")
    p_reg.add_argument("--device", default="", help="Device label (auto-detected if omitted)")
    p_reg.add_argument("--db-dir", default="", help="WeChat 4.x account directory (e.g. .../xwechat_files/wxid_xxx)")
    p_reg.add_argument("--key-file", default="", help="Path to key JSON (defaults to plugins/wechat/keys/<id>.json)")
    p_reg.add_argument("--db-path", default="", help="Optional plain SQLite database path")
    p_reg.set_defaults(plugin_handler=cli_register)

    p_ing = subparsers.add_parser("ingest", help="Push a decoded incremental WeChat message into OnlyWhen")
    p_ing.add_argument("--account", required=True, help="Account ID")
    p_ing.add_argument("--label", default="", help="Account display name")
    p_ing.add_argument("--device", default="", help="Device label")
    p_ing.add_argument("--chat", required=True, help="Chat or group name")
    p_ing.add_argument("--sender", required=True, help="Sender display name")
    p_ing.add_argument("--text", required=True, help="Decoded UTF-8 message text")
    p_ing.add_argument("--self", dest="is_self", action="store_true", help="Message sent by current user")
    p_ing.set_defaults(plugin_handler=lambda args, ctx: cli_ingest(plugin, args, ctx))

    p_ver = subparsers.add_parser("verify", help="Verify account registration, watcher status, and DB readability")
    p_ver.add_argument("--account", required=True, help="Account ID to verify")
    p_ver.set_defaults(plugin_handler=cli_verify)


def cli_doctor(args: Any, ctx: dict[str, Any]) -> int:
    del args
    sys_name = platform.system().lower()
    if sys_name == "darwin":
        cands = [
            Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Library/Application Support/com.tencent.xinWeChat",
            Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files",
        ]
    elif sys_name == "windows":
        cands = [Path.home() / "Documents/WeChat Files", Path.home() / "Documents/xwechat_files"]
    else:
        cands = []
    wechat_dirs = [str(c) for c in cands if c.exists()]
    account_dirs = discover_wechat_account_dirs(wechat_dirs)
    keys_dir = plugin_keys_dir(ctx["store"], ctx.get("home"))
    plugin_keys = list_plugin_keys(keys_dir)
    decoders = {name: bool(shutil.which(name)) for name in ("chatlog", "weflow", "wxdump")}
    accounts = list_wechat_accounts(ctx["store"], ctx["config"].plugins.get("wechat", {}))
    next_step = "ready_to_register" if (account_dirs and plugin_keys) else "need_key_extraction"
    print(
        json.dumps(
            {
                "ok": True,
                "os": sys_name,
                "host": platform.node(),
                "server": ctx.get("server"),
                "wechat_dirs": wechat_dirs,
                "account_dirs": account_dirs,
                "keys_dir": str(keys_dir),
                "plugin_keys": plugin_keys,
                "decoders": decoders,
                "accounts": accounts,
                "next_step": next_step,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cli_import_key(args: Any, ctx: dict[str, Any]) -> int:
    aid = str(args.account).strip()
    src = Path(str(args.src)).expanduser()
    db_dir = str(args.db_dir or "").strip()
    if not aid:
        print(json.dumps({"ok": False, "error": "account is required"}, ensure_ascii=False))
        return 1
    dest = plugin_keys_dir(ctx["store"], ctx.get("home")) / f"{aid}.json"
    try:
        keymap = import_key_file(src, dest)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
        return 1
    probe = probe_wechat_source(db_dir=db_dir, key_file=str(dest)) if db_dir else None
    ok = True if probe is None else bool(probe.get("ok"))
    print(
        json.dumps(
            {
                "ok": ok,
                "account": aid,
                "key_file": str(dest.resolve()),
                "entries": len(keymap),
                "probe": probe,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if ok else 1


def cli_register(args: Any, ctx: dict[str, Any]) -> int:
    aid = str(args.id).strip()
    label = str(args.label or aid).strip()
    device = str(args.device or platform.node() or platform.system()).strip()
    db_dir = str(getattr(args, "db_dir", "") or "").strip()
    key_file = str(getattr(args, "key_file", "") or "").strip()
    db_path = str(getattr(args, "db_path", "") or "").strip()

    if db_dir and not key_file:
        default_kf = plugin_keys_dir(ctx["store"], ctx.get("home")) / f"{aid}.json"
        if default_kf.is_file():
            key_file = str(default_kf.resolve())

    source_probe: dict[str, Any] | None = None
    if (db_dir and key_file) or db_path:
        source_probe = probe_wechat_source(db_dir=db_dir, key_file=key_file, db_path=db_path)
        if not source_probe.get("ok"):
            print(
                json.dumps(
                    {"ok": False, "error": f"数据源校验失败: {source_probe.get('error')}", "source_probe": source_probe},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 1

    body: dict[str, Any] = {"id": aid, "label": label, "device": device}
    if db_dir:
        body["db_dir"] = str(Path(db_dir).expanduser().resolve())
    if key_file:
        body["key_file"] = str(Path(key_file).expanduser().resolve())
    if db_path:
        body["db_path"] = str(Path(db_path).expanduser().resolve())

    srv = ctx.get("server")
    if isinstance(srv, dict) and srv.get("base_url"):
        url = f"{srv['base_url'].rstrip('/')}/api/plugins/wechat/accounts/save"
        req = urllib.request.Request(
            url,
            data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if source_probe is not None:
            data["source_probe"] = source_probe
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0 if data.get("ok") else 1
    entry = upsert_wechat_account(
        ctx["store"],
        account_id=aid,
        label=label,
        device=device,
        db_dir=body.get("db_dir"),
        key_file=body.get("key_file"),
        db_path=body.get("db_path"),
    )
    print(
        json.dumps(
            {"ok": True, "account": entry, "offline": True, "source_probe": source_probe},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


def cli_ingest(plugin: Any, args: Any, ctx: dict[str, Any]) -> int:
    payload = {
        "source": "wechat",
        "account": str(args.account).strip(),
        "account_label": str(args.label or "").strip(),
        "device": str(args.device or platform.node() or "").strip(),
        "chat": str(args.chat).strip(),
        "sender": str(args.sender).strip(),
        "text": str(args.text).strip(),
        "is_self": bool(args.is_self),
    }
    srv = ctx.get("server")
    if isinstance(srv, dict) and srv.get("base_url"):
        url = f"{srv['base_url'].rstrip('/')}/api/events/ingest"
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        print(json.dumps(data, ensure_ascii=False, indent=2))
        return 0 if data.get("ok") else 1
    now_ts = time.time()
    if not plugin.on_event_ingest(payload, store=ctx["store"], now=now_ts):
        print(json.dumps({"ok": True, "ignored": True, "reason": "account_disabled", "offline": True}, ensure_ascii=False))
        return 0
    ctx["store"].enqueue(f"rt:wechat:{int(now_ts * 1000)}", "wechat", payload, now=now_ts)
    print(json.dumps({"ok": True, "offline": True}, ensure_ascii=False))
    return 0


def cli_verify(args: Any, ctx: dict[str, Any]) -> int:
    aid = str(args.account).strip()
    accounts = list_wechat_accounts(ctx["store"], ctx["config"].plugins.get("wechat", {}))
    hit = next((a for a in accounts if a.get("id") == aid), None)
    raw_accts = ctx["store"].get("wechat_accounts")
    raw_entry = raw_accts.get(aid) if isinstance(raw_accts, dict) and isinstance(raw_accts.get(aid), dict) else {}
    source_probe: dict[str, Any] | None = None
    if raw_entry.get("db_dir") or raw_entry.get("db_path"):
        source_probe = probe_wechat_source(
            db_dir=str(raw_entry.get("db_dir") or ""),
            key_file=str(raw_entry.get("key_file") or ""),
            db_path=str(raw_entry.get("db_path") or ""),
        )
    watcher_running = False
    srv = ctx.get("server")
    if isinstance(srv, dict) and srv.get("base_url"):
        try:
            url = f"{srv['base_url'].rstrip('/')}/api/plugins/wechat/watcher/status"
            with urllib.request.urlopen(url, timeout=5) as resp:
                ws = json.loads(resp.read().decode("utf-8"))
                watcher_running = bool(ws.get("watcher_running"))
        except Exception:
            pass
    ok = hit is not None and (source_probe is None or bool(source_probe.get("ok")))
    err = ""
    if hit is None:
        err = f"账号 {aid!r} 尚未注册"
    elif source_probe is not None and not source_probe.get("ok"):
        err = f"数据源不可读: {source_probe.get('error')}"
    print(
        json.dumps(
            {
                "ok": ok,
                "account": hit,
                "server_running": bool(srv),
                "watcher_running": watcher_running,
                "source_probe": source_probe,
                "error": err,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if ok else 1
