"""E2EE RelayBridge runner that connects a local OnlyWhen server to a paired peer."""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from typing import Any

from onlywhen.core.store import Store

_CONTROL_ROUTES: dict[str, str] = {
    "pet_mode": "/api/pet/mode",
    "pet_focus": "/api/pet/focus",
    "pet_reply": "/api/pet/reply",
    "decision_ack": "/api/decisions/ack",
    "decision_unack": "/api/decisions/unack",
    "decision_delete": "/api/decisions/delete",
    "decision_to_loop": "/api/decisions/to-loop",
    "loop_close": "/api/loops/close",
    "loop_reopen": "/api/loops/reopen",
    "loop_delete": "/api/loops/delete",
    "loop_snooze": "/api/loops/snooze",
    "wechat_account_save": "/api/plugins/wechat/accounts/save",
    "wechat_account_delete": "/api/plugins/wechat/accounts/delete",
    "harness_use": "/api/harnesses/use",
    "harness_model": "/api/harnesses/model",
    "harness_visibility": "/api/harnesses/visibility",
    "harness_refresh": "/api/harnesses/refresh",
    "email_inbox_save": "/api/channels/email/inboxes/save",
    "email_inbox_toggle": "/api/channels/email/inboxes/toggle",
    "email_inbox_delete": "/api/channels/email/inboxes/delete",
    "email_target_save": "/api/channels/email/targets/save",
    "email_target_toggle": "/api/channels/email/targets/toggle",
    "email_target_delete": "/api/channels/email/targets/delete",
}


def start_relay_bridge_if_paired(
    store: Store,
    local_base: str,
    *,
    logger: logging.Logger | None = None,
) -> bool:
    """Start background E2EE RelayBridge (and Brain overview pusher) when a relay pairing exists."""
    from onlywhen.outputs.pet_out import get_pet_broker
    from onlywhen.relay import RelayBridge, RelayClient, get_pairing, get_rpc_tunnel

    pairing = get_pairing(store)
    if not pairing or not pairing.get("relay_url"):
        return False

    def _on_remote_event(ev_payload: dict[str, Any]) -> None:
        if ev_payload.get("_rpc") == "req":
            req_id = str(ev_payload.get("req_id") or "")
            method = str(ev_payload.get("method") or "GET").upper()
            rpath = str(ev_payload.get("path") or "/api/overview")
            rbody = ev_payload.get("body")
            data_bytes = (
                json.dumps(rbody if isinstance(rbody, dict) else {}, ensure_ascii=False).encode("utf-8")
                if method != "GET"
                else None
            )
            headers = {"Content-Type": "application/json"} if data_bytes is not None else {}
            req = urllib.request.Request(f"{local_base}{rpath}", data=data_bytes, headers=headers, method=method)
            status_code = 200
            resp_obj: Any = {}
            rpc_timeout = 180 if rpath in ("/api/harnesses/install", "/api/harnesses/upgrade") else 20
            try:
                with urllib.request.urlopen(req, timeout=rpc_timeout) as r:
                    status_code = int(getattr(r, "status", 200))
                    raw = r.read().decode("utf-8", errors="replace")
                    try:
                        resp_obj = json.loads(raw)
                    except Exception:
                        resp_obj = {"raw": raw}
            except urllib.error.HTTPError as exc:
                status_code = int(exc.code)
                raw_err = exc.read().decode("utf-8", errors="replace") if exc.fp else ""
                try:
                    resp_obj = json.loads(raw_err)
                except Exception:
                    resp_obj = {"ok": False, "error": raw_err or str(exc)}
            except Exception as exc:
                status_code = 502
                resp_obj = {"ok": False, "error": str(exc)}
            try:
                RelayClient(pairing).send_via_relay(
                    "pet",
                    {"_rpc": "res", "req_id": req_id, "status": status_code, "body": resp_obj},
                )
            except Exception:
                pass
            return

        ctrl = str(ev_payload.get("_control") or "")
        endpoint = _CONTROL_ROUTES.get(ctrl, "/api/events/ingest")
        req = urllib.request.Request(
            f"{local_base}{endpoint}",
            data=json.dumps(ev_payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        try:
            urllib.request.urlopen(req, timeout=10).read()
        except Exception:
            pass

    def _on_remote_pet(pet_payload: dict[str, Any]) -> None:
        if pet_payload.get("_rpc") == "res":
            get_rpc_tunnel().resolve(str(pet_payload.get("req_id") or ""), pet_payload)
            return
        ptype = pet_payload.get("type")
        if ptype == "sync_overview":
            store.put("remote_overview", pet_payload.get("data") or {})
        elif ptype == "focus":
            snap = store.get("remote_overview")
            if isinstance(snap, dict):
                snap["focus"] = pet_payload.get("focus") or {}
                store.put("remote_overview", snap)
            get_pet_broker().publish(pet_payload)
        elif ptype == "bubble":
            txt = str(pet_payload.get("text") or "").strip()
            if txt:
                store.add_pet_message(
                    "pet",
                    txt,
                    title=str(pet_payload.get("title") or "OnlyWhen"),
                    quote=pet_payload.get("quote") if isinstance(pet_payload.get("quote"), dict) else None,
                    msg_id=str(pet_payload.get("msg_id") or "").strip() or None,
                )
            get_pet_broker().publish(pet_payload)
        else:
            get_pet_broker().publish(pet_payload)

    bridge = RelayBridge(pairing, on_event=_on_remote_event, on_pet=_on_remote_pet, logger=logger)
    threading.Thread(target=bridge.run_forever, daemon=True).start()

    if pairing.get("role") == "brain":
        def _push_overview_loop() -> None:
            client = RelayClient(pairing, timeout=15)
            while True:
                try:
                    with urllib.request.urlopen(f"{local_base}/api/overview", timeout=5) as resp:
                        snap = json.loads(resp.read().decode("utf-8"))
                    client.send_via_relay(
                        "pet",
                        {
                            "type": "sync_overview",
                            "data": {
                                "loops": snap.get("loops") or [],
                                "closed_loops": snap.get("closed_loops") or [],
                                "decisions": (snap.get("decisions") or [])[:30],
                                "memory": (snap.get("memory") or "")[:6000],
                                "focus": snap.get("focus") or {},
                                "channels": snap.get("channels") or {},
                                "installed_plugins": snap.get("installed_plugins") or [],
                                "pet_messages": (snap.get("pet_messages") or [])[-60:],
                                "harnesses": snap.get("harnesses"),
                            },
                        },
                    )
                except Exception:
                    pass
                time.sleep(15)

        threading.Thread(target=_push_overview_loop, daemon=True).start()

    if logger:
        logger.info("relay_bridge_started role=%s relay=%s", pairing.get("role"), pairing.get("relay_url"))
    return True
