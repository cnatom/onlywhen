"""Signal ingestion, HTML feed view, open loops, decisions, and timers routes."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from onlywhen.agent.prompts import PET_COMPANION, render_companion_user_prompt
from onlywhen.server.context import ServerContext
from onlywhen.server.http import Request, Router

log = logging.getLogger("onlywhen")


def register(router: Router, ctx: ServerContext) -> None:
    def _serve_feed(req: Request) -> None:
        from onlywhen.outputs.html_feed import HtmlFeedOutput, render_feed_html

        feed_dir = ctx.state_dir or (ctx.home / ".state" if ctx.home else Path.cwd() / ".state")
        feed = HtmlFeedOutput(feed_dir, tz=ctx.tz)
        req.send_html(200, render_feed_html(feed.load_items()).encode("utf-8"))

    router.get("/feed")(_serve_feed)
    router.get("/feed/")(_serve_feed)

    @router.post("/api/events/ingest", auth="local_or_link")
    def post_events_ingest(req: Request) -> None:
        from onlywhen.outputs.pet_out import get_pet_broker
        from onlywhen.relay import RelayClient, get_pairing

        body = req.read_json()
        source = str(body.get("source") or "custom").strip()
        sender = str(body.get("sender") or "").strip()
        chat = str(body.get("chat") or "").strip()
        text = str(body.get("text") or "").strip()
        if not text:
            req.send_json(400, {"ok": False, "error": "text is required"})
            return

        now_ts = time.time()
        ev_key = str(body.get("ev_key") or f"rt:{source}:{int(now_ts * 1000)}:{secrets.token_hex(4)}")
        payload = {
            "source": source,
            "account": str(body.get("account") or "").strip(),
            "account_label": str(body.get("account_label") or "").strip(),
            "device": str(body.get("device") or "").strip(),
            "sender": sender,
            "chat": chat,
            "text": text,
            "is_self": bool(body.get("is_self")),
            "active_chat": str(body.get("active_chat") or "").strip(),
            "urgent": bool(body.get("urgent")),
        }

        # L1: Reject events for known optional/uninstalled channel plugins (fail-closed)
        if not ctx.is_plugin_installed(source):
            req.send_json(200, {"ok": True, "ignored": True, "reason": "plugin_not_installed"})
            return

        # L2: Respect channel-level input switch before delegating to plugin
        in_sw = ctx.store.get("input_switches")
        if isinstance(in_sw, dict) and in_sw.get(source) is False:
            req.send_json(200, {"ok": True, "ignored": True, "reason": "channel_disabled"})
            return

        # L3: Plugin-level allowlist & enrichment hook (fail-closed on False or error)
        src_plug = ctx.find_plugin(source)
        on_ingest = getattr(src_plug, "on_event_ingest", None) if src_plug is not None else None
        if callable(on_ingest):
            try:
                allow_ingest = on_ingest(payload, store=ctx.store, now=now_ts)
                if allow_ingest is False:
                    req.send_json(200, {"ok": True, "ignored": True, "reason": "account_disabled"})
                    return
            except Exception:
                log.exception("plugin_on_event_ingest_failed", extra={"source": source})
                req.send_json(200, {"ok": True, "ignored": True, "reason": "plugin_error"})
                return
        urgent = bool(payload["urgent"])

        pairing = get_pairing(ctx.store)
        if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
            ctx.companion_engine.should_react(payload, now=now_ts)
            try:
                RelayClient(pairing).send_via_relay("events", {**payload, "ev_key": ev_key})
                get_pet_broker().set_state(
                    "review", detail=f"focus:{ctx.companion_engine.get_status().get('focus_chat', '')}"
                )
                req.send_json(
                    200,
                    {"ok": True, "ev_key": ev_key, "relayed": True, "focus": ctx.companion_engine.get_status()},
                )
                return
            except Exception as exc:
                req.send_json(502, {"ok": False, "error": f"relay forward failed: {exc}"})
                return

        enqueued = ctx.store.enqueue(ev_key, source, payload, now=now_ts)
        pet_mode = str(ctx.store.get("pet_mode") or "silent")
        if not enqueued:
            req.send_json(200, {
                "ok": True, "ev_key": ev_key, "enqueued": False, "pet_mode": pet_mode,
                "reacted": False, "focus": ctx.companion_engine.get_status(now=now_ts),
            })
            return
        direction = "out" if payload["is_self"] else "in"
        ctx.store.add_interaction(ev_key, source, direction, now_ts, subject=chat or sender, summary=text[:500])

        broker = get_pet_broker()
        should_speak, focus_chat = ctx.companion_engine.should_react(payload, now=now_ts)
        focus_now = ctx.companion_engine.get_status(now=now_ts)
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
            *,
            record_signal: bool = False,
        ) -> None:
            saved_p = ctx.store.add_pet_message("pet", msg_s, title=title_s, quote=quote_obj)
            dec_id = ""
            if record_signal:
                dec_id = f"rt:{source}:{saved_p['id']}"
                try:
                    ctx.store.record_decision(
                        decision_id=dec_id,
                        ts=time.time(),
                        trigger_kind=source,
                        event_ids=[ev_key],
                        report_id=dec_id,
                        decision="speak",
                        reason=msg_s[:240],
                        actions=[],
                        message_subject=title_s[:120],
                        model="realtime",
                        elapsed_ms=0,
                    )
                except Exception:
                    log.exception("realtime_decision_save_failed")
            broker.say(
                msg_s, title=title_s, state=state_s, urgency=urg_s,
                quote=quote_obj, msg_id=saved_p["id"], report_id=dec_id,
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
                        "report_id": dec_id,
                        "msg_id": saved_p["id"],
                    }
                    if quote_obj:
                        relay_ev["quote"] = quote_obj
                    RelayClient(pairing).send_via_relay("pet", relay_ev)
                except Exception:
                    pass

        dnd_until = float(ctx.store.get("pet_dnd_until") or 0)
        reacted = dnd_until <= now_ts and (urgent or (pet_mode == "companion" and should_speak))
        if reacted:
            def _handle_batch(chat_key: str, batch: list[dict[str, Any]], recent_ctx: list[dict[str, Any]]) -> None:
                last_ev = batch[-1]
                is_urg = any(bool(e.get("urgent")) for e in batch)
                title_s = chat_key or last_ev.get("sender") or source.upper()
                acct_tag = str(last_ev.get("account_label") or last_ev.get("account") or "").strip()
                quote_obj = {
                    "source": source,
                    "source_label": ctx.source_label(source),
                    "context": str(last_ev.get("chat") or chat_key or "").strip(),
                    "sender": str(last_ev.get("sender") or "").strip(),
                    "snippet": str(last_ev.get("text") or "")[:240],
                    "account": acct_tag,
                }
                if not is_urg and ctx.config is not None and not body.get("no_ai"):
                    gen = ctx.stale_tracker.next_gen(f"chat:{chat_key}")
                    try:
                        from onlywhen.harness.realtime import run_harness_realtime

                        runner, m_ov, _vis, _lbl = ctx.resolve_fast_runner(ctx.config)
                        ctx_block = ctx.build_pet_live_context(include_pet_chat=True)
                        dialog = "\n".join(
                            f"{m['sender']}：{m['text']}"
                            for m in recent_ctx[-PET_COMPANION.recent_window_limit :]
                        )
                        bubble_title = f"{title_s} · {acct_tag}" if acct_tag else title_s
                        usr_p = render_companion_user_prompt(
                            context=ctx_block,
                            bubble_title=bubble_title,
                            dialog=dialog,
                        )
                        try:
                            raw_out = run_harness_realtime(
                                runner,
                                PET_COMPANION.system_prompt,
                                usr_p,
                                budget=PET_COMPANION.budget_sec,
                                model=m_ov,
                            )
                        except Exception as first_exc:
                            if m_ov:
                                log.warning(
                                    "companion_model_override_failed model=%s err=%s; retrying default",
                                    m_ov,
                                    first_exc,
                                )
                                raw_out = run_harness_realtime(
                                    runner,
                                    PET_COMPANION.system_prompt,
                                    usr_p,
                                    budget=PET_COMPANION.budget_sec,
                                    model=None,
                                )
                            else:
                                raise
                        if not ctx.stale_tracker.is_latest(f"chat:{chat_key}", gen):
                            return
                        reply = raw_out.splitlines()[0][: PET_COMPANION.max_reply_chars] if raw_out else ""
                        _emit_pet(
                            bubble_title,
                            reply or str(last_ev.get("text") or "")[:120],
                            "waving",
                            "urgent" if is_urg else "normal",
                            quote_obj,
                            record_signal=is_urg,
                        )
                    except Exception as exc:
                        log.warning("companion_whisper_failed err=%s", exc)
                        if ctx.stale_tracker.is_latest(f"chat:{chat_key}", gen):
                            _emit_pet(
                                title_s,
                                str(last_ev.get("text") or "")[:120],
                                "waiting",
                                "normal",
                                quote_obj,
                                record_signal=False,
                            )
                else:
                    _emit_pet(
                        title_s,
                        str(last_ev.get("text") or "")[:140],
                        "waving" if is_urg else "waiting",
                        "urgent" if is_urg else "normal",
                        quote_obj,
                        record_signal=is_urg,
                    )

            if urgent:
                threading.Thread(
                    target=_handle_batch,
                    args=(focus_chat, [payload], ctx.companion_engine.get_recent_context(focus_chat)),
                    daemon=True,
                ).start()
            else:
                ctx.companion_engine.submit_debounced(focus_chat, payload, _handle_batch)

        req.send_json(
            200,
            {
                "ok": True,
                "ev_key": ev_key,
                "enqueued": enqueued,
                "pet_mode": pet_mode,
                "reacted": reacted,
                "focus": ctx.companion_engine.get_status(),
            },
        )

    @router.post("/api/loops")
    def post_loop_create(req: Request) -> None:
        body = req.read_json()
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            req.send_json(*proxied)
            return
        what = str(body.get("what") or "").strip()
        if not what:
            req.send_json(400, {"ok": False, "error": "what is required"})
            return
        lid = ctx.store.upsert_loop(
            {
                "owner": "me",
                "who": str(body.get("who") or "")[:80],
                "what": what[:300],
                "due": str(body.get("due") or "").strip() or None,
                "source": "dashboard",
            }
        )
        req.send_json(200, {"ok": True, "id": lid})

    @router.post("/api/loops/close")
    def post_loop_close(req: Request) -> None:
        body = req.read_json()
        lid = str(body.get("id") or "")
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    moving = [x for x in (snap.get("loops") or []) if str(x.get("id")) == lid]
                    snap["loops"] = [x for x in (snap.get("loops") or []) if str(x.get("id")) != lid]
                    if moving:
                        closed = list(snap.get("closed_loops") or [])
                        closed.insert(0, {**moving[0], "status": "closed"})
                        snap["closed_loops"] = closed[:50]
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        summ = ctx.loop_summary_by_id(lid)
        ok = ctx.store.close_loop(lid, "dashboard")
        if ok and summ:
            ctx.record_resolved_note(f"已完成/取消待办：{summ}")
        req.send_json(200 if ok else 404, {"ok": ok})

    @router.post("/api/loops/reopen")
    def post_loop_reopen(req: Request) -> None:
        body = req.read_json()
        lid = str(body.get("id") or "")
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    moving = [x for x in (snap.get("closed_loops") or []) if str(x.get("id")) == lid]
                    snap["closed_loops"] = [x for x in (snap.get("closed_loops") or []) if str(x.get("id")) != lid]
                    if moving:
                        opened = list(snap.get("loops") or [])
                        opened.insert(0, {**moving[0], "status": "open"})
                        snap["loops"] = opened
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        ok = ctx.store.reopen_loop(lid)
        req.send_json(200 if ok else 404, {"ok": ok})

    @router.post("/api/loops/delete")
    def post_loop_delete(req: Request) -> None:
        body = req.read_json()
        lid = str(body.get("id") or "")
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    snap["loops"] = [x for x in (snap.get("loops") or []) if str(x.get("id")) != lid]
                    snap["closed_loops"] = [x for x in (snap.get("closed_loops") or []) if str(x.get("id")) != lid]
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        summ = ctx.loop_summary_by_id(lid)
        ok = ctx.store.delete_loop(lid)
        if ok and summ:
            ctx.record_resolved_note(f"已删除待办：{summ}")
        req.send_json(200 if ok else 404, {"ok": ok})

    @router.post("/api/loops/snooze")
    def post_loop_snooze(req: Request) -> None:
        body = req.read_json()
        lid = str(body.get("id") or "")
        hrs = int(body.get("hours") or 24)
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            req.send_json(*proxied)
            return
        ok = ctx.store.snooze_loop(lid, hrs)
        req.send_json(200 if ok else 404, {"ok": ok})

    @router.post("/api/decisions/ack")
    def post_decision_ack(req: Request) -> None:
        body = req.read_json()
        dec_id = str(body.get("decision_id") or "").strip()
        if not dec_id:
            req.send_json(400, {"ok": False, "error": "decision_id is required"})
            return
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                ctx.mark_dismissed(dec_id)
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    for d in snap.get("decisions") or []:
                        if str(d.get("id") or "") == dec_id:
                            d["acknowledged"] = True
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        ctx.mark_dismissed(dec_id)
        req.send_json(200, {"ok": True, "decision_id": dec_id})

    @router.post("/api/decisions/unack")
    def post_decision_unack(req: Request) -> None:
        body = req.read_json()
        dec_id = str(body.get("decision_id") or "").strip()
        if not dec_id:
            req.send_json(400, {"ok": False, "error": "decision_id is required"})
            return
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                ctx.unmark_dismissed(dec_id)
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    for d in snap.get("decisions") or []:
                        if str(d.get("id") or "") == dec_id:
                            d["acknowledged"] = False
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        ctx.unmark_dismissed(dec_id)
        req.send_json(200, {"ok": True, "decision_id": dec_id})

    @router.post("/api/decisions/delete")
    def post_decision_delete(req: Request) -> None:
        body = req.read_json()
        dec_id = str(body.get("decision_id") or "").strip()
        if not dec_id:
            req.send_json(400, {"ok": False, "error": "decision_id is required"})
            return
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                ctx.mark_purged(dec_id)
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    snap["decisions"] = [d for d in (snap.get("decisions") or []) if str(d.get("id") or "") != dec_id]
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        ctx.mark_purged(dec_id)
        req.send_json(200, {"ok": True, "decision_id": dec_id})

    @router.post("/api/decisions/to-loop")
    def post_decision_to_loop(req: Request) -> None:
        body = req.read_json()
        dec_id = str(body.get("decision_id") or "").strip()
        what = str(body.get("what") or "").strip()
        who = str(body.get("who") or "").strip()
        if not what:
            req.send_json(400, {"ok": False, "error": "what is required"})
            return
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=15.0, offline_msg="远程设备无响应，转待办未生效"
        )
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                if dec_id:
                    ctx.mark_dismissed(dec_id)
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    loops_list = list(snap.get("loops") or [])
                    new_id = str(rbody.get("id") or f"pending-{dec_id or 'new'}")
                    loops_list.insert(0, {"id": new_id, "who": who or "我", "what": what, "due": None})
                    snap["loops"] = loops_list
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        if dec_id:
            ctx.mark_dismissed(dec_id)
        lid = ctx.store.upsert_loop(
            {"owner": "me", "who": who[:80], "what": what[:300], "due": None, "source": "signal"}
        )
        req.send_json(200, {"ok": True, "id": lid})

    @router.post("/api/decisions/feedback")
    def post_decision_feedback(req: Request) -> None:
        body = req.read_json()
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            req.send_json(*proxied)
            return
        ok = ctx.store.set_decision_feedback(str(body.get("decision_id") or ""), str(body.get("vote") or ""))
        req.send_json(200 if ok else 404, {"ok": ok})

    @router.post("/api/timers")
    def post_timers(req: Request) -> None:
        body = req.read_json()
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            req.send_json(*proxied)
            return
        res = ctx.timer_svc.create(
            at=body.get("at") or None,
            repeat=str(body.get("repeat") or "once"),
            intent=str(body.get("intent") or ""),
            created_by="dashboard",
        )
        req.send_json(200, {"ok": True, **res})

    @router.post("/api/timers/cancel")
    def post_timers_cancel(req: Request) -> None:
        body = req.read_json()
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            req.send_json(*proxied)
            return
        res = ctx.timer_svc.cancel(str(body.get("id") or ""))
        req.send_json(200, {"ok": True, **res})
