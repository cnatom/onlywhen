"""System health, overview aggregation, memory editing, setup wizard, signed email actions, and static SPA fallback."""

from __future__ import annotations

import datetime as dt
import mimetypes
import os
from pathlib import Path
from typing import Any

from tomcat.core.store import Store
from tomcat.doctor import run_doctor, send_welcome_email
from tomcat.presets import MAIL_PRESETS, MODEL_PRESETS, apply_web_setup
from tomcat.scheduling.reminders import ReminderService
from tomcat.server.context import ServerContext
from tomcat.server.http import Request, Router, render_page
from tomcat.service import install_services


def execute_action(
    store: Store,
    action: str,
    payload: dict[str, Any],
    *,
    reminders: ReminderService | None = None,
) -> tuple[bool, str, str | None]:
    """Execute a validated signed-email action. Returns ``(ok, message, redirect_url)``."""
    if action == "open_source":
        url = str(payload.get("url") or "")
        if not url.startswith("https://"):
            return False, "无效的跳转链接", None
        return True, "正在跳转…", url
    if action == "close_loop":
        loop_id = str(payload.get("loop") or "")
        closed = store.close_loop(loop_id, "email_button")
        return (True, f"已关闭闭环 {loop_id}", None) if closed else (False, f"未找到闭环 {loop_id}", None)
    if action == "snooze_loop":
        loop_id = str(payload.get("loop") or "")
        hours = int(payload.get("hours") or 24)
        snoozed = store.snooze_loop(loop_id, hours)
        return (
            (True, f"已将闭环 {loop_id} 延后 {hours} 小时", None)
            if snoozed
            else (False, f"未找到闭环 {loop_id}", None)
        )
    if action == "undo_calendar":
        if reminders is None:
            return False, "未配置日历服务", None
        uid = str(payload.get("uid") or "")
        date = str(payload.get("date") or "")
        res = reminders.cancel(uid=uid, date=date)
        if isinstance(res, dict) and res.get("deleted") is False:
            return False, f"日历提醒 {uid} 已不存在或已撤销", None
        return True, f"已撤销日历提醒 {uid}", None
    if action == "feedback":
        dec_id = str(payload.get("decision_id") or "")
        vote = str(payload.get("vote") or "")
        ok = store.set_decision_feedback(dec_id, vote)
        label = "已记下：这类消息以后少打扰（下次 Dream 会写入长期偏好）" if vote == "noisy" else "感谢反馈！"
        return (True, label, None) if ok else (False, f"未找到决策记录 {dec_id}", None)
    if action == "test":
        return True, "验证成功！邮件一键按钮链路工作正常。", None
    return False, f"未知动作：{action}", None


def register(router: Router, ctx: ServerContext) -> None:
    @router.get("/health", auth="public")
    def get_health(req: Request) -> None:
        req.send_json(200, {"ok": True})

    @router.get("/favicon.ico", auth="public")
    def get_favicon(req: Request) -> None:
        req.send_no_content()

    @router.get("/skills/remote-core/skill.md", auth="public")
    def get_remote_skill(req: Request) -> None:
        skill_file = Path(__file__).resolve().parents[4] / "skills" / "remote-core" / "SKILL.md"
        if skill_file.is_file():
            req.send_bytes(200, skill_file.read_bytes(), "text/markdown; charset=utf-8")
            return
        req.send_json(404, {"ok": False, "error": "skill not found"})

    @router.get("/api/setup/presets")
    def get_setup_presets(req: Request) -> None:
        configured = bool(
            ctx.home and ((ctx.home / "config.toml").is_file() or (ctx.home / "config" / "config.toml").is_file())
        )
        req.send_json(
            200,
            {
                "ok": True,
                "configured": configured,
                "mail_presets": MAIL_PRESETS,
                "model_presets": MODEL_PRESETS,
            },
        )

    @router.get("/api/overview", auth="local_or_link")
    def get_overview(req: Request) -> None:
        from tomcat.relay import get_pairing, get_relay_transport_status

        mem_text = ""
        if ctx.memory_path and ctx.memory_path.is_file():
            mem_text = ctx.memory_path.read_text(encoding="utf-8", errors="replace")
        dismissed_set = set(ctx.get_dismissed())
        purged_set = set(ctx.get_purged())
        decisions = []
        for row in ctx.store.recent_decisions(50):
            if str(row.get("id") or "") in purged_set:
                continue
            item = dict(row)
            item["ts_iso"] = dt.datetime.fromtimestamp(float(row["ts"]), ctx.tz).isoformat(timespec="minutes")
            item["acknowledged"] = str(row.get("id") or "") in dismissed_set
            decisions.append(item)

        feed_items: list[dict[str, Any]] = []
        if ctx.state_dir is not None:
            from tomcat.outputs.html_feed import HtmlFeedOutput

            feed_items = HtmlFeedOutput(ctx.state_dir, tz=ctx.tz).load_items()[:40]

        pairing = get_pairing(ctx.store)
        relay_status = get_relay_transport_status(pairing) if pairing else {}
        link_info = (
            {
                "paired": True,
                "role": pairing.get("role"),
                "relay_url": pairing.get("relay_url") or "",
                "direct_url": pairing.get("direct_url") or "",
                "transport": relay_status.get("transport", ""),
                "connected": bool(relay_status.get("connected", False)),
                "peer_online": relay_status.get("peer_online"),
            }
            if pairing
            else {"paired": False}
        )
        remote_snap = ctx.store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
        if isinstance(remote_snap, dict):
            remote_decs = []
            for d in remote_snap.get("decisions") or []:
                if str(d.get("id") or "") in purged_set:
                    continue
                item = dict(d)
                if str(item.get("id") or "") in dismissed_set:
                    item["acknowledged"] = True
                remote_decs.append(item)
            req.send_json(
                200,
                {
                    "ok": True,
                    "link": link_info,
                    "hosts": ctx.build_hosts_payload(),
                    "loops": remote_snap.get("loops") or [],
                    "closed_loops": remote_snap.get("closed_loops") or [],
                    "timers": remote_snap.get("timers") or [],
                    "decisions": remote_decs,
                    "memory": remote_snap.get("memory") or "",
                    "demo_inbox": ctx.demo_inbox or [],
                    "feed": remote_snap.get("feed") or [],
                    "focus": remote_snap.get("focus") or ctx.companion_engine.get_status(),
                    "channels": remote_snap.get("channels") or ctx.build_local_channels(),
                    "outputs": ctx.switchboard.list_outputs() if ctx.switchboard is not None else [],
                    "pet_messages": ctx.merged_pet_messages(80),
                },
            )
            return

        req.send_json(
            200,
            {
                "ok": True,
                "link": link_info,
                "hosts": ctx.build_hosts_payload(),
                "loops": ctx.store.loops(include_snoozed=True),
                "closed_loops": ctx.store.list_closed_loops(limit=50),
                "timers": ctx.timer_svc.list(limit=50),
                "decisions": decisions,
                "memory": mem_text,
                "demo_inbox": ctx.demo_inbox or [],
                "feed": feed_items,
                "focus": ctx.companion_engine.get_status(),
                "channels": ctx.build_local_channels(),
                "installed_plugins": sorted(ctx.installed_plugin_ids()),
                "outputs": ctx.switchboard.list_outputs() if ctx.switchboard is not None else [],
                "pet_messages": ctx.store.list_pet_messages(limit=80),
                "harnesses": ctx.build_harnesses_payload(ctx.config) if ctx.config is not None else None,
            },
        )

    @router.post("/api/memory")
    def post_memory(req: Request) -> None:
        body = req.read_json()
        content = str(body.get("content") or "")
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=15.0, offline_msg="远程设备无响应，记忆未保存"
        )
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    snap["memory"] = content
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        if ctx.memory_path is None:
            req.send_json(400, {"ok": False, "error": "memory_path not configured"})
            return
        if ctx.memory_path.is_file() and ctx.state_dir is not None:
            bak_dir = ctx.state_dir / "secretary-backups"
            bak_dir.mkdir(parents=True, exist_ok=True)
            stamp = dt.datetime.now(ctx.tz).strftime("%Y%m%d-%H%M%S")
            (bak_dir / f"SECRETARY-ui-{stamp}.md").write_text(
                ctx.memory_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8"
            )
        ctx.memory_path.parent.mkdir(parents=True, exist_ok=True)
        ctx.memory_path.write_text(content, encoding="utf-8")
        req.send_json(200, {"ok": True, "chars": len(content)})

    @router.post("/api/setup/save")
    def post_setup_save(req: Request) -> None:
        if ctx.home is None:
            req.send_json(400, {"ok": False, "error": "home not configured"})
            return
        cfg = apply_web_setup(ctx.home, req.read_json())
        req.send_json(200, {"ok": True, "home": str(cfg.paths.home)})

    @router.post("/api/setup/verify")
    def post_setup_verify(req: Request) -> None:
        if ctx.home is None:
            req.send_json(400, {"ok": False, "error": "home not configured"})
            return
        from tomcat.config import load_config
        from tomcat.harness.registry import resolve_harness
        from tomcat.scheduling.calendar_caldav import CalDAVCalendarProvider

        cfg = load_config(home=ctx.home)
        cal = CalDAVCalendarProvider(cfg.calendar, cfg.tz, home=ctx.home) if cfg.calendar.enabled else None
        active_ov = ctx.store.get("harness_override")
        runner = resolve_harness(
            cfg,
            override_provider=str(active_ov) if isinstance(active_ov, str) and active_ov else None,
        )
        rep = run_doctor(cfg, ctx.store, runner=runner, calendar=cal, verify=True)
        req.send_json(200, {"ok": True, "verify": rep.get("verify", {})})

    @router.post("/api/setup/welcome")
    def post_setup_welcome(req: Request) -> None:
        if ctx.home is None:
            req.send_json(400, {"ok": False, "error": "home not configured"})
            return
        from tomcat.config import load_config
        from tomcat.mail.transport import SMTPTransport

        cfg = load_config(home=ctx.home)
        res = send_welcome_email(cfg, SMTPTransport(cfg.mail, cfg.persona.bot_name), ctx.tokens)
        req.send_json(200, res)

    @router.post("/api/setup/install-service")
    def post_install_service(req: Request) -> None:
        if ctx.home is None:
            req.send_json(400, {"ok": False, "error": "home not configured"})
            return
        body = req.read_json()
        res = install_services(ctx.home, dry_run=bool(body.get("dry_run", False)))
        req.send_json(200 if res.get("ok") else 400, res)

    @router.get_prefix("/a/", auth="public")
    def get_signed_action(req: Request) -> None:
        token = req.path[3:].strip("/")
        ok, status, record = ctx.tokens.consume(token)
        if not ok or record is None:
            reasons = {
                "not_found": "链接无效或不存在。",
                "already_used": "该按钮已经点过，不能重复执行。",
                "expired": "该按钮已过期。",
            }
            req.send_html(410, render_page("无法执行", reasons.get(status, status), ok=False))
            return
        exec_ok, msg, redirect = execute_action(
            ctx.store, record["action"], record["payload"], reminders=ctx.reminders
        )
        if redirect:
            req.send_redirect(redirect)
            return
        req.send_html(200 if exec_ok else 400, render_page("已完成" if exec_ok else "执行失败", msg, ok=exec_ok))

    def _static_spa_fallback(req: Request) -> None:
        web_dist = os.environ.get("ONLYWHEN_WEB_DIST", "").strip()
        if web_dist:
            dist_root = Path(web_dist).resolve()
            rel = "index.html" if req.path in ("", "/") else req.path.lstrip("/")
            cand = (dist_root / rel).resolve()
            if cand.is_relative_to(dist_root) and cand.is_file():
                ctype, _ = mimetypes.guess_type(str(cand))
                ct_full = (
                    f"{ctype or 'application/octet-stream'}; charset=utf-8"
                    if (ctype or "").startswith("text/") or ctype in ("application/javascript", "application/json")
                    else (ctype or "application/octet-stream")
                )
                req.send_bytes(200, cand.read_bytes(), ct_full)
                return
        req.send_html(404, render_page("未找到页面", "路径无效。", ok=False))

    router.set_get_fallback(_static_spa_fallback)
