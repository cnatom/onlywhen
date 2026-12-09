"""Hermes Agent harness adapter (CLI ``hermes chat -q --format stream-json`` + in-process fallback)."""

from __future__ import annotations

import json
import subprocess
from collections.abc import Callable
from pathlib import Path

from tomcat.agent.runner import HermesRunner
from tomcat.config import ModelConfig
from tomcat.harness.base import (
    HarnessError,
    HarnessInfo,
    combine_prompt,
    run_streaming_cli,
)


def _extract_hermes_stream_delta(line: str) -> str:
    """Extract only incremental text deltas from ``hermes chat --format stream-json``."""
    s = (line or "").strip()
    if not s or not s.startswith("{"):
        return ""
    try:
        ev = json.loads(s)
    except json.JSONDecodeError:
        return ""
    if not isinstance(ev, dict):
        return ""
    ev_type = str(ev.get("type") or "")
    if ev_type in ("text", "delta") and isinstance(ev.get("text"), str) and ev["text"]:
        return ev["text"]
    if isinstance(ev.get("delta"), str) and ev["delta"]:
        return ev["delta"]
    return ""


def _extract_hermes_text(stdout: str) -> str:
    """Extract assistant response from ``hermes chat --format stream-json`` JSONL output."""
    chunks: list[str] = []
    final_response = ""
    plain_lines: list[str] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith(("Session:", "session_id:")):
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            plain_lines.append(line)
            continue
        if not isinstance(ev, dict):
            continue
        ev_type = str(ev.get("type") or "")
        if ev.get("final_response"):
            final_response = str(ev["final_response"])
        elif ev_type == "result" and isinstance(ev.get("text"), str) and ev["text"].strip():
            final_response = ev["text"]
        elif ev_type == "result" and isinstance(ev.get("result"), str) and ev["result"].strip():
            final_response = ev["result"]
        elif ev_type in ("text", "delta", "assistant") and ev.get("text"):
            chunks.append(str(ev["text"]))
        elif isinstance(ev.get("delta"), str):
            chunks.append(ev["delta"])

    if final_response.strip():
        return final_response.strip()
    if chunks:
        return "".join(chunks).strip()
    return "\n".join(plain_lines).strip()


class HermesHarness:
    """Connects OnlyWhen to Nous Research's Hermes Agent via headless CLI or in-process SDK."""

    name = "hermes"
    label = "Hermes Agent"

    def __init__(
        self,
        *,
        binary: str = "hermes",
        model: str = "",
        model_config: ModelConfig | None = None,
        extra_args: list[str] | None = None,
    ) -> None:
        self.binary = binary or "hermes"
        self.model = model
        self.model_config = model_config or ModelConfig(backend="hermes")
        self.extra_args = list(extra_args or [])

    def _has_in_process(self) -> bool:
        try:
            import importlib.util

            return importlib.util.find_spec("hermes_cli") is not None
        except Exception:
            return False

    def detect(self) -> HarnessInfo:
        from tomcat.harness.versions import resolve_cli_binary

        path, version = resolve_cli_binary(self.binary, "hermes")
        in_proc = self._has_in_process()
        if not path and not in_proc:
            return HarnessInfo(
                name=self.name,
                label=self.label,
                installed=False,
                authenticated=False,
                detail="Not found on PATH (see https://hermes-agent.nousresearch.com)",
            )
        version = version if path else "in-process"
        hermes_home = Path.home() / ".hermes"
        local_hermes = Path.home() / "AppData" / "Local" / "hermes"
        has_profile = hermes_home.is_dir() or local_hermes.is_dir() or in_proc
        detail = (
            "Available via CLI & profile"
            if path and has_profile
            else ("Available in-process" if in_proc else "Installed (run `hermes` to configure provider)")
        )
        return HarnessInfo(
            name=self.name,
            label=self.label,
            installed=True,
            authenticated=has_profile,
            binary_path=path or "in-process",
            version=version,
            detail=detail,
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
        from tomcat.harness.versions import resolve_cli_binary

        path, _ = resolve_cli_binary(self.binary, "hermes")
        # Prefer in-process HermesRunner when running inside Hermes's own Python environment
        # (preserves 100% compatibility with existing Windows Hermes setups).
        if self._has_in_process() and not path:
            out = HermesRunner(self.model_config).run(
                system_prompt, user_text, budget=budget, model=model or self.model or None
            )
            if on_delta and out:
                on_delta(out)
            return out

        if not path:
            raise HarnessError("Hermes CLI not found on PATH")

        prompt = combine_prompt(system_prompt, user_text)
        if images:
            prompt += "\n\nAttached image files:\n" + "\n".join(f"- {p}" for p in images)
        cmd: list[str] = [
            path,
            "chat",
            "--query-file",
            "-",
            "--oneshot",
            "--format",
            "stream-json",
        ]
        target_model = model or self.model
        if target_model:
            cmd.extend(["-m", target_model])
        cmd.extend(self.extra_args)

        try:
            rc, stdout, stderr = run_streaming_cli(
                cmd,
                input_text=prompt,
                timeout=max(15, int(budget)),
                line_parser=_extract_hermes_stream_delta,
                on_delta=on_delta,
            )
        except subprocess.TimeoutExpired as exc:
            raise HarnessError(f"Hermes timed out after {budget}s") from exc
        except Exception as exc:
            raise HarnessError(f"Hermes invocation failed: {exc}") from exc

        text = _extract_hermes_text(stdout or "")
        if rc != 0 and not text:
            err = (stderr or stdout or "").strip()[:300]
            raise HarnessError(f"Hermes exited with {rc}: {err}")
        if not text:
            raise HarnessError("Hermes returned empty response")
        return text
