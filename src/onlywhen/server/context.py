"""Slim ServerContext dependency container delegating domain work to focused services."""

from __future__ import annotations

import datetime as dt
import logging
from pathlib import Path
from typing import Any

from onlywhen.companion import CompanionEngine
from onlywhen.core.store import Store
from onlywhen.harness.realtime import StaleRequestTracker
from onlywhen.harness.status_manager import HarnessStatusManager
from onlywhen.mail.actions import ActionTokenService
from onlywhen.scheduling.reminders import ReminderService
from onlywhen.scheduling.timers import TimerService
from onlywhen.server.services import harnesses as harness_svc
from onlywhen.server.services import hosts_channels as hosts_svc
from onlywhen.server.services import pet_context as pet_svc

_SOURCE_LABELS = {
    "email": "邮箱",
    "mail": "邮箱",
    "telegram": "Telegram",
    "slack": "Slack",
}


class ServerContext:
    """Single dependency container shared across all HTTP route modules."""

    def __init__(
        self,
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
        server_host: str | None = None,
        server_port: int | None = None,
    ) -> None:
        self.store = store
        self.tokens = tokens
        self.reminders = reminders
        self.timer_svc = timers or TimerService(store, tz)
        self.memory_path = memory_path
        self.state_dir = state_dir
        self.home = home
        self.tz = tz
        self.demo_inbox = demo_inbox
        self.switchboard = switchboard
        self.plugins = plugins
        self.config = config
        self.logger = logger
        self.server_host = server_host
        self.server_port = server_port
        self.companion_engine = CompanionEngine()
        self.stale_tracker = StaleRequestTracker()
        self.relay_manager: Any = None
        cache_dir = (home / "userdata") if home else (state_dir if state_dir else None)
        cache_path = (cache_dir / "harness_status_cache.json") if cache_dir else None
        self.harness_manager = HarnessStatusManager(store, cache_path=cache_path)

    def reload_relay_bridge(self) -> bool:
        """Hot-reload the background RelayBridge to match current SQLite pairing state."""
        mgr = self.relay_manager
        if mgr is None:
            return False
        try:
            return bool(mgr.sync())
        except Exception as exc:
            if self.logger:
                self.logger.warning("relay_bridge_reload_failed err=%s", exc)
            return False

    def effective_port(self) -> int:
        if self.server_port and int(self.server_port) > 0:
            return int(self.server_port)
        cfg_obj = self.load_effective_config()
        mcfg = cfg_obj.mail if cfg_obj is not None else None
        return int(mcfg.action_port) if (mcfg and mcfg.action_port) else 18790

    def effective_host(self) -> str:
        if self.server_host and self.server_host not in ("0.0.0.0", "::"):
            return str(self.server_host)
        cfg_obj = self.load_effective_config()
        mcfg = cfg_obj.mail if cfg_obj is not None else None
        h = str(mcfg.action_host) if (mcfg and mcfg.action_host) else "127.0.0.1"
        return "127.0.0.1" if h in ("0.0.0.0", "::") else h

    def load_effective_config(self) -> Any:
        from onlywhen.config import load_config

        return load_config(home=self.home) if self.home else self.config

    # ------------------------------------------------------------------
    # Remote Companion / E2EE Relay Seam
    # ------------------------------------------------------------------

    def companion_pairing(self) -> dict[str, Any] | None:
        from onlywhen.relay import get_pairing

        pairing = get_pairing(self.store)
        if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
            return pairing
        return None

    def proxy_remote_rpc(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 15.0,
        offline_msg: str = "远程设备无响应或已离线，操作未生效",
    ) -> tuple[int, dict[str, Any]] | None:
        """If connected to a remote companion host, synchronously proxy the RPC and return (status, body)."""
        from onlywhen.relay import (
            RelayClient,
            get_relay_transport_status,
            get_rpc_tunnel,
            mark_relay_peer_unreachable,
        )

        pairing = self.companion_pairing()
        if not pairing:
            return None
        t_status = get_relay_transport_status(pairing)
        if not t_status.get("connected") or not t_status.get("peer_online"):
            return 503, {"ok": False, "error": offline_msg}
        rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), method, path, body, timeout=timeout)
        if not isinstance(rpc_resp, dict):
            mark_relay_peer_unreachable(pairing)
            return 504, {"ok": False, "error": offline_msg}
        code = int(rpc_resp.get("status") or 502)
        rbody = rpc_resp.get("body")
        if not isinstance(rbody, dict):
            return 502, {"ok": False, "error": "远程响应格式无效"}
        return code, rbody

    def probe_remote_peer(self, *, timeout: float = 4.0) -> dict[str, Any]:
        """Run a fast end-to-end /health probe against the active remote companion peer."""
        from onlywhen.relay import (
            RelayClient,
            get_relay_transport_status,
            get_rpc_tunnel,
            mark_relay_peer_unreachable,
        )

        pairing = self.companion_pairing()
        if not pairing:
            return {"peer_online": True, "probed": False}
        t_status = get_relay_transport_status(pairing)
        if not t_status.get("connected") or not t_status.get("peer_online"):
            return {"peer_online": False, "probed": False}
        try:
            rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "GET", "/health", timeout=timeout)
        except Exception:
            rpc_resp = None
        if isinstance(rpc_resp, dict) and 200 <= int(rpc_resp.get("status") or 0) < 300:
            return {"peer_online": True, "probed": True}
        mark_relay_peer_unreachable(pairing)
        return {"peer_online": False, "probed": True}

    # ------------------------------------------------------------------
    # Signal / Decision / Loop Resolution Helpers
    # ------------------------------------------------------------------

    def get_dismissed(self) -> list[str]:
        raw = self.store.get("dismissed_decisions")
        return [str(x) for x in raw] if isinstance(raw, list) else []

    def record_resolved_note(self, note: str) -> None:
        clean = " ".join(str(note or "").split()).strip()[:180]
        if not clean:
            return
        raw = self.store.get("resolved_signal_notes")
        notes = [str(x) for x in raw if str(x).strip()] if isinstance(raw, list) else []
        if clean not in notes:
            notes.append(clean)
            self.store.put("resolved_signal_notes", notes[-40:])

    def decision_summary_by_id(self, decision_id: str) -> str:
        for d in self.store.recent_decisions(limit=120):
            if str(d.get("decision_id") or "") == decision_id:
                return str(d.get("reason") or d.get("event_id") or "").strip()
        return ""

    def loop_summary_by_id(self, loop_id: str) -> str:
        for lp in self.store.list_open_loops(limit=120) + self.store.list_closed_loops(limit=60):
            if str(lp.get("id") or "") == loop_id:
                return str(lp.get("what") or "").strip()
        return ""

    def mark_dismissed(self, decision_id: str) -> None:
        if not decision_id:
            return
        items = self.get_dismissed()
        if decision_id not in items:
            items.append(decision_id)
            self.store.put("dismissed_decisions", items[-500:])
        summ = self.decision_summary_by_id(decision_id)
        if summ:
            self.record_resolved_note(f"已忽略/已读信号：{summ}")

    def unmark_dismissed(self, decision_id: str) -> None:
        if not decision_id:
            return
        self.store.put("dismissed_decisions", [x for x in self.get_dismissed() if x != decision_id])

    def get_purged(self) -> list[str]:
        raw = self.store.get("purged_decisions")
        return [str(x) for x in raw] if isinstance(raw, list) else []

    def mark_purged(self, decision_id: str) -> None:
        if not decision_id:
            return
        summ = self.decision_summary_by_id(decision_id)
        if summ:
            self.record_resolved_note(f"已删除信号：{summ}")
        items = self.get_purged()
        if decision_id not in items:
            items.append(decision_id)
            self.store.put("purged_decisions", items[-500:])

    # ------------------------------------------------------------------
    # Plugin Registry Helpers
    # ------------------------------------------------------------------

    def plugins_dir(self) -> Path | None:
        return (self.home / "plugins") if self.home is not None else None

    def all_plugins(self) -> list[Any]:
        from onlywhen.plugins.sdk import discover_user_plugins

        items: list[Any] = list(self.plugins or ())
        seen = {getattr(p, "name", "") for p in items}
        for up in discover_user_plugins(self.plugins_dir()):
            name = getattr(up, "name", "")
            if name and name not in seen:
                items.append(up)
                seen.add(name)
        return items

    def installed_plugin_ids(self) -> set[str]:
        from onlywhen.plugins import get_installed_plugin_ids
        from onlywhen.relay import get_pairing

        pairing = get_pairing(self.store)
        if pairing and pairing.get("role") == "companion":
            snap = self.store.get("remote_overview")
            if isinstance(snap, dict):
                rem_inst = snap.get("installed_plugins")
                if isinstance(rem_inst, list):
                    return {str(x).strip() for x in rem_inst if str(x).strip()}
                inferred = set(get_installed_plugin_ids(self.store))
                rem_ch = snap.get("channels")
                if isinstance(rem_ch, dict):
                    for pname, pval in rem_ch.items():
                        if pname in ("email", "html_digest"):
                            continue
                        if isinstance(pval, dict) and (pval.get("accounts") or pval.get("configured")):
                            inferred.add(str(pname))
                return inferred

        return get_installed_plugin_ids(self.store)

    def is_plugin_installed(self, plugin_id: str) -> bool:
        from onlywhen.plugins import OPTIONAL_CHANNEL_PLUGINS, PRIVATE_SCHEDULER_PLUGINS

        if plugin_id in OPTIONAL_CHANNEL_PLUGINS or plugin_id in PRIVATE_SCHEDULER_PLUGINS:
            return plugin_id in self.installed_plugin_ids()
        return True

    def find_plugin(self, plugin_id: str, *, require_installed: bool = True) -> Any | None:
        if require_installed and not self.is_plugin_installed(plugin_id):
            return None
        for p in self.all_plugins():
            if getattr(p, "name", "") == plugin_id:
                return p
        return None

    def plugin_api_ctx(self, plugin_id: str) -> dict[str, Any]:
        from onlywhen.relay import get_pairing

        cfg_obj = self.load_effective_config()
        host_str = self.effective_host()
        port_num = self.effective_port()
        ingest_url = f"http://{host_str}:{port_num}/api/events/ingest"
        pairing = get_pairing(self.store)
        remote_snap = self.store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
        remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None
        accounts = None
        if isinstance(remote_ch, dict) and isinstance(remote_ch.get(plugin_id), dict):
            accounts = remote_ch[plugin_id].get("accounts")
        focus_st = (
            remote_snap.get("focus")
            if isinstance(remote_snap, dict) and isinstance(remote_snap.get("focus"), dict)
            else self.companion_engine.get_status()
        )
        in_ov = self.store.get("input_switches")
        in_map = in_ov if isinstance(in_ov, dict) else {}
        ch_ov = remote_ch.get(plugin_id) if isinstance(remote_ch, dict) else None
        default_in = bool(ch_ov.get("configured")) if isinstance(ch_ov, dict) else True
        input_enabled = bool(in_map[plugin_id]) if plugin_id in in_map else default_in
        outs_list = self.switchboard.list_outputs() if self.switchboard is not None else []
        return {
            "store": self.store,
            "config": cfg_obj,
            "plugin_cfg": (cfg_obj.plugins.get(plugin_id, {}) if cfg_obj is not None else {}),
            "ingest_url": ingest_url,
            "accounts": accounts,
            "home": self.home,
            "companion_engine": self.companion_engine,
            "focus": focus_st,
            "pet_mode": str(self.store.get("pet_mode") or "silent"),
            "input_enabled": input_enabled,
            "outputs": outs_list,
            "remote_channels": remote_ch if isinstance(remote_ch, dict) else None,
        }

    # ------------------------------------------------------------------
    # Thin Delegations to Domain Services
    # ------------------------------------------------------------------

    def source_label(self, src: str) -> str:
        key = (src or "").lower()
        if key in _SOURCE_LABELS:
            return _SOURCE_LABELS[key]
        plug = self.find_plugin(key, require_installed=False)
        if plug is not None:
            lbl = getattr(plug, "label", "") or getattr(plug, "name", "")
            if lbl:
                return str(lbl)
        return src or "来源"

    def media_dir(self) -> Path:
        return pet_svc.media_dir(self)

    def save_media_data_uri(self, data_uri: str) -> str:
        return pet_svc.save_media_data_uri(self, data_uri)

    def append_secretary_memo(self, memo: str) -> None:
        pet_svc.append_secretary_memo(self, memo)

    def build_pet_live_context(
        self,
        *,
        include_pet_chat: bool = True,
        runtime_engine: str = "",
        runtime_model: str = "",
    ) -> str:
        return pet_svc.build_pet_live_context(
            self,
            include_pet_chat=include_pet_chat,
            runtime_engine=runtime_engine,
            runtime_model=runtime_model,
        )

    def apply_pet_sync_actions(self, raw_reply: str) -> str:
        return pet_svc.apply_pet_sync_actions(self, raw_reply)

    def merged_pet_messages(self, limit: int = 120) -> list[dict[str, Any]]:
        return pet_svc.merged_pet_messages(self, limit=limit)

    def build_harnesses_payload(
        self,
        cfg_obj: Any,
        *,
        refresh_models: bool = False,
        target_engine: str | None = None,
        hydrate_path: bool = False,
    ) -> dict[str, Any]:
        return harness_svc.build_harnesses_payload(
            self,
            cfg_obj,
            refresh_models=refresh_models,
            target_engine=target_engine,
            hydrate_path=hydrate_path,
        )

    def resolve_fast_runner(self, cfg_obj: Any) -> tuple[Any, str | None, bool, str]:
        return harness_svc.resolve_fast_runner(self, cfg_obj)

    def load_saved_hosts(self) -> list[dict[str, Any]]:
        return hosts_svc.load_saved_hosts(self)

    def build_hosts_payload(self) -> dict[str, Any]:
        return hosts_svc.build_hosts_payload(self)

    def build_local_channels(self) -> dict[str, Any]:
        return hosts_svc.build_local_channels(self)
