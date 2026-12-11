"""Dynamic local model discovery and vision capability inference for CLI engines."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from onlywhen.harness.base import subprocess_hidden_kwargs
from onlywhen.harness.versions import decode_cli_output, find_best_cli_binary

VISION_HINTS = (
    "vl",
    "vision",
    "gpt-4o",
    "gpt-4.1",
    "gpt-5",
    "gpt-6",
    "o3",
    "o4",
    "claude",
    "gemini",
    "pixtral",
    "llava",
    "glm-4v",
    "qwen3.5",
)

_MODEL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SEC = 60.0


def infer_model_vision(model_name: str) -> bool:
    low = (model_name or "").strip().lower()
    if not low:
        return False
    return any(h in low for h in VISION_HINTS)


def invalidate_model_cache(engine_name: str | None = None) -> None:
    if engine_name is None:
        _MODEL_CACHE.clear()
    else:
        _MODEL_CACHE.pop(engine_name, None)


def _discover_codex_models() -> dict[str, Any]:
    """Read real models from ~/.codex/models_cache.json and default from ~/.codex/config.toml."""
    default_model = ""
    default_reasoning = ""
    cfg_path = Path.home() / ".codex" / "config.toml"
    if cfg_path.is_file():
        try:
            text = cfg_path.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'^\s*model\s*=\s*"([^"]+)"', text, flags=re.MULTILINE)
            if m:
                default_model = m.group(1).strip()
            r = re.search(r'^\s*model_reasoning_effort\s*=\s*"([^"]+)"', text, flags=re.MULTILINE)
            if r:
                default_reasoning = r.group(1).strip()
        except Exception:
            pass

    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    cache_path = Path.home() / ".codex" / "models_cache.json"
    if cache_path.is_file():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8", errors="replace"))
            items = raw.get("models") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            for it in items or []:
                if not isinstance(it, dict):
                    continue
                slug = str(it.get("slug") or it.get("id") or "").strip()
                if not slug or slug in seen or it.get("visibility") == "hide":
                    continue
                seen.add(slug)
                mods = it.get("input_modalities")
                vis = ("image" in mods) if isinstance(mods, list) else infer_model_vision(slug)
                levels_raw = it.get("supported_reasoning_levels") or []
                levels = [
                    str(x.get("effort") if isinstance(x, dict) else x)
                    for x in levels_raw
                    if (x.get("effort") if isinstance(x, dict) else x)
                ]
                models.append({"id": slug, "vision": bool(vis), "reasoning_levels": levels})
        except Exception:
            pass

    if default_model and default_model not in seen:
        models.insert(0, {"id": default_model, "vision": infer_model_vision(default_model), "reasoning_levels": []})

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": default_reasoning,
    }


def _discover_opencode_models() -> dict[str, Any]:
    """Read real callable models from `opencode models` and default from opencode.json."""
    default_model = ""
    for cand in (
        Path.home() / ".config" / "opencode" / "opencode.json",
        Path.home() / ".opencode" / "opencode.json",
    ):
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, dict) and data.get("model"):
                    default_model = str(data["model"]).strip()
                    break
            except Exception:
                pass

    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    health_error = ""
    binary = find_best_cli_binary("opencode")[0] or shutil.which("opencode")
    if binary:
        from onlywhen.harness.shell_env import sync_system_proxy_env

        sync_system_proxy_env()
        try:
            proc = subprocess.run(
                [binary, "models"],
                capture_output=True,
                timeout=8,
                **subprocess_hidden_kwargs(),
            )
            stdout_txt = decode_cli_output(proc.stdout)
            stderr_txt = decode_cli_output(proc.stderr)
            if proc.returncode == 0:
                for line in stdout_txt.splitlines():
                    mid = line.strip()
                    if not mid or " " in mid or mid.startswith("#") or mid in seen:
                        continue
                    seen.add(mid)
                    models.append({"id": mid, "vision": infer_model_vision(mid)})
            else:
                err_msg = (stderr_txt or stdout_txt).strip()
                if err_msg:
                    health_error = err_msg.splitlines()[0][:180]
        except Exception as exc:
            health_error = str(exc)[:180]

    if default_model and default_model not in seen:
        models.insert(0, {"id": default_model, "vision": infer_model_vision(default_model)})

    # Prefer opencode-go/* and opencode/* models ahead of potentially geo-restricted providers.
    def _opencode_rank(item: dict[str, Any]) -> tuple[int, str]:
        mid = str(item.get("id") or "")
        if default_model and mid == default_model:
            return (0, mid)
        if mid.startswith("opencode-go/"):
            return (1, mid)
        if mid.startswith("opencode/"):
            return (2, mid)
        return (3, mid)

    models.sort(key=_opencode_rank)

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": "",
        "health_error": health_error,
    }


def _discover_hermes_models() -> dict[str, Any]:
    """Read real configured model & fallbacks from ~/.hermes/config.yaml."""
    default_model = ""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(mid: str) -> None:
        m = (mid or "").strip().strip('"').strip("'")
        if not m or m in seen or m.startswith("#"):
            return
        seen.add(m)
        models.append({"id": m, "vision": infer_model_vision(m)})

    for cand in (
        Path.home() / ".hermes" / "config.yaml",
        Path.home() / "AppData" / "Local" / "hermes" / "config.yaml",
    ):
        if not cand.is_file():
            continue
        try:
            text = cand.read_text(encoding="utf-8", errors="replace")
            in_model_block = False
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if not line.startswith(" ") and not line.startswith("\t"):
                    in_model_block = stripped.startswith("model:")
                    continue
                if in_model_block:
                    m_def = re.match(r'^default\s*:\s*["\']?([^"\'#\s]+)', stripped)
                    if m_def and not default_model:
                        default_model = m_def.group(1).strip()
                        _add(default_model)
            for fm in re.finditer(r'^\s*(?:-\s*)?model\s*:\s*["\']?([A-Za-z0-9_.:/-]+)', text, flags=re.MULTILINE):
                val = fm.group(1).strip()
                if val and val not in ("true", "false", "null", "none"):
                    _add(val)
            break
        except Exception:
            pass

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": "",
    }


def _discover_claude_models() -> dict[str, Any]:
    """Read real configured models from ~/.claude/settings.json."""
    default_model = ""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(mid: str) -> None:
        m = (mid or "").strip()
        if not m or m in seen:
            return
        seen.add(m)
        models.append({"id": m, "vision": infer_model_vision(m)})

    cfg_path = Path.home() / ".claude" / "settings.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict):
                if data.get("model"):
                    default_model = str(data["model"]).strip()
                    _add(default_model)
                env = data.get("env")
                if isinstance(env, dict):
                    for key in (
                        "ANTHROPIC_MODEL",
                        "ANTHROPIC_DEFAULT_SONNET_MODEL",
                        "ANTHROPIC_DEFAULT_OPUS_MODEL",
                        "ANTHROPIC_DEFAULT_HAIKU_MODEL",
                        "ANTHROPIC_DEFAULT_FABLE_MODEL",
                    ):
                        val = str(env.get(key) or "").strip()
                        if val:
                            if not default_model and key in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL"):
                                default_model = val
                            _add(val)
        except Exception:
            pass

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": "",
    }


def _discover_gemini_models() -> dict[str, Any]:
    """Read real configured model from ~/.gemini/settings.json."""
    default_model = ""
    models: list[dict[str, Any]] = []
    cfg_path = Path.home() / ".gemini" / "settings.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict):
                m = data.get("model")
                if isinstance(m, dict) and m.get("name"):
                    default_model = str(m["name"]).strip()
                elif isinstance(m, str) and m.strip():
                    default_model = m.strip()
        except Exception:
            pass
    if default_model:
        models.append({"id": default_model, "vision": True})
    return {
        "models": models,
        "default_model": default_model,
        "default_reasoning": "",
    }


_DISCOVERERS: dict[str, Callable[[], dict[str, Any]]] = {
    "codex": _discover_codex_models,
    "opencode": _discover_opencode_models,
    "hermes": _discover_hermes_models,
    "claude": _discover_claude_models,
    "gemini": _discover_gemini_models,
}


def discover_cli_models(engine_name: str, *, force: bool = False) -> dict[str, Any]:
    """Return real callable models for an installed CLI engine (cached 60s)."""
    now = time.monotonic()
    if not force:
        entry = _MODEL_CACHE.get(engine_name)
        if entry is not None and now - entry[0] < _CACHE_TTL_SEC:
            return entry[1]

    fn = _DISCOVERERS.get(engine_name)
    res = fn() if fn is not None else {"models": [], "default_model": "", "default_reasoning": ""}
    _MODEL_CACHE[engine_name] = (now, res)
    return res
