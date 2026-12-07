"""Local Headless HTTP API & SSE server for OnlyWhen Desktop (Tauri) and signed email buttons."""

from __future__ import annotations

import datetime as dt
import html
import json
import logging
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

    timer_svc = timers or TimerService(store, tz)
    companion_engine = CompanionEngine()

    def _relay_control(cmd: str, payload: dict[str, Any]) -> bool:
        import threading as _th

        from tomcat.relay import RelayClient, get_pairing

        pairing = get_pairing(store)
        if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
            # Optimistically mirror WeChat account CRUD into local remote_overview cache
            if cmd in ("wechat_account_save", "wechat_account_delete"):
                snap = store.get("remote_overview")
                if isinstance(snap, dict) and isinstance(snap.get("channels"), dict):
                    wx = snap["channels"].get("wechat")
                    if isinstance(wx, dict):
                        accts = [a for a in (wx.get("accounts") or []) if str(a.get("id")) != str(payload.get("id"))]
                        if cmd == "wechat_account_save":
                            accts.append(
                                {
                                    "id": str(payload.get("id")),
                                    "label": str(payload.get("label") or payload.get("id")),
                                    "device": str(payload.get("device") or ""),
                                    "status": "pending",
                                    "last_seen_text": "等待消息",
                                }
                            )
                        wx["accounts"] = accts
                        store.put("remote_overview", snap)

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

    def _find_plugin(plugin_id: str) -> Any | None:
        for p in (plugins or ()):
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

    def _build_harnesses_payload(cfg_obj: Any) -> dict[str, Any]:
        from tomcat.harness.catalog import API_ENGINE_PRESETS, CLI_ENGINE_META, describe_model_type
        from tomcat.harness.registry import summarize_harnesses

        active_ov = store.get("harness_override")
        ov_str = str(active_ov) if isinstance(active_ov, str) and active_ov else None
        raw_models = store.get("harness_models")
        model_map = dict(raw_models) if isinstance(raw_models, dict) else {}
        raw_vis = store.get("harness_vision")
        vis_map = dict(raw_vis) if isinstance(raw_vis, dict) else {}
        raw_custom = store.get("custom_engines")
        custom_list = list(raw_custom) if isinstance(raw_custom, list) else []
        raw_direct = store.get("direct_override")
        direct_ov = dict(raw_direct) if isinstance(raw_direct, dict) else {}

        base_sum = summarize_harnesses(
            cfg_obj,
            active_override=ov_str if (ov_str and not ov_str.startswith("custom:")) else None,
        )
        active_name = ov_str if (ov_str and ov_str.startswith("custom:")) else base_sum["active"]

        enriched: list[dict[str, Any]] = []
        for h in base_sum.get("harnesses") or []:
            name = str(h.get("name") or "")
            meta = CLI_ENGINE_META.get(name, {})
            cur_model = str(model_map.get(name) or "")
            if not cur_model:
                if name == "direct-api":
                    cur_model = str(direct_ov.get("model") or cfg_obj.model.model or "")
                else:
                    cur_model = str(cfg_obj.harness.model or (meta.get("models") or [{}])[0].get("id") or "")
            vis_ov = vis_map.get(name) if name in vis_map else None
            vis, m_type, m_desc = describe_model_type(cur_model, vis_ov)
            item = {
                **h,
                "kind": meta.get("kind", "cli"),
                "tagline": meta.get("tagline", ""),
                "model": cur_model,
                "supports_vision": vis,
                "model_type": m_type,
                "model_type_desc": m_desc,
                "models": meta.get("models") or [],
                "install_hint": meta.get("install_hint", ""),
                "can_install": bool(meta.get("install_cmd")),
                "custom": False,
            }
            if name == "direct-api":
                item["base_url"] = str(direct_ov.get("base_url") or cfg_obj.model.base_url or "")
                item["has_api_key"] = bool(direct_ov.get("api_key") or cfg_obj.model.api_key)
                if item["has_api_key"]:
                    item["authenticated"] = True
            enriched.append(item)

        for c in custom_list:
            if not isinstance(c, dict) or not c.get("id"):
                continue
            cid = f"custom:{c['id']}"
            cm = str(c.get("model") or "")
            vis, m_type, m_desc = describe_model_type(cm, c.get("supports_vision"))
            enriched.append(
                {
                    "name": cid,
                    "custom_id": str(c["id"]),
                    "label": str(c.get("label") or c["id"]),
                    "installed": True,
                    "authenticated": bool(c.get("base_url") and cm),
                    "binary_path": str(c.get("base_url") or ""),
                    "version": cm,
                    "detail": f"{cm} @ {c.get('base_url') or ''}",
                    "kind": "api",
                    "tagline": str(c.get("tagline") or "自定义 OpenAI 兼容模型接口"),
                    "model": cm,
                    "base_url": str(c.get("base_url") or ""),
                    "has_api_key": bool(c.get("api_key")),
                    "supports_vision": vis,
                    "model_type": m_type,
                    "model_type_desc": m_desc,
                    "models": [
                        {"id": m, "type": describe_model_type(m)[1], "vision": describe_model_type(m)[0], "desc": describe_model_type(m)[2]}
                        for m in (c.get("models") or ([cm] if cm else []))
                    ],
                    "install_hint": "",
                    "can_install": False,
                    "custom": True,
                }
            )

        active_entry = next((x for x in enriched if x["name"] == active_name), None)
        return {
            "active": active_name,
            "active_label": (active_entry or {}).get("label") or active_name,
            "active_model": (active_entry or {}).get("model") or "",
            "active_vision": bool((active_entry or {}).get("supports_vision", False)),
            "active_model_type": (active_entry or {}).get("model_type") or "纯文本",
            "dream_active": base_sum.get("dream_active"),
            "configured_provider": base_sum.get("configured_provider"),
            "harnesses": enriched,
            "presets": API_ENGINE_PRESETS,
        }

    def _resolve_fast_runner(cfg_obj: Any) -> tuple[Any, str | None, bool, str]:
        """Return ``(runner, model_override, supports_vision, engine_label)`` for fast-lane chat."""
        from tomcat.config import ModelConfig
        from tomcat.harness.direct import DirectAPIHarness
        from tomcat.harness.registry import resolve_harness

        payload = _build_harnesses_payload(cfg_obj)
        active = str(payload.get("active") or "direct-api")
        entry = next((x for x in payload["harnesses"] if x["name"] == active), None)
        if entry and entry.get("custom"):
            raw_custom = store.get("custom_engines") or []
            cobj = next((c for c in raw_custom if isinstance(c, dict) and f"custom:{c.get('id')}" == active), None)
            if cobj:
                mcfg = ModelConfig(
                    backend="openai",
                    base_url=str(cobj.get("base_url") or ""),
                    model=str(cobj.get("model") or ""),
                    api_key_inline=str(cobj.get("api_key") or ""),
                    api_key_env="",
                )
                return DirectAPIHarness(mcfg), mcfg.model, bool(entry["supports_vision"]), str(entry["label"])

        if active == "direct-api" or (entry is None and (cfg_obj.model.base_url or cfg_obj.model.model)):
            raw_direct = store.get("direct_override")
            dov = dict(raw_direct) if isinstance(raw_direct, dict) else {}
            mcfg = ModelConfig(
                backend="openai",
                base_url=str(dov.get("base_url") or cfg_obj.model.base_url or ""),
                model=str(dov.get("model") or (entry or {}).get("model") or cfg_obj.model.model or ""),
                api_key_inline=str(dov.get("api_key") or cfg_obj.model.api_key or ""),
                api_key_env=cfg_obj.model.api_key_env,
            )
            return DirectAPIHarness(mcfg), mcfg.model, bool((entry or {}).get("supports_vision", False)), str((entry or {}).get("label") or "Direct API")

        runner = resolve_harness(cfg_obj, role="judge", override_provider=active)
        m_ov = str((entry or {}).get("model") or "").strip() or None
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
        from tomcat.plugins.wechat import build_wechat_setup_prompt, list_wechat_accounts

        cfg_obj = load_config(home=home) if home else config
        mcfg = cfg_obj.mail if cfg_obj is not None else None
        host_str = mcfg.action_host if mcfg else "127.0.0.1"
        port_num = mcfg.action_port if mcfg else 18790
        ingest_url = f"http://{host_str}:{port_num}/api/events/ingest"
        host_label = cfg_obj.persona.host_name if cfg_obj is not None else ""

        email_accounts: list[dict[str, Any]] = []
        if mcfg and mcfg.imap_host and mcfg.imap_user:
            email_accounts.append(
                {
                    "id": f"imap:{mcfg.imap_user}",
                    "label": mcfg.imap_user,
                    "role": "收件 IMAP",
                    "device": host_label,
                    "status": "online",
                    "detail": mcfg.imap_host,
                }
            )
        if mcfg and mcfg.smtp_host and (mcfg.email_to or mcfg.smtp_user):
            out_addr = mcfg.email_to or mcfg.smtp_user
            email_accounts.append(
                {
                    "id": f"smtp:{out_addr}",
                    "label": out_addr,
                    "role": "发件 SMTP",
                    "device": host_label,
                    "status": "online",
                    "detail": mcfg.smtp_host,
                }
            )

        wx_cfg = cfg_obj.plugins.get("wechat", {}) if cfg_obj is not None else {}
        wx_accounts = list_wechat_accounts(store, wx_cfg)
        for a in wx_accounts:
            if not a.get("device") and host_label:
                a["device"] = host_label
        wx_prompt = build_wechat_setup_prompt(ingest_url, accounts=wx_accounts)
        return {
            "email": {
                "config_mode": "form",
                "configured": bool(email_accounts),
                "address": mcfg.email_to if mcfg else "",
                "imap_user": mcfg.imap_user if mcfg else "",
                "smtp_host": mcfg.smtp_host if mcfg else "",
                "smtp_port": mcfg.smtp_port if mcfg else 465,
                "imap_host": mcfg.imap_host if mcfg else "",
                "accounts": email_accounts,
            },
            "wechat": {
                "config_mode": "prompt",
                "ingest_url": ingest_url,
                "configured": bool(wx_cfg.get("enabled", False) or wx_accounts),
                "accounts": wx_accounts,
                "setup_prompt": wx_prompt,
            },
        }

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
            if not _is_direct_localhost(self):
                self._send(403, render_page("仅限本机访问", "本地控制台禁止通过公网隧道访问。", ok=False))
                return False
            return True

        def _require_local_or_link(self) -> bool:
            """Allow direct localhost OR authenticated remote paired client (Bearer link_secret)."""
            if _is_direct_localhost(self):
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

                raw_inst = store.get("installed_plugins")
                inst_set = {str(x) for x in raw_inst} if isinstance(raw_inst, list) else set()
                inst_set.update({"email", "wechat"})
                for p in (plugins or ()):
                    if getattr(p, "name", "") not in {"rss_digest", "github_inbox", "github_trending", "wangda", "cert"}:
                        inst_set.add(p.name)
                in_ov = store.get("input_switches")
                in_map = in_ov if isinstance(in_ov, dict) else {}
                en_set = {k for k, v in in_map.items() if v}
                self._send_json(200, {"ok": True, "plugins": list_marketplace(installed_ids=inst_set, enabled_ids=en_set)})
                return
            if path.startswith("/api/plugins/"):
                if not self._require_local():
                    return
                parts = path.split("/", 4)
                if len(parts) < 5 or not parts[4]:
                    self._send_json(404, {"ok": False, "error": "plugin action required"})
                    return
                pid, action = parts[3], parts[4]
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
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "mode": str(store.get("pet_mode") or "silent"),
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
                private_builtins = {"rss_digest", "github_inbox", "github_trending", "wangda", "cert"}
                raw_inst = store.get("installed_plugins")
                installed_extra = {str(x) for x in raw_inst} if isinstance(raw_inst, list) else set()
                seen_names = {"email"}
                for p in (plugins or ()):
                    if p.name in private_builtins and p.name not in installed_extra:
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
            if path == "/api/channels/config":
                if not self._require_local():
                    return
                from tomcat.plugins.wechat import build_wechat_setup_prompt
                from tomcat.relay import get_pairing

                pairing = get_pairing(store)
                remote_snap = store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
                local_ch = _build_local_channels()
                remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None
                eff_email = (remote_ch.get("email") if isinstance(remote_ch, dict) and remote_ch.get("email") else local_ch["email"])
                eff_wx = dict(remote_ch.get("wechat") if isinstance(remote_ch, dict) and remote_ch.get("wechat") else local_ch["wechat"])
                # Always keep local ingest URL on Companion so local Mac agents can push directly
                eff_wx["ingest_url"] = local_ch["wechat"]["ingest_url"]
                eff_wx["setup_prompt"] = build_wechat_setup_prompt(
                    eff_wx["ingest_url"], accounts=eff_wx.get("accounts") or []
                )
                self._send_json(
                    200,
                    {
                        "ok": True,
                        "mail_presets": MAIL_PRESETS,
                        "email": eff_email,
                        "wechat": eff_wx,
                        "link": {
                            "paired": bool(pairing),
                            "role": pairing.get("role") if pairing else "",
                            "relay_url": pairing.get("relay_url") if pairing else "https://onlywhen-relay.cnatom.workers.dev",
                            "room_id": pairing.get("room_id") if pairing else "",
                        },
                    },
                )
                return
            if path == "/api/setup/presets":
                if not self._require_local():
                    return
                configured = bool(home and (home / "config" / "config.toml").is_file())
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
                        "loops": store.loops(include_snoozed=True),
                        "closed_loops": store.list_closed_loops(limit=50),
                        "timers": timer_svc.list(limit=50),
                        "decisions": decisions,
                        "memory": mem_text,
                        "demo_inbox": demo_inbox or [],
                        "feed": feed_items,
                        "focus": companion_engine.get_status(),
                        "channels": _build_local_channels(),
                        "outputs": switchboard.list_outputs() if switchboard is not None else [],
                        "pet_messages": store.list_pet_messages(limit=80),
                        "harnesses": _build_harnesses_payload(config) if config is not None else None,
                    },
                )
                return
            if not path.startswith("/a/"):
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

                    pid = str(body.get("id") or "").strip()
                    pkg = str(body.get("package") or "").strip()
                    code, resp = install_marketplace_plugin(pid, package=pkg, store=store)
                    self._send_json(code, resp)
                    return
                if path.startswith("/api/plugins/"):
                    parts = path.split("/", 4)
                    if len(parts) < 5 or not parts[4]:
                        self._send_json(404, {"ok": False, "error": "plugin action required"})
                        return
                    pid, action = parts[3], parts[4]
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

                    mode = "companion" if str(body.get("mode") or "").lower() == "companion" else "silent"
                    store.put("pet_mode", mode)
                    get_pet_broker().set_state("waving", mode=mode)
                    _relay_control("pet_mode", {"mode": mode})
                    self._send_json(200, {"ok": True, "mode": mode})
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

                                def _call_runner(model_arg: str | None) -> str:
                                    if clean_data_uris and hasattr(runner, "run"):
                                        try:
                                            return runner.run(sys_p, ctx_block, budget=25, model=model_arg, images=clean_data_uris).strip()
                                        except TypeError:
                                            return runner.run(sys_p, ctx_block, budget=25, model=model_arg).strip()
                                    return runner.run(sys_p, ctx_block, budget=20, model=model_arg).strip()

                                try:
                                    raw_out = _call_runner(m_ov)
                                except Exception as first_exc:
                                    base_m = str(cfg_obj.model.model or "").strip() or None
                                    if m_ov and base_m and m_ov != base_m:
                                        log.warning("pet_reply_model_override_failed model=%s err=%s; retrying base=%s", m_ov, first_exc, base_m)
                                        raw_out = _call_runner(base_m)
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

                    source = str(body.get("source") or "wechat").strip()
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
                    if source == "wechat":
                        from tomcat.plugins.wechat import record_wechat_account_seen

                        record_wechat_account_seen(
                            store,
                            account_id=account or "default",
                            label=account_label,
                            device=device,
                            now=now_ts,
                        )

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

                    if body.get("urgent") or (pet_mode == "companion" and should_speak):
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
                                try:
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
                                        raw_out = runner.run(sys_p, usr_p, budget=15, model=m_ov).strip()
                                    except Exception as first_exc:
                                        base_m = str(config.model.model or "").strip() or None
                                        if m_ov and base_m and m_ov != base_m:
                                            log.warning("companion_model_override_failed model=%s err=%s; retrying base=%s", m_ov, first_exc, base_m)
                                            raw_out = runner.run(sys_p, usr_p, budget=15, model=base_m).strip()
                                        else:
                                            raise
                                    reply = raw_out.splitlines()[0][:120] if raw_out else ""
                                    _emit_pet(bubble_title, reply or str(last_ev.get("text") or "")[:120], "waving", "urgent" if is_urg else "normal", quote_obj)
                                except Exception as exc:
                                    log.warning("companion_whisper_failed err=%s", exc)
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
                if path == "/api/harnesses/use":
                    from tomcat.harness.registry import BUILT_IN_HARNESSES, normalize_harness_name

                    raw_prov = str(body.get("provider") or "").strip()
                    norm = raw_prov if raw_prov.startswith("custom:") else normalize_harness_name(raw_prov)
                    if norm != "auto" and not norm.startswith("custom:") and norm not in BUILT_IN_HARNESSES:
                        self._send_json(400, {"ok": False, "error": f"unknown harness: {norm}"})
                        return
                    store.put("harness_override", norm)
                    if _relay_control("harness_use", {"provider": norm}):
                        snap = store.get("remote_overview")
                        if isinstance(snap, dict) and isinstance(snap.get("harnesses"), dict):
                            snap["harnesses"]["active"] = norm
                            h_item = next((x for x in (snap["harnesses"].get("harnesses") or []) if x.get("name") == norm), None)
                            if h_item:
                                snap["harnesses"]["active_label"] = h_item.get("label") or norm
                                snap["harnesses"]["active_vision"] = bool(h_item.get("supports_vision", False))
                                snap["harnesses"]["active_model"] = h_item.get("model") or ""
                            store.put("remote_overview", snap)
                    self._send_json(200, {"ok": True, "active": norm})
                    return
                if path == "/api/harnesses/model":
                    name = str(body.get("name") or "").strip()
                    model = str(body.get("model") or "").strip()
                    vis = body.get("supports_vision")
                    base_url = str(body.get("base_url") or "").strip()
                    api_key = str(body.get("api_key") or "").strip()
                    if not name:
                        self._send_json(400, {"ok": False, "error": "name is required"})
                        return
                    if name.startswith("custom:"):
                        cid = name[len("custom:") :]
                        raw_c = list(store.get("custom_engines") or [])
                        for item in raw_c:
                            if isinstance(item, dict) and str(item.get("id")) == cid:
                                if model:
                                    item["model"] = model
                                if base_url:
                                    item["base_url"] = base_url
                                if api_key:
                                    item["api_key"] = api_key
                                if isinstance(vis, bool):
                                    item["supports_vision"] = vis
                        store.put("custom_engines", raw_c)
                    else:
                        mm = dict(store.get("harness_models") or {})
                        if model:
                            mm[name] = model
                        store.put("harness_models", mm)
                        if isinstance(vis, bool):
                            vm = dict(store.get("harness_vision") or {})
                            vm[name] = vis
                            store.put("harness_vision", vm)
                        if name == "direct-api":
                            dov = dict(store.get("direct_override") or {})
                            if model:
                                dov["model"] = model
                            if base_url:
                                dov["base_url"] = base_url
                            if api_key:
                                dov["api_key"] = api_key
                            store.put("direct_override", dov)
                    _relay_control("harness_model", body)
                    self._send_json(200, {"ok": True, "name": name, "model": model})
                    return
                if path == "/api/harnesses/add":
                    import re as _re
                    import time as _t

                    label = str(body.get("label") or "").strip()
                    base_url = str(body.get("base_url") or "").strip()
                    api_key = str(body.get("api_key") or "").strip()
                    model = str(body.get("model") or "").strip()
                    supports_vision = bool(body.get("supports_vision", False))
                    if not label or not base_url or not model:
                        self._send_json(400, {"ok": False, "error": "请填写引擎名称、Base URL 和模型名"})
                        return
                    slug = _re.sub(r"[^a-z0-9_-]+", "-", label.lower()).strip("-") or f"eng-{int(_t.time())}"
                    cid = f"{slug}-{int(_t.time()) % 10000}"
                    raw_c = list(store.get("custom_engines") or [])
                    entry = {
                        "id": cid,
                        "label": label,
                        "base_url": base_url,
                        "api_key": api_key,
                        "model": model,
                        "supports_vision": supports_vision,
                        "models": body.get("models") if isinstance(body.get("models"), list) else [model],
                        "tagline": str(body.get("tagline") or "自定义 OpenAI 兼容接口"),
                    }
                    raw_c.append(entry)
                    store.put("custom_engines", raw_c)
                    if body.get("activate", True):
                        store.put("harness_override", f"custom:{cid}")
                    _relay_control("harness_add", entry)
                    self._send_json(200, {"ok": True, "name": f"custom:{cid}", "engine": entry})
                    return
                if path == "/api/harnesses/delete":
                    name = str(body.get("name") or "").strip()
                    cid = name[len("custom:") :] if name.startswith("custom:") else name
                    raw_c = [c for c in (store.get("custom_engines") or []) if not (isinstance(c, dict) and str(c.get("id")) == cid)]
                    store.put("custom_engines", raw_c)
                    if str(store.get("harness_override") or "") == f"custom:{cid}":
                        store.put("harness_override", "direct-api")
                    _relay_control("harness_delete", {"name": name})
                    self._send_json(200, {"ok": True})
                    return
                if path == "/api/harnesses/install":
                    from tomcat.harness.catalog import install_cli_engine

                    name = str(body.get("name") or "").strip()
                    code, resp = install_cli_engine(name)
                    self._send_json(code, resp)
                    return
                if path == "/api/harnesses/test":
                    from tomcat.config import load_config
                    from tomcat.harness.catalog import test_direct_engine

                    cfg_obj = config or load_config(home=home)
                    base_url = str(body.get("base_url") or cfg_obj.model.base_url or "").strip()
                    api_key = str(body.get("api_key") or cfg_obj.model.api_key or "").strip()
                    model = str(body.get("model") or cfg_obj.model.model or "").strip()
                    code, resp = test_direct_engine(base_url, api_key, model)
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
                if path == "/api/channels/wechat/install":
                    import shutil as _sh
                    import subprocess as _sp
                    import sys as _sys

                    pkg = str(body.get("package") or "").strip()
                    if not pkg or any(ch in pkg for ch in (";", "&", "|", "`", "$", "\n")):
                        self._send_json(400, {"ok": False, "error": "请输入有效的插件包名或 Git 仓库地址"})
                        return
                    uv_bin = _sh.which("uv")
                    cmd = (
                        [uv_bin, "pip", "install", "--python", _sys.executable, pkg]
                        if uv_bin
                        else [_sys.executable, "-m", "pip", "install", pkg]
                    )
                    proc = _sp.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
                    self._send_json(
                        200 if proc.returncode == 0 else 400,
                        {"ok": proc.returncode == 0, "output": (proc.stdout or proc.stderr or "").strip()[-400:]},
                    )
                    return
                if path == "/api/link/init":
                    from urllib.parse import urlencode

                    from tomcat.relay import init_pairing

                    relay_url = str(body.get("relay_url") or "https://onlywhen-relay.cnatom.workers.dev").strip()
                    direct_url = str(body.get("direct_url") or "").strip()
                    rec = init_pairing(store, relay_url=relay_url, direct_url=direct_url, role="brain")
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
                    if uri.startswith("onlywhen://"):
                        parsed = urlparse(uri)
                        qs = parse_qs(parsed.query)
                        room = (qs.get("room") or [room])[0]
                        secret = (qs.get("secret") or [secret])[0]
                        relay_url = (qs.get("relay") or [relay_url])[0]
                        direct_url = (qs.get("direct") or [direct_url])[0]
                    if not room or not secret:
                        self._send_json(400, {"ok": False, "error": "配对码格式无效，请粘贴完整的 onlywhen://link?... 配对串"})
                        return
                    rec = join_pairing(store, room_id=room, secret=secret, relay_url=relay_url, direct_url=direct_url, role="companion")
                    self._send_json(200, {"ok": True, "room_id": rec["room_id"], "relay_url": rec["relay_url"]})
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
    return _ReusableHTTPServer((host, port), handler)
