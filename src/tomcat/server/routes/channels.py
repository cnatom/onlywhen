"""Outputs, input switches, HTML digest preview, and email channel configuration routes."""

from __future__ import annotations

import datetime as dt
import html
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any

from tomcat.presets import MAIL_PRESETS, apply_web_setup
from tomcat.server.context import ServerContext
from tomcat.server.http import Request, Router

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_valid_email(addr: str) -> bool:
    return bool(_EMAIL_RE.match(addr.strip()))


def _humanize_mail_error(smtp_res: dict[str, Any], imap_res: dict[str, Any]) -> str:
    combined = f"{smtp_res.get('detail') or ''} {imap_res.get('detail') or ''}".lower()
    if any(k in combined for k in ("authentication failed", "authenticationfailed", "535", "invalid credentials", "login failed", "auth")):
        return "邮箱授权码不正确，请检查应用专用密码"
    if any(k in combined for k in ("timed out", "timeout", "gaierror", "nodename", "name or service", "connection refused", "unreachable")):
        return "无法连接邮箱服务器，请检查网络或服务器地址"
    if any(k in combined for k in ("ssl", "certificate", "tls")):
        return "安全连接失败，请检查邮箱服务器端口与加密设置"
    return "邮箱连接验证失败，请检查邮箱地址与授权码"


def register(router: Router, ctx: ServerContext) -> None:
    def _proxy_email_mutation(req: Request, body: dict[str, Any]) -> bool:
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=18.0, offline_msg="远程设备无响应，请确认对方在线"
        )
        if proxied is None:
            return False
        req.send_json(*proxied)
        return True

    @router.get("/api/outputs", auth="local_or_link")
    def get_outputs(req: Request) -> None:
        from tomcat.plugins.base import plugin_metadata
        from tomcat.relay import get_pairing

        pairing = get_pairing(ctx.store)
        remote_snap = ctx.store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
        local_ch = ctx.build_local_channels()
        remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None
        eff_ch = remote_ch if isinstance(remote_ch, dict) else local_ch

        outs = ctx.switchboard.list_outputs() if ctx.switchboard is not None else []
        if isinstance(remote_ch, dict):
            rem_email_ok = bool((remote_ch.get("email") or {}).get("configured"))
            rem_wx_ok = bool((remote_ch.get("wechat") or {}).get("configured"))
            for o in outs:
                if o.get("name") == "email" and rem_email_ok:
                    o["configured"] = True
                if o.get("name") == "weixin" and rem_wx_ok:
                    o["configured"] = True

        in_ov = ctx.store.get("input_switches")
        in_map = in_ov if isinstance(in_ov, dict) else {}
        email_in_default = bool((eff_ch.get("email") or {}).get("configured"))
        inputs = [
            {
                "name": "email",
                "label": "邮箱",
                "subtitle": "收件箱监听与卡片提醒",
                "tier": "OFFICIAL",
                "directions": ["INPUT", "OUTPUT"],
                "config_mode": "form",
                "has_ui": False,
                "ui_url": "",
                "accounts": (eff_ch.get("email") or {}).get("accounts") or [],
                "enabled": bool(in_map["email"]) if "email" in in_map else email_in_default,
            },
        ]
        installed_extra = ctx.installed_plugin_ids()
        seen_names = {"email"}
        for p in ctx.all_plugins():
            if not ctx.is_plugin_installed(p.name):
                continue
            seen_names.add(p.name)
            p_cfg = ctx.config.plugins.get(p.name, {}) if ctx.config is not None else {}
            ch_override = eff_ch.get(p.name) if isinstance(eff_ch, dict) else None
            accts_ov = ch_override.get("accounts") if isinstance(ch_override, dict) else None
            default_en = bool(ch_override.get("configured")) if isinstance(ch_override, dict) else p.is_enabled(p_cfg)
            enabled = bool(in_map[p.name]) if p.name in in_map else default_en
            inputs.append(
                plugin_metadata(p, store=ctx.store, plugin_cfg=p_cfg, enabled=enabled, accounts_override=accts_ov)
            )
        if installed_extra:
            from tomcat.plugins.catalog import MARKETPLACE_CATALOG

            for cat in MARKETPLACE_CATALOG:
                cid = cat["id"]
                if cid in installed_extra and cid not in seen_names:
                    seen_names.add(cid)
                    inputs.append(
                        {
                            "name": cid,
                            "label": cat["name"],
                            "subtitle": cat["tagline"],
                            "tier": "COMMUNITY",
                            "directions": ["INPUT"],
                            "config_mode": cat.get("config_mode", "prompt"),
                            "has_ui": False,
                            "ui_url": "",
                            "accounts": [],
                            "enabled": bool(in_map.get(cid, True)),
                        }
                    )
        req.send_json(200, {"ok": True, "outputs": outs, "inputs": inputs, "channels": eff_ch})

    @router.get("/api/channels/email/preview", auth="public")
    def get_email_preview(req: Request) -> None:
        include_actions = req.query_param("actions", "1") != "0"
        freq = req.query_param("frequency", "urgent").strip()
        subject = (
            "【OnlyWhen 每日汇总】今日 2 条重点事项"
            if freq == "digest"
            else "【OnlyWhen 提醒】财务部发来 12 月付款计划确认"
        )
        actions_html = (
            '<div style="margin-top:16px;padding-top:14px;border-top:1px solid #ececef;display:flex;gap:8px;">'
            '<span style="display:inline-block;padding:6px 12px;border-radius:6px;background:#18181b;color:#fff;font-size:12px;">标记已完成</span>'
            '<span style="display:inline-block;padding:6px 12px;border-radius:6px;background:#f4f4f5;color:#18181b;border:1px solid #e4e4e7;font-size:12px;">稍后提醒（2 小时后）</span>'
            '<span style="display:inline-block;padding:6px 12px;border-radius:6px;background:#f4f4f5;color:#71717a;border:1px solid #e4e4e7;font-size:12px;">忽略</span>'
            "</div>"
            if include_actions
            else ""
        )
        sample_html = (
            "<!DOCTYPE html><html lang='zh-CN'><head><meta charset='utf-8'>"
            "<style>body{margin:0;padding:16px;background:#f6f6f7;color:#18181b;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC',sans-serif;font-size:13px;line-height:1.6;}"
            ".mail{max-width:560px;margin:0 auto;background:#fff;border:1px solid #e4e4e7;border-radius:10px;overflow:hidden;}"
            ".mhead{padding:12px 16px;background:#fafafa;border-bottom:1px solid #ececef;}"
            ".msubj{font-weight:600;font-size:14px;margin-bottom:3px;}"
            ".mmeta{font-size:11.5px;color:#71717a;}"
            ".mbody{padding:16px;}"
            ".mquote{margin:10px 0;padding:8px 12px;background:#f4f4f5;border-left:2px solid #d4d4d8;border-radius:6px;font-size:12px;color:#52525b;}"
            "</style></head><body><div class='mail'>"
            f"<div class='mhead'><div class='msubj'>{html.escape(subject)}</div>"
            "<div class='mmeta'>发件人：OnlyWhen · 来源：收件箱 / 微信工作号</div></div>"
            "<div class='mbody'>"
            "<p style='margin:0 0 8px;'>财务部刚发邮件确认本月是否有新增付款计划，截止时间今天 17:00，如无新增可不填。</p>"
            "<div class='mquote'>原文摘录：请各室于今日 17:00 前确认 12 月新增付款计划并在在线表中登记…</div>"
            f"{actions_html}"
            "</div></div></body></html>"
        )
        req.send_html(200, sample_html.encode("utf-8"))

    @router.get("/api/outputs/html/preview")
    def get_html_preview(req: Request) -> None:
        from tomcat.outputs.html_feed import render_feed_html

        state_root = ctx.state_dir or (ctx.home / ".state" if ctx.home else None)
        html_file = (state_root / "feed.html") if state_root else None
        if html_file and html_file.is_file():
            req.send_html(200, html_file.read_bytes())
            return
        items: list[dict[str, Any]] = []
        for lp in ctx.store.list_open_loops(limit=12):
            items.append(
                {
                    "subject": lp.get("what") or "待处理事项",
                    "urgency": "normal",
                    "ts_iso": str(lp.get("due_at") or "待处理"),
                    "text_body": f"来源：{lp.get('owner') or 'OnlyWhen'}",
                }
            )
        for d in ctx.store.recent_decisions(limit=12):
            if d.get("decision") == "speak":
                items.append(
                    {
                        "subject": d.get("event_id") or "重点提醒",
                        "urgency": "normal",
                        "ts_iso": str(d.get("decided_at") or ""),
                        "text_body": str(d.get("reason") or ""),
                    }
                )
        req.send_html(200, render_feed_html(items, title="OnlyWhen · 网页简报").encode("utf-8"))

    @router.get("/api/channels/config")
    def get_channels_config(req: Request) -> None:
        from tomcat.relay import RelayClient, detect_lan_url, get_pairing, get_rpc_tunnel

        pairing = get_pairing(ctx.store)
        local_ch = ctx.build_local_channels()
        remote_ch = None
        if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
            rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "GET", "/api/channels/config", timeout=8.0)
            if isinstance(rpc_resp, dict) and int(rpc_resp.get("status") or 0) == 200:
                rbody = rpc_resp.get("body")
                if isinstance(rbody, dict) and rbody.get("ok"):
                    remote_ch = {k: v for k, v in rbody.items() if k not in ("ok", "mail_presets", "link")}
            if remote_ch is None:
                remote_snap = ctx.store.get("remote_overview")
                remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None

        eff_email = (
            remote_ch.get("email") if isinstance(remote_ch, dict) and remote_ch.get("email") else local_ch["email"]
        )
        resp_payload: dict[str, Any] = {
            "ok": True,
            "mail_presets": MAIL_PRESETS,
            "email": eff_email,
            "html_digest": local_ch.get("html_digest") or {"max_items": 200, "preview_url": "/api/outputs/html/preview"},
            "link": {
                "paired": bool(pairing),
                "role": pairing.get("role") if pairing else "",
                "relay_url": pairing.get("relay_url") if pairing else "",
                "direct_url": pairing.get("direct_url") if pairing else "",
                "room_id": pairing.get("room_id") if pairing else "",
                "lan_url": detect_lan_url(ctx.effective_port()),
                "remote_skill_url": "https://raw.githubusercontent.com/cnatom/onlywhen/main/skills/remote-core/SKILL.md",
            },
        }
        for pname, pval in local_ch.items():
            if pname in ("email", "html_digest"):
                continue
            rval = remote_ch.get(pname) if isinstance(remote_ch, dict) else None
            resp_payload[pname] = dict(rval) if isinstance(rval, dict) else pval
        req.send_json(200, resp_payload)

    @router.post("/api/outputs/toggle")
    def post_output_toggle(req: Request) -> None:
        body = req.read_json()
        name = str(body.get("name") or "")
        if name != "pet":
            proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
            if proxied is not None:
                req.send_json(*proxied)
                return
        if ctx.switchboard is None:
            req.send_json(400, {"ok": False, "error": "switchboard not configured"})
            return
        enabled = bool(body.get("enabled", False))
        state = ctx.switchboard.set_enabled(name, enabled)
        req.send_json(200, {"ok": True, "output": state})

    @router.post("/api/outputs/test")
    def post_output_test(req: Request) -> None:
        from tomcat.outputs.base import OutputMessage

        if ctx.switchboard is None:
            req.send_json(400, {"ok": False, "error": "switchboard not configured"})
            return
        body = req.read_json()
        name = str(body.get("name") or "")
        adapter = ctx.switchboard.adapters.get(name)
        if adapter is None:
            req.send_json(404, {"ok": False, "error": f"unknown output: {name}"})
            return
        if not adapter.is_configured():
            req.send_json(400, {"ok": False, "error": f"output {name!r} is not configured"})
            return
        now_ts = dt.datetime.now(ctx.tz).timestamp()
        msg = OutputMessage(
            report_id=f"test-{int(now_ts)}",
            subject="OnlyWhen Test Signal",
            body_markdown="This is a live test signal from OnlyWhen.",
            html_body="<p>This is a live test signal from <strong>OnlyWhen</strong>.</p>",
            text_body="This is a live test signal from OnlyWhen.",
            urgency="urgent",
            timestamp=now_ts,
        )
        receipt = adapter.send(msg)
        req.send_json(200, {"ok": True, "output": name, "receipt": receipt})

    @router.post("/api/inputs/toggle")
    def post_input_toggle(req: Request) -> None:
        body = req.read_json()
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            req.send_json(*proxied)
            return
        name = str(body.get("name") or "").strip()
        if not name:
            req.send_json(400, {"ok": False, "error": "name is required"})
            return
        enabled = bool(body.get("enabled", False))
        ctx.store.update_meta(
            "input_switches",
            lambda cur: {**(cur if isinstance(cur, dict) else {}), name: enabled},
            default={},
        )
        req.send_json(200, {"ok": True, "name": name, "enabled": enabled})

    @router.post("/api/outputs/html/config")
    def post_html_config(req: Request) -> None:
        body = req.read_json()
        max_items = max(10, min(1000, int(body.get("max_items") or 200)))
        ctx.store.put("html_digest_config", {"max_items": max_items})
        req.send_json(200, {"ok": True, "max_items": max_items})

    @router.post("/api/channels/email/inboxes/save")
    def post_inbox_save(req: Request) -> None:
        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        addr = str(body.get("email") or "").strip()
        if not addr:
            req.send_json(400, {"ok": False, "error": "请填写收件邮箱地址"})
            return
        if not _is_valid_email(addr):
            req.send_json(400, {"ok": False, "error": "邮箱地址格式不正确"})
            return
        preset_key = str(body.get("mail_preset") or "")
        mp = MAIL_PRESETS.get(preset_key, {}) if preset_key else {}
        imap_host = str(body.get("imap_host") or mp.get("imap_host") or "").strip()
        imap_port = int(body.get("imap_port") or mp.get("imap_port") or 993)
        label = str(body.get("label") or addr.split("@")[0]).strip()
        iid = str(body.get("id") or f"inbox:{int(time.time() * 1000) % 1000000}")
        raw_list = list(ctx.store.get("email_inboxes") or [])
        entry = {
            "id": iid,
            "label": label,
            "email": addr,
            "imap_host": imap_host,
            "imap_port": imap_port,
            "preset": preset_key,
            "enabled": bool(body.get("enabled", True)),
            "has_password": bool(body.get("password")),
        }
        updated = False
        for idx, x in enumerate(raw_list):
            if isinstance(x, dict) and str(x.get("id")) == iid:
                entry["has_password"] = bool(body.get("password") or x.get("has_password"))
                raw_list[idx] = entry
                updated = True
                break
        if not updated:
            raw_list.append(entry)
        ctx.store.put("email_inboxes", raw_list)
        cur_del = [x for x in (ctx.store.get("email_deleted_primaries") or []) if str(x).lower() != addr.lower()]
        ctx.store.put("email_deleted_primaries", cur_del)
        if ctx.home is not None and body.get("password") and imap_host:
            from tomcat.config import load_config

            cur_cfg = load_config(home=ctx.home)
            if not cur_cfg.mail.imap_user or cur_cfg.mail.imap_user.lower() == addr.lower():
                apply_web_setup(
                    ctx.home,
                    {
                        "mail_preset": preset_key or "icloud",
                        "email": addr,
                        "mail_password": str(body.get("password")),
                        "smtp_host": str(body.get("smtp_host") or mp.get("smtp_host") or cur_cfg.mail.smtp_host or ""),
                        "smtp_port": int(body.get("smtp_port") or mp.get("smtp_port") or cur_cfg.mail.smtp_port or 465),
                        "imap_host": imap_host,
                        "enable_imap": True,
                        "harness_provider": cur_cfg.harness.provider or "auto",
                        "user_name": cur_cfg.persona.user_name,
                        "bot_name": cur_cfg.persona.bot_name,
                    },
                )
        req.send_json(200, {"ok": True, "inbox": entry})

    @router.post("/api/channels/email/inboxes/toggle")
    def post_inbox_toggle(req: Request) -> None:
        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        iid = str(body.get("id") or "").strip()
        enabled = bool(body.get("enabled", True))
        raw_list = list(ctx.store.get("email_inboxes") or [])
        found = False
        for x in raw_list:
            if isinstance(x, dict) and str(x.get("id")) == iid:
                x["enabled"] = enabled
                found = True
        if not found and iid == "inbox:primary":
            c0 = ctx.load_effective_config()
            if c0 and c0.mail.imap_user:
                raw_list.append(
                    {
                        "id": "inbox:primary",
                        "label": "主收件箱",
                        "email": c0.mail.imap_user,
                        "imap_host": c0.mail.imap_host,
                        "imap_port": c0.mail.imap_port or 993,
                        "enabled": enabled,
                        "builtin": True,
                    }
                )
        ctx.store.put("email_inboxes", raw_list)
        req.send_json(200, {"ok": True, "id": iid, "enabled": enabled})

    @router.post("/api/channels/email/inboxes/delete")
    def post_inbox_delete(req: Request) -> None:
        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        iid = str(body.get("id") or "").strip()
        prev_list = list(ctx.store.get("email_inboxes") or [])
        removed_emails: set[str] = set()
        raw_list = []
        for x in prev_list:
            if isinstance(x, dict) and str(x.get("id")) == iid:
                em = str(x.get("email") or "").strip().lower()
                if em:
                    removed_emails.add(em)
            else:
                raw_list.append(x)
        if iid == "inbox:primary":
            c0 = ctx.load_effective_config()
            if c0 and c0.mail.imap_user:
                removed_emails.add(c0.mail.imap_user.strip().lower())
        ctx.store.put("email_inboxes", raw_list)
        if removed_emails:
            cur_del = {str(x).lower() for x in (ctx.store.get("email_deleted_primaries") or []) if isinstance(x, str)}
            cur_del.update(removed_emails)
            ctx.store.put("email_deleted_primaries", sorted(cur_del))
        req.send_json(200, {"ok": True})

    @router.post("/api/channels/email/targets/save")
    def post_target_save(req: Request) -> None:
        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        addr = str(body.get("email") or "").strip()
        if not addr:
            req.send_json(400, {"ok": False, "error": "请填写提醒接收邮箱地址"})
            return
        if not _is_valid_email(addr):
            req.send_json(400, {"ok": False, "error": "邮箱地址格式不正确"})
            return
        explicit_id = str(body.get("id") or "").strip()
        tid = explicit_id or f"target:{int(time.time() * 1000) % 1000000}"
        preset_key = str(body.get("mail_preset") or "")
        mp = MAIL_PRESETS.get(preset_key, {}) if preset_key else {}
        raw_list = list(ctx.store.get("email_targets") or [])
        if not explicit_id:
            existing_emails = {
                str(x.get("email") or "").strip().lower() for x in raw_list if isinstance(x, dict)
            }
            c0 = ctx.load_effective_config()
            del_prim = {
                str(x).lower() for x in (ctx.store.get("email_deleted_target_primaries") or []) if isinstance(x, str)
            }
            if c0 and c0.mail.smtp_host and (c0.mail.email_to or c0.mail.smtp_user):
                prim_em = (c0.mail.email_to or c0.mail.smtp_user).strip().lower()
                if prim_em and prim_em not in del_prim:
                    existing_emails.add(prim_em)
            if addr.lower() in existing_emails:
                req.send_json(400, {"ok": False, "error": "该提醒邮箱已存在，无需重复添加"})
                return
        entry = {
            "id": tid,
            "label": str(body.get("label") or addr.split("@")[0]).strip(),
            "email": addr,
            "smtp_host": str(body.get("smtp_host") or mp.get("smtp_host") or "").strip(),
            "smtp_port": int(body.get("smtp_port") or mp.get("smtp_port") or 465),
            "frequency": str(body.get("frequency") or "urgent"),
            "include_actions": bool(body.get("include_actions", True)),
            "enabled": bool(body.get("enabled", True)),
        }
        updated = False
        for idx, x in enumerate(raw_list):
            if isinstance(x, dict) and str(x.get("id")) == tid:
                raw_list[idx] = entry
                updated = True
                break
        if not updated:
            raw_list.append(entry)
        ctx.store.put("email_targets", raw_list)
        cur_del_t = [x for x in (ctx.store.get("email_deleted_target_primaries") or []) if str(x).lower() != addr.lower()]
        ctx.store.put("email_deleted_target_primaries", cur_del_t)
        req.send_json(200, {"ok": True, "target": entry})

    @router.post("/api/channels/email/targets/toggle")
    def post_target_toggle(req: Request) -> None:
        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        tid = str(body.get("id") or "").strip()
        enabled = bool(body.get("enabled", True))
        raw_list = list(ctx.store.get("email_targets") or [])
        found = False
        for x in raw_list:
            if isinstance(x, dict) and str(x.get("id")) == tid:
                x["enabled"] = enabled
                found = True
        if not found and tid == "target:primary":
            c0 = ctx.load_effective_config()
            out_addr = (c0.mail.email_to or c0.mail.smtp_user) if c0 else ""
            if out_addr:
                raw_list.append(
                    {
                        "id": "target:primary",
                        "label": "默认提醒邮箱",
                        "email": out_addr,
                        "smtp_host": c0.mail.smtp_host if c0 else "",
                        "smtp_port": (c0.mail.smtp_port or 465) if c0 else 465,
                        "frequency": "urgent",
                        "include_actions": True,
                        "enabled": enabled,
                        "builtin": True,
                    }
                )
        ctx.store.put("email_targets", raw_list)
        req.send_json(200, {"ok": True, "id": tid, "enabled": enabled})

    @router.post("/api/channels/email/targets/delete")
    def post_target_delete(req: Request) -> None:
        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        tid = str(body.get("id") or "").strip()
        prev_list = list(ctx.store.get("email_targets") or [])
        removed_emails: set[str] = set()
        raw_list = []
        for x in prev_list:
            if isinstance(x, dict) and str(x.get("id")) == tid:
                em = str(x.get("email") or "").strip().lower()
                if em:
                    removed_emails.add(em)
            else:
                raw_list.append(x)
        if tid == "target:primary":
            c0 = ctx.load_effective_config()
            out_addr = (c0.mail.email_to or c0.mail.smtp_user) if c0 else ""
            if out_addr:
                removed_emails.add(out_addr.strip().lower())
        ctx.store.put("email_targets", raw_list)
        if removed_emails:
            cur_del = {str(x).lower() for x in (ctx.store.get("email_deleted_target_primaries") or []) if isinstance(x, str)}
            cur_del.update(removed_emails)
            ctx.store.put("email_deleted_target_primaries", sorted(cur_del))
        req.send_json(200, {"ok": True})

    @router.post("/api/channels/email/save")
    def post_email_save(req: Request) -> None:
        if ctx.home is None:
            req.send_json(400, {"ok": False, "error": "home not configured"})
            return
        from tomcat.config import load_config

        body = req.read_json()
        preset_key = str(body.get("mail_preset") or "icloud")
        email_addr = str(body.get("email") or "").strip()
        password = str(body.get("password") or "").strip()
        if not email_addr:
            req.send_json(400, {"ok": False, "error": "请填写邮箱地址"})
            return
        cur_cfg = load_config(home=ctx.home)
        payload = {
            "mail_preset": preset_key,
            "email": email_addr,
            "mail_password": password,
            "smtp_host": body.get("smtp_host") or "",
            "smtp_port": body.get("smtp_port") or 0,
            "imap_host": body.get("imap_host") or "",
            "enable_imap": True,
            "harness_provider": cur_cfg.harness.provider or "auto",
            "user_name": cur_cfg.persona.user_name,
            "bot_name": cur_cfg.persona.bot_name,
        }
        apply_web_setup(ctx.home, payload)
        if ctx.switchboard is not None:
            ctx.switchboard.set_enabled("email", True)
        cur_in = ctx.store.get("input_switches")
        in_map = dict(cur_in) if isinstance(cur_in, dict) else {}
        in_map["email"] = True
        ctx.store.put("input_switches", in_map)
        req.send_json(200, {"ok": True, "email": email_addr})

    @router.post("/api/channels/email/test")
    def post_email_test(req: Request) -> None:
        from tomcat.config import Config, MailConfig, PathsConfig
        from tomcat.doctor import _probe_imap, _probe_smtp

        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        base_cfg = ctx.load_effective_config()
        preset_key = str(body.get("mail_preset") or "")
        mp = MAIL_PRESETS.get(preset_key, {}) if preset_key else {}
        email_addr = str(body.get("email") or (base_cfg.mail.email_to if base_cfg else "")).strip()
        smtp_host = str(body.get("smtp_host") or mp.get("smtp_host") or (base_cfg.mail.smtp_host if base_cfg else "")).strip()
        smtp_port = int(body.get("smtp_port") or mp.get("smtp_port") or (base_cfg.mail.smtp_port if base_cfg else 465))
        smtp_ssl = bool(mp["smtp_ssl"]) if "smtp_ssl" in mp else (smtp_port == 465)
        imap_host = str(body.get("imap_host") or mp.get("imap_host") or (base_cfg.mail.imap_host if base_cfg else "")).strip()
        imap_port = int(body.get("imap_port") or mp.get("imap_port") or 993)
        raw_pw = str(body.get("password") or "").strip()

        tmp_env = f"ONLYWHEN_TMP_MAIL_TEST_PW_{secrets.token_hex(8)}"
        if raw_pw:
            os.environ[tmp_env] = raw_pw
        try:
            test_mail = MailConfig(
                email_to=email_addr,
                bot_from=email_addr,
                smtp_host=smtp_host,
                smtp_port=smtp_port,
                smtp_ssl=smtp_ssl,
                smtp_user=email_addr,
                smtp_password_env=tmp_env if raw_pw else (base_cfg.mail.smtp_password_env if base_cfg else "TOMCAT_SMTP_PASSWORD"),
                imap_host=imap_host,
                imap_port=imap_port,
                imap_user=email_addr,
                imap_password_env=tmp_env if raw_pw else (base_cfg.mail.imap_password_env if base_cfg else "TOMCAT_IMAP_PASSWORD"),
            )
            test_cfg = Config(paths=PathsConfig.from_home(ctx.home or Path.cwd()), mail=test_mail)
            smtp_res = _probe_smtp(test_cfg)
            imap_res = _probe_imap(test_cfg)
        finally:
            os.environ.pop(tmp_env, None)
        ok = bool(smtp_res.get("ok") or imap_res.get("ok"))
        payload_out: dict[str, Any] = {"ok": ok, "smtp": smtp_res, "imap": imap_res}
        if not ok:
            payload_out["error"] = _humanize_mail_error(smtp_res, imap_res)
        req.send_json(200, payload_out)
