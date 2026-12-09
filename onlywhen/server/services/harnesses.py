"""Harness status aggregation and active runner resolution."""

from __future__ import annotations

import os
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from onlywhen.server.context import ServerContext


def build_harnesses_payload(ctx: ServerContext, cfg_obj: Any, *, refresh_models: bool = False) -> dict[str, Any]:
    from onlywhen.harness.catalog import (
        CLI_ENGINE_META,
        check_engine_update,
        discover_cli_models,
        discover_engine_account,
        get_engine_device_auth_status,
        get_engine_upgrade_status,
        infer_model_vision,
    )
    from onlywhen.harness.registry import summarize_harnesses

    active_ov = ctx.store.get("harness_override")
    ov_str = str(active_ov) if isinstance(active_ov, str) and active_ov else None
    if ov_str == "direct-api" or (ov_str and ov_str.startswith("custom:")):
        ov_str = None
    raw_models = ctx.store.get("harness_models")
    model_map = dict(raw_models) if isinstance(raw_models, dict) else {}
    raw_reason = ctx.store.get("harness_reasoning")
    reason_map = dict(raw_reason) if isinstance(raw_reason, dict) else {}
    raw_vis_sidebar = ctx.store.get("harness_sidebar_visibility")
    sidebar_map = dict(raw_vis_sidebar) if isinstance(raw_vis_sidebar, dict) else {}

    sandbox_seed = ctx.store.get("sandbox_harnesses") if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1" else None
    base_sum = summarize_harnesses(cfg_obj, active_override=ov_str)

    enriched: list[dict[str, Any]] = []
    for h in base_sum.get("harnesses") or []:
        name = str(h.get("name") or "")
        if name not in CLI_ENGINE_META:
            continue
        meta = CLI_ENGINE_META[name]
        sb_item = (
            sandbox_seed.get(name)
            if isinstance(sandbox_seed, dict) and isinstance(sandbox_seed.get(name), dict)
            else None
        )
        installed = bool(sb_item.get("installed")) if sb_item is not None else bool(h.get("installed"))
        if sb_item is not None:
            disc = {
                "models": list(sb_item.get("models") or []),
                "default_model": str(sb_item.get("default_model") or ""),
                "default_reasoning": str(sb_item.get("default_reasoning") or ""),
            }
        else:
            disc = (
                discover_cli_models(name, force=refresh_models)
                if installed
                else {"models": [], "default_model": "", "default_reasoning": ""}
            )
        real_models = list(disc.get("models") or [])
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
        cur_reasoning = str(
            reason_map.get(name) or disc.get("default_reasoning") or ("low" if meta.get("supports_reasoning") else "")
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

        raw_ver_display = cur_ver_raw or h.get("version") or ""
        clean_ver_display = (
            f"v{upd_info['current_version']}"
            if upd_info.get("current_version")
            else str(raw_ver_display).split("·")[0].strip()
        )
        enriched.append(
            {
                **h,
                "installed": installed,
                "authenticated": is_auth,
                "version": clean_ver_display,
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


def resolve_fast_runner(ctx: ServerContext, cfg_obj: Any) -> tuple[Any, str | None, bool, str]:
    """Return ``(runner, model_override, supports_vision, engine_label)`` for the active CLI."""
    from onlywhen.harness.registry import resolve_harness

    payload = build_harnesses_payload(ctx, cfg_obj)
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
