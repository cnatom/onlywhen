"""Harness status aggregation and active runner resolution."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from onlywhen.server.context import ServerContext


def build_harnesses_payload(
    ctx: ServerContext,
    cfg_obj: Any,
    *,
    refresh_models: bool = False,
    target_engine: str | None = None,
    hydrate_path: bool = False,
) -> dict[str, Any]:
    """Return cached or refreshed harnesses payload via ``ctx.harness_manager``."""
    return ctx.harness_manager.get_snapshot(
        cfg_obj,
        refresh=refresh_models,
        target_engine=target_engine,
        hydrate_path=hydrate_path,
    )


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
