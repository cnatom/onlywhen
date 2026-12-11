"""Direct OpenAI-compatible HTTP API fallback harness."""

from __future__ import annotations

from collections.abc import Callable

from onlywhen.agent.runner import OpenAICompatibleRunner
from onlywhen.config import ModelConfig
from onlywhen.harness.base import HarnessInfo


class DirectAPIHarness:
    """Zero-CLI fallback harness using any OpenAI-compatible ``/chat/completions`` endpoint."""

    name = "direct-api"
    label = "Direct API (OpenAI-compatible)"

    def __init__(self, model_config: ModelConfig) -> None:
        self.model_config = model_config
        self._runner = OpenAICompatibleRunner(model_config)

    def detect(self) -> HarnessInfo:
        has_key = bool(self.model_config.api_key)
        return HarnessInfo(
            name=self.name,
            label=self.label,
            installed=True,
            authenticated=has_key,
            binary_path=self.model_config.base_url,
            version=self.model_config.model,
            detail=(
                f"{self.model_config.model} @ {self.model_config.base_url}"
                if has_key
                else f"Set {self.model_config.api_key_env} to use Direct API"
            ),
        )

    def run(
        self,
        system_prompt: str,
        user_text: str,
        *,
        budget: int = 60,
        model: str | None = None,
        images: list[str] | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        out = self._runner.run(system_prompt, user_text, budget=budget, model=model, images=images)
        if on_delta and out:
            on_delta(out)
        return out
