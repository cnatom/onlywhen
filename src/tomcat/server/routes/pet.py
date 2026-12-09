"""Desktop pet state, sprites, media uploads, chat history, SSE streaming, and AI reply."""

from __future__ import annotations

import json
import logging
import mimetypes
import queue
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import unquote

from tomcat.server.context import ServerContext
from tomcat.server.http import Request, Router

log = logging.getLogger("tomcat")

_PET_REPLY_SYSTEM_PROMPT = (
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


def _humanize_pet_error(exc: Exception) -> str:
    raw = str(exc or "").lower()
    if any(k in raw for k in ("not available in your country", "region", "country", "geo", "unsupported_country")):
        return "当前模型在所在地区不可用，请在「引擎」中切换其他模型。"
    if any(k in raw for k in ("401", "403", "unauthorized", "invalid api key", "authentication", "not logged in")):
        return "当前引擎尚未登录或授权已过期，请在「引擎」中重新登录。"
    if any(k in raw for k in ("timed out", "timeout", "deadline")):
        return "当前模型响应超时，请稍后重试或在「引擎」中切换其他模型。"
    if any(k in raw for k in ("quota", "rate limit", "429", "insufficient", "billing")):
        return "当前模型额度不足或触发限流，请稍后重试或切换其他模型。"
    return "当前模型暂时不可用，请检查「引擎」里的模型设置或切换其他模型。"


def register(router: Router, ctx: ServerContext) -> None:
    @router.get("/api/pet/pets", auth="local_or_link")
    def get_pets(req: Request) -> None:
        from tomcat.outputs.pet_out import discover_codex_pets
        from tomcat.relay import get_pairing

        pets = discover_codex_pets()
        pairing = get_pairing(ctx.store)
        remote_snap = ctx.store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
        focus_st = (
            remote_snap.get("focus")
            if isinstance(remote_snap, dict) and isinstance(remote_snap.get("focus"), dict)
            else ctx.companion_engine.get_status()
        )
        dnd_until = float(ctx.store.get("pet_dnd_until") or 0)
        dnd_active = dnd_until > time.time()
        req.send_json(
            200,
            {
                "ok": True,
                "mode": str(ctx.store.get("pet_mode") or "silent"),
                "dnd_until": dnd_until if dnd_active else 0,
                "dnd_active": dnd_active,
                "focus": focus_st,
                "pets": [{k: v for k, v in p.items() if k != "sprite_path"} for p in pets],
            },
        )

    @router.get_prefix("/api/pet/sprite/", auth="local_or_link")
    def get_pet_sprite(req: Request) -> None:
        from tomcat.outputs.pet_out import discover_codex_pets

        target_id = unquote(req.path[len("/api/pet/sprite/") :]).strip("/")
        match = next(
            (p for p in discover_codex_pets() if p["dir_name"] == target_id or p["id"] == target_id),
            None,
        )
        if not match:
            req.send_json(404, {"ok": False, "error": "pet not found"})
            return
        raw_bytes = Path(match["sprite_path"]).read_bytes()
        ctype = "image/png" if match["sprite_path"].endswith(".png") else "image/webp"
        req.send_bytes(200, raw_bytes, ctype)

    @router.get_prefix("/api/media/", auth="local_or_link")
    def get_media(req: Request) -> None:
        fname = req.path[len("/api/media/") :].strip("/")
        if not fname or "/" in fname or "\\" in fname or ".." in fname:
            req.send_json(400, {"ok": False, "error": "invalid media name"})
            return
        fpath = ctx.media_dir() / fname
        if not fpath.is_file():
            req.send_json(404, {"ok": False, "error": "media not found"})
            return
        ctype, _ = mimetypes.guess_type(str(fpath))
        req.send_bytes(200, fpath.read_bytes(), ctype or "application/octet-stream")

    @router.get("/api/pet/messages", auth="local_or_link")
    def get_pet_messages(req: Request) -> None:
        req.send_json(200, {"ok": True, "messages": ctx.merged_pet_messages(120)})

    @router.get("/api/pet/stream", auth="local_or_link")
    def get_pet_stream(req: Request) -> None:
        from tomcat.outputs.pet_out import get_pet_broker

        broker = get_pet_broker()
        sub_q = broker.subscribe()
        req.begin_sse()
        try:
            while True:
                try:
                    ev = sub_q.get(timeout=20)
                    frame = f"data: {json.dumps(ev, ensure_ascii=False)}\n\n".encode()
                except queue.Empty:
                    frame = b": heartbeat\n\n"
                req.write_raw(frame)
        except Exception:
            pass
        finally:
            broker.unsubscribe(sub_q)

    @router.post("/api/pet/mode", auth="local_or_link")
    def post_pet_mode(req: Request) -> None:
        from tomcat.outputs.pet_out import get_pet_broker

        body = req.read_json()
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=15.0, offline_msg="远程设备无响应或已离线，模式切换未生效"
        )
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                rmode = str(rbody.get("mode") or "")
                if rmode in ("silent", "companion"):
                    ctx.store.put("pet_mode", rmode)
                    get_pet_broker().set_state("waving", mode=rmode)
                    snap = ctx.store.get("remote_overview")
                    if isinstance(snap, dict):
                        snap["pet_mode"] = rmode
                        ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return

        cur_mode = str(ctx.store.get("pet_mode") or "silent")
        if "mode" in body and body.get("mode") is not None:
            mode = "companion" if str(body.get("mode") or "").lower() == "companion" else "silent"
            ctx.store.put("pet_mode", mode)
            get_pet_broker().set_state("waving", mode=mode)
        else:
            mode = cur_mode

        if "dnd_minutes" in body:
            try:
                mins = int(body.get("dnd_minutes") or 0)
            except (TypeError, ValueError):
                mins = 0
            dnd_until = (time.time() + mins * 60) if mins > 0 else 0.0
            ctx.store.put("pet_dnd_until", dnd_until)
        else:
            dnd_until = float(ctx.store.get("pet_dnd_until") or 0)

        dnd_active = dnd_until > time.time()
        req.send_json(
            200,
            {
                "ok": True,
                "mode": mode,
                "dnd_until": dnd_until if dnd_active else 0,
                "dnd_active": dnd_active,
            },
        )

    @router.post("/api/pet/focus")
    def post_pet_focus(req: Request) -> None:
        body = req.read_json()
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=15.0, offline_msg="远程设备无响应或已离线，跟进会话未更新"
        )
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok") and isinstance(rbody.get("focus"), dict):
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    snap["focus"] = rbody["focus"]
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        chat_name = str(body.get("chat") or "").strip()
        paused = bool(body.get("paused", False))
        st = ctx.companion_engine.set_focus(chat_name, paused=paused)
        req.send_json(200, {"ok": True, "focus": st})

    @router.post("/api/pet/say", auth="local_or_link")
    def post_pet_say(req: Request) -> None:
        from tomcat.outputs.pet_out import get_pet_broker

        body = req.read_json()
        text = str(body.get("text") or "").strip()
        title = str(body.get("title") or "OnlyWhen").strip()
        state = str(body.get("state") or "waving").strip()
        ttl = int(body.get("ttl_sec") or 12)
        quote = body.get("quote") if isinstance(body.get("quote"), dict) else None
        if not text:
            req.send_json(400, {"ok": False, "error": "text is required"})
            return
        saved = ctx.store.add_pet_message("pet", text, title=title, quote=quote)
        get_pet_broker().say(text, title=title, state=state, ttl_sec=ttl, quote=quote, msg_id=saved["id"])
        req.send_json(200, {"ok": True, "message": saved})

    @router.post("/api/pet/reply")
    def post_pet_reply(req: Request) -> None:
        from tomcat.outputs.pet_out import get_pet_broker
        from tomcat.relay import RelayClient, get_pairing

        body = req.read_json(max_bytes=8 * 1024 * 1024)
        text = str(body.get("text") or "").strip()
        raw_images = body.get("images") if isinstance(body.get("images"), list) else []
        clean_data_uris = [str(x) for x in raw_images if str(x).strip()][:4]
        if not text and not clean_data_uris:
            req.send_json(400, {"ok": False, "error": "text or images is required"})
            return

        cfg_obj = ctx.config or ctx.load_effective_config()
        pairing = get_pairing(ctx.store)
        if clean_data_uris:
            remote_snap = ctx.store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
            if isinstance(remote_snap, dict) and isinstance(remote_snap.get("harnesses"), dict):
                active_vis = bool(remote_snap["harnesses"].get("active_vision", False))
                active_lbl = str(remote_snap["harnesses"].get("active_label") or "当前模型")
            else:
                hp = ctx.build_harnesses_payload(cfg_obj)
                active_vis = bool(hp.get("active_vision", False))
                active_lbl = str(hp.get("active_label") or "当前模型")
            if not active_vis:
                req.send_json(
                    400,
                    {
                        "ok": False,
                        "error": f"当前引擎「{active_lbl}」不支持看图，请先在「引擎」中切换或添加支持多模态的模型。",
                    },
                )
                return

        req_quote = body.get("quote") if isinstance(body.get("quote"), dict) else None
        req_msg_id = str(body.get("msg_id") or "").strip() or None

        # Remote companion mode: proxy synchronously via RPC so offline/errors fail fast instead of hanging.
        if ctx.companion_pairing() is not None:
            rpc_body: dict[str, Any] = {"text": text}
            if req_msg_id:
                rpc_body["msg_id"] = req_msg_id
            if req_quote:
                rpc_body["quote"] = req_quote
            if clean_data_uris:
                rpc_body["images"] = clean_data_uris
            if body.get("no_ai"):
                rpc_body["no_ai"] = True
            proxied = ctx.proxy_remote_rpc(
                "POST",
                req.path,
                rpc_body,
                timeout=15.0,
                offline_msg="远程设备离线或无响应，消息未发送",
            )
            if proxied is not None:
                code, rbody = proxied
                if code == 200 and rbody.get("ok"):
                    saved_img_urls = [ctx.save_media_data_uri(u) for u in clean_data_uris]
                    remote_msg = rbody.get("message") if isinstance(rbody.get("message"), dict) else None
                    final_id = str((remote_msg or {}).get("id") or req_msg_id or "").strip() or None
                    user_msg = ctx.store.add_pet_message(
                        "user",
                        text or "（发送了图片）",
                        quote=req_quote,
                        images=saved_img_urls,
                        msg_id=final_id,
                    )
                    broker = get_pet_broker()
                    broker.publish({"type": "chat", "message": user_msg})
                    broker.set_state("review", detail="replying")
                    req.send_json(200, {"ok": True, "message": user_msg, "relayed": True})
                    return
                req.send_json(code, rbody)
                return

        saved_img_urls = [ctx.save_media_data_uri(u) for u in clean_data_uris]
        user_msg = ctx.store.add_pet_message(
            "user",
            text or "（发送了图片）",
            quote=req_quote,
            images=saved_img_urls,
            msg_id=req_msg_id,
        )
        broker = get_pet_broker()
        broker.publish({"type": "chat", "message": user_msg})

        def _reply_worker() -> None:
            broker.set_state("review", detail="replying")
            reply_text = ""
            err_msg = ""
            used_engine = ""
            used_model = ""
            is_brain_relay = bool(pairing and pairing.get("role") == "brain" and pairing.get("relay_url"))
            relay_client = RelayClient(pairing) if is_brain_relay else None
            last_delta_push = 0.0
            try:
                if cfg_obj is not None and not body.get("no_ai"):
                    from tomcat.harness.realtime import run_harness_realtime

                    runner, m_ov, _vis, eng_lbl = ctx.resolve_fast_runner(cfg_obj)
                    ctx_block = ctx.build_pet_live_context(
                        include_pet_chat=True,
                        runtime_engine=eng_lbl,
                        runtime_model=m_ov or "",
                    )
                    streamed_buf: list[str] = []

                    def _on_delta(chunk: str) -> None:
                        nonlocal last_delta_push
                        streamed_buf.append(chunk)
                        preview = "".join(streamed_buf).split("[MEMO:")[0].split("[CLOSE_LOOP:")[0].strip()
                        if preview:
                            clipped = preview[:500]
                            broker.publish({"type": "chat_delta", "text": clipped, "reply_to": user_msg["id"]})
                            if relay_client is not None:
                                now_m = time.monotonic()
                                if now_m - last_delta_push >= 0.12:
                                    last_delta_push = now_m
                                    try:
                                        relay_client.send_via_relay(
                                            "pet",
                                            {"type": "chat_delta", "text": clipped, "reply_to": user_msg["id"]},
                                        )
                                    except Exception:
                                        pass

                    try:
                        raw_out = run_harness_realtime(
                            runner,
                            _PET_REPLY_SYSTEM_PROMPT,
                            ctx_block,
                            budget=60,
                            model=m_ov,
                            images=clean_data_uris or None,
                            on_delta=_on_delta,
                        )
                        used_engine = eng_lbl
                        used_model = m_ov or ""
                    except Exception as first_exc:
                        is_timeout = "timed out" in str(first_exc).lower() or "timeout" in str(first_exc).lower()
                        if m_ov and not is_timeout:
                            log.warning(
                                "pet_reply_model_override_failed model=%s err=%s; retrying default",
                                m_ov,
                                first_exc,
                            )
                            raw_out = run_harness_realtime(
                                runner,
                                _PET_REPLY_SYSTEM_PROMPT,
                                ctx_block,
                                budget=60,
                                model=None,
                                images=clean_data_uris or None,
                                on_delta=_on_delta,
                            )
                            used_engine = eng_lbl
                            used_model = ""
                        else:
                            raise
                    reply_text = ctx.apply_pet_sync_actions(raw_out)
            except Exception as exc:
                log.warning("pet_reply_failed err=%s", exc)
                err_msg = _humanize_pet_error(exc)
                reply_text = ""

            if not reply_text:
                if err_msg:
                    reply_text = err_msg
                else:
                    reply_text = "收到啦，我已经记下了。有需要随时再叫我。"

            saved_pet = ctx.store.add_pet_message(
                "pet",
                reply_text[:500],
                title="OnlyWhen",
                engine_label=used_engine,
                model=used_model,
            )
            broker.say(saved_pet["text"], title="OnlyWhen", state="waving", ttl_sec=14, msg_id=saved_pet["id"])
            if relay_client is not None:
                bubble_payload = {
                    "type": "bubble",
                    "title": "OnlyWhen",
                    "text": saved_pet["text"],
                    "state": "waving",
                    "urgency": "normal",
                    "ttl_sec": 14,
                    "msg_id": saved_pet["id"],
                    "engine_label": used_engine,
                    "model": used_model,
                    "reply_to": user_msg["id"],
                }
                for _attempt in range(2):
                    try:
                        relay_client.send_via_relay("pet", bubble_payload)
                        break
                    except Exception:
                        time.sleep(0.3)

        threading.Thread(target=_reply_worker, daemon=True).start()
        req.send_json(200, {"ok": True, "message": user_msg})
