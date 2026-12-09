"""Cached, thread-safe AI engine (harness) status registry & atomic selection store.

Inspired by T3 Code's ``ProviderRegistry`` + ``providerStatusCache`` +
``ModelSelection``:
- Keeps per-engine probe results in memory and atomically persists them to disk
  (``harness_status_cache.json``) so ``GET /api/harnesses`` and
  ``resolve_fast_runner()`` serve instantaneously with 0 subprocess spawns.
- Supports targeted single-engine refreshes (install/upgrade/auth) and
  non-blocking background revalidation after TTL expiry or cold boot.
- Enforces active-engine availability guards (never leaves an uninstalled or
  broken engine as ``active`` when a ready/installed engine exists) and
  validates per-model reasoning levels.
"""

from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from tomcat.core.store import Store

_DEFAULT_TTL_SEC = 60.0


def read_harness_selection(store: Store) -> dict[str, Any]:
    """Read unified selection state, seamlessly falling back to legacy meta keys."""
    sel = store.get("harness_selection")
    sel_dict = dict(sel) if isinstance(sel, dict) else {}

    legacy_ov = store.get("harness_override")
    legacy_models = store.get("harness_models")
    legacy_reason = store.get("harness_reasoning")

    models: dict[str, str] = {}
    if isinstance(legacy_models, dict):
        models.update({str(k): str(v) for k, v in legacy_models.items() if v})
    if isinstance(sel_dict.get("models"), dict):
        models.update({str(k): str(v) for k, v in sel_dict["models"].items() if v})

    reasoning: dict[str, str] = {}
    if isinstance(legacy_reason, dict):
        reasoning.update({str(k): str(v) for k, v in legacy_reason.items() if v})
    if isinstance(sel_dict.get("reasoning"), dict):
        reasoning.update({str(k): str(v) for k, v in sel_dict["reasoning"].items() if v})

    provider = str(sel_dict.get("provider") or "").strip()
    if not provider and isinstance(legacy_ov, str):
        provider = legacy_ov.strip()
    # Keep legacy override authoritative if someone wrote directly to it outside update_harness_selection
    if isinstance(legacy_ov, str) and legacy_ov.strip() and not sel_dict:
        provider = legacy_ov.strip()

    if provider == "direct-api" or provider.startswith("custom:"):
        provider = ""

    return {
        "provider": provider,
        "models": models,
        "reasoning": reasoning,
    }


def update_harness_selection(
    store: Store,
    *,
    provider: str | None = None,
    engine_name: str | None = None,
    model: str | None = None,
    reasoning: str | None = None,
) -> dict[str, Any]:
    """Atomically update selection state and mirror to legacy meta keys for compatibility."""
    cur = read_harness_selection(store)
    if provider is not None:
        cur["provider"] = provider.strip()
        store.put("harness_override", cur["provider"])
    if engine_name:
        if model:
            cur["models"][engine_name] = model.strip()
            store.put("harness_models", dict(cur["models"]))
        if reasoning:
            cur["reasoning"][engine_name] = reasoning.strip()
            store.put("harness_reasoning", dict(cur["reasoning"]))
    store.put("harness_selection", cur)
    return cur


class HarnessStatusManager:
    """In-memory + disk-backed cache of local CLI engine probes."""

    def __init__(
        self,
        store: Store,
        *,
        cache_path: Path | None = None,
        ttl_sec: float = _DEFAULT_TTL_SEC,
    ) -> None:
        self.store = store
        self.cache_path = cache_path
        self.ttl_sec = max(5.0, float(ttl_sec))
        self._lock = threading.RLock()
        self._probes: dict[str, dict[str, Any]] = {}
        self._probed_in_process = False
        self._last_full_probe: float = 0.0
        self._bg_refreshing = False
        if self.cache_path is not None and os.environ.get("ONLYWHEN_SANDBOX_MODE") != "1":
            self._load_disk_cache()

    def _load_disk_cache(self) -> None:
        if self.cache_path is None or not self.cache_path.is_file():
            return
        try:
            raw = json.loads(self.cache_path.read_text(encoding="utf-8", errors="replace"))
            probes = raw.get("probes") if isinstance(raw, dict) else None
            if isinstance(probes, dict):
                with self._lock:
                    for k, v in probes.items():
                        if isinstance(k, str) and isinstance(v, dict):
                            self._probes[k] = v
        except Exception:
            pass

    def _save_disk_cache(self) -> None:
        if self.cache_path is None or os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
            return
        try:
            with self._lock:
                payload = {
                    "saved_at": time.time(),
                    "probes": dict(self._probes),
                }
            self.cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.cache_path.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            os.replace(tmp, self.cache_path)
        except Exception:
            pass

    def _probe_single_engine(self, name: str, cfg_obj: Any, *, force_models: bool = False) -> dict[str, Any]:
        from tomcat.harness.catalog import (
            check_engine_update,
            discover_cli_models,
            discover_engine_account,
        )
        from tomcat.harness.registry import build_harness

        try:
            info = build_harness(name, cfg_obj).detect().to_dict()
        except Exception as exc:
            info = {
                "name": name,
                "label": name,
                "installed": False,
                "authenticated": False,
                "binary_path": "",
                "version": "",
                "detail": str(exc)[:160],
            }

        installed = bool(info.get("installed"))
        if installed:
            disc = discover_cli_models(name, force=force_models)
            upd_info = check_engine_update(name, str(info.get("version") or ""), force=force_models)
            acct_info = discover_engine_account(name)
        else:
            disc = {"models": [], "default_model": "", "default_reasoning": "", "health_error": ""}
            upd_info = {"current_version": "", "latest_version": "", "update_available": False}
            acct_info = {"account_label": "", "account_plan": ""}

        return {
            "info": info,
            "disc": disc,
            "upd_info": upd_info,
            "acct_info": acct_info,
            "probed_at": time.monotonic(),
        }

    def refresh(
        self,
        cfg_obj: Any,
        *,
        target_engine: str | None = None,
        force_models: bool = True,
        hydrate_path: bool = False,
    ) -> None:
        """Probe either a single target engine or all built-in CLI engines."""
        from tomcat.harness.catalog import CLI_ENGINE_META
        from tomcat.harness.shell_env import hydrate_process_path
        from tomcat.harness.versions import invalidate_version_cache

        if hydrate_path and not target_engine:
            hydrate_process_path(force=True)
            invalidate_version_cache()

        targets = [target_engine] if (target_engine and target_engine in CLI_ENGINE_META) else list(CLI_ENGINE_META.keys())
        new_results: dict[str, dict[str, Any]] = {}
        for name in targets:
            new_results[name] = self._probe_single_engine(name, cfg_obj, force_models=force_models)

        with self._lock:
            self._probes.update(new_results)
            if not target_engine:
                self._probed_in_process = True
                self._last_full_probe = time.monotonic()
        self._save_disk_cache()

    def refresh_async(self, cfg_obj: Any, *, hydrate_path: bool = False) -> None:
        """Trigger a deduplicated background refresh without blocking the caller."""
        with self._lock:
            if self._bg_refreshing:
                return
            self._bg_refreshing = True

        def _worker() -> None:
            try:
                self.refresh(cfg_obj, force_models=False, hydrate_path=hydrate_path)
            except Exception:
                pass
            finally:
                with self._lock:
                    self._bg_refreshing = False

        threading.Thread(target=_worker, name="owhen-harness-refresh", daemon=True).start()

    def _build_sandbox_payload(self, cfg_obj: Any, sandbox_seed: dict[str, Any]) -> dict[str, Any]:
        """Deterministic payload builder for isolated E2E tests with seeded sandbox harnesses."""
        from tomcat.harness.catalog import (
            CLI_ENGINE_META,
            check_engine_update,
            get_engine_device_auth_status,
            get_engine_upgrade_status,
            infer_model_vision,
        )
        from tomcat.harness.registry import summarize_harnesses

        sel = read_harness_selection(self.store)
        ov_str = sel["provider"] or None
        model_map = sel["models"]
        reason_map = sel["reasoning"]
        raw_vis_sidebar = self.store.get("harness_sidebar_visibility")
        sidebar_map = dict(raw_vis_sidebar) if isinstance(raw_vis_sidebar, dict) else {}

        base_sum = summarize_harnesses(cfg_obj, active_override=ov_str)
        enriched: list[dict[str, Any]] = []
        for h in base_sum.get("harnesses") or []:
            name = str(h.get("name") or "")
            if name not in CLI_ENGINE_META:
                continue
            meta = CLI_ENGINE_META[name]
            sb_item = sandbox_seed.get(name) if isinstance(sandbox_seed.get(name), dict) else None
            installed = bool(sb_item.get("installed")) if sb_item is not None else bool(h.get("installed"))
            disc = (
                {
                    "models": list(sb_item.get("models") or []),
                    "default_model": str(sb_item.get("default_model") or ""),
                    "default_reasoning": str(sb_item.get("default_reasoning") or ""),
                    "health_error": str(sb_item.get("health_error") or ""),
                }
                if sb_item is not None
                else {"models": [], "default_model": "", "default_reasoning": "", "health_error": ""}
            )
            cur_ver_raw = str(sb_item.get("version") or "") if sb_item is not None else str(h.get("version") or "")
            lat_ver_ov = str(sb_item.get("latest_version") or "") if sb_item is not None else ""
            upd_info = (
                check_engine_update(name, cur_ver_raw, latest_override=lat_ver_ov, force=False)
                if installed
                else {"current_version": "", "latest_version": "", "update_available": False}
            )
            acct_info = (
                {
                    "account_label": str(sb_item.get("account_label") or ""),
                    "account_plan": str(sb_item.get("account_plan") or ""),
                }
                if sb_item is not None
                else {"account_label": "", "account_plan": ""}
            )
            is_auth = bool(sb_item.get("authenticated", True)) if sb_item is not None else bool(h.get("authenticated"))
            enriched.append(
                self._assemble_entry(
                    name=name,
                    meta=meta,
                    base_info=h,
                    installed=installed,
                    is_auth=is_auth,
                    cur_ver_raw=cur_ver_raw,
                    disc=disc,
                    upd_info=upd_info,
                    acct_info=acct_info,
                    model_map=model_map,
                    reason_map=reason_map,
                    sidebar_map=sidebar_map,
                    upg_job=get_engine_upgrade_status(name),
                    auth_sess=get_engine_device_auth_status(name),
                    infer_model_vision=infer_model_vision,
                )
            )

        return self._finalize_payload(
            enriched=enriched,
            ov_str=ov_str,
            base_active=str(base_sum.get("active") or ""),
            dream_active=base_sum.get("dream_active"),
            configured_provider=base_sum.get("configured_provider"),
        )

    @staticmethod
    def _assemble_entry(
        *,
        name: str,
        meta: dict[str, Any],
        base_info: dict[str, Any],
        installed: bool,
        is_auth: bool,
        cur_ver_raw: str,
        disc: dict[str, Any],
        upd_info: dict[str, Any],
        acct_info: dict[str, Any],
        model_map: dict[str, str],
        reason_map: dict[str, str],
        sidebar_map: dict[str, Any],
        upg_job: dict[str, Any],
        auth_sess: dict[str, Any],
        infer_model_vision: Any,
    ) -> dict[str, Any]:
        real_models = [dict(m) for m in (disc.get("models") or []) if isinstance(m, dict)]
        cur_model = str(model_map.get(name) or disc.get("default_model") or "")
        if not cur_model and real_models:
            cur_model = str(real_models[0].get("id") or "")
        if cur_model and not any(str(m.get("id")) == cur_model for m in real_models):
            real_models.insert(0, {"id": cur_model, "vision": infer_model_vision(cur_model)})

        matched = next((m for m in real_models if str(m.get("id")) == cur_model), None)
        supports_vis = (
            bool(matched.get("vision"))
            if isinstance(matched, dict) and "vision" in matched
            else infer_model_vision(cur_model)
        )

        # Validate reasoning level against model-specific or engine-level supported levels
        model_levels = (
            [str(x) for x in (matched.get("reasoning_levels") or []) if x]
            if isinstance(matched, dict)
            else []
        )
        engine_levels = list(meta.get("reasoning_levels") or [])
        allowed_levels = model_levels or engine_levels
        cur_reasoning = str(
            reason_map.get(name) or disc.get("default_reasoning") or ("low" if meta.get("supports_reasoning") else "")
        )
        if allowed_levels and cur_reasoning and cur_reasoning not in allowed_levels:
            cur_reasoning = "low" if "low" in allowed_levels else allowed_levels[0]

        visible_sidebar = bool(sidebar_map[name]) if name in sidebar_map else installed
        health_err = str(disc.get("health_error") or "")
        if not installed:
            eng_state = "not_installed"
        elif health_err:
            eng_state = "broken"
        elif not is_auth and not real_models:
            eng_state = "needs_auth"
        else:
            eng_state = "ready"

        raw_ver_display = cur_ver_raw or base_info.get("version") or ""
        clean_ver_display = (
            f"v{upd_info['current_version']}"
            if upd_info.get("current_version")
            else str(raw_ver_display).split("·")[0].strip()
        )
        return {
            **base_info,
            "installed": installed,
            "authenticated": is_auth,
            "version": clean_ver_display,
            "current_version": upd_info.get("current_version", ""),
            "latest_version": upd_info.get("latest_version", ""),
            "update_available": bool(upd_info.get("update_available", False)),
            "upgrade_status": upg_job.get("status", "idle"),
            "upgrade_message": upg_job.get("message", ""),
            "account_label": acct_info.get("account_label", ""),
            "account_plan": acct_info.get("account_plan", ""),
            "auth_session": auth_sess if auth_sess.get("status") not in (None, "idle") else None,
            "state": eng_state,
            "health_error": health_err,
            "label": meta.get("label") or base_info.get("label") or name,
            "kind": "cli",
            "tagline": meta.get("tagline", ""),
            "model": cur_model,
            "supports_vision": supports_vis,
            "models": real_models,
            "reasoning": cur_reasoning,
            "supports_reasoning": bool(meta.get("supports_reasoning")),
            "reasoning_levels": engine_levels,
            "install_hint": meta.get("install_hint", ""),
            "can_install": bool(meta.get("install_cmd")),
            "can_upgrade": bool(meta.get("install_cmd")),
            "supports_device_auth": name == "codex",
            "supports_api_config": name == "opencode",
            "visible_in_sidebar": visible_sidebar,
        }

    @staticmethod
    def _finalize_payload(
        *,
        enriched: list[dict[str, Any]],
        ov_str: str | None,
        base_active: str,
        dream_active: Any,
        configured_provider: Any,
    ) -> dict[str, Any]:
        from tomcat.harness.catalog import CLI_ENGINE_META

        active_name = ov_str or base_active
        chosen_entry = next((x for x in enriched if x["name"] == active_name), None)

        # Availability guard: never leave an uninstalled or broken engine as active
        # when a ready or installed engine exists on this machine.
        is_usable = (
            chosen_entry is not None
            and active_name in CLI_ENGINE_META
            and bool(chosen_entry.get("installed"))
            and chosen_entry.get("state") != "broken"
        )
        if not is_usable:
            ready = next((x for x in enriched if x["installed"] and x["state"] == "ready"), None)
            any_inst = next((x for x in enriched if x["installed"] and x["state"] != "broken"), None)
            fallback = ready or any_inst
            if fallback is not None:
                active_name = str(fallback["name"])
                chosen_entry = fallback
            elif active_name not in CLI_ENGINE_META:
                active_name = str((enriched[0] if enriched else {}).get("name", "hermes"))
                chosen_entry = next((x for x in enriched if x["name"] == active_name), None)

        return {
            "active": active_name,
            "active_label": (chosen_entry or {}).get("label") or active_name,
            "active_model": (chosen_entry or {}).get("model") or "",
            "active_vision": bool((chosen_entry or {}).get("supports_vision", False)),
            "dream_active": dream_active,
            "configured_provider": configured_provider,
            "harnesses": enriched,
        }

    def get_snapshot(
        self,
        cfg_obj: Any,
        *,
        refresh: bool = False,
        target_engine: str | None = None,
        hydrate_path: bool = False,
    ) -> dict[str, Any]:
        """Return the full harnesses payload from cache (0 subprocesses on cache hit)."""
        from tomcat.harness.catalog import (
            CLI_ENGINE_META,
            get_engine_device_auth_status,
            get_engine_upgrade_status,
            infer_model_vision,
        )

        sandbox_seed = (
            self.store.get("sandbox_harnesses") if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1" else None
        )
        if isinstance(sandbox_seed, dict):
            return self._build_sandbox_payload(cfg_obj, sandbox_seed)

        if refresh:
            self.refresh(cfg_obj, target_engine=target_engine, force_models=True, hydrate_path=hydrate_path)
        else:
            with self._lock:
                has_any = bool(self._probes)
                probed_here = self._probed_in_process
                stale = (time.monotonic() - self._last_full_probe) > self.ttl_sec
            if not has_any:
                # Cold boot with no disk cache yet: do one synchronous initial probe
                self.refresh(cfg_obj, force_models=False, hydrate_path=hydrate_path)
            elif not probed_here or stale:
                # Instant return from disk/memory cache while revalidating in background
                self.refresh_async(cfg_obj, hydrate_path=not probed_here)

        sel = read_harness_selection(self.store)
        ov_str = sel["provider"] or None
        model_map = sel["models"]
        reason_map = sel["reasoning"]
        raw_vis_sidebar = self.store.get("harness_sidebar_visibility")
        sidebar_map = dict(raw_vis_sidebar) if isinstance(raw_vis_sidebar, dict) else {}

        with self._lock:
            probes_copy = dict(self._probes)

        enriched: list[dict[str, Any]] = []
        for name, meta in CLI_ENGINE_META.items():
            rec = probes_copy.get(name) or {}
            base_info = dict(rec.get("info") or {"name": name, "label": meta.get("label", name), "installed": False, "authenticated": False})
            disc = dict(rec.get("disc") or {"models": [], "default_model": "", "default_reasoning": "", "health_error": ""})
            upd_info = dict(rec.get("upd_info") or {"current_version": "", "latest_version": "", "update_available": False})
            acct_info = dict(rec.get("acct_info") or {"account_label": "", "account_plan": ""})
            installed = bool(base_info.get("installed"))
            is_auth = bool(base_info.get("authenticated"))
            cur_ver_raw = str(base_info.get("version") or "")
            enriched.append(
                self._assemble_entry(
                    name=name,
                    meta=meta,
                    base_info=base_info,
                    installed=installed,
                    is_auth=is_auth,
                    cur_ver_raw=cur_ver_raw,
                    disc=disc,
                    upd_info=upd_info,
                    acct_info=acct_info,
                    model_map=model_map,
                    reason_map=reason_map,
                    sidebar_map=sidebar_map,
                    upg_job=get_engine_upgrade_status(name),
                    auth_sess=get_engine_device_auth_status(name),
                    infer_model_vision=infer_model_vision,
                )
            )

        hcfg = getattr(cfg_obj, "harness", None)
        configured_provider = (getattr(hcfg, "provider", "") if hcfg else "") or "(legacy model.backend)"
        base_active = (
            (getattr(hcfg, "judge_provider", "") if hcfg else "")
            or (getattr(hcfg, "provider", "") if hcfg else "")
            or ("hermes" if getattr(getattr(cfg_obj, "model", None), "backend", "") == "hermes" else "")
        )
        dream_active = (getattr(hcfg, "dream_provider", "") if hcfg else "") or ov_str or base_active or "hermes"

        return self._finalize_payload(
            enriched=enriched,
            ov_str=ov_str,
            base_active=base_active,
            dream_active=dream_active,
            configured_provider=configured_provider,
        )
