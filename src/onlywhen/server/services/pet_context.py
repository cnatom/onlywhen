"""Pet live-context assembly, media storage, and SECRETARY.md directive sync."""

from __future__ import annotations

import base64
import datetime as dt
import hashlib
import logging
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from onlywhen.server.context import ServerContext

log = logging.getLogger("onlywhen")


def media_dir(ctx: ServerContext) -> Path:
    base = ctx.state_dir or (ctx.home / ".state" if ctx.home else Path.cwd() / ".state")
    d = base / "media"
    d.mkdir(parents=True, exist_ok=True)
    return d


def save_media_data_uri(ctx: ServerContext, data_uri: str) -> str:
    raw = (data_uri or "").strip()
    if not raw.startswith("data:image/") or ";base64," not in raw:
        return raw
    head, b64_part = raw.split(";base64,", 1)
    ext = head.split("/", 1)[1].split(";", 1)[0].lower()
    if ext not in ("png", "jpeg", "jpg", "webp", "gif"):
        ext = "png"
    if ext == "jpeg":
        ext = "jpg"
    blob = base64.b64decode(b64_part)
    fname = f"img_{hashlib.sha1(blob).hexdigest()[:16]}.{ext}"
    (media_dir(ctx) / fname).write_bytes(blob)
    return f"/api/media/{fname}"


def append_secretary_memo(ctx: ServerContext, memo: str) -> None:
    """Persist a short user-confirmed status/cancellation note into SECRETARY.md."""
    clean = " ".join(str(memo or "").split()).strip()[:200]
    if not clean:
        return
    ctx.record_resolved_note(f"宠物对话确认：{clean}")
    if not ctx.memory_path:
        return
    try:
        ctx.memory_path.parent.mkdir(parents=True, exist_ok=True)
        existing = ctx.memory_path.read_text(encoding="utf-8", errors="replace") if ctx.memory_path.is_file() else ""
        if clean in existing:
            return
        header = "## 实时状态更新（宠物对话同步）"
        today = dt.date.today().isoformat()
        bullet = f"- {clean}（{today}）"
        if header in existing:
            idx = existing.index(header) + len(header)
            updated = existing[:idx] + "\n" + bullet + existing[idx:]
        else:
            sep = "\n\n" if existing.strip() else ""
            updated = f"{existing.rstrip()}{sep}{header}\n{bullet}\n"
        ctx.memory_path.write_text(updated, encoding="utf-8")
    except OSError as exc:
        log.warning("append_secretary_memo_failed err=%s", exc)


def build_pet_live_context(
    ctx: ServerContext,
    *,
    include_pet_chat: bool = True,
    runtime_engine: str = "",
    runtime_model: str = "",
) -> str:
    """Build unified ground-truth context shared by Pet Chat and Companion whispers."""
    sections: list[str] = []
    if runtime_engine or runtime_model:
        rt_parts = [p for p in (f"引擎：{runtime_engine}" if runtime_engine else "", f"模型：{runtime_model}" if runtime_model else "") if p]
        sections.append(
            f"【本轮真实运行环境（若历史对话提及其他引擎/模型，均以本轮为准）】\n{'，'.join(rt_parts)}"
        )
    mem = ""
    if ctx.memory_path and ctx.memory_path.is_file():
        mem = ctx.memory_path.read_text(encoding="utf-8", errors="replace")[:2200]
    sections.append(f"【长期记忆】\n{mem or '（暂无）'}")

    # Inject real OnlyWhen channel configuration so the pet never hallucinates host CLI tools (e.g. himalaya).
    try:
        local_ch = ctx.build_local_channels()
        ch_lines: list[str] = []
        em = local_ch.get("email") if isinstance(local_ch, dict) else None
        if isinstance(em, dict):
            inboxes = em.get("inboxes") or []
            targets = em.get("targets") or []
            if inboxes:
                ib_desc = "、".join(
                    f"{x.get('label') or x.get('email')}({x.get('email')}, {'监听开' if x.get('enabled', True) else '监听关'})"
                    for x in inboxes
                )
                ch_lines.append(f"- 邮箱收件箱：{ib_desc}")
            else:
                ch_lines.append("- 邮箱收件箱：未配置")
            if targets:
                tg_desc = "、".join(
                    f"{x.get('label') or x.get('email')}({x.get('email')}, {'已开启' if x.get('enabled', True) else '已关闭'})"
                    for x in targets
                )
                ch_lines.append(f"- 提醒邮箱：{tg_desc}")
            else:
                ch_lines.append("- 提醒邮箱：未配置")
        if isinstance(local_ch, dict):
            for ch_name, ch_val in local_ch.items():
                if ch_name in ("email", "html_digest") or not isinstance(ch_val, dict):
                    continue
                plug = ctx.find_plugin(ch_name, require_installed=False)
                if plug is None:
                    continue
                ch_label = getattr(plug, "label", "") or ch_name
                ch_accts = ch_val.get("accounts") or []
                if ch_accts:
                    desc = "、".join(
                        f"{x.get('label') or x.get('id')}({'已开启' if x.get('enabled', True) else '已暂停'})"
                        for x in ch_accts
                    )
                    ch_lines.append(f"- {ch_label}账号：{desc}")
                else:
                    ch_lines.append(f"- {ch_label}通道：已安装，暂未接入账号")
        if ch_lines:
            sections.append(
                "【OnlyWhen 当前真实通道配置（回答通道状态时必须严格以此为准，严禁引用或编造宿主电脑其他工具的配置）】\n"
                + "\n".join(ch_lines)
            )
    except Exception as exc:
        log.warning("build_pet_live_context_channels_failed: %s", exc)

    open_loops = ctx.store.list_open_loops(limit=20)
    if open_loops:
        ol_lines = [f"- [{lp['id']}] {lp['what']}" for lp in open_loops]
        sections.append("【当前待处理事项（仅这些仍未完成）】\n" + "\n".join(ol_lines))
    else:
        sections.append("【当前待处理事项】\n（无）")

    resolved_lines: list[str] = []
    seen_res: set[str] = set()
    for cl in ctx.store.list_closed_loops(limit=15):
        w = str(cl.get("what") or "").strip()
        if w and w not in seen_res:
            seen_res.add(w)
            resolved_lines.append(f"- 已完成/取消待办：{w}")

    dismissed_ids = set(ctx.get_dismissed()) | set(ctx.get_purged())
    if dismissed_ids:
        for d in ctx.store.recent_decisions(limit=80):
            if str(d.get("decision_id") or "") in dismissed_ids:
                r = str(d.get("reason") or "").strip()
                if r and r not in seen_res:
                    seen_res.add(r)
                    resolved_lines.append(f"- 已处理/忽略信号：{r}")

    raw_notes = ctx.store.get("resolved_signal_notes")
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
        for m in ctx.store.list_pet_messages(limit=12):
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


def apply_pet_sync_actions(ctx: ServerContext, raw_reply: str) -> str:
    """Strip hidden [MEMO: ...] / [CLOSE_LOOP: ...] sync directives and apply them."""
    visible_lines: list[str] = []
    for line in (raw_reply or "").splitlines():
        s = line.strip()
        m_memo = re.match(r"^\[MEMO:\s*(.+?)\]$", s, flags=re.IGNORECASE)
        if m_memo:
            append_secretary_memo(ctx, m_memo.group(1))
            continue
        m_close = re.match(r"^\[CLOSE_LOOP:\s*([^\]]+)\]$", s, flags=re.IGNORECASE)
        if m_close:
            lid = m_close.group(1).strip()
            if lid:
                summ = ctx.loop_summary_by_id(lid)
                if ctx.store.close_loop(lid, "pet_chat") and summ:
                    ctx.record_resolved_note(f"宠物对话关闭待办：{summ}")
            continue
        visible_lines.append(line)
    return "\n".join(visible_lines).strip()


def merged_pet_messages(ctx: ServerContext, limit: int = 120) -> list[dict[str, Any]]:
    from onlywhen.relay import get_pairing

    by_id: dict[str, dict[str, Any]] = {}
    for m in ctx.store.list_pet_messages(limit=limit):
        by_id[str(m["id"])] = m
    pairing = get_pairing(ctx.store)
    if pairing and pairing.get("role") == "companion":
        snap = ctx.store.get("remote_overview")
        if isinstance(snap, dict):
            for m in snap.get("pet_messages") or []:
                if isinstance(m, dict) and m.get("id"):
                    by_id.setdefault(str(m["id"]), m)
    merged = sorted(by_id.values(), key=lambda x: float(x.get("ts") or 0.0))
    return merged[-limit:]
