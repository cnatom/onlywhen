"""E2EE RelayBridge lifecycle manager with concurrent RPC dispatch and event-driven snapshot sync."""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from typing import Any

from tomcat.core.store import Store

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


def _pairing_signature(pairing: dict[str, Any] | None) -> tuple[str, str, str, str] | None:
    if not isinstance(pairing, dict):
        return None
    relay_url = str(pairing.get("relay_url") or "").strip().rstrip("/")
    room_id = str(pairing.get("room_id") or "").strip()
    secret = str(pairing.get("secret") or "").strip()
    role = str(pairing.get("role") or "brain").strip()
    if not relay_url or not room_id or not secret:
        return None
    return (room_id, secret, relay_url, role)


class RelayBridgeManager:
    """Thread-safe controller that hot-reloads RelayBridge when pairing state changes."""

    def __init__(
        self,
        store: Store,
        local_base: str,
        *,
        logger: logging.Logger | None = None,
        overview_interval_sec: float = 45.0,
    ) -> None:
        self.store = store
        self.local_base = local_base.rstrip("/")
        self.logger = logger
        self.overview_interval_sec = max(0.5, float(overview_interval_sec))
        self._lock = threading.Lock()
        self._bridge: Any = None
        self._bridge_thread: threading.Thread | None = None
        self._overview_stop: threading.Event | None = None
        self._overview_trigger: threading.Event | None = None
        self._overview_thread: threading.Thread | None = None
        self._rpc_pool: ThreadPoolExecutor | None = None
        self._active_sig: tuple[str, str, str, str] | None = None

    def trigger_overview_push(self) -> None:
        """Schedule an immediate snapshot push from Brain to Companion."""
        with self._lock:
            trig = self._overview_trigger
        if trig is not None:
            trig.set()

    def _stop_locked(self) -> None:
        if self._overview_stop is not None:
            self._overview_stop.set()
            self._overview_stop = None
        if self._overview_trigger is not None:
            self._overview_trigger.set()
            self._overview_trigger = None
        if self._bridge is not None:
            try:
                self._bridge.stop()
            except Exception:
                pass
            self._bridge = None
        if self._rpc_pool is not None:
            try:
                self._rpc_pool.shutdown(wait=False, cancel_futures=True)
            except Exception:
                pass
            self._rpc_pool = None
        self._bridge_thread = None
        self._overview_thread = None
        self._active_sig = None

    def stop(self) -> None:
        with self._lock:
            was_active = self._active_sig is not None
            self._stop_locked()
        if was_active and self.logger:
            self.logger.info("relay_bridge_stopped")

    def status(self) -> dict[str, Any]:
        with self._lock:
            sig = self._active_sig
            bridge = self._bridge
            running = bool(
                sig is not None
                and bridge is not None
                and self._bridge_thread is not None
                and self._bridge_thread.is_alive()
            )
            transport_info = bridge.transport_status() if (running and hasattr(bridge, "transport_status")) else {}
            return {
                "running": running,
                "room_id": sig[0] if sig else "",
                "relay_url": sig[2] if sig else "",
                "role": sig[3] if sig else "",
                **transport_info,
            }

    def sync(self) -> bool:
        """Reconcile running bridge threads against the current pairing stored in SQLite."""
        from tomcat.outputs.pet_out import get_pet_broker
        from tomcat.relay import RelayBridge, RelayClient, get_pairing, get_rpc_tunnel

        pairing = get_pairing(self.store)
        sig = _pairing_signature(pairing)

        with self._lock:
            if sig is None:
                if self._active_sig is not None:
                    self._stop_locked()
                    if self.logger:
                        self.logger.info("relay_bridge_stopped_unpaired")
                return False

            if (
                sig == self._active_sig
                and self._bridge is not None
                and self._bridge_thread is not None
                and self._bridge_thread.is_alive()
            ):
                return True

            # Pairing changed or bridge died: tear down old workers cleanly before starting new ones.
            self._stop_locked()
            assert pairing is not None
            pairing_copy = dict(pairing)
            local_base = self.local_base
            store = self.store
            rpc_pool = ThreadPoolExecutor(max_workers=8, thread_name_prefix="owhen-rpc")
            overview_stop: threading.Event | None = None
            overview_trigger: threading.Event | None = None
            overview_thread: threading.Thread | None = None

            if pairing_copy.get("role") == "brain":
                overview_stop = threading.Event()
                overview_trigger = threading.Event()

            def _handle_rpc_request(ev_payload: dict[str, Any]) -> None:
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
                req = urllib.request.Request(
                    f"{local_base}{rpath}",
                    data=data_bytes,
                    headers=headers,
                    method=method,
                )
                status_code = 200
                resp_obj: Any = {}
                rpc_timeout = 180 if rpath in ("/api/harnesses/install", "/api/harnesses/upgrade") else 25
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
                    RelayClient(pairing_copy).send_via_relay(
                        "pet",
                        {"_rpc": "res", "req_id": req_id, "status": status_code, "body": resp_obj},
                    )
                except Exception:
                    pass
                # Event-driven snapshot push: after any successful remote mutation, sync fresh state right away.
                if method != "GET" and status_code == 200 and overview_trigger is not None:
                    overview_trigger.set()

            def _handle_legacy_control(ev_payload: dict[str, Any]) -> None:
                ctrl = str(ev_payload.get("_control") or "")
                endpoint = _CONTROL_ROUTES.get(ctrl, "/api/events/ingest")
                req = urllib.request.Request(
                    f"{local_base}{endpoint}",
                    data=json.dumps(ev_payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                try:
                    urllib.request.urlopen(req, timeout=15).read()
                    if overview_trigger is not None:
                        overview_trigger.set()
                except Exception:
                    pass

            def _on_remote_event(ev_payload: dict[str, Any]) -> None:
                if ev_payload.get("_rpc") == "req":
                    try:
                        rpc_pool.submit(_handle_rpc_request, ev_payload)
                    except RuntimeError:
                        pass
                    return
                try:
                    rpc_pool.submit(_handle_legacy_control, ev_payload)
                except RuntimeError:
                    pass

            def _on_remote_pet(pet_payload: dict[str, Any]) -> None:
                if pet_payload.get("_rpc") == "res":
                    get_rpc_tunnel().resolve(str(pet_payload.get("req_id") or ""), pet_payload)
                    return
                ptype = pet_payload.get("type")
                if ptype == "sync_overview":
                    data = pet_payload.get("data") or {}
                    store.put("remote_overview", data)
                    if isinstance(data, dict) and isinstance(data.get("pet_mode"), str):
                        store.put("pet_mode", data["pet_mode"])
                    get_pet_broker().publish({"type": "overview_updated", "ts": time.time()})
                elif ptype == "focus":
                    snap = store.get("remote_overview")
                    if isinstance(snap, dict):
                        snap["focus"] = pet_payload.get("focus") or {}
                        store.put("remote_overview", snap)
                    get_pet_broker().publish(pet_payload)
                elif ptype == "chat_delta":
                    get_pet_broker().publish(pet_payload)
                elif ptype == "chat_error":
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
                            engine_label=str(pet_payload.get("engine_label") or "").strip(),
                            model=str(pet_payload.get("model") or "").strip(),
                        )
                    get_pet_broker().publish(pet_payload)
                else:
                    get_pet_broker().publish(pet_payload)

            def _on_peer_state(peers: dict[str, int]) -> None:
                if pairing_copy.get("role") == "brain":
                    if peers.get("companion", 0) > 0 and overview_trigger is not None:
                        overview_trigger.set()
                else:
                    get_pet_broker().publish(
                        {
                            "type": "peer_state",
                            "peers": peers,
                            "peer_online": peers.get("brain", 0) > 0,
                        }
                    )

            bridge = RelayBridge(
                pairing_copy,
                on_event=_on_remote_event,
                on_pet=_on_remote_pet,
                on_peer_state=_on_peer_state,
                logger=self.logger,
            )
            bridge_thread = threading.Thread(
                target=bridge.run_forever,
                name=f"owhen-relay-{sig[3]}-{sig[0][:6]}",
                daemon=True,
            )
            bridge_thread.start()

            if pairing_copy.get("role") == "brain" and overview_stop is not None and overview_trigger is not None:
                interval = self.overview_interval_sec

                def _push_overview_loop(
                    stop_ev: threading.Event = overview_stop,
                    trig_ev: threading.Event = overview_trigger,
                ) -> None:
                    client = RelayClient(pairing_copy, timeout=15)
                    while not stop_ev.is_set():
                        trig_ev.clear()
                        try:
                            with urllib.request.urlopen(f"{local_base}/api/overview", timeout=5) as resp:
                                snap = json.loads(resp.read().decode("utf-8"))
                            if stop_ev.is_set():
                                break
                            in_sw = store.get("input_switches")
                            pet_mode = str(store.get("pet_mode") or "silent")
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
                                        "pet_mode": pet_mode,
                                        "input_switches": in_sw if isinstance(in_sw, dict) else {},
                                    },
                                },
                            )
                        except Exception:
                            pass
                        # Wait until either an event triggers an immediate push or the safety interval elapses.
                        if trig_ev.wait(timeout=interval):
                            # Tiny 60ms coalesce window to batch rapid back-to-back mutations.
                            stop_ev.wait(0.06)

                overview_thread = threading.Thread(
                    target=_push_overview_loop,
                    name=f"owhen-relay-overview-{sig[0][:6]}",
                    daemon=True,
                )
                overview_thread.start()

            self._bridge = bridge
            self._bridge_thread = bridge_thread
            self._overview_stop = overview_stop
            self._overview_trigger = overview_trigger
            self._overview_thread = overview_thread
            self._rpc_pool = rpc_pool
            self._active_sig = sig

        if self.logger:
            self.logger.info("relay_bridge_started role=%s relay=%s", sig[3], sig[2])
        return True


def start_relay_bridge_if_paired(
    store: Store,
    local_base: str,
    *,
    logger: logging.Logger | None = None,
) -> bool:
    """Compatibility helper that starts a RelayBridge when a relay pairing exists."""
    return RelayBridgeManager(store, local_base, logger=logger).sync()
