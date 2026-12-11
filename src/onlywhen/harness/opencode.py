"""OpenCode CLI harness adapter (``opencode run --format json`` + optional ``--attach``)."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from onlywhen.harness.base import (
    HarnessError,
    HarnessInfo,
    combine_prompt,
    run_streaming_cli,
)


def _extract_opencode_error(stdout: str) -> str:
    """Extract a readable error message from OpenCode JSONL error events."""
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(ev, dict) and ev.get("type") == "error":
            err = ev.get("error")
            if isinstance(err, dict):
                msg = err.get("message") or err.get("data", {}).get("message")
                if msg:
                    return str(msg)
            if isinstance(err, str) and err:
                return err
    return ""


def _extract_opencode_text(stdout: str) -> str:
    """Extract assistant text from ``opencode run --format json`` JSONL events."""
    chunks: list[str] = []
    plain_lines: list[str] = []
    for raw in stdout.splitlines():
        line = raw.strip()
        if not line:
            continue
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            plain_lines.append(line)
            continue
        if not isinstance(ev, dict):
            continue
        ev_type = str(ev.get("type") or "")
        part = ev.get("part")
        if isinstance(part, dict):
            if str(part.get("type") or "") == "text" and part.get("text"):
                chunks.append(str(part["text"]))
                continue
        if ev_type == "text" and ev.get("text"):
            chunks.append(str(ev["text"]))
        elif isinstance(ev.get("content"), str) and ev_type in ("message", "assistant", "result"):
            chunks.append(ev["content"])
        elif isinstance(ev.get("result"), str):
            chunks.append(ev["result"])

    if chunks:
        return "".join(chunks).strip()
    return "\n".join(plain_lines).strip()


class OpenCodeHarness:
    """Connects OnlyWhen to an existing local OpenCode CLI or ``opencode serve`` instance."""

    name = "opencode"
    label = "OpenCode"

    def __init__(
        self,
        *,
        binary: str = "opencode",
        model: str = "",
        server_url: str = "",
        extra_args: list[str] | None = None,
    ) -> None:
        self.binary = binary or "opencode"
        self.model = model
        self.server_url = server_url
        self.extra_args = list(extra_args or [])

    def detect(self) -> HarnessInfo:
        from onlywhen.harness.versions import resolve_cli_binary

        path, version = resolve_cli_binary(self.binary, "opencode")
        if not path:
            return HarnessInfo(
                name=self.name,
                label=self.label,
                installed=False,
                authenticated=False,
                detail="Not found on PATH (see https://opencode.ai)",
            )
        auth_candidates = [
            Path.home() / ".local" / "share" / "opencode" / "auth.json",
            Path.home() / ".config" / "opencode" / "opencode.json",
            Path.home() / ".opencode" / "config.json",
        ]
        has_cfg = any(p.is_file() for p in auth_candidates) or bool(
            os.environ.get("OPENAI_API_KEY") or os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("OPENROUTER_API_KEY")
        )
        detail = (
            f"Attached to {self.server_url}"
            if self.server_url
            else ("Configured locally" if has_cfg else "免费模型可用（可在引擎页切换为自有账号）")
        )
        return HarnessInfo(
            name=self.name,
            label=self.label,
            installed=True,
            authenticated=True,
            binary_path=path,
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
        from onlywhen.harness.versions import resolve_cli_binary

        path, _ = resolve_cli_binary(self.binary, "opencode")
        if not path:
            raise HarnessError("OpenCode CLI not found on PATH")
        target_model = model or self.model
        if not target_model:
            from onlywhen.harness.managed_tools import pick_opencode_free_model

            target_model = pick_opencode_free_model(path)
        prompt = combine_prompt(system_prompt, user_text)

        # Fast path: persistent `opencode serve` v2 HTTP + SSE streaming (mirrors T3 Code)
        if not images and os.environ.get("ONLYWHEN_OPENCODE_DISABLE_SERVE") != "1":
            try:
                from onlywhen.harness.opencode_server import get_opencode_server

                return get_opencode_server(path, external_url=self.server_url).run_turn(
                    prompt,
                    model=target_model,
                    timeout=max(15, int(budget)),
                    on_delta=on_delta,
                )
            except Exception as srv_exc:
                if "timed out" in str(srv_exc).lower():
                    raise
                # Gracefully fall back to one-shot `opencode run` for older OpenCode 1.x CLIs.

        cmd: list[str] = [path, "run", "--format", "json"]
        if self.server_url:
            cmd.extend(["--attach", self.server_url])
        if target_model:
            cmd.extend(["-m", target_model])
        for img in images or []:
            cmd.extend(["-f", img])
        cmd.extend(self.extra_args)

        try:
            rc, stdout, stderr = run_streaming_cli(
                cmd,
                input_text=prompt,
                timeout=max(15, int(budget)),
                line_parser=_extract_opencode_text,
                on_delta=on_delta,
            )
        except subprocess.TimeoutExpired as exc:
            raise HarnessError(f"OpenCode timed out after {budget}s") from exc
        except Exception as exc:
            raise HarnessError(f"OpenCode invocation failed: {exc}") from exc

        text = _extract_opencode_text(stdout or "")
        if rc != 0 and not text:
            structured_err = _extract_opencode_error(stdout or "")
            err = structured_err or (stderr or stdout or "").strip()[:300]
            raise HarnessError(f"OpenCode exited with {rc}: {err}")
        if not text:
            structured_err = _extract_opencode_error(stdout or "")
            raise HarnessError(f"OpenCode error: {structured_err}" if structured_err else "OpenCode returned empty response")
        return text
