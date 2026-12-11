"""Unified CLI entry point for OnlyWhen (``owhen`` / ``onlywhen``)."""

from __future__ import annotations

import argparse
import json
import os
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


def _use_color() -> bool:
    if os.environ.get("NO_COLOR"):
        return False
    return bool(sys.stdout is not None and sys.stdout.isatty())


def _c(code: str, text: str) -> str:
    if not _use_color():
        return text
    return f"\033[{code}m{text}\033[0m"


def _dump(data: Any) -> None:
    if sys.stdout is None:
        return
    print(json.dumps(data, ensure_ascii=False, indent=2))


def _out(text: str) -> None:
    if sys.stdout is None:
        return
    try:
        print(text)
    except UnicodeEncodeError:
        enc = getattr(sys.stdout, "encoding", None) or "utf-8"
        print(text.encode(enc, errors="replace").decode(enc, errors="replace"))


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
    if args.as_json:
        _dump(res)
    elif res.get("ok"):
        url_str = res.get("url") or ""
        if res.get("already_running"):
            _out(f"{_c('32', '✓')} OnlyWhen 已在后台运行 {_c('2', f'({url_str})')}")
        else:
            _out(f"{_c('32', '✓')} OnlyWhen 已在后台启动 {_c('2', f'({url_str})')}")
    else:
        _out(f"{_c('31', '✗')} 启动失败：{res.get('error', '未知错误')}")
    return 0 if res.get("ok") else 1


def _cmd_stop(args: argparse.Namespace, cfg: Config) -> int:
    res = stop_server(cfg.paths.home)
    if args.as_json:
        _dump(res)
    elif res.get("stopped"):
        _out(f"{_c('32', '✓')} OnlyWhen 已停止")
    else:
        _out(f"{_c('2', '•')} OnlyWhen 当前未在运行")
    return 0 if res.get("ok") else 1


def _cmd_status(args: argparse.Namespace, cfg: Config) -> int:
    from onlywhen.relay import get_pairing

    status = get_status(cfg.paths.home, default_port=cfg.mail.action_port)
    orch = Orchestrator(cfg)
    pairing = get_pairing(orch.store)
    status["paired"] = bool(pairing)
    if pairing:
        status["link_role"] = pairing.get("role", "")
        status["relay_url"] = pairing.get("relay_url", "")

    active_eng = str(orch.store.get("harness_provider") or "").strip()
    status["active_engine"] = active_eng

    if args.as_json:
        _dump(status)
        return 0

    url_str = status.get("url") or ""
    state_txt = (
        f"{_c('32', '运行中')} {_c('2', f'({url_str})')}"
        if status.get("running")
        else _c("2", "未运行（运行 owhen start 启动）")
    )
    auto_txt = _c("32", "已开启") if status.get("autostart") else _c("2", "未开启（运行 owhen autostart on 开启）")
    eng_txt = active_eng or _c("2", "自动检测")
    link_txt = (
        f"{_c('32', '已就绪')} {_c('2', '(运行 owhen link 查看连接码)')}"
        if status.get("paired")
        else _c("2", "未配置（运行 owhen link 生成连接码）")
    )

    _out("")
    _out(f"  {_c('1;36', '◆ OnlyWhen')}  {state_txt}")
    _out("")
    _out(f"  {_c('2', '开机自启')}    {auto_txt}")
    _out(f"  {_c('2', 'AI 引擎')}     {eng_txt}")
    _out(f"  {_c('2', '跨设备连接')}  {link_txt}")
    _out(f"  {_c('2', '数据目录')}    {_c('2', status['home'])}")
    _out("")
    return 0


def _cmd_autostart(args: argparse.Namespace, cfg: Config) -> int:
    enabled = args.state == "on"
    res = set_autostart(cfg.paths.home, enabled=enabled)
    if args.as_json:
        _dump(res)
    elif res.get("ok"):
        if enabled:
            _out(f"{_c('32', '✓')} 已开启登录开机自动启动")
        else:
            _out(f"{_c('32', '✓')} 已关闭开机自动启动")
    else:
        _out(f"{_c('31', '✗')} 操作失败：{res.get('error', '未知错误')}")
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
            if args.as_json:
                _dump({"ok": False, "error": "连接码格式无效，需要 onlywhen://link?room=...&secret=..."})
            else:
                _out(f"{_c('31', '✗')} 连接码格式无效，请粘贴完整的 onlywhen://link?... 连接码")
            return 1
        rec = join_pairing(orch.store, room_id=room, secret=secret, relay_url=relay, direct_url=direct, role="companion")
        if args.as_json:
            _dump({"ok": True, "pairing": {k: v for k, v in rec.items() if k != "secret"}})
        else:
            _out(f"{_c('32', '✓')} 已连接到远端设备 {_c('2', f'(room: {room[:8]})')}")
        return 0

    relay_url = (args.relay or "").strip() or DEFAULT_RELAY_URL
    rec = init_pairing(orch.store, relay_url=relay_url, role="brain")
    params = {"room": rec["room_id"], "secret": rec["secret"]}
    if rec.get("relay_url"):
        params["relay"] = rec["relay_url"]
    if rec.get("direct_url"):
        params["direct"] = rec["direct_url"]
    uri = "onlywhen://link?" + urlencode(params)
    if args.as_json:
        _dump({"ok": True, "link_uri": uri, "room_id": rec["room_id"], "relay_url": rec.get("relay_url", "")})
    else:
        _out("")
        _out(f"  {_c('32', '✓')} 本机连接码（在另一台设备的 OnlyWhen →「+ 连接新设备」粘贴）：")
        _out("")
        _out(f"  {_c('1;36', uri)}")
        _out("")
    return 0


def _cmd_update(args: argparse.Namespace) -> int:
    import time

    from onlywhen.updater import apply_self_update, check_for_update

    home = resolve_home(args.home)
    delay = float(getattr(args, "delay", 0.0) or 0.0)
    if delay > 0:
        time.sleep(min(delay, 10.0))

    if args.check:
        res = check_for_update(home, force=True)
        if args.as_json:
            _dump(res)
            return 0 if res.get("ok") else 1
        if not res.get("ok"):
            _out(f"{_c('31', '✗')} 检查更新失败：{res.get('error') or '未知错误'}")
            return 1
        cur = res.get("current_version") or ""
        lat = res.get("latest_version") or cur
        if res.get("update_available"):
            _out(f"{_c('36', '●')} 发现新版本：v{cur} → v{lat}")
            if res.get("can_self_update"):
                _out("  运行 owhen update 即可更新")
        else:
            _out(f"{_c('32', '✓')} 已是最新版本 (v{cur})")
        return 0

    res = apply_self_update(home, force=bool(args.force), restart=True)
    if args.as_json:
        _dump(res)
        return 0 if res.get("ok") else 1
    if res.get("ok"):
        _out(f"{_c('32', '✓')} {res.get('message') or '更新完成'}")
        return 0
    _out(f"{_c('31', '✗')} {res.get('error') or '更新失败'}")
    return 1


def _cmd_uninstall(args: argparse.Namespace) -> int:
    home = resolve_home(args.home)
    purge = bool(args.purge)
    if not args.yes and sys.stdin is not None and sys.stdin.isatty():
        if not purge:
            ans = input(f"是否同时删除本地数据与配置 ({home})？[y/N] ").strip().lower()
            purge = ans in ("y", "yes")
        confirm = input("确认卸载 OnlyWhen？[y/N] ").strip().lower()
        if confirm not in ("y", "yes"):
            if args.as_json:
                _dump({"ok": False, "cancelled": True})
            else:
                _out("已取消卸载")
            return 0
    res = uninstall_onlywhen(home, purge=purge)
    if args.as_json:
        _dump(res)
    elif res.get("ok"):
        if purge:
            _out(f"{_c('32', '✓')} OnlyWhen 已彻底卸载（本地数据与配置已全部清空）")
        else:
            _out(f"{_c('32', '✓')} OnlyWhen 已卸载（本地数据已保留于 {home / 'userdata'}）")
    else:
        _out(f"{_c('31', '✗')} 卸载失败")
    return 0 if res.get("ok") else 1


def main(argv: Sequence[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass
    raw_argv = list(sys.argv[1:] if argv is None else argv)
    dyn_rc = _try_dispatch_dynamic_plugin_cli(raw_argv)
    if dyn_rc is not None:
        return dyn_rc

    parser = build_parser()
    args = parser.parse_args(raw_argv)

    if args.cmd == "update":
        return _cmd_update(args)
    if args.cmd == "uninstall":
        return _cmd_uninstall(args)

    cfg = load_config(args.config, home=args.home)
    if args.cmd == "start":
        return _cmd_start(args, cfg)
    if args.cmd == "stop":
        return _cmd_stop(args, cfg)
    if args.cmd == "status":
        return _cmd_status(args, cfg)
    if args.cmd == "autostart":
        return _cmd_autostart(args, cfg)
    if args.cmd == "link":
        return _cmd_link(args, cfg)
    if args.cmd == "plugin":
        return _cmd_plugin(args, cfg, Orchestrator(cfg))
    return 1


if __name__ == "__main__":
    sys.exit(main())
