"""Local Headless HTTP API & SSE server for OnlyWhen Desktop (Tauri) and signed email buttons."""

from __future__ import annotations

import datetime as dt
import html
import json
import logging
import os
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from tomcat.core.store import Store
from tomcat.doctor import run_doctor, send_welcome_email
from tomcat.mail.actions import ActionTokenService
from tomcat.presets import MAIL_PRESETS, MODEL_PRESETS, apply_web_setup
from tomcat.scheduling.reminders import ReminderService
from tomcat.scheduling.timers import TimerService
from tomcat.service import install_services

_PROXY_HEADERS = ("x-forwarded-for", "cf-connecting-ip", "x-real-ip", "forwarded")
log = logging.getLogger("tomcat")


def render_page(title: str, detail: str, *, ok: bool = True) -> bytes:
    accent = "#0a66c2" if ok else "#b91c1c"
    body = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title></head>"
        '<body style="margin:0;padding:24px;background:#f5f6f8;'
        "font-family:-apple-system,'PingFang SC',sans-serif;\">"
        '<div style="max-width:480px;margin:32px auto;background:#fff;border:1px solid #e5e7eb;'
        f'border-radius:14px;padding:24px;border-top:4px solid {accent};">'
        f'<h2 style="margin:0 0 12px;font-size:19px;color:#111827;">{html.escape(title)}</h2>'
        f'<p style="margin:0;font-size:15px;line-height:1.6;color:#374151;">{html.escape(detail)}</p>'
        "</div></body></html>"
    )
    return body.encode("utf-8")


def execute_action(
    store: Store,
    action: str,
    payload: dict[str, Any],
    *,
    reminders: ReminderService | None = None,
) -> tuple[bool, str, str | None]:
    """Execute a validated action.  Returns ``(ok, message, redirect_url)``."""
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
        reminders.cancel(uid=uid, date=date)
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


def _is_direct_localhost(handler: BaseHTTPRequestHandler) -> bool:
    """Allow /ui and /api ONLY from direct loopback, never via public reverse tunnels."""
    if handler.client_address[0] not in ("127.0.0.1", "::1"):
        return False
    lower_headers = {k.lower() for k in handler.headers.keys()}
    return not any(h in lower_headers for h in _PROXY_HEADERS)


def make_handler(
    store: Store,
    tokens: ActionTokenService,
    *,
    reminders: ReminderService | None = None,
    timers: TimerService | None = None,
    memory_path: Path | None = None,
    state_dir: Path | None = None,
    home: Path | None = None,
    tz: dt.timezone = dt.timezone(dt.timedelta(hours=8)),
    demo_inbox: list[dict[str, Any]] | None = None,
    switchboard: Any | None = None,
    plugins: Any | None = None,
    config: Any | None = None,
    logger: logging.Logger | None = None,
) -> type[BaseHTTPRequestHandler]:
    from tomcat.companion import CompanionEngine
    from tomcat.harness.realtime import StaleRequestTracker

    timer_svc = timers or TimerService(store, tz)
    companion_engine = CompanionEngine()
    stale_tracker = StaleRequestTracker()

    def _relay_control(cmd: str, payload: dict[str, Any]) -> bool:
        import threading as _th

        from tomcat.relay import RelayClient, get_pairing

        pairing = get_pairing(store)
        if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
            def _send_async() -> None:
                try:
                    RelayClient(pairing).send_via_relay("events", {"_control": cmd, **payload})
                except Exception:
                    pass

            _th.Thread(target=_send_async, daemon=True).start()
            return True
        return False

    def _get_dismissed() -> list[str]:
        raw = store.get("dismissed_decisions")
        return [str(x) for x in raw] if isinstance(raw, list) else []

    def _record_resolved_note(note: str) -> None:
        clean = " ".join(str(note or "").split()).strip()[:180]
        if not clean:
            return
        raw = store.get("resolved_signal_notes")
        notes = [str(x) for x in raw if str(x).strip()] if isinstance(raw, list) else []
        if clean not in notes:
            notes.append(clean)
            store.put("resolved_signal_notes", notes[-40:])

    def _decision_summary_by_id(decision_id: str) -> str:
        try:
            for d in store.recent_decisions(limit=120):
                if str(d.get("decision_id") or "") == decision_id:
                    return str(d.get("reason") or d.get("event_id") or "").strip()
        except Exception:
            pass
        return ""

    def _loop_summary_by_id(loop_id: str) -> str:
        try:
            for lp in store.list_open_loops(limit=120) + store.list_closed_loops(limit=60):
                if str(lp.get("id") or "") == loop_id:
                    return str(lp.get("what") or "").strip()
        except Exception:
            pass
        return ""

    def _mark_dismissed(decision_id: str) -> None:
        if not decision_id:
            return
        items = _get_dismissed()
        if decision_id not in items:
            items.append(decision_id)
            store.put("dismissed_decisions", items[-500:])
        summ = _decision_summary_by_id(decision_id)
        if summ:
            _record_resolved_note(f"已忽略/已读信号：{summ}")

    def _unmark_dismissed(decision_id: str) -> None:
        if not decision_id:
            return
        items = [x for x in _get_dismissed() if x != decision_id]
        store.put("dismissed_decisions", items)

    def _get_purged() -> list[str]:
        raw = store.get("purged_decisions")
        return [str(x) for x in raw] if isinstance(raw, list) else []

    def _mark_purged(decision_id: str) -> None:
        if not decision_id:
            return
        summ = _decision_summary_by_id(decision_id)
        if summ:
            _record_resolved_note(f"已删除信号：{summ}")
        items = _get_purged()
        if decision_id not in items:
            items.append(decision_id)
            store.put("purged_decisions", items[-500:])

    def _plugins_dir() -> Path | None:
        return (home / "plugins") if home is not None else None

    def _all_plugins() -> list[Any]:
        from tomcat.plugins.sdk import discover_user_plugins

        items: list[Any] = list(plugins or ())
        seen = {getattr(p, "name", "") for p in items}
        for up in discover_user_plugins(_plugins_dir()):
            name = getattr(up, "name", "")
            if name and name not in seen:
                items.append(up)
                seen.add(name)
        return items

    def _installed_plugin_ids() -> set[str]:
        from tomcat.plugins import get_installed_plugin_ids
        from tomcat.relay import get_pairing

        pairing = get_pairing(store)
        if pairing and pairing.get("role") == "companion":
            snap = store.get("remote_overview")
            if isinstance(snap, dict):
                rem_inst = snap.get("installed_plugins")
                if isinstance(rem_inst, list):
                    return {str(x).strip() for x in rem_inst if str(x).strip()}
                # Backward-compat for remote brains that already have active plugin accounts
                inferred = set(get_installed_plugin_ids(store))
                rem_ch = snap.get("channels")
                if isinstance(rem_ch, dict):
                    for pname, pval in rem_ch.items():
                        if pname in ("email", "html_digest"):
                            continue
                        if isinstance(pval, dict) and (pval.get("accounts") or pval.get("configured")):
                            inferred.add(str(pname))
                return inferred

        raw_inst = store.get("installed_plugins")
        if raw_inst is None:
            # Auto-preserve for upgrading veteran users who already had connected accounts
            inferred_local: set[str] = set()
            wx_accts = store.get("wechat_accounts")
            if isinstance(wx_accts, dict) and len(wx_accts) > 0:
                inferred_local.add("wechat")
            return inferred_local
        return get_installed_plugin_ids(store)

    def _is_plugin_installed(plugin_id: str) -> bool:
        from tomcat.plugins import OPTIONAL_CHANNEL_PLUGINS, PRIVATE_SCHEDULER_PLUGINS

        if plugin_id in OPTIONAL_CHANNEL_PLUGINS or plugin_id in PRIVATE_SCHEDULER_PLUGINS:
            return plugin_id in _installed_plugin_ids()
        return True

    def _find_plugin(plugin_id: str, *, require_installed: bool = True) -> Any | None:
        if require_installed and not _is_plugin_installed(plugin_id):
            return None
        for p in _all_plugins():
            if getattr(p, "name", "") == plugin_id:
                return p
        return None

    def _source_label(src: str) -> str:
        labels = {"wechat": "微信", "email": "邮箱", "mail": "邮箱", "telegram": "Telegram", "slack": "Slack"}
        return labels.get((src or "").lower(), src or "来源")

    def _media_dir() -> Path:
        base = state_dir or (home / ".state" if home else Path.cwd() / ".state")
        d = base / "media"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def _save_media_data_uri(data_uri: str) -> str:
        import base64 as _b64
        import hashlib as _hl

        raw = (data_uri or "").strip()
        if not raw.startswith("data:image/") or ";base64," not in raw:
            return raw
        head, b64_part = raw.split(";base64,", 1)
        ext = head.split("/", 1)[1].split(";", 1)[0].lower()
        if ext not in ("png", "jpeg", "jpg", "webp", "gif"):
            ext = "png"
        if ext == "jpeg":
            ext = "jpg"
        blob = _b64.b64decode(b64_part)
        fname = f"img_{_hl.sha1(blob).hexdigest()[:16]}.{ext}"
        (_media_dir() / fname).write_bytes(blob)
        return f"/api/media/{fname}"

    def _build_harnesses_payload(cfg_obj: Any, *, refresh_models: bool = False) -> dict[str, Any]:
        from tomcat.harness.catalog import CLI_ENGINE_META, discover_cli_models, infer_model_vision
        from tomcat.harness.registry import summarize_harnesses

        active_ov = store.get("harness_override")
        ov_str = str(active_ov) if isinstance(active_ov, str) and active_ov else None
        if ov_str == "direct-api" or (ov_str and ov_str.startswith("custom:")):
            ov_str = None
        raw_models = store.get("harness_models")
        model_map = dict(raw_models) if isinstance(raw_models, dict) else {}
        raw_reason = store.get("harness_reasoning")
        reason_map = dict(raw_reason) if isinstance(raw_reason, dict) else {}
        raw_vis_sidebar = store.get("harness_sidebar_visibility")
        sidebar_map = dict(raw_vis_sidebar) if isinstance(raw_vis_sidebar, dict) else {}

        sandbox_seed = store.get("sandbox_harnesses") if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1" else None
        base_sum = summarize_harnesses(cfg_obj, active_override=ov_str)

        enriched: list[dict[str, Any]] = []
        for h in base_sum.get("harnesses") or []:
            name = str(h.get("name") or "")
            if name not in CLI_ENGINE_META:
                continue
            meta = CLI_ENGINE_META[name]
            sb_item = sandbox_seed.get(name) if isinstance(sandbox_seed, dict) and isinstance(sandbox_seed.get(name), dict) else None
            installed = bool(sb_item.get("installed")) if sb_item is not None else bool(h.get("installed"))
            if sb_item is not None:
                disc = {
                    "models": list(sb_item.get("models") or []),
                    "default_model": str(sb_item.get("default_model") or ""),
                    "default_reasoning": str(sb_item.get("default_reasoning") or ""),
                }
            else:
                disc = discover_cli_models(name, force=refresh_models) if installed else {"models": [], "default_model": "", "default_reasoning": ""}
            real_models = list(disc.get("models") or [])
            cur_model = str(model_map.get(name) or disc.get("default_model") or "")
            if not cur_model and real_models:
                cur_model = str(real_models[0].get("id") or "")
            if cur_model and not any(str(m.get("id")) == cur_model for m in real_models):
                real_models.insert(0, {"id": cur_model, "vision": infer_model_vision(cur_model)})

            matched = next((m for m in real_models if str(m.get("id")) == cur_model), None)
            supports_vis = bool(matched.get("vision")) if isinstance(matched, dict) and "vision" in matched else infer_model_vision(cur_model)
            cur_reasoning = str(reason_map.get(name) or disc.get("default_reasoning") or ("low" if meta.get("supports_reasoning") else ""))
            from tomcat.harness.catalog import (
                check_engine_update,
                discover_engine_account,
                get_engine_device_auth_status,
                get_engine_upgrade_status,
            )

            visible_sidebar = bool(sidebar_map[name]) if name in sidebar_map else installed
            health_err = str(disc.get("health_error") or "")
            is_auth = bool(sb_item.get("authenticated", True)) if sb_item is not None else bool(h.get("authenticated"))
            cur_ver_raw = str(sb_item.get("version") or "") if sb_item is not None else str(h.get("version") or "")
            lat_ver_ov = str(sb_item.get("latest_version") or "") if sb_item is not None else ""
            upd_info = (
                check_engine_update(name, cur_ver_raw, latest_override=lat_ver_ov, force=refresh_models)
                if installed
                else {"current_version": "", "latest_version": "", "update_available": False}
            )
            upg_job = get_engine_upgrade_status(name)
            auth_sess = get_engine_device_auth_status(name)
            acct_info = (
                {
                    "account_label": str(sb_item.get("account_label") or ""),
                    "account_plan": str(sb_item.get("account_plan") or ""),
                }
                if sb_item is not None
                else (discover_engine_account(name) if installed else {"account_label": "", "account_plan": ""})
            )
            if not installed:
                eng_state = "not_installed"
            elif health_err:
                eng_state = "broken"
            elif not is_auth and not real_models:
                eng_state = "needs_auth"
            else:
                eng_state = "ready"

            enriched.append(
                {
                    **h,
                    "installed": installed,
                    "authenticated": is_auth,
                    "version": cur_ver_raw or h.get("version") or "",
                    "current_version": upd_info["current_version"],
                    "latest_version": upd_info["latest_version"],
                    "update_available": upd_info["update_available"],
                    "upgrade_status": upg_job.get("status", "idle"),
                    "upgrade_message": upg_job.get("message", ""),
                    "account_label": acct_info["account_label"],
                    "account_plan": acct_info["account_plan"],
                    "auth_session": auth_sess if auth_sess.get("status") not in (None, "idle") else None,
                    "state": eng_state,
                    "health_error": health_err,
                    "label": meta.get("label") or h.get("label") or name,
                    "kind": "cli",
                    "tagline": meta.get("tagline", ""),
                    "model": cur_model,
                    "supports_vision": supports_vis,
                    "models": real_models,
                    "reasoning": cur_reasoning,
                    "supports_reasoning": bool(meta.get("supports_reasoning")),
                    "reasoning_levels": list(meta.get("reasoning_levels") or []),
                    "install_hint": meta.get("install_hint", ""),
                    "can_install": bool(meta.get("install_cmd")),
                    "can_upgrade": bool(meta.get("install_cmd")),
                    "supports_device_auth": name == "codex",
                    "supports_api_config": name == "opencode",
                    "visible_in_sidebar": visible_sidebar,
                }
            )

        active_name = ov_str or str(base_sum.get("active") or "")
        if active_name not in CLI_ENGINE_META:
            ready = next((x for x in enriched if x["installed"] and x["authenticated"]), None)
            any_inst = next((x for x in enriched if x["installed"]), None)
            active_name = (ready or any_inst or (enriched[0] if enriched else {})).get("name", "hermes")

        active_entry = next((x for x in enriched if x["name"] == active_name), None)
        return {
            "active": active_name,
            "active_label": (active_entry or {}).get("label") or active_name,
            "active_model": (active_entry or {}).get("model") or "",
            "active_vision": bool((active_entry or {}).get("supports_vision", False)),
            "dream_active": base_sum.get("dream_active"),
            "configured_provider": base_sum.get("configured_provider"),
            "harnesses": enriched,
        }

    def _resolve_fast_runner(cfg_obj: Any) -> tuple[Any, str | None, bool, str]:
        """Return ``(runner, model_override, supports_vision, engine_label)`` for the active CLI."""
        from tomcat.harness.registry import resolve_harness

        payload = _build_harnesses_payload(cfg_obj)
        active = str(payload.get("active") or "hermes")
        entry = next((x for x in payload["harnesses"] if x["name"] == active), None)
        runner = resolve_harness(cfg_obj, role="judge", override_provider=active)
        m_ov = str((entry or {}).get("model") or "").strip() or None
        reasoning = str((entry or {}).get("reasoning") or "").strip()
        if reasoning and hasattr(runner, "extra_args"):
            if active == "codex" and "-c" not in runner.extra_args:
                runner.extra_args.extend(["-c", f'model_reasoning_effort="{reasoning}"'])
            elif active == "hermes" and "--reasoning" not in runner.extra_args:
                runner.extra_args.extend(["--reasoning", reasoning])
        return runner, m_ov, bool((entry or {}).get("supports_vision", False)), str((entry or {}).get("label") or active)

    def _append_secretary_memo(memo: str) -> None:
        """Persist a short user-confirmed status/cancellation note into SECRETARY.md."""
        import datetime as _dt

        clean = " ".join(str(memo or "").split()).strip()[:200]
        if not clean:
            return
        _record_resolved_note(f"宠物对话确认：{clean}")
        if not memory_path:
            return
        try:
            memory_path.parent.mkdir(parents=True, exist_ok=True)
            existing = memory_path.read_text(encoding="utf-8", errors="replace") if memory_path.is_file() else ""
            if clean in existing:
                return
            header = "## 实时状态更新（宠物对话同步）"
            today = _dt.date.today().isoformat()
            bullet = f"- {clean}（{today}）"
            if header in existing:
                idx = existing.index(header) + len(header)
                updated = existing[:idx] + "\n" + bullet + existing[idx:]
            else:
                sep = "\n\n" if existing.strip() else ""
                updated = f"{existing.rstrip()}{sep}{header}\n{bullet}\n"
            memory_path.write_text(updated, encoding="utf-8")
        except Exception as exc:
            log.warning("append_secretary_memo_failed err=%s", exc)

    def _build_pet_live_context(*, include_pet_chat: bool = True) -> str:
        """Build unified ground-truth context shared by Pet Chat and Companion whispers.

        Keeps Signal Stream (open/closed/dismissed loops & decisions), SECRETARY.md,
        and recent Pet Chat instructions strictly in sync so cancelled items are
        never re-mentioned.
        """
        sections: list[str] = []
        mem = ""
        if memory_path and memory_path.is_file():
            mem = memory_path.read_text(encoding="utf-8", errors="replace")[:2200]
        sections.append(f"【长期记忆】\n{mem or '（暂无）'}")

        try:
            open_loops = store.list_open_loops(limit=20)
        except Exception:
            open_loops = []
        if open_loops:
            ol_lines = [f"- [{lp['id']}] {lp['what']}" for lp in open_loops]
            sections.append("【当前待处理事项（仅这些仍未完成）】\n" + "\n".join(ol_lines))
        else:
            sections.append("【当前待处理事项】\n（无）")

        resolved_lines: list[str] = []
        seen_res: set[str] = set()
        try:
            for cl in store.list_closed_loops(limit=15):
                w = str(cl.get("what") or "").strip()
                if w and w not in seen_res:
                    seen_res.add(w)
                    resolved_lines.append(f"- 已完成/取消待办：{w}")
        except Exception:
            pass
        try:
            dismissed_ids = set(_get_dismissed()) | set(_get_purged())
            if dismissed_ids:
                for d in store.recent_decisions(limit=80):
                    if str(d.get("decision_id") or "") in dismissed_ids:
                        r = str(d.get("reason") or "").strip()
                        if r and r not in seen_res:
                            seen_res.add(r)
                            resolved_lines.append(f"- 已处理/忽略信号：{r}")
        except Exception:
            pass
        raw_notes = store.get("resolved_signal_notes")
        if isinstance(raw_notes, list):
            for n in reversed(raw_notes[-20:]):
                ns = str(n).strip()
                if ns and ns not in seen_res:
                    seen_res.add(ns)
                    resolved_lines.append(f"- {ns}")
        if resolved_lines:
            sections.append(
                "【用户已取消 / 已完成 / 已忽略的事项（严禁再次提醒或假设仍在进行！）】\n"
                + "\n".join(resolved_lines[:24])
            )

        if include_pet_chat:
            hist_lines: list[str] = []
            for m in store.list_pet_messages(limit=12):
                who = "用户" if m["role"] == "user" else "宠物"
                q = m.get("quote")
                if isinstance(q, dict) and q.get("snippet"):
                    q_src = " · ".join(
                        x for x in (q.get("source_label") or q.get("source"), q.get("context"), q.get("sender")) if x
                    )
                    hist_lines.append(f"[引用 {q_src}: {q['snippet'][:140]}]")
                hist_lines.append(f"{who}：{m['text']}")
            if hist_lines:
                sections.append("【最近宠物对话（用户在此处的最新表态优先级高于旧记忆）】\n" + "\n".join(hist_lines))

        return "\n\n".join(sections)

    def _apply_pet_sync_actions(raw_reply: str) -> str:
        """Strip hidden [MEMO: ...] / [CLOSE_LOOP: ...] sync directives and apply them."""
        import re as _re

        visible_lines: list[str] = []
        for line in (raw_reply or "").splitlines():
            s = line.strip()
            m_memo = _re.match(r"^\[MEMO:\s*(.+?)\]$", s, flags=_re.IGNORECASE)
            if m_memo:
                _append_secretary_memo(m_memo.group(1))
                continue
            m_close = _re.match(r"^\[CLOSE_LOOP:\s*([^\]]+)\]$", s, flags=_re.IGNORECASE)
            if m_close:
                lid = m_close.group(1).strip()
                if lid:
                    summ = _loop_summary_by_id(lid)
                    if store.close_loop(lid, "pet_chat") and summ:
                        _record_resolved_note(f"宠物对话关闭待办：{summ}")
                continue
            visible_lines.append(line)
        return "\n".join(visible_lines).strip()

    def _load_saved_hosts() -> list[dict[str, Any]]:
        from tomcat.relay import get_pairing

        raw = store.get("saved_hosts")
        hosts = [dict(x) for x in raw if isinstance(x, dict) and x.get("id")] if isinstance(raw, list) else []
        pairing = get_pairing(store)
        if pairing and pairing.get("role") == "companion" and pairing.get("room_id"):
            rid = str(pairing["room_id"])
            if not any(str(h.get("room_id") or "") == rid for h in hosts):
                hosts.append(
                    {
                        "id": f"host:{rid[:8]}",
                        "name": "远程设备",
                        "kind": "relay",
                        "room_id": rid,
                        "secret": str(pairing.get("secret") or ""),
                        "relay_url": str(pairing.get("relay_url") or ""),
                        "direct_url": str(pairing.get("direct_url") or ""),
                        "token": "",
                    }
                )
                store.put("saved_hosts", hosts)
        return hosts

    def _build_hosts_payload() -> dict[str, Any]:
        from tomcat.relay import get_pairing

        saved = _load_saved_hosts()
        sel = str(store.get("selected_host_id") or "").strip()
        pairing = get_pairing(store)
        if not sel:
            if pairing and pairing.get("role") == "companion" and pairing.get("room_id"):
                match = next((h for h in saved if str(h.get("room_id") or "") == str(pairing["room_id"])), None)
                sel = str(match["id"]) if match else "local"
            else:
                sel = "local"
        if sel != "local" and not any(h["id"] == sel for h in saved):
            sel = "local"

        local_name = "本机"
        host_nm = str(getattr(config.persona, "host_name", "") or "").strip() if config is not None else ""
        if host_nm and host_nm not in ("本机", "localhost", "127.0.0.1"):
            local_name = f"本机（{host_nm}）"
        all_hosts: list[dict[str, Any]] = [
            {"id": "local", "name": local_name, "kind": "local", "online": True}
        ]
        for h in saved:
            all_hosts.append(
                {
                    "id": h["id"],
                    "name": str(h.get("name") or h["id"]),
                    "kind": str(h.get("kind") or ("relay" if h.get("relay_url") else "direct")),
                    "room_id": str(h.get("room_id") or ""),
                    "relay_url": str(h.get("relay_url") or ""),
                    "direct_url": str(h.get("direct_url") or ""),
                    "has_token": bool(h.get("token")),
                    "online": True,
                }
            )
        active_obj = next((h for h in all_hosts if h["id"] == sel), all_hosts[0])
        return {
            "active_host_id": sel,
            "active_host_name": active_obj["name"],
            "hosts": all_hosts,
        }

    def _merged_pet_messages(limit: int = 120) -> list[dict[str, Any]]:
        from tomcat.relay import get_pairing

        by_id: dict[str, dict[str, Any]] = {}
        for m in store.list_pet_messages(limit=limit):
            by_id[str(m["id"])] = m
        pairing = get_pairing(store)
        if pairing and pairing.get("role") == "companion":
            snap = store.get("remote_overview")
            if isinstance(snap, dict):
                for m in snap.get("pet_messages") or []:
                    if isinstance(m, dict) and m.get("id"):
                        by_id.setdefault(str(m["id"]), m)
        merged = sorted(by_id.values(), key=lambda x: float(x.get("ts") or 0.0))
        return merged[-limit:]

    def _plugin_api_ctx(plugin_id: str) -> dict[str, Any]:
        from tomcat.config import load_config
        from tomcat.relay import get_pairing

        cfg_obj = load_config(home=home) if home else config
        mcfg = cfg_obj.mail if cfg_obj is not None else None
        host_str = mcfg.action_host if mcfg else "127.0.0.1"
        port_num = mcfg.action_port if mcfg else 18790
        ingest_url = f"http://{host_str}:{port_num}/api/events/ingest"
        pairing = get_pairing(store)
        remote_snap = store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
        remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None
        accounts = None
        if isinstance(remote_ch, dict) and isinstance(remote_ch.get(plugin_id), dict):
            accounts = remote_ch[plugin_id].get("accounts")
        focus_st = (
            remote_snap.get("focus")
            if isinstance(remote_snap, dict) and isinstance(remote_snap.get("focus"), dict)
            else companion_engine.get_status()
        )
        in_ov = store.get("input_switches")
        in_map = in_ov if isinstance(in_ov, dict) else {}
        ch_ov = remote_ch.get(plugin_id) if isinstance(remote_ch, dict) else None
        default_in = bool(ch_ov.get("configured")) if isinstance(ch_ov, dict) else True
        input_enabled = bool(in_map[plugin_id]) if plugin_id in in_map else default_in
        outs_list = switchboard.list_outputs() if switchboard is not None else []
        return {
            "store": store,
            "config": cfg_obj,
            "plugin_cfg": (cfg_obj.plugins.get(plugin_id, {}) if cfg_obj is not None else {}),
            "ingest_url": ingest_url,
            "accounts": accounts,
            "home": home,
            "relay_control": _relay_control,
            "focus": focus_st,
            "pet_mode": str(store.get("pet_mode") or "silent"),
            "input_enabled": input_enabled,
            "outputs": outs_list,
            "remote_channels": remote_ch if isinstance(remote_ch, dict) else None,
        }

    def _build_local_channels() -> dict[str, Any]:
        from tomcat.config import load_config

        cfg_obj = load_config(home=home) if home else config
        mcfg = cfg_obj.mail if cfg_obj is not None else None
        host_str = mcfg.action_host if mcfg else "127.0.0.1"
        port_num = mcfg.action_port if mcfg else 18790
        ingest_url = f"http://{host_str}:{port_num}/api/events/ingest"
        host_label = cfg_obj.persona.host_name if cfg_obj is not None else ""

        inboxes: list[dict[str, Any]] = []
        raw_inboxes = store.get("email_inboxes")
        stored_inboxes = [dict(x) for x in raw_inboxes if isinstance(x, dict)] if isinstance(raw_inboxes, list) else []
        if mcfg and mcfg.imap_host and mcfg.imap_user:
            if not any(str(x.get("email") or "").lower() == mcfg.imap_user.lower() for x in stored_inboxes):
                inboxes.append(
                    {
                        "id": "inbox:primary",
                        "label": "主收件箱",
                        "email": mcfg.imap_user,
                        "imap_host": mcfg.imap_host,
                        "imap_port": mcfg.imap_port or 993,
                        "enabled": True,
                        "device": host_label,
                        "builtin": True,
                    }
                )
        inboxes.extend(stored_inboxes)

        targets: list[dict[str, Any]] = []
        raw_targets = store.get("email_targets")
        stored_targets = [dict(x) for x in raw_targets if isinstance(x, dict)] if isinstance(raw_targets, list) else []
        if mcfg and mcfg.smtp_host and (mcfg.email_to or mcfg.smtp_user):
            out_addr = mcfg.email_to or mcfg.smtp_user
            if not any(str(x.get("email") or "").lower() == out_addr.lower() for x in stored_targets):
                targets.append(
                    {
                        "id": "target:primary",
                        "label": "默认提醒邮箱",
                        "email": out_addr,
                        "smtp_host": mcfg.smtp_host,
                        "smtp_port": mcfg.smtp_port or 465,
                        "frequency": "urgent",
                        "include_actions": True,
                        "enabled": True,
                        "builtin": True,
                    }
                )
        targets.extend(stored_targets)

        email_accounts: list[dict[str, Any]] = [
            {"id": x["id"], "label": x["email"], "role": "收件箱", "status": "online" if x.get("enabled", True) else "off"}
            for x in inboxes
        ] + [
            {"id": x["id"], "label": x["email"], "role": "提醒邮箱", "status": "online" if x.get("enabled", True) else "off"}
            for x in targets
        ]

        html_cfg = store.get("html_digest_config")
        html_max = int(html_cfg.get("max_items") or 200) if isinstance(html_cfg, dict) else 200
        result: dict[str, Any] = {
            "email": {
                "config_mode": "form",
                "configured": bool(inboxes or targets),
                "address": mcfg.email_to if mcfg else "",
                "imap_user": mcfg.imap_user if mcfg else "",
                "smtp_host": mcfg.smtp_host if mcfg else "",
                "smtp_port": mcfg.smtp_port if mcfg else 465,
                "imap_host": mcfg.imap_host if mcfg else "",
                "accounts": email_accounts,
                "inboxes": inboxes,
                "targets": targets,
            },
            "html_digest": {
                "max_items": html_max,
                "preview_url": "/api/outputs/html/preview",
            },
        }
        for p in _all_plugins():
            pname = getattr(p, "name", "")
            if not pname or not _is_plugin_installed(pname):
                continue
            summary_fn = getattr(p, "get_channel_summary", None)
            if callable(summary_fn):
                p_cfg = cfg_obj.plugins.get(pname, {}) if cfg_obj is not None else {}
                try:
                    result[pname] = summary_fn(store, p_cfg, ingest_url=ingest_url, host_label=host_label)
                except Exception:
                    continue
        return result

    class ActionHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            if logger:
                logger.info("action_http " + fmt, *args)

        def _cors_headers(self) -> None:
            origin = str(self.headers.get("Origin") or "")
            allowed_prefixes = (
                "tauri://",
                "http://tauri.localhost",
                "https://tauri.localhost",
                "http://localhost",
                "http://127.0.0.1",
            )
            if origin and any(origin.startswith(p) for p in allowed_prefixes):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

        def do_OPTIONS(self) -> None:
            self.send_response(204)
            self._cors_headers()
            self.end_headers()

        def _send(self, status: int, content: bytes, content_type: str = "text/html; charset=utf-8") -> None:
            self.send_response(status)
            self._cors_headers()
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def _send_json(self, status: int, data: dict[str, Any]) -> None:
            self._send(status, json.dumps(data, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

        def _read_json(self) -> dict[str, Any]:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(min(length, 262_144)) if length > 0 else b"{}"
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            return parsed if isinstance(parsed, dict) else {}

        def _require_local(self) -> bool:
            import os as _os

            if _os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
                return True
            if not _is_direct_localhost(self):
                self._send(403, render_page("仅限本机访问", "本地控制台禁止通过公网隧道访问。", ok=False))
                return False
            return True

        def _require_local_or_link(self) -> bool:
            """Allow direct localhost OR authenticated remote paired client (Bearer link_secret)."""
            import os as _os

            if _os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1" or _is_direct_localhost(self):
                return True
            import hmac

            link_cfg = store.get("link_pairing")
            expected = str(link_cfg.get("secret") or "") if isinstance(link_cfg, dict) else ""
            if not expected:
                self._send_json(403, {"ok": False, "error": "remote access requires `owhen link` pairing"})
                return False
            auth = str(self.headers.get("Authorization") or "")
            token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
            if not token or not hmac.compare_digest(token, expected):
                self._send_json(401, {"ok": False, "error": "invalid link token"})
                return False
            return True

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/health":
                self._send_json(200, {"ok": True})
                return
            if path.startswith("/plugins/"):
                if not self._require_local():
                    return
                import mimetypes

                from tomcat.plugins.base import plugin_ui_dir

                parts = path.split("/", 4)
                # /plugins/<id>/skill.md (AI-Native plugin setup skill)
                if len(parts) == 4 and parts[3].lower() == "skill.md":
                    pid = parts[2]
                    plug = _find_plugin(pid)
                    get_skill = getattr(plug, "get_skill_path", None) if plug is not None else None
                    skill_file = Path(get_skill()) if callable(get_skill) else None
                    if skill_file is None or not skill_file.is_file():
                        self._send_json(404, {"ok": False, "error": f"plugin {pid!r} has no SKILL.md"})
                        return
                    self._send(200, skill_file.read_bytes(), "text/markdown; charset=utf-8")
                    return
                # /plugins/<id>/ui/ or /plugins/<id>/ui/<rel>
                if len(parts) < 4 or parts[3] != "ui":
                    self._send_json(404, {"ok": False, "error": "plugin ui path invalid"})
                    return
                pid = parts[2]
                rel = parts[4] if len(parts) > 4 and parts[4] else "index.html"
                plug = _find_plugin(pid)
                ui_root = plugin_ui_dir(plug) if plug is not None else None
                if ui_root is None:
                    self._send_json(404, {"ok": False, "error": f"plugin {pid!r} has no ui"})
                    return
                target = (ui_root / rel).resolve()
                if not target.is_relative_to(ui_root) or not target.is_file():
                    self._send_json(404, {"ok": False, "error": "asset not found"})
                    return
                ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                if ctype.startswith("text/") or ctype == "application/javascript":
                    ctype += "; charset=utf-8"
                self._send(200, target.read_bytes(), ctype)
                return
            if path == "/api/plugins/marketplace":
                if not self._require_local():
                    return
                from tomcat.plugins.catalog import list_marketplace

                inst_set = _installed_plugin_ids()
                inst_set.add("email")
                in_ov = store.get("input_switches")
                in_map = in_ov if isinstance(in_ov, dict) else {}
                en_set = {k for k, v in in_map.items() if v}
                self._send_json(200, {"ok": True, "plugins": list_marketplace(installed_ids=inst_set, enabled_ids=en_set)})
                return
            if path.startswith("/api/plugins/"):
                if not self._require_local():
                    return
                from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                parts = path.split("/", 4)
                if len(parts) < 5 or not parts[4]:
                    self._send_json(404, {"ok": False, "error": "plugin action required"})
                    return
                from urllib.parse import parse_qs as _pqs
                from urllib.parse import urlparse as _up

                pid, action = parts[3], parts[4]
                want_fresh = (_pqs(_up(self.path).query).get("fresh") or [""])[0] == "1"
                pairing = get_pairing(store)
                if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                    snap = store.get("remote_overview")
                    has_cached = isinstance(snap, dict) and isinstance((snap.get("channels") or {}).get(pid), dict)
                    if want_fresh or not has_cached:
                        rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "GET", path, timeout=8.0)
                        if isinstance(rpc_resp, dict) and int(rpc_resp.get("status") or 0) == 200:
                            rbody = rpc_resp.get("body")
                            if isinstance(rbody, dict):
                                self._send_json(200, rbody)
                                return
                plug = _find_plugin(pid)
                handler_fn = getattr(plug, "handle_api", None) if plug is not None else None
                if not callable(handler_fn):
                    self._send_json(404, {"ok": False, "error": f"plugin {pid!r} has no api handler"})
                    return
                status_code, resp_data = handler_fn(action, "GET", {}, _plugin_api_ctx(pid))
                self._send_json(status_code, resp_data)
                return
            if path == "/api/pet/pets":
                if not self._require_local_or_link():
                    return
                from tomcat.outputs.pet_out import discover_codex_pets

                pets = discover_codex_pets()
                from tomcat.relay import get_pairing

                pairing = get_pairing(store)
                remote_snap = store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
                focus_st = (
                    remote_snap.get("focus")
                    if isinstance(remote_snap, dict) and isinstance(remote_snap.get("focus"), dict)
                    else companion_engine.get_status()
                )
                dnd_until = float(store.get("pet_dnd_until") or 0)
                dnd_active = dnd_until > time.time()
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "mode": str(store.get("pet_mode") or "silent"),
                        "dnd_until": dnd_until if dnd_active else 0,
                        "dnd_active": dnd_active,
                        "focus": focus_st,
                        "pets": [
                            {k: v for k, v in p.items() if k != "sprite_path"}
                            for p in pets
                        ],
                    },
                )
                return
            if path.startswith("/api/pet/sprite/"):
                if not self._require_local_or_link():
                    return
                from urllib.parse import unquote

                from tomcat.outputs.pet_out import discover_codex_pets

                target_id = unquote(path[len("/api/pet/sprite/") :]).strip("/")
                match = next(
                    (p for p in discover_codex_pets() if p["dir_name"] == target_id or p["id"] == target_id),
                    None,
                )
                if not match:
                    self._send_json(404, {"ok": False, "error": "pet not found"})
                    return
                raw_bytes = Path(match["sprite_path"]).read_bytes()
                ctype = "image/png" if match["sprite_path"].endswith(".png") else "image/webp"
                self._send(200, raw_bytes, ctype)
                return
            if path.startswith("/api/media/"):
                if not self._require_local_or_link():
                    return
                import mimetypes

                fname = path[len("/api/media/") :].strip("/")
                if not fname or "/" in fname or "\\" in fname or ".." in fname:
                    self._send_json(400, {"ok": False, "error": "invalid media name"})
                    return
                fpath = _media_dir() / fname
                if not fpath.is_file():
                    self._send_json(404, {"ok": False, "error": "media not found"})
                    return
                ctype, _ = mimetypes.guess_type(str(fpath))
                self._send(200, fpath.read_bytes(), ctype or "application/octet-stream")
                return
            if path == "/api/pet/messages":
                if not self._require_local_or_link():
                    return
                self._send_json(200, {"ok": True, "messages": _merged_pet_messages(120)})
                return
            if path == "/api/pet/stream":
                if not self._require_local_or_link():
                    return
                import queue as _q

                from tomcat.outputs.pet_out import get_pet_broker

                broker = get_pet_broker()
                sub_q = broker.subscribe()
                self.send_response(200)
                self._cors_headers()
                self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                self.send_header("Cache-Control", "no-cache")
                self.send_header("Connection", "keep-alive")
                self.end_headers()
                try:
                    while True:
                        try:
                            ev = sub_q.get(timeout=20)
                            frame = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
                        except _q.Empty:
                            frame = b": heartbeat\n\n"
                        self.wfile.write(frame)
                        self.wfile.flush()
                except Exception:
                    pass
                finally:
                    broker.unsubscribe(sub_q)
                return
            if path in ("/feed", "/feed/"):
                if not self._require_local():
                    return
                from tomcat.outputs.html_feed import HtmlFeedOutput, render_feed_html

                feed_dir = state_dir or (home / ".state" if home else Path.cwd() / ".state")
                feed = HtmlFeedOutput(feed_dir, tz=tz)
                self._send(200, render_feed_html(feed.load_items()).encode("utf-8"))
                return
            if path == "/api/harnesses/upgrade/status":
                if not self._require_local():
                    return
                from urllib.parse import parse_qs as _pqs
                from urllib.parse import urlparse as _up

                from tomcat.harness.catalog import get_engine_upgrade_status
                from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                eng_name = (_pqs(_up(self.path).query).get("name") or [""])[0].strip()
                pairing = get_pairing(store)
                if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                    rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "GET", self.path, timeout=8.0)
                    if isinstance(rpc_resp, dict) and int(rpc_resp.get("status") or 0) == 200:
                        rbody = rpc_resp.get("body")
                        if isinstance(rbody, dict):
                            self._send_json(200, rbody)
                            return
                self._send_json(200, get_engine_upgrade_status(eng_name))
                return
            if path == "/api/harnesses/auth/status":
                if not self._require_local():
                    return
                from urllib.parse import parse_qs as _pqs
                from urllib.parse import urlparse as _up

                from tomcat.harness.catalog import get_engine_device_auth_status
                from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                eng_name = (_pqs(_up(self.path).query).get("name") or [""])[0].strip()
                pairing = get_pairing(store)
                if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                    rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "GET", self.path, timeout=8.0)
                    if isinstance(rpc_resp, dict) and int(rpc_resp.get("status") or 0) == 200:
                        rbody = rpc_resp.get("body")
                        if isinstance(rbody, dict):
                            self._send_json(200, rbody)
                            return
                self._send_json(200, get_engine_device_auth_status(eng_name))
                return
            if path == "/api/harnesses":
                if not self._require_local():
                    return
                from tomcat.config import load_config
                from tomcat.relay import get_pairing

                cfg_obj = config or load_config(home=home)
                pairing = get_pairing(store)
                remote_snap = store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
                if isinstance(remote_snap, dict) and isinstance(remote_snap.get("harnesses"), dict):
                    self._send_json(200, {"ok": True, **remote_snap["harnesses"]})
                    return
                self._send_json(200, {"ok": True, **_build_harnesses_payload(cfg_obj)})
                return
            if path == "/api/outputs":
                if not self._require_local():
                    return
                from tomcat.relay import get_pairing

                pairing = get_pairing(store)
                remote_snap = store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
                local_ch = _build_local_channels()
                remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None
                eff_ch = remote_ch if isinstance(remote_ch, dict) else local_ch

                outs = switchboard.list_outputs() if switchboard is not None else []
                # Reflect remote email/wechat readiness on companion view
                if isinstance(remote_ch, dict):
                    rem_email_ok = bool((remote_ch.get("email") or {}).get("configured"))
                    rem_wx_ok = bool((remote_ch.get("wechat") or {}).get("configured"))
                    for o in outs:
                        if o.get("name") == "email" and rem_email_ok:
                            o["configured"] = True
                        if o.get("name") == "weixin" and rem_wx_ok:
                            o["configured"] = True
                from tomcat.plugins.base import plugin_metadata

                in_ov = store.get("input_switches")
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
                installed_extra = _installed_plugin_ids()
                seen_names = {"email"}
                for p in _all_plugins():
                    if not _is_plugin_installed(p.name):
                        continue
                    seen_names.add(p.name)
                    p_cfg = config.plugins.get(p.name, {}) if config is not None else {}
                    ch_override = eff_ch.get(p.name) if isinstance(eff_ch, dict) else None
                    accts_ov = ch_override.get("accounts") if isinstance(ch_override, dict) else None
                    default_en = bool(ch_override.get("configured")) if isinstance(ch_override, dict) else p.is_enabled(p_cfg)
                    enabled = bool(in_map[p.name]) if p.name in in_map else default_en
                    inputs.append(
                        plugin_metadata(
                            p,
                            store=store,
                            plugin_cfg=p_cfg,
                            enabled=enabled,
                            accounts_override=accts_ov,
                        )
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
                self._send_json(200, {"ok": True, "outputs": outs, "inputs": inputs, "channels": eff_ch})
                return
            if path == "/api/channels/email/preview":
                from urllib.parse import parse_qs as _pqs
                from urllib.parse import urlparse as _up

                qs = _pqs(_up(self.path).query)
                include_actions = (qs.get("actions", ["1"])[0] or "1") != "0"
                freq = (qs.get("frequency", ["urgent"])[0] or "urgent").strip()
                subject = "【OnlyWhen 每日汇总】今日 2 条重点事项" if freq == "digest" else "【OnlyWhen 提醒】财务部发来 12 月付款计划确认"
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
                self._send_html(200, sample_html.encode("utf-8"))
                return
            if path == "/api/outputs/html/preview":
                from tomcat.outputs.html_feed import render_feed_html

                html_file = (home / "state" / "feed.html") if home else None
                if html_file and html_file.is_file():
                    self._send_html(200, html_file.read_bytes())
                    return
                # Build live preview from current signals/loops so user sees real content immediately
                items: list[dict[str, Any]] = []
                for lp in store.list_open_loops(limit=12):
                    items.append(
                        {
                            "subject": lp.get("what") or "待处理事项",
                            "urgency": "normal",
                            "ts_iso": str(lp.get("due_at") or "待处理"),
                            "text_body": f"来源：{lp.get('owner') or 'OnlyWhen'}",
                        }
                    )
                for d in store.recent_decisions(limit=12):
                    if d.get("decision") == "speak":
                        items.append(
                            {
                                "subject": d.get("event_id") or "重点提醒",
                                "urgency": "normal",
                                "ts_iso": str(d.get("decided_at") or ""),
                                "text_body": str(d.get("reason") or ""),
                            }
                        )
                self._send_html(200, render_feed_html(items, title="OnlyWhen · 网页简报").encode("utf-8"))
                return
            if path == "/skills/remote-core/skill.md":
                skill_file = Path(__file__).resolve().parents[3] / "skills" / "remote-core" / "SKILL.md"
                if skill_file.is_file():
                    data = skill_file.read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "text/markdown; charset=utf-8")
                    self.send_header("Content-Length", str(len(data)))
                    self._cors_headers()
                    self.end_headers()
                    self.wfile.write(data)
                    return
                self._send_json(404, {"ok": False, "error": "skill not found"})
                return
            if path == "/api/hosts":
                if not self._require_local():
                    return
                self._send_json(200, {"ok": True, **_build_hosts_payload()})
                return
            if path == "/api/channels/config":
                if not self._require_local():
                    return
                from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                pairing = get_pairing(store)
                local_ch = _build_local_channels()
                remote_ch = None
                if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                    rpc_resp = get_rpc_tunnel().call(
                        RelayClient(pairing), "GET", "/api/channels/config", timeout=8.0
                    )
                    if isinstance(rpc_resp, dict) and int(rpc_resp.get("status") or 0) == 200:
                        rbody = rpc_resp.get("body")
                        if isinstance(rbody, dict) and rbody.get("ok"):
                            remote_ch = {k: v for k, v in rbody.items() if k not in ("ok", "mail_presets", "link")}
                    if remote_ch is None:
                        remote_snap = store.get("remote_overview")
                        remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None
                eff_email = (remote_ch.get("email") if isinstance(remote_ch, dict) and remote_ch.get("email") else local_ch["email"])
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
                        "lan_url": __import__("tomcat.relay", fromlist=["detect_lan_url"]).detect_lan_url(
                            config.mail.action_port if config else 18790
                        ),
                        "remote_skill_url": "https://raw.githubusercontent.com/cnatom/onlywhen/main/skills/remote-core/SKILL.md",
                    },
                }
                for pname, pval in local_ch.items():
                    if pname in ("email", "html_digest"):
                        continue
                    rval = remote_ch.get(pname) if isinstance(remote_ch, dict) else None
                    resp_payload[pname] = dict(rval) if isinstance(rval, dict) else pval
                self._send_json(200, resp_payload)
                return
            if path == "/api/setup/presets":
                if not self._require_local():
                    return
                configured = bool(home and ((home / "config.toml").is_file() or (home / "config" / "config.toml").is_file()))
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "configured": configured,
                        "mail_presets": MAIL_PRESETS,
                        "model_presets": MODEL_PRESETS,
                    },
                )
                return
            if path == "/api/overview":
                if not self._require_local():
                    return
                mem_text = ""
                if memory_path and memory_path.is_file():
                    mem_text = memory_path.read_text(encoding="utf-8", errors="replace")
                dismissed_set = set(_get_dismissed())
                purged_set = set(_get_purged())
                decisions = []
                for row in store.recent_decisions(50):
                    if str(row.get("id") or "") in purged_set:
                        continue
                    item = dict(row)
                    item["ts_iso"] = dt.datetime.fromtimestamp(float(row["ts"]), tz).isoformat(timespec="minutes")
                    item["acknowledged"] = str(row.get("id") or "") in dismissed_set
                    decisions.append(item)
                feed_items: list[dict[str, Any]] = []
                if state_dir is not None:
                    from tomcat.outputs.html_feed import HtmlFeedOutput

                    feed_items = HtmlFeedOutput(state_dir, tz=tz).load_items()[:40]
                from tomcat.relay import get_pairing

                pairing = get_pairing(store)
                link_info = (
                    {
                        "paired": True,
                        "role": pairing.get("role"),
                        "relay_url": pairing.get("relay_url") or "",
                        "direct_url": pairing.get("direct_url") or "",
                    }
                    if pairing
                    else {"paired": False}
                )
                remote_snap = store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
                if isinstance(remote_snap, dict):
                    remote_decs = []
                    for d in remote_snap.get("decisions") or []:
                        if str(d.get("id") or "") in purged_set:
                            continue
                        item = dict(d)
                        if str(item.get("id") or "") in dismissed_set:
                            item["acknowledged"] = True
                        remote_decs.append(item)
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "link": link_info,
                            "hosts": _build_hosts_payload(),
                            "loops": remote_snap.get("loops") or [],
                            "closed_loops": remote_snap.get("closed_loops") or [],
                            "timers": remote_snap.get("timers") or [],
                            "decisions": remote_decs,
                            "memory": remote_snap.get("memory") or "",
                            "demo_inbox": demo_inbox or [],
                            "feed": remote_snap.get("feed") or [],
                            "focus": remote_snap.get("focus") or companion_engine.get_status(),
                            "channels": remote_snap.get("channels") or _build_local_channels(),
                            "outputs": switchboard.list_outputs() if switchboard is not None else [],
                            "pet_messages": _merged_pet_messages(80),
                        },
                    )
                    return
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "link": link_info,
                        "hosts": _build_hosts_payload(),
                        "loops": store.loops(include_snoozed=True),
                        "closed_loops": store.list_closed_loops(limit=50),
                        "timers": timer_svc.list(limit=50),
                        "decisions": decisions,
                        "memory": mem_text,
                        "demo_inbox": demo_inbox or [],
                        "feed": feed_items,
                        "focus": companion_engine.get_status(),
                        "channels": _build_local_channels(),
                        "installed_plugins": sorted(_installed_plugin_ids()),
                        "outputs": switchboard.list_outputs() if switchboard is not None else [],
                        "pet_messages": store.list_pet_messages(limit=80),
                        "harnesses": _build_harnesses_payload(config) if config is not None else None,
                    },
                )
                return
            if path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if not path.startswith("/a/"):
                import mimetypes as _mt
                import os as _os

                web_dist = _os.environ.get("ONLYWHEN_WEB_DIST", "").strip()
                if web_dist:
                    dist_root = Path(web_dist).resolve()
                    rel = "index.html" if path in ("", "/") else path.lstrip("/")
                    cand = (dist_root / rel).resolve()
                    if str(cand).startswith(str(dist_root)) and cand.is_file():
                        ctype, _ = _mt.guess_type(str(cand))
                        data = cand.read_bytes()
                        self.send_response(200)
                        self.send_header("Content-Type", f"{ctype or 'application/octet-stream'}; charset=utf-8" if (ctype or "").startswith("text/") or ctype in ("application/javascript", "application/json") else (ctype or "application/octet-stream"))
                        self.send_header("Content-Length", str(len(data)))
                        self._cors_headers()
                        self.end_headers()
                        self.wfile.write(data)
                        return
                self._send(404, render_page("未找到页面", "路径无效。", ok=False))
                return
            token = path[3:].strip("/")
            ok, status, record = tokens.consume(token)
            if not ok or record is None:
                reasons = {
                    "not_found": "链接无效或不存在。",
                    "already_used": "该按钮已经点过，不能重复执行。",
                    "expired": "该按钮已过期。",
                }
                self._send(410, render_page("无法执行", reasons.get(status, status), ok=False))
                return
            exec_ok, msg, redirect = execute_action(
                store, record["action"], record["payload"], reminders=reminders
            )
            if redirect:
                self.send_response(302)
                self.send_header("Location", redirect)
                self.end_headers()
                return
            self._send(200 if exec_ok else 400, render_page("已完成" if exec_ok else "执行失败", msg, ok=exec_ok))

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            if not path.startswith("/api/"):
                self._send_json(404, {"ok": False, "error": "not found"})
                return
            remote_ok_paths = ("/api/events/ingest", "/api/pet/mode", "/api/pet/say")
            if path in remote_ok_paths:
                if not self._require_local_or_link():
                    return
            elif not self._require_local():
                return
            try:
                body = self._read_json()
                if path == "/api/plugins/marketplace/install":
                    from tomcat.plugins.catalog import install_marketplace_plugin
                    from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                    pid = str(body.get("id") or "").strip()
                    pkg = str(body.get("package") or "").strip()
                    pairing = get_pairing(store)
                    if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                        rpc_resp = get_rpc_tunnel().call(
                            RelayClient(pairing), "POST", path, body, timeout=15.0
                        )
                        if not isinstance(rpc_resp, dict):
                            self._send_json(504, {"ok": False, "error": "远程设备无响应或已离线，安装未生效"})
                            return
                        code = int(rpc_resp.get("status") or 502)
                        rbody = rpc_resp.get("body") if isinstance(rpc_resp.get("body"), dict) else {"ok": False, "error": "远程响应无效"}
                        if code == 200 and rbody.get("ok"):
                            snap = store.get("remote_overview")
                            if isinstance(snap, dict):
                                r_inst = list(snap.get("installed_plugins") or [])
                                target_id = str(rbody.get("id") or pid)
                                if target_id and target_id not in r_inst:
                                    r_inst.append(target_id)
                                snap["installed_plugins"] = r_inst
                                store.put("remote_overview", snap)
                        self._send_json(code, rbody)
                        return
                    code, resp = install_marketplace_plugin(
                        pid, package=pkg, store=store, plugins_dir=_plugins_dir()
                    )
                    self._send_json(code, resp)
                    return
                if path == "/api/plugins/marketplace/uninstall":
                    from tomcat.plugins.catalog import uninstall_marketplace_plugin
                    from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                    pid = str(body.get("id") or "").strip()
                    pairing = get_pairing(store)
                    if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                        rpc_resp = get_rpc_tunnel().call(
                            RelayClient(pairing), "POST", path, body, timeout=15.0
                        )
                        if not isinstance(rpc_resp, dict):
                            self._send_json(504, {"ok": False, "error": "远程设备无响应或已离线，卸载未生效"})
                            return
                        code = int(rpc_resp.get("status") or 502)
                        rbody = rpc_resp.get("body") if isinstance(rpc_resp.get("body"), dict) else {"ok": False, "error": "远程响应无效"}
                        if code == 200 and rbody.get("ok"):
                            snap = store.get("remote_overview")
                            if isinstance(snap, dict):
                                r_inst = [str(x) for x in (snap.get("installed_plugins") or []) if str(x) != pid]
                                snap["installed_plugins"] = r_inst
                                if isinstance(snap.get("channels"), dict):
                                    snap["channels"].pop(pid, None)
                                store.put("remote_overview", snap)
                        self._send_json(code, rbody)
                        return
                    plug = _find_plugin(pid, require_installed=False)
                    code, resp = uninstall_marketplace_plugin(
                        pid, store=store, plugins_dir=_plugins_dir(), plugin_instance=plug
                    )
                    self._send_json(code, resp)
                    return
                if path.startswith("/api/plugins/"):
                    from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                    parts = path.split("/", 4)
                    if len(parts) < 5 or not parts[4]:
                        self._send_json(404, {"ok": False, "error": "plugin action required"})
                        return
                    pid, action = parts[3], parts[4]
                    pairing = get_pairing(store)
                    if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                        rpc_resp = get_rpc_tunnel().call(
                            RelayClient(pairing), "POST", path, body, timeout=15.0
                        )
                        if not isinstance(rpc_resp, dict):
                            self._send_json(504, {"ok": False, "error": "远程设备无响应或已离线，操作未生效"})
                            return
                        code = int(rpc_resp.get("status") or 502)
                        rbody = rpc_resp.get("body") if isinstance(rpc_resp.get("body"), dict) else {"ok": False, "error": "远程响应无效"}
                        self._send_json(code, rbody)
                        return
                    plug = _find_plugin(pid)
                    handler_fn = getattr(plug, "handle_api", None) if plug is not None else None
                    if not callable(handler_fn):
                        self._send_json(404, {"ok": False, "error": f"plugin {pid!r} has no api handler"})
                        return
                    status_code, resp_data = handler_fn(action, "POST", body, _plugin_api_ctx(pid))
                    self._send_json(status_code, resp_data)
                    return
                if path == "/api/pet/mode":
                    from tomcat.outputs.pet_out import get_pet_broker

                    cur_mode = str(store.get("pet_mode") or "silent")
                    if "mode" in body and body.get("mode") is not None:
                        mode = "companion" if str(body.get("mode") or "").lower() == "companion" else "silent"
                        store.put("pet_mode", mode)
                        get_pet_broker().set_state("waving", mode=mode)
                        _relay_control("pet_mode", {"mode": mode})
                    else:
                        mode = cur_mode

                    if "dnd_minutes" in body:
                        try:
                            mins = int(body.get("dnd_minutes") or 0)
                        except (TypeError, ValueError):
                            mins = 0
                        dnd_until = (time.time() + mins * 60) if mins > 0 else 0.0
                        store.put("pet_dnd_until", dnd_until)
                    else:
                        dnd_until = float(store.get("pet_dnd_until") or 0)

                    dnd_active = dnd_until > time.time()
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "mode": mode,
                            "dnd_until": dnd_until if dnd_active else 0,
                            "dnd_active": dnd_active,
                        },
                    )
                    return
                if path == "/api/pet/focus":
                    chat_name = str(body.get("chat") or "").strip()
                    paused = bool(body.get("paused", False))
                    st = companion_engine.set_focus(chat_name, paused=paused)
                    _relay_control("pet_focus", {"chat": chat_name, "paused": paused})
                    self._send_json(200, {"ok": True, "focus": st})
                    return
                if path == "/api/pet/say":
                    from tomcat.outputs.pet_out import get_pet_broker

                    text = str(body.get("text") or "").strip()
                    title = str(body.get("title") or "OnlyWhen").strip()
                    state = str(body.get("state") or "waving").strip()
                    ttl = int(body.get("ttl_sec") or 12)
                    quote = body.get("quote") if isinstance(body.get("quote"), dict) else None
                    if not text:
                        self._send_json(400, {"ok": False, "error": "text is required"})
                        return
                    saved = store.add_pet_message("pet", text, title=title, quote=quote)
                    get_pet_broker().say(
                        text,
                        title=title,
                        state=state,
                        ttl_sec=ttl,
                        quote=quote,
                        msg_id=saved["id"],
                    )
                    self._send_json(200, {"ok": True, "message": saved})
                    return
                if path == "/api/pet/reply":
                    import threading as _th

                    from tomcat.config import load_config
                    from tomcat.outputs.pet_out import get_pet_broker
                    from tomcat.relay import RelayClient, get_pairing

                    text = str(body.get("text") or "").strip()
                    raw_images = body.get("images") if isinstance(body.get("images"), list) else []
                    clean_data_uris = [str(x) for x in raw_images if str(x).strip()][:4]
                    if not text and not clean_data_uris:
                        self._send_json(400, {"ok": False, "error": "text or images is required"})
                        return

                    # Vision gate: if images are attached, active engine MUST support vision
                    cfg_obj = config or load_config(home=home)
                    pairing = get_pairing(store)
                    if clean_data_uris:
                        remote_snap = store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
                        if isinstance(remote_snap, dict) and isinstance(remote_snap.get("harnesses"), dict):
                            active_vis = bool(remote_snap["harnesses"].get("active_vision", False))
                            active_lbl = str(remote_snap["harnesses"].get("active_label") or "当前模型")
                        else:
                            hp = _build_harnesses_payload(cfg_obj)
                            active_vis = bool(hp.get("active_vision", False))
                            active_lbl = str(hp.get("active_label") or "当前模型")
                        if not active_vis:
                            self._send_json(
                                400,
                                {
                                    "ok": False,
                                    "error": f"当前引擎「{active_lbl}」不支持看图，请先在「引擎」中切换或添加支持多模态的模型。",
                                },
                            )
                            return

                    saved_img_urls = [_save_media_data_uri(u) for u in clean_data_uris]
                    req_quote = body.get("quote") if isinstance(body.get("quote"), dict) else None
                    user_msg = store.add_pet_message(
                        "user",
                        text or "（发送了图片）",
                        quote=req_quote,
                        images=saved_img_urls,
                        msg_id=str(body.get("msg_id") or "").strip() or None,
                    )
                    broker = get_pet_broker()
                    broker.publish({"type": "chat", "message": user_msg})
                    relay_payload: dict[str, Any] = {"text": text, "msg_id": user_msg["id"]}
                    if req_quote:
                        relay_payload["quote"] = req_quote
                    if clean_data_uris:
                        relay_payload["images"] = clean_data_uris
                    if _relay_control("pet_reply", relay_payload):
                        broker.set_state("review", detail="replying")
                        self._send_json(200, {"ok": True, "message": user_msg, "relayed": True})
                        return

                    def _reply_worker() -> None:
                        broker.set_state("review", detail="replying")
                        reply_text = ""
                        err_msg = ""
                        try:
                            if cfg_obj is not None and not body.get("no_ai"):
                                runner, m_ov, _vis, _lbl = _resolve_fast_runner(cfg_obj)
                                ctx_block = _build_pet_live_context(include_pet_chat=True)
                                sys_p = (
                                    "你是 OnlyWhen 桌面贴身秘书宠物，正在和用户直接对话。\n"
                                    "请结合长期记忆、当前待处理事项、已取消/已完成事项以及最近对话（含引用消息和图片）给出简洁、自然、有用的中文回复（通常 1~3 句，不要官腔）。\n"
                                    "重要规则：\n"
                                    "1. 【用户已取消/已完成/已忽略的事项】和用户在对话中已取消的事，严禁再提醒或当成仍在进行。\n"
                                    "2. 如果用户明确告知你取消、完成或变更了某件事/某个约定（如“不约饭了”“已经回复了”“改到明天”），请在回复正文末尾另起一行附上：\n"
                                    "   [MEMO: 一句话记录该最新状态或取消事实]\n"
                                    "   若该事对应【当前待处理事项】中的某一项 [loop_id]，再另起一行附上：\n"
                                    "   [CLOSE_LOOP: loop_id]\n"
                                    "   这些方括号指令会被系统自动执行并隐藏，不要在正文里提及它们。"
                                )

                                from tomcat.harness.realtime import run_harness_realtime

                                streamed_buf: list[str] = []

                                def _on_delta(chunk: str) -> None:
                                    streamed_buf.append(chunk)
                                    preview = "".join(streamed_buf).split("[MEMO:")[0].split("[CLOSE_LOOP:")[0].strip()
                                    if preview:
                                        broker.publish({"type": "chat_delta", "text": preview[:500]})

                                try:
                                    raw_out = run_harness_realtime(
                                        runner,
                                        sys_p,
                                        ctx_block,
                                        budget=25,
                                        model=m_ov,
                                        images=clean_data_uris or None,
                                        on_delta=_on_delta,
                                    )
                                except Exception as first_exc:
                                    if m_ov:
                                        log.warning("pet_reply_model_override_failed model=%s err=%s; retrying default", m_ov, first_exc)
                                        raw_out = run_harness_realtime(
                                            runner,
                                            sys_p,
                                            ctx_block,
                                            budget=25,
                                            model=None,
                                            images=clean_data_uris or None,
                                            on_delta=_on_delta,
                                        )
                                    else:
                                        raise
                                reply_text = _apply_pet_sync_actions(raw_out)
                        except Exception as exc:
                            log.warning("pet_reply_failed err=%s", exc)
                            err_msg = f"{type(exc).__name__}: {str(exc)[:110]}"
                            reply_text = ""
                        if not reply_text:
                            if err_msg:
                                reply_text = f"当前模型调用失败（{err_msg}），请检查「引擎」里的模型名称或 API 配置。"
                            else:
                                reply_text = "收到啦，我已经记下了。有需要随时再叫我。"
                        saved_pet = store.add_pet_message("pet", reply_text[:500], title="OnlyWhen")
                        broker.say(
                            saved_pet["text"],
                            title="OnlyWhen",
                            state="waving",
                            ttl_sec=14,
                            msg_id=saved_pet["id"],
                        )
                        if pairing and pairing.get("role") == "brain" and pairing.get("relay_url"):
                            try:
                                RelayClient(pairing).send_via_relay(
                                    "pet",
                                    {
                                        "type": "bubble",
                                        "title": "OnlyWhen",
                                        "text": saved_pet["text"],
                                        "state": "waving",
                                        "urgency": "normal",
                                        "ttl_sec": 14,
                                        "msg_id": saved_pet["id"],
                                    },
                                )
                            except Exception:
                                pass

                    _th.Thread(target=_reply_worker, daemon=True).start()
                    self._send_json(200, {"ok": True, "message": user_msg})
                    return
                if path == "/api/events/ingest":
                    import threading as _th
                    import time as _t

                    from tomcat.outputs.pet_out import get_pet_broker
                    from tomcat.relay import RelayClient, get_pairing

                    source = str(body.get("source") or "custom").strip()
                    sender = str(body.get("sender") or "").strip()
                    chat = str(body.get("chat") or "").strip()
                    text = str(body.get("text") or "").strip()
                    if not text:
                        self._send_json(400, {"ok": False, "error": "text is required"})
                        return
                    now_ts = _t.time()
                    ev_key = str(body.get("ev_key") or f"rt:{source}:{int(now_ts * 1000)}")
                    account = str(body.get("account") or "").strip()
                    account_label = str(body.get("account_label") or "").strip()
                    device = str(body.get("device") or "").strip()
                    payload = {
                        "source": source,
                        "account": account,
                        "account_label": account_label,
                        "device": device,
                        "sender": sender,
                        "chat": chat,
                        "text": text,
                        "is_self": bool(body.get("is_self")),
                        "active_chat": str(body.get("active_chat") or "").strip(),
                        "urgent": bool(body.get("urgent")),
                    }
                    src_plug = _find_plugin(source)
                    on_ingest = getattr(src_plug, "on_event_ingest", None) if src_plug is not None else None
                    if callable(on_ingest):
                        try:
                            allow_ingest = on_ingest(payload, store=store, now=now_ts)
                            if allow_ingest is False:
                                self._send_json(200, {"ok": True, "ignored": True, "reason": "account_disabled"})
                                return
                        except Exception:
                            pass

                    pairing = get_pairing(store)
                    if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                        # Keep local focus status mirrored for UI display
                        companion_engine.should_react(payload, now=now_ts)
                        # Companion mode: seal & forward E2EE to Brain via blind Cloudflare Worker Relay
                        try:
                            RelayClient(pairing).send_via_relay("events", payload)
                            get_pet_broker().set_state("review", detail=f"focus:{companion_engine.get_status().get('focus_chat', '')}")
                            self._send_json(
                                200,
                                {"ok": True, "ev_key": ev_key, "relayed": True, "focus": companion_engine.get_status()},
                            )
                            return
                        except Exception as exc:
                            self._send_json(502, {"ok": False, "error": f"relay forward failed: {exc}"})
                            return

                    enqueued = store.enqueue(ev_key, source, payload, now=now_ts)
                    direction = "out" if payload["is_self"] else "in"
                    store.add_interaction(
                        ev_key, source, direction, now_ts, subject=chat or sender, summary=text[:500]
                    )
                    broker = get_pet_broker()
                    pet_mode = str(store.get("pet_mode") or "silent")
                    should_speak, focus_chat = companion_engine.should_react(payload, now=now_ts)
                    focus_now = companion_engine.get_status(now=now_ts)
                    broker.set_state("review", mode=pet_mode, detail=f"{source}:{focus_chat or sender}")
                    if should_speak and pairing and pairing.get("role") == "brain" and pairing.get("relay_url"):
                        try:
                            RelayClient(pairing).send_via_relay("pet", {"type": "focus", "focus": focus_now})
                        except Exception:
                            pass

                    def _emit_pet(
                        title_s: str,
                        msg_s: str,
                        state_s: str,
                        urg_s: str,
                        quote_obj: dict[str, Any] | None = None,
                    ) -> None:
                        saved_p = store.add_pet_message("pet", msg_s, title=title_s, quote=quote_obj)
                        broker.say(
                            msg_s,
                            title=title_s,
                            state=state_s,
                            urgency=urg_s,
                            quote=quote_obj,
                            msg_id=saved_p["id"],
                        )
                        if pairing and pairing.get("role") == "brain" and pairing.get("relay_url"):
                            try:
                                relay_ev: dict[str, Any] = {
                                    "type": "bubble",
                                    "title": title_s,
                                    "text": msg_s,
                                    "state": state_s,
                                    "urgency": urg_s,
                                    "ttl_sec": 12,
                                    "msg_id": saved_p["id"],
                                }
                                if quote_obj:
                                    relay_ev["quote"] = quote_obj
                                RelayClient(pairing).send_via_relay("pet", relay_ev)
                            except Exception:
                                pass

                    dnd_until = float(store.get("pet_dnd_until") or 0)
                    dnd_active = dnd_until > now_ts
                    if not dnd_active and (body.get("urgent") or (pet_mode == "companion" and should_speak)):
                        def _handle_batch(chat_key: str, batch: list[dict[str, Any]], ctx: list[dict[str, Any]]) -> None:
                            last_ev = batch[-1]
                            is_urg = any(bool(e.get("urgent")) for e in batch)
                            title_s = chat_key or last_ev.get("sender") or source.upper()
                            acct_tag = str(last_ev.get("account_label") or last_ev.get("account") or "").strip()
                            quote_obj = {
                                "source": source,
                                "source_label": _source_label(source),
                                "context": str(last_ev.get("chat") or chat_key or "").strip(),
                                "sender": str(last_ev.get("sender") or "").strip(),
                                "snippet": str(last_ev.get("text") or "")[:240],
                                "account": acct_tag,
                            }
                            if config is not None and not body.get("no_ai"):
                                gen = stale_tracker.next_gen(f"chat:{chat_key}")
                                try:
                                    from tomcat.harness.realtime import run_harness_realtime

                                    runner, m_ov, _vis, _lbl = _resolve_fast_runner(config)
                                    ctx_block = _build_pet_live_context(include_pet_chat=True)
                                    dialog = "\n".join(f"{m['sender']}：{m['text']}" for m in ctx[-6:])
                                    bubble_title = f"{title_s} · {acct_tag}" if acct_tag else title_s
                                    sys_p = (
                                        "你是贴在用户屏幕角落的贴身秘书伴聊桌宠，正在实时旁观用户当前打开的聊天窗口。\n"
                                        "根据最近几句对话和用户的上下文，给出一条简短、自然、带一点幽默感或实用提醒的伴聊吐槽/建议（不超过38字，不要官腔，不要复述原话，直接开口）。\n"
                                        "严格禁令：凡是【用户已取消/已完成/已忽略的事项】或用户在【最近宠物对话】中明确说取消/不做了的事情，绝对不要再提醒或提及！"
                                    )
                                    usr_p = f"{ctx_block}\n\n【当前聊天窗口（{bubble_title}）最近对话】\n{dialog}"
                                    try:
                                        raw_out = run_harness_realtime(runner, sys_p, usr_p, budget=20, model=m_ov)
                                    except Exception as first_exc:
                                        if m_ov:
                                            log.warning("companion_model_override_failed model=%s err=%s; retrying default", m_ov, first_exc)
                                            raw_out = run_harness_realtime(runner, sys_p, usr_p, budget=20, model=None)
                                        else:
                                            raise
                                    if not stale_tracker.is_latest(f"chat:{chat_key}", gen):
                                        return
                                    reply = raw_out.splitlines()[0][:120] if raw_out else ""
                                    _emit_pet(bubble_title, reply or str(last_ev.get("text") or "")[:120], "waving", "urgent" if is_urg else "normal", quote_obj)
                                except Exception as exc:
                                    log.warning("companion_whisper_failed err=%s", exc)
                                    if stale_tracker.is_latest(f"chat:{chat_key}", gen):
                                        _emit_pet(title_s, str(last_ev.get("text") or "")[:120], "waiting", "urgent" if is_urg else "normal", quote_obj)
                            else:
                                _emit_pet(title_s, str(last_ev.get("text") or "")[:140], "waving" if is_urg else "waiting", "urgent" if is_urg else "normal", quote_obj)

                        if body.get("urgent"):
                            _th.Thread(
                                target=_handle_batch,
                                args=(focus_chat, [payload], companion_engine.get_recent_context(focus_chat)),
                                daemon=True,
                            ).start()
                        else:
                            companion_engine.submit_debounced(focus_chat, payload, _handle_batch)

                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "ev_key": ev_key,
                            "enqueued": enqueued,
                            "pet_mode": pet_mode,
                            "reacted": bool(body.get("urgent") or (pet_mode == "companion" and should_speak)),
                            "focus": companion_engine.get_status(),
                        },
                    )
                    return
                if path == "/api/loops":
                    what = str(body.get("what") or "").strip()
                    if not what:
                        self._send_json(400, {"ok": False, "error": "what is required"})
                        return
                    lid = store.upsert_loop(
                        {
                            "owner": "me",
                            "who": str(body.get("who") or "")[:80],
                            "what": what[:300],
                            "due": str(body.get("due") or "").strip() or None,
                            "source": "dashboard",
                        }
                    )
                    self._send_json(200, {"ok": True, "id": lid})
                    return
                if path == "/api/loops/close":
                    lid = str(body.get("id") or "")
                    if _relay_control("loop_close", {"id": lid}):
                        snap = store.get("remote_overview")
                        if isinstance(snap, dict):
                            moving = [x for x in (snap.get("loops") or []) if str(x.get("id")) == lid]
                            snap["loops"] = [x for x in (snap.get("loops") or []) if str(x.get("id")) != lid]
                            if moving:
                                closed = list(snap.get("closed_loops") or [])
                                closed.insert(0, {**moving[0], "status": "closed"})
                                snap["closed_loops"] = closed[:50]
                            store.put("remote_overview", snap)
                        self._send_json(200, {"ok": True, "relayed": True})
                        return
                    summ = _loop_summary_by_id(lid)
                    ok = store.close_loop(lid, "dashboard")
                    if ok and summ:
                        _record_resolved_note(f"已完成/取消待办：{summ}")
                    self._send_json(200 if ok else 404, {"ok": ok})
                    return
                if path == "/api/loops/reopen":
                    lid = str(body.get("id") or "")
                    if _relay_control("loop_reopen", {"id": lid}):
                        snap = store.get("remote_overview")
                        if isinstance(snap, dict):
                            moving = [x for x in (snap.get("closed_loops") or []) if str(x.get("id")) == lid]
                            snap["closed_loops"] = [x for x in (snap.get("closed_loops") or []) if str(x.get("id")) != lid]
                            if moving:
                                opened = list(snap.get("loops") or [])
                                opened.insert(0, {**moving[0], "status": "open"})
                                snap["loops"] = opened
                            store.put("remote_overview", snap)
                        self._send_json(200, {"ok": True, "relayed": True})
                        return
                    ok = store.reopen_loop(lid)
                    self._send_json(200 if ok else 404, {"ok": ok})
                    return
                if path == "/api/loops/delete":
                    lid = str(body.get("id") or "")
                    if _relay_control("loop_delete", {"id": lid}):
                        snap = store.get("remote_overview")
                        if isinstance(snap, dict):
                            snap["loops"] = [x for x in (snap.get("loops") or []) if str(x.get("id")) != lid]
                            snap["closed_loops"] = [x for x in (snap.get("closed_loops") or []) if str(x.get("id")) != lid]
                            store.put("remote_overview", snap)
                        self._send_json(200, {"ok": True, "relayed": True})
                        return
                    summ = _loop_summary_by_id(lid)
                    ok = store.delete_loop(lid)
                    if ok and summ:
                        _record_resolved_note(f"已删除待办：{summ}")
                    self._send_json(200 if ok else 404, {"ok": ok})
                    return
                if path == "/api/loops/snooze":
                    lid = str(body.get("id") or "")
                    hrs = int(body.get("hours") or 24)
                    if _relay_control("loop_snooze", {"id": lid, "hours": hrs}):
                        self._send_json(200, {"ok": True, "relayed": True})
                        return
                    ok = store.snooze_loop(lid, hrs)
                    self._send_json(200 if ok else 404, {"ok": ok})
                    return
                if path == "/api/decisions/ack":
                    dec_id = str(body.get("decision_id") or "").strip()
                    if not dec_id:
                        self._send_json(400, {"ok": False, "error": "decision_id is required"})
                        return
                    _mark_dismissed(dec_id)
                    _relay_control("decision_ack", {"decision_id": dec_id})
                    self._send_json(200, {"ok": True, "decision_id": dec_id})
                    return
                if path == "/api/decisions/unack":
                    dec_id = str(body.get("decision_id") or "").strip()
                    if not dec_id:
                        self._send_json(400, {"ok": False, "error": "decision_id is required"})
                        return
                    _unmark_dismissed(dec_id)
                    _relay_control("decision_unack", {"decision_id": dec_id})
                    self._send_json(200, {"ok": True, "decision_id": dec_id})
                    return
                if path == "/api/decisions/delete":
                    dec_id = str(body.get("decision_id") or "").strip()
                    if not dec_id:
                        self._send_json(400, {"ok": False, "error": "decision_id is required"})
                        return
                    _mark_purged(dec_id)
                    _relay_control("decision_delete", {"decision_id": dec_id})
                    self._send_json(200, {"ok": True, "decision_id": dec_id})
                    return
                if path == "/api/decisions/to-loop":
                    dec_id = str(body.get("decision_id") or "").strip()
                    what = str(body.get("what") or "").strip()
                    who = str(body.get("who") or "").strip()
                    if not what:
                        self._send_json(400, {"ok": False, "error": "what is required"})
                        return
                    if dec_id:
                        _mark_dismissed(dec_id)
                    if _relay_control("decision_to_loop", {"decision_id": dec_id, "what": what, "who": who}):
                        snap = store.get("remote_overview")
                        if isinstance(snap, dict):
                            loops_list = list(snap.get("loops") or [])
                            loops_list.insert(0, {"id": f"pending-{dec_id or 'new'}", "who": who or "我", "what": what, "due": None})
                            snap["loops"] = loops_list
                            store.put("remote_overview", snap)
                        self._send_json(200, {"ok": True, "relayed": True})
                        return
                    lid = store.upsert_loop(
                        {
                            "owner": "me",
                            "who": who[:80],
                            "what": what[:300],
                            "due": None,
                            "source": "signal",
                        }
                    )
                    self._send_json(200, {"ok": True, "id": lid})
                    return
                if path == "/api/timers":
                    res = timer_svc.create(
                        at=body.get("at") or None,
                        repeat=str(body.get("repeat") or "once"),
                        intent=str(body.get("intent") or ""),
                        created_by="dashboard",
                    )
                    self._send_json(200, {"ok": True, **res})
                    return
                if path == "/api/timers/cancel":
                    res = timer_svc.cancel(str(body.get("id") or ""))
                    self._send_json(200, {"ok": True, **res})
                    return
                if path == "/api/decisions/feedback":
                    ok = store.set_decision_feedback(
                        str(body.get("decision_id") or ""), str(body.get("vote") or "")
                    )
                    self._send_json(200 if ok else 404, {"ok": ok})
                    return
                if path == "/api/memory":
                    if memory_path is None:
                        self._send_json(400, {"ok": False, "error": "memory_path not configured"})
                        return
                    content = str(body.get("content") or "")
                    if memory_path.is_file() and state_dir is not None:
                        bak_dir = state_dir / "secretary-backups"
                        bak_dir.mkdir(parents=True, exist_ok=True)
                        stamp = dt.datetime.now(tz).strftime("%Y%m%d-%H%M%S")
                        (bak_dir / f"SECRETARY-ui-{stamp}.md").write_text(
                            memory_path.read_text(encoding="utf-8", errors="replace"), encoding="utf-8"
                        )
                    memory_path.parent.mkdir(parents=True, exist_ok=True)
                    memory_path.write_text(content, encoding="utf-8")
                    self._send_json(200, {"ok": True, "chars": len(content)})
                    return
                if path == "/api/setup/save":
                    if home is None:
                        self._send_json(400, {"ok": False, "error": "home not configured"})
                        return
                    cfg = apply_web_setup(home, body)
                    self._send_json(200, {"ok": True, "home": str(cfg.paths.home)})
                    return
                if path == "/api/setup/verify":
                    if home is None:
                        self._send_json(400, {"ok": False, "error": "home not configured"})
                        return
                    from tomcat.config import load_config
                    from tomcat.harness.registry import resolve_harness
                    from tomcat.scheduling.calendar_caldav import CalDAVCalendarProvider

                    cfg = load_config(home=home)
                    cal = CalDAVCalendarProvider(cfg.calendar, cfg.tz, home=home) if cfg.calendar.enabled else None
                    active_ov = store.get("harness_override")
                    runner = resolve_harness(
                        cfg,
                        override_provider=str(active_ov) if isinstance(active_ov, str) and active_ov else None,
                    )
                    rep = run_doctor(cfg, store, runner=runner, calendar=cal, verify=True)
                    self._send_json(200, {"ok": True, "verify": rep.get("verify", {})})
                    return
                if path == "/api/setup/welcome":
                    if home is None:
                        self._send_json(400, {"ok": False, "error": "home not configured"})
                        return
                    from tomcat.config import load_config
                    from tomcat.mail.transport import SMTPTransport

                    cfg = load_config(home=home)
                    res = send_welcome_email(cfg, SMTPTransport(cfg.mail, cfg.persona.bot_name), tokens)
                    self._send_json(200, res)
                    return
                if path in (
                    "/api/harnesses/use",
                    "/api/harnesses/model",
                    "/api/harnesses/visibility",
                    "/api/harnesses/refresh",
                    "/api/harnesses/install",
                    "/api/harnesses/upgrade",
                    "/api/harnesses/auth/start",
                    "/api/harnesses/auth/cancel",
                    "/api/harnesses/auth/configure",
                ):
                    from tomcat.config import load_config
                    from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                    pairing = get_pairing(store)
                    if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
                        rpc_timeout = 180.0 if path in ("/api/harnesses/install", "/api/harnesses/upgrade") else 20.0
                        rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "POST", path, body, timeout=rpc_timeout)
                        if not isinstance(rpc_resp, dict):
                            self._send_json(504, {"ok": False, "error": "远程设备无响应或已离线，操作未生效"})
                            return
                        code = int(rpc_resp.get("status") or 502)
                        rbody = rpc_resp.get("body") if isinstance(rpc_resp.get("body"), dict) else {"ok": False, "error": "远程响应无效"}
                        if code == 200 and rbody.get("ok") and isinstance(rbody.get("harnesses_snapshot"), dict):
                            snap = store.get("remote_overview")
                            if isinstance(snap, dict):
                                snap["harnesses"] = rbody["harnesses_snapshot"]
                                store.put("remote_overview", snap)
                        self._send_json(code, rbody)
                        return

                    cfg_obj = config or load_config(home=home)
                    if path == "/api/harnesses/use":
                        from tomcat.harness.registry import BUILT_IN_HARNESSES, normalize_harness_name

                        raw_prov = str(body.get("provider") or "").strip()
                        norm = raw_prov if raw_prov.startswith("custom:") else normalize_harness_name(raw_prov)
                        if norm != "auto" and not norm.startswith("custom:") and norm not in BUILT_IN_HARNESSES:
                            self._send_json(400, {"ok": False, "error": f"unknown harness: {norm}"})
                            return
                        store.put("harness_override", norm)
                        h_snap = _build_harnesses_payload(cfg_obj)
                        self._send_json(200, {"ok": True, "active": norm, "harnesses_snapshot": h_snap})
                        return
                    if path == "/api/harnesses/model":
                        name = str(body.get("name") or "").strip()
                        model = str(body.get("model") or "").strip()
                        reasoning = str(body.get("reasoning") or "").strip()
                        if not name:
                            self._send_json(400, {"ok": False, "error": "name is required"})
                            return
                        if model:
                            mm = dict(store.get("harness_models") or {})
                            mm[name] = model
                            store.put("harness_models", mm)
                        if reasoning:
                            rm = dict(store.get("harness_reasoning") or {})
                            rm[name] = reasoning
                            store.put("harness_reasoning", rm)
                        h_snap = _build_harnesses_payload(cfg_obj)
                        self._send_json(200, {"ok": True, "name": name, "model": model, "reasoning": reasoning, "harnesses_snapshot": h_snap})
                        return
                    if path == "/api/harnesses/visibility":
                        name = str(body.get("name") or "").strip()
                        visible = bool(body.get("visible", True))
                        if not name:
                            self._send_json(400, {"ok": False, "error": "name is required"})
                            return
                        vm = dict(store.get("harness_sidebar_visibility") or {})
                        vm[name] = visible
                        store.put("harness_sidebar_visibility", vm)
                        h_snap = _build_harnesses_payload(cfg_obj)
                        self._send_json(200, {"ok": True, "name": name, "visible": visible, "harnesses_snapshot": h_snap})
                        return
                    if path == "/api/harnesses/refresh":
                        h_snap = _build_harnesses_payload(cfg_obj, refresh_models=True)
                        self._send_json(200, {"ok": True, "harnesses_snapshot": h_snap, **h_snap})
                        return
                    if path == "/api/harnesses/install":
                        from tomcat.harness.catalog import install_cli_engine

                        name = str(body.get("name") or "").strip()
                        code, resp = install_cli_engine(name)
                        if code == 200:
                            vm = dict(store.get("harness_sidebar_visibility") or {})
                            vm[name] = True
                            store.put("harness_sidebar_visibility", vm)
                            resp["harnesses_snapshot"] = _build_harnesses_payload(cfg_obj, refresh_models=True)
                        self._send_json(code, resp)
                        return
                    if path == "/api/harnesses/upgrade":
                        from tomcat.harness.catalog import upgrade_cli_engine

                        name = str(body.get("name") or "").strip()
                        code, resp = upgrade_cli_engine(name)
                        if code == 200 and resp.get("status") == "done":
                            resp["harnesses_snapshot"] = _build_harnesses_payload(cfg_obj, refresh_models=True)
                        self._send_json(code, resp)
                        return
                    if path == "/api/harnesses/auth/start":
                        from tomcat.harness.catalog import start_engine_device_auth

                        name = str(body.get("name") or "").strip()
                        code, resp = start_engine_device_auth(name)
                        self._send_json(code, resp)
                        return
                    if path == "/api/harnesses/auth/cancel":
                        from tomcat.harness.catalog import cancel_engine_device_auth

                        name = str(body.get("name") or "").strip()
                        self._send_json(200, cancel_engine_device_auth(name))
                        return
                    if path == "/api/harnesses/auth/configure":
                        from tomcat.harness.catalog import configure_engine_credentials

                        name = str(body.get("name") or "").strip()
                        code, resp = configure_engine_credentials(
                            name,
                            provider=str(body.get("provider") or ""),
                            api_key=str(body.get("api_key") or ""),
                            base_url=str(body.get("base_url") or ""),
                            model=str(body.get("model") or ""),
                        )
                        if code == 200:
                            resp["harnesses_snapshot"] = _build_harnesses_payload(cfg_obj, refresh_models=True)
                        self._send_json(code, resp)
                        return
                if path == "/api/outputs/toggle":
                    if switchboard is None:
                        self._send_json(400, {"ok": False, "error": "switchboard not configured"})
                        return
                    name = str(body.get("name") or "")
                    enabled = bool(body.get("enabled", False))
                    state = switchboard.set_enabled(name, enabled)
                    self._send_json(200, {"ok": True, "output": state})
                    return
                if path == "/api/outputs/test":
                    if switchboard is None:
                        self._send_json(400, {"ok": False, "error": "switchboard not configured"})
                        return
                    from tomcat.outputs.base import OutputMessage

                    name = str(body.get("name") or "")
                    adapter = switchboard.adapters.get(name)
                    if adapter is None:
                        self._send_json(404, {"ok": False, "error": f"unknown output: {name}"})
                        return
                    if not adapter.is_configured():
                        self._send_json(400, {"ok": False, "error": f"output {name!r} is not configured"})
                        return
                    now_ts = dt.datetime.now(tz).timestamp()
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
                    self._send_json(200, {"ok": True, "output": name, "receipt": receipt})
                    return
                if path == "/api/inputs/toggle":
                    name = str(body.get("name") or "").strip()
                    if not name:
                        self._send_json(400, {"ok": False, "error": "name is required"})
                        return
                    cur = store.get("input_switches")
                    in_map = dict(cur) if isinstance(cur, dict) else {}
                    in_map[name] = bool(body.get("enabled", False))
                    store.put("input_switches", in_map)
                    self._send_json(200, {"ok": True, "name": name, "enabled": in_map[name]})
                    return
                # Synchronous RPC proxy for email channel mutations when connected to a remote host
                if path in (
                    "/api/channels/email/inboxes/save",
                    "/api/channels/email/inboxes/toggle",
                    "/api/channels/email/inboxes/delete",
                    "/api/channels/email/targets/save",
                    "/api/channels/email/targets/toggle",
                    "/api/channels/email/targets/delete",
                    "/api/channels/email/test",
                ):
                    from tomcat.relay import RelayClient, get_pairing, get_rpc_tunnel

                    _p = get_pairing(store)
                    if _p and _p.get("role") == "companion" and _p.get("relay_url"):
                        rpc_res = get_rpc_tunnel().call(
                            RelayClient(_p), "POST", path, body, timeout=18.0
                        )
                        if not isinstance(rpc_res, dict):
                            self._send_json(504, {"ok": False, "error": "远程设备无响应，请确认对方在线"})
                            return
                        st = int(rpc_res.get("status") or 200)
                        rb = rpc_res.get("body")
                        self._send_json(st, rb if isinstance(rb, dict) else {"ok": st < 400})
                        return

                if path == "/api/channels/email/inboxes/save":
                    import time as _t

                    addr = str(body.get("email") or "").strip()
                    if not addr:
                        self._send_json(400, {"ok": False, "error": "请填写收件邮箱地址"})
                        return
                    preset_key = str(body.get("mail_preset") or "")
                    mp = MAIL_PRESETS.get(preset_key, {}) if preset_key else {}
                    imap_host = str(body.get("imap_host") or mp.get("imap_host") or "").strip()
                    imap_port = int(body.get("imap_port") or mp.get("imap_port") or 993)
                    label = str(body.get("label") or addr.split("@")[0]).strip()
                    iid = str(body.get("id") or f"inbox:{int(_t.time() * 1000) % 1000000}")
                    raw_list = list(store.get("email_inboxes") or [])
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
                    store.put("email_inboxes", raw_list)
                    # Also sync primary config.toml if password + imap_host provided and no primary yet
                    if home is not None and body.get("password") and imap_host:
                        from tomcat.config import load_config

                        cur_cfg = load_config(home=home)
                        if not cur_cfg.mail.imap_user or cur_cfg.mail.imap_user.lower() == addr.lower():
                            apply_web_setup(
                                home,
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
                    self._send_json(200, {"ok": True, "inbox": entry})
                    return
                if path == "/api/channels/email/inboxes/toggle":
                    iid = str(body.get("id") or "").strip()
                    enabled = bool(body.get("enabled", True))
                    raw_list = list(store.get("email_inboxes") or [])
                    found = False
                    for x in raw_list:
                        if isinstance(x, dict) and str(x.get("id")) == iid:
                            x["enabled"] = enabled
                            found = True
                    if not found and iid == "inbox:primary":
                        from tomcat.config import load_config

                        c0 = load_config(home=home) if home else config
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
                    store.put("email_inboxes", raw_list)
                    self._send_json(200, {"ok": True, "id": iid, "enabled": enabled})
                    return
                if path == "/api/channels/email/inboxes/delete":
                    iid = str(body.get("id") or "").strip()
                    raw_list = [x for x in (store.get("email_inboxes") or []) if not (isinstance(x, dict) and str(x.get("id")) == iid)]
                    store.put("email_inboxes", raw_list)
                    self._send_json(200, {"ok": True})
                    return
                if path == "/api/channels/email/targets/save":
                    import time as _t

                    addr = str(body.get("email") or "").strip()
                    if not addr:
                        self._send_json(400, {"ok": False, "error": "请填写提醒接收邮箱地址"})
                        return
                    tid = str(body.get("id") or f"target:{int(_t.time() * 1000) % 1000000}")
                    preset_key = str(body.get("mail_preset") or "")
                    mp = MAIL_PRESETS.get(preset_key, {}) if preset_key else {}
                    raw_list = list(store.get("email_targets") or [])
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
                    store.put("email_targets", raw_list)
                    self._send_json(200, {"ok": True, "target": entry})
                    return
                if path == "/api/channels/email/targets/toggle":
                    tid = str(body.get("id") or "").strip()
                    enabled = bool(body.get("enabled", True))
                    raw_list = list(store.get("email_targets") or [])
                    found = False
                    for x in raw_list:
                        if isinstance(x, dict) and str(x.get("id")) == tid:
                            x["enabled"] = enabled
                            found = True
                    if not found and tid == "target:primary":
                        from tomcat.config import load_config

                        c0 = load_config(home=home) if home else config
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
                    store.put("email_targets", raw_list)
                    self._send_json(200, {"ok": True, "id": tid, "enabled": enabled})
                    return
                if path == "/api/channels/email/targets/delete":
                    tid = str(body.get("id") or "").strip()
                    raw_list = [x for x in (store.get("email_targets") or []) if not (isinstance(x, dict) and str(x.get("id")) == tid)]
                    store.put("email_targets", raw_list)
                    self._send_json(200, {"ok": True})
                    return
                if path == "/api/outputs/html/config":
                    max_items = max(10, min(1000, int(body.get("max_items") or 200)))
                    store.put("html_digest_config", {"max_items": max_items})
                    self._send_json(200, {"ok": True, "max_items": max_items})
                    return
                if path == "/api/channels/email/save":
                    if home is None:
                        self._send_json(400, {"ok": False, "error": "home not configured"})
                        return
                    from tomcat.config import load_config

                    preset_key = str(body.get("mail_preset") or "icloud")
                    email_addr = str(body.get("email") or "").strip()
                    password = str(body.get("password") or "").strip()
                    if not email_addr:
                        self._send_json(400, {"ok": False, "error": "请填写邮箱地址"})
                        return
                    cur_cfg = load_config(home=home)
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
                    apply_web_setup(home, payload)
                    if switchboard is not None:
                        switchboard.set_enabled("email", True)
                    cur_in = store.get("input_switches")
                    in_map = dict(cur_in) if isinstance(cur_in, dict) else {}
                    in_map["email"] = True
                    store.put("input_switches", in_map)
                    self._send_json(200, {"ok": True, "email": email_addr})
                    return
                if path == "/api/channels/email/test":
                    from tomcat.config import Config, MailConfig, PathsConfig, load_config
                    from tomcat.doctor import _probe_imap, _probe_smtp

                    base_cfg = load_config(home=home) if home else config
                    preset_key = str(body.get("mail_preset") or "")
                    mp = MAIL_PRESETS.get(preset_key, {}) if preset_key else {}
                    email_addr = str(body.get("email") or (base_cfg.mail.email_to if base_cfg else "")).strip()
                    smtp_host = str(body.get("smtp_host") or mp.get("smtp_host") or (base_cfg.mail.smtp_host if base_cfg else "")).strip()
                    smtp_port = int(body.get("smtp_port") or mp.get("smtp_port") or (base_cfg.mail.smtp_port if base_cfg else 465))
                    smtp_ssl = bool(mp["smtp_ssl"]) if "smtp_ssl" in mp else (smtp_port == 465)
                    imap_host = str(body.get("imap_host") or mp.get("imap_host") or (base_cfg.mail.imap_host if base_cfg else "")).strip()
                    imap_port = int(body.get("imap_port") or mp.get("imap_port") or 993)
                    raw_pw = str(body.get("password") or "").strip()

                    import os as _os
                    tmp_env = "ONLYWHEN_TMP_MAIL_TEST_PW"
                    if raw_pw:
                        _os.environ[tmp_env] = raw_pw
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
                        test_cfg = Config(paths=PathsConfig.from_home(home or Path.cwd()), mail=test_mail)
                        smtp_res = _probe_smtp(test_cfg)
                        imap_res = _probe_imap(test_cfg)
                    finally:
                        _os.environ.pop(tmp_env, None)
                    self._send_json(200, {"ok": bool(smtp_res.get("ok") or imap_res.get("ok")), "smtp": smtp_res, "imap": imap_res})
                    return
                if path == "/api/hosts/select":
                    from tomcat.relay import PAIRING_META_KEY

                    target_id = str(body.get("id") or "local").strip()
                    saved = _load_saved_hosts()
                    if target_id == "local":
                        store.put("selected_host_id", "local")
                        local_share = store.get("local_share_pairing")
                        store.put(PAIRING_META_KEY, local_share if isinstance(local_share, dict) else None)
                        self._send_json(200, {"ok": True, "selected": "local", "kind": "local", **_build_hosts_payload()})
                        return
                    target = next((h for h in saved if h["id"] == target_id), None)
                    if not target:
                        self._send_json(404, {"ok": False, "error": f"未找到设备：{target_id}"})
                        return
                    store.put("selected_host_id", target_id)
                    if target.get("kind") == "relay" and target.get("room_id") and target.get("secret"):
                        store.put(
                            PAIRING_META_KEY,
                            {
                                "room_id": target["room_id"],
                                "secret": target["secret"],
                                "relay_url": target.get("relay_url") or "",
                                "direct_url": target.get("direct_url") or "",
                                "role": "companion",
                            },
                        )
                    self._send_json(
                        200,
                        {
                            "ok": True,
                            "selected": target_id,
                            "kind": target.get("kind", "relay"),
                            "direct_url": target.get("direct_url") or "",
                            "token": target.get("token") or "",
                            **_build_hosts_payload(),
                        },
                    )
                    return
                if path == "/api/hosts/add":
                    import time as _t
                    from urllib.parse import parse_qs, urlparse

                    from tomcat.relay import PAIRING_META_KEY

                    uri = str(body.get("link_uri") or "").strip()
                    name = str(body.get("name") or "").strip()
                    direct_url = str(body.get("direct_url") or "").strip()
                    token = str(body.get("token") or "").strip()
                    room = str(body.get("room_id") or "").strip()
                    secret = str(body.get("secret") or "").strip()
                    relay_url = str(body.get("relay_url") or "").strip()

                    if uri.startswith("onlywhen://"):
                        qs = parse_qs(urlparse(uri).query)
                        room = (qs.get("room") or [room])[0]
                        secret = (qs.get("secret") or [secret])[0]
                        relay_url = (qs.get("relay") or [relay_url])[0]
                        direct_url = (qs.get("direct") or [direct_url])[0]

                    is_relay = bool(room and secret)
                    if not is_relay and not direct_url:
                        self._send_json(400, {"ok": False, "error": "请填写完整的配对码或服务器地址"})
                        return

                    saved = _load_saved_hosts()
                    hid = f"host:{room[:8]}" if is_relay else f"host:srv_{int(_t.time()) % 100000}"
                    entry = {
                        "id": hid,
                        "name": name or (f"远端设备 ({room[:6]})" if is_relay else direct_url.replace("https://", "").replace("http://", "")[:24]),
                        "kind": "relay" if is_relay else "direct",
                        "room_id": room,
                        "secret": secret,
                        "relay_url": relay_url,
                        "direct_url": direct_url,
                        "token": token,
                    }
                    saved = [h for h in saved if h["id"] != hid]
                    saved.append(entry)
                    store.put("saved_hosts", saved)
                    if body.get("activate", True):
                        store.put("selected_host_id", hid)
                        if is_relay:
                            store.put(
                                PAIRING_META_KEY,
                                {
                                    "room_id": room,
                                    "secret": secret,
                                    "relay_url": relay_url,
                                    "direct_url": direct_url,
                                    "role": "companion",
                                },
                            )
                    self._send_json(200, {"ok": True, "host": entry, **_build_hosts_payload()})
                    return
                if path == "/api/hosts/rename":
                    hid = str(body.get("id") or "").strip()
                    new_name = str(body.get("name") or "").strip()
                    if not hid or not new_name:
                        self._send_json(400, {"ok": False, "error": "id and name are required"})
                        return
                    saved = _load_saved_hosts()
                    for h in saved:
                        if h["id"] == hid:
                            h["name"] = new_name
                    store.put("saved_hosts", saved)
                    self._send_json(200, {"ok": True, **_build_hosts_payload()})
                    return
                if path == "/api/hosts/remove":
                    from tomcat.relay import PAIRING_META_KEY

                    hid = str(body.get("id") or "").strip()
                    saved = [h for h in _load_saved_hosts() if h["id"] != hid]
                    store.put("saved_hosts", saved)
                    if str(store.get("selected_host_id") or "") == hid:
                        store.put("selected_host_id", "local")
                        local_share = store.get("local_share_pairing")
                        store.put(PAIRING_META_KEY, local_share if isinstance(local_share, dict) else None)
                    self._send_json(200, {"ok": True, **_build_hosts_payload()})
                    return
                if path == "/api/link/init":
                    import secrets as _sec
                    from urllib.parse import urlencode

                    from tomcat.relay import PAIRING_META_KEY

                    relay_url = str(body.get("relay_url") or "").strip()
                    direct_url = str(body.get("direct_url") or "").strip()
                    if not relay_url and not direct_url:
                        self._send_json(400, {"ok": False, "error": "请填写自建中继地址或局域网直连地址"})
                        return
                    existing_share = store.get("local_share_pairing")
                    if isinstance(existing_share, dict) and existing_share.get("room_id") and existing_share.get("secret"):
                        rec = {**existing_share, "relay_url": relay_url, "direct_url": direct_url, "role": "brain"}
                    else:
                        rec = {
                            "room_id": _sec.token_hex(8),
                            "secret": _sec.token_hex(16),
                            "relay_url": relay_url,
                            "direct_url": direct_url,
                            "role": "brain",
                        }
                    # Save local sharing separately so it NEVER overwrites an active remote host selection!
                    store.put("local_share_pairing", rec)
                    if str(store.get("selected_host_id") or "local") == "local":
                        store.put(PAIRING_META_KEY, rec)
                    params = {"room": rec["room_id"], "secret": rec["secret"]}
                    if rec["relay_url"]:
                        params["relay"] = rec["relay_url"]
                    if rec["direct_url"]:
                        params["direct"] = rec["direct_url"]
                    link_uri = "onlywhen://link?" + urlencode(params)
                    self._send_json(200, {"ok": True, "link_uri": link_uri, "room_id": rec["room_id"]})
                    return
                if path == "/api/link/join":
                    from urllib.parse import parse_qs, urlparse

                    from tomcat.relay import join_pairing

                    uri = str(body.get("link_uri") or "").strip()
                    room = str(body.get("room_id") or "").strip()
                    secret = str(body.get("secret") or "").strip()
                    relay_url = str(body.get("relay_url") or "").strip()
                    direct_url = str(body.get("direct_url") or "").strip()
                    name = str(body.get("name") or "").strip()
                    if uri.startswith("onlywhen://"):
                        parsed = urlparse(uri)
                        qs = parse_qs(parsed.query)
                        room = (qs.get("room") or [room])[0]
                        secret = (qs.get("secret") or [secret])[0]
                        relay_url = (qs.get("relay") or [relay_url])[0]
                        direct_url = (qs.get("direct") or [direct_url])[0]
                    if not room or not secret:
                        self._send_json(400, {"ok": False, "error": "连接码格式无效，请粘贴完整的 onlywhen://link?... 连接码"})
                        return
                    rec = join_pairing(store, room_id=room, secret=secret, relay_url=relay_url, direct_url=direct_url, role="companion")
                    hid = f"host:{room[:8]}"
                    saved = [h for h in _load_saved_hosts() if h["id"] != hid]
                    saved.append(
                        {
                            "id": hid,
                            "name": name or f"远端设备 ({room[:6]})",
                            "kind": "relay",
                            "room_id": room,
                            "secret": secret,
                            "relay_url": relay_url,
                            "direct_url": direct_url,
                            "token": "",
                        }
                    )
                    store.put("saved_hosts", saved)
                    store.put("selected_host_id", hid)
                    self._send_json(200, {"ok": True, "room_id": rec["room_id"], "relay_url": rec["relay_url"], **_build_hosts_payload()})
                    return
                if path == "/api/link/disconnect":
                    from tomcat.relay import PAIRING_META_KEY

                    store.put("selected_host_id", "local")
                    local_share = store.get("local_share_pairing")
                    store.put(PAIRING_META_KEY, local_share if isinstance(local_share, dict) else None)
                    self._send_json(200, {"ok": True, **_build_hosts_payload()})
                    return
                if path == "/api/setup/install-service":
                    if home is None:
                        self._send_json(400, {"ok": False, "error": "home not configured"})
                        return
                    res = install_services(home, dry_run=bool(body.get("dry_run", False)))
                    self._send_json(200 if res.get("ok") else 400, res)
                    return
                self._send_json(404, {"ok": False, "error": "unknown api endpoint"})
            except Exception as exc:
                self._send_json(400, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})

    return ActionHandler


class _ReusableHTTPServer(ThreadingHTTPServer):
    allow_reuse_address = True
    _runtime_file: Path | None = None

    def server_close(self) -> None:
        rf = getattr(self, "_runtime_file", None)
        if rf is not None:
            try:
                if rf.is_file():
                    data = json.loads(rf.read_text(encoding="utf-8"))
                    if data.get("pid") == os.getpid():
                        rf.unlink(missing_ok=True)
            except Exception:
                pass
        super().server_close()


def discover_running_server(home: Path | None = None) -> dict[str, Any] | None:
    """Discover a live OnlyWhen action-server from ``<home>/runtime.json`` (or fallback 18790 for default home)."""
    from tomcat.config import DEFAULT_ONLYWHEN_HOME, resolve_home

    h = resolve_home(home)
    candidates: list[dict[str, Any]] = []
    rf = h / "runtime.json"
    if rf.is_file():
        try:
            data = json.loads(rf.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("base_url"):
                candidates.append(data)
        except Exception:
            pass
    if h == DEFAULT_ONLYWHEN_HOME.resolve():
        candidates.append({"base_url": "http://127.0.0.1:18790", "port": 18790, "host": "127.0.0.1"})
    for cand in candidates:
        base = str(cand.get("base_url") or "").rstrip("/")
        if not base:
            continue
        try:
            req = urllib.request.Request(f"{base}/health", method="GET")
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status == 200:
                    return {**cand, "base_url": base}
        except Exception:
            continue
    return None


def serve_actions(
    host: str,
    port: int,
    store: Store,
    tokens: ActionTokenService,
    *,
    reminders: ReminderService | None = None,
    timers: TimerService | None = None,
    memory_path: Path | None = None,
    state_dir: Path | None = None,
    home: Path | None = None,
    tz: dt.timezone = dt.timezone(dt.timedelta(hours=8)),
    demo_inbox: list[dict[str, Any]] | None = None,
    switchboard: Any | None = None,
    plugins: Any | None = None,
    config: Any | None = None,
    logger: logging.Logger | None = None,
) -> ThreadingHTTPServer:
    handler = make_handler(
        store,
        tokens,
        reminders=reminders,
        timers=timers,
        memory_path=memory_path,
        state_dir=state_dir,
        home=home,
        tz=tz,
        demo_inbox=demo_inbox,
        switchboard=switchboard,
        plugins=plugins,
        config=config,
        logger=logger,
    )
    srv = _ReusableHTTPServer((host, port), handler)
    if home is not None:
        try:
            actual_port = int(srv.server_address[1])
            rf = Path(home) / "runtime.json"
            rf.parent.mkdir(parents=True, exist_ok=True)
            rf.write_text(
                json.dumps(
                    {
                        "pid": os.getpid(),
                        "host": host,
                        "port": actual_port,
                        "base_url": f"http://127.0.0.1:{actual_port}",
                        "home": str(Path(home).resolve()),
                        "started_at": int(time.time()),
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )
            srv._runtime_file = rf
        except Exception:
            pass
    return srv
