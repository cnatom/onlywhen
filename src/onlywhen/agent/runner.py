"""ModelRunner seam: OpenAI-compatible HTTP adapter, Hermes adapter, and FakeRunner."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from collections import deque
from collections.abc import Callable
from typing import Any, Protocol

from onlywhen.config import ModelConfig


class ModelError(RuntimeError):
    pass


class ModelRunner(Protocol):
    """Single-turn, tool-free LLM invocation seam (untrusted mail bodies never get direct tools)."""

    def run(
        self,
        system_prompt: str,
        user_text: str,
        *,
        budget: int = 60,
        model: str | None = None,
    ) -> str: ...


class OpenAICompatibleRunner:
    """Zero-dependency HTTP client for any OpenAI-compatible ``/chat/completions`` endpoint."""

    def __init__(self, config: ModelConfig) -> None:
        self.config = config

    def run(
        self,
        system_prompt: str,
        user_text: str,
        *,
        budget: int = 60,
        model: str | None = None,
        images: list[str] | None = None,
    ) -> str:
        api_key = self.config.api_key
        if not api_key:
            raise ModelError(f"API key missing (set env {self.config.api_key_env})")
        url = self.config.base_url.rstrip("/") + "/chat/completions"
        user_content: Any = user_text
        if images:
            parts: list[dict[str, Any]] = []
            if user_text:
                parts.append({"type": "text", "text": user_text})
            for img_url in images[:4]:
                if img_url:
                    parts.append({"type": "image_url", "image_url": {"url": img_url}})
            user_content = parts
        payload = {
            "model": model or self.config.model,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content},
            ],
            "temperature": 0.2,
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {api_key}",
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=max(10, int(budget))) as resp:
                body = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:300]
            raise ModelError(f"HTTP {exc.code}: {detail}") from exc
        except Exception as exc:
            raise ModelError(f"model request failed: {exc}") from exc
        try:
            content = body["choices"][0]["message"]["content"]
        except (KeyError, IndexError, TypeError) as exc:
            raise ModelError("unexpected chat/completions response") from exc
        if not content or not str(content).strip():
            raise ModelError("model returned empty response")
        return str(content)


class HermesRunner:
    """Adapter for running inside a Hermes agent environment."""

    def __init__(self, config: ModelConfig) -> None:
        self.config = config

    def run(
        self,
        system_prompt: str,
        user_text: str,
        *,
        budget: int = 60,
        model: str | None = None,
    ) -> str:
        from hermes_cli.config import load_config as load_hermes_config  # type: ignore[import-not-found]
        from hermes_cli.runtime_provider import resolve_runtime_provider  # type: ignore[import-not-found]
        from run_agent import AIAgent  # type: ignore[import-not-found]

        cfg = load_hermes_config()
        m_cfg = cfg["model"]
        target = model or m_cfg["default"]
        runtime = resolve_runtime_provider(requested=m_cfg["provider"], target_model=target)
        agent = AIAgent(
            model=target,
            provider=runtime["provider"],
            api_key=runtime.get("api_key"),
            base_url=runtime.get("base_url"),
            api_mode=runtime.get("api_mode"),
            enabled_toolsets=[],
            quiet_mode=True,
            skip_memory=True,
            max_iterations=1,
            run_budget_seconds=budget,
            ephemeral_system_prompt=system_prompt,
        )
        if getattr(agent, "tools", None):
            raise ModelError("proactive composer must not have tools")
        result = agent.run_conversation(user_text)
        if result.get("failed") or not result.get("final_response"):
            raise ModelError("Hermes model did not return a usable response")
        return str(result["final_response"])


class FakeRunner:
    """Deterministic in-memory runner for unit and integration tests."""

    def __init__(
        self,
        responses: list[str] | None = None,
        handler: Callable[[str, str], str] | None = None,
    ) -> None:
        self._queue: deque[str] = deque(responses or [])
        self._handler = handler
        self.calls: list[dict[str, str]] = []

    def run(
        self,
        system_prompt: str,
        user_text: str,
        *,
        budget: int = 60,
        model: str | None = None,
    ) -> str:
        self.calls.append({"system": system_prompt, "user": user_text})
        if self._handler is not None:
            return self._handler(system_prompt, user_text)
        if not self._queue:
            raise ModelError("FakeRunner queue exhausted")
        return self._queue.popleft()


def build_runner(config: ModelConfig) -> ModelRunner:
    if config.backend == "hermes":
        return HermesRunner(config)
    return OpenAICompatibleRunner(config)
