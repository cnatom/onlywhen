"""Email channel routes: preview, multi-inbox CRUD, reminder target CRUD, and live probe."""

from __future__ import annotations

import html
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from tomcat.mail.accounts import delete_inbox_secret, save_verified_inbox, set_inbox_secret
from tomcat.mail.autoconfig import InboxSetupError, verify_inbox_setup
from tomcat.presets import MAIL_PRESETS, apply_web_setup
from tomcat.server.context import ServerContext
from tomcat.server.http import Request, Router

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _is_valid_email(addr: str) -> bool:
    return bool(_EMAIL_RE.match(addr.strip()))


def _humanize_mail_error(smtp_res: dict[str, Any], imap_res: dict[str, Any]) -> str:
    combined = f"{smtp_res.get('detail') or ''} {imap_res.get('detail') or ''}".lower()
    if any(
        k in combined
        for k in ("authentication failed", "authenticationfailed", "535", "invalid credentials", "login failed", "auth")
    ):
        return "邮箱授权码不正确，请检查应用专用密码"
    if any(
        k in combined
        for k in ("timed out", "timeout", "gaierror", "nodename", "name or service", "connection refused", "unreachable")
    ):
        return "无法连接邮箱服务器，请检查网络或服务器地址"
    if any(k in combined for k in ("ssl", "certificate", "tls")):
        return "安全连接失败，请检查邮箱服务器端口与加密设置"
    return "邮箱连接验证失败，请检查邮箱地址与授权码"


def register(router: Router, ctx: ServerContext) -> None:
    inbox_write_lock = threading.Lock()

    def _proxy_email_mutation(req: Request, body: dict[str, Any]) -> bool:
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=18.0, offline_msg="远程设备无响应，请确认对方在线"
        )
        if proxied is None:
            return False
        req.send_json(*proxied)
        return True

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

    @router.post("/api/channels/email/inboxes/add")
    def post_inbox_add(req: Request) -> None:
        body = req.read_json()
        if _proxy_email_mutation(req, body):
            return
        addr = str(body.get("email") or "").strip()
        if not _is_valid_email(addr) or len(addr) > 254 or any(c in addr for c in "\r\n\0"):
            req.send_json(200, {"ok": False, "code": "invalid_email", "error": "邮箱地址格式不正确"})
            return
        try:
            settings, initial_uid = verify_inbox_setup({**body, "email": addr}, home=ctx.home)
        except InboxSetupError as exc:
            req.send_json(200, {"ok": False, "code": exc.code, "error": str(exc)})
            return
        with inbox_write_lock:
            entry = save_verified_inbox(ctx.store, addr, settings.fields(), body["password"], initial_uid)
        req.send_json(200, {"ok": True, "inbox": entry})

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
        with inbox_write_lock:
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
            if body.get("password"):
                set_inbox_secret(ctx.store, iid, str(body.get("password")))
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
        with inbox_write_lock:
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
        with inbox_write_lock:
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
            delete_inbox_secret(ctx.store, iid)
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
        cur_del_t = [
            x for x in (ctx.store.get("email_deleted_target_primaries") or []) if str(x).lower() != addr.lower()
        ]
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
            cur_del = {
                str(x).lower() for x in (ctx.store.get("email_deleted_target_primaries") or []) if isinstance(x, str)
            }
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
        smtp_host = str(
            body.get("smtp_host") or mp.get("smtp_host") or (base_cfg.mail.smtp_host if base_cfg else "")
        ).strip()
        smtp_port = int(
            body.get("smtp_port") or mp.get("smtp_port") or (base_cfg.mail.smtp_port if base_cfg else 465)
        )
        smtp_ssl = bool(mp["smtp_ssl"]) if "smtp_ssl" in mp else (smtp_port == 465)
        imap_host = str(
            body.get("imap_host") or mp.get("imap_host") or (base_cfg.mail.imap_host if base_cfg else "")
        ).strip()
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
                smtp_password_env=tmp_env
                if raw_pw
                else (base_cfg.mail.smtp_password_env if base_cfg else "TOMCAT_SMTP_PASSWORD"),
                imap_host=imap_host,
                imap_port=imap_port,
                imap_user=email_addr,
                imap_password_env=tmp_env
                if raw_pw
                else (base_cfg.mail.imap_password_env if base_cfg else "TOMCAT_IMAP_PASSWORD"),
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
