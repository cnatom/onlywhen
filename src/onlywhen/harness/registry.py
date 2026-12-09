"""Harness Registry: auto-detection, factory lookup, and role-based resolution."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from onlywhen.harness.base import HarnessAdapter, HarnessError, HarnessInfo
from onlywhen.harness.claude import ClaudeCodeHarness
from onlywhen.harness.codex import CodexHarness
from onlywhen.harness.direct import DirectAPIHarness
from onlywhen.harness.gemini import GeminiHarness
from onlywhen.harness.hermes import HermesHarness
from onlywhen.harness.opencode import OpenCodeHarness

if TYPE_CHECKING:
    from onlywhen.config import Config

BUILT_IN_HARNESSES: tuple[str, ...] = ("hermes", "codex", "opencode", "claude", "gemini", "direct-api")

_ALIASES: dict[str, str] = {
    "openai": "direct-api",
    "direct": "direct-api",
    "api": "direct-api",
    "claude-code": "claude",
    "hermes-agent": "hermes",
    "gemini-cli": "gemini",
}


def normalize_harness_name(name: str) -> str:
    cleaned = (name or "").strip().lower()
    return _ALIASES.get(cleaned, cleaned)


def build_harness(name: str, config: Config) -> HarnessAdapter:
    """Instantiate a specific harness adapter by name."""
    norm = normalize_harness_name(name)
    hcfg = config.harness
    if norm == "codex":
        return CodexHarness(
            binary=hcfg.codex_bin,
            model=hcfg.model,
            sandbox=hcfg.sandbox,
        )
    if norm == "opencode":
        return OpenCodeHarness(
            binary=hcfg.opencode_bin,
            model=hcfg.model,
            server_url=hcfg.opencode_server_url,
        )
    if norm == "hermes":
        return HermesHarness(
            binary=hcfg.hermes_bin,
            model=hcfg.model,
            model_config=config.model,
        )
    if norm == "claude":
        return ClaudeCodeHarness(
            binary=hcfg.claude_bin,
            model=hcfg.model,
        )
    if norm == "gemini":
        return GeminiHarness(
            binary=hcfg.gemini_bin,
            model=hcfg.model,
        )
    if norm == "direct-api":
        return DirectAPIHarness(config.model)
    raise HarnessError(f"Unknown harness provider: {name!r} (expected one of {', '.join(BUILT_IN_HARNESSES)})")


def detect_harnesses(config: Config) -> list[HarnessInfo]:
    """Probe all built-in harnesses on the local machine."""
    return [build_harness(name, config).detect() for name in BUILT_IN_HARNESSES]


def resolve_harness(
    config: Config,
    *,
    role: str = "judge",
    override_provider: str | None = None,
) -> HarnessAdapter:
    """Resolve the active harness for a given role (``judge`` | ``dream`` | ``converse``).

    Resolution precedence:
    1. Explicit ``override_provider`` (e.g., from runtime SQLite meta switch in ``/ui``)
    2. Role-specific config (``harness.dream_provider`` / ``harness.judge_provider``)
    3. ``harness.provider`` (supports ``auto`` detection)
    4. Backward-compatible fallback to legacy ``model.backend`` (``openai`` / ``hermes``)
    """
    hcfg = config.harness
    chosen = (override_provider or "").strip()
    if not chosen:
        if role == "dream" and hcfg.dream_provider:
            chosen = hcfg.dream_provider
        elif role == "judge" and hcfg.judge_provider:
            chosen = hcfg.judge_provider
        elif hcfg.provider:
            chosen = hcfg.provider

    if not chosen:
        # Seamless backward compatibility with existing config.toml that only has [model]
        chosen = "hermes" if config.model.backend == "hermes" else "direct-api"

    if chosen.lower() == "auto":
        for info in detect_harnesses(config):
            if info.installed and info.authenticated:
                return build_harness(info.name, config)
        # Fallback to direct-api even if unauthenticated so error messages stay clear
        return DirectAPIHarness(config.model)

    return build_harness(chosen, config)


def summarize_harnesses(config: Config, *, active_override: str | None = None) -> dict[str, Any]:
    """Return a JSON-serializable summary for CLI ``owhen harness list`` and ``/api/harnesses``."""
    infos = detect_harnesses(config)
    active = resolve_harness(config, role="judge", override_provider=active_override)
    dream_active = resolve_harness(config, role="dream", override_provider=active_override)
    return {
        "active": active.name,
        "dream_active": dream_active.name,
        "configured_provider": config.harness.provider or "(legacy model.backend)",
        "harnesses": [i.to_dict() for i in infos],
    }
