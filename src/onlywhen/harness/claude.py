"""Claude Code CLI harness adapter (``claude -p --output-format stream-json``)."""

from __future__ import annotations

import json
import os
import subprocess
from collections.abc import Callable
from pathlib import Path

from onlywhen.harness.base import (
    HarnessError,
    HarnessInfo,
    run_streaming_cli,
)


def _extract_claude_stream_delta(line: str) -> str:
    """Extract incremental text deltas from ``claude -p --output-format stream-json --include-partial-messages``."""
    s = (line or "").strip()
    if not s:
        return ""
    try:
        ev = json.loads(s)
    except json.JSONDecodeError:
        return ""
    if not isinstance(ev, dict):
        return ""
    ev_type = str(ev.get("type") or "")
    if ev_type == "stream_event":
        inner = ev.get("event")
        if isinstance(inner, dict) and inner.get("type") == "content_block_delta":
            delta = inner.get("delta")
            if isinstance(delta, dict) and delta.get("type") == "text_delta" and delta.get("text"):
                return str(delta["text"])
        return ""
    if ev_type == "content_block_delta":
        delta = ev.get("delta")
        if isinstance(delta, dict) and delta.get("text"):
            return str(delta["text"])
    return ""


def _extract_claude_text(stdout: str) -> str:
    """Extract assistant response from ``claude -p --output-format stream-json`` JSONL."""
    chunks: list[str] = []
    final_result = ""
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
        if ev_type == "result" and isinstance(ev.get("result"), str):
            final_result = ev["result"]
        elif ev_type == "assistant":
            msg = ev.get("message")
            if isinstance(msg, dict) and isinstance(msg.get("content"), list):
                for part in msg["content"]:
                    if isinstance(part, dict) and part.get("type") == "text" and part.get("text"):
                        chunks.append(str(part["text"]))
        elif ev_type == "text" and ev.get("text"):
            chunks.append(str(ev["text"]))

    if final_result.strip():
        return final_result.strip()
    if chunks:
        return "\n".join(chunks).strip()
    return "\n".join(plain_lines).strip()


class ClaudeCodeHarness:
    """Connects OnlyWhen to an existing local Claude Code CLI installation."""

    name = "claude"
    label = "Claude Code"

    def __init__(
        self,
        *,
        binary: str = "claude",
        model: str = "",
        extra_args: list[str] | None = None,
    ) -> None:
        self.binary = binary or "claude"
        self.model = model
        self.extra_args = list(extra_args or [])

    def detect(self) -> HarnessInfo:
        from onlywhen.harness.versions import resolve_cli_binary

        path, version = resolve_cli_binary(self.binary, "claude")
        if not path:
            return HarnessInfo(
                name=self.name,
                label=self.label,
                installed=False,
                authenticated=False,
                detail="Not found on PATH (install with: npm i -g @anthropic-ai/claude-code)",
            )
        claude_dir = Path.home() / ".claude"
        authed = claude_dir.is_dir() or bool(os.environ.get("ANTHROPIC_API_KEY"))
        detail = (
            "Logged in locally"
            if claude_dir.is_dir()
            else ("Authenticated via ANTHROPIC_API_KEY" if authed else "Run `claude auth login` to authenticate")
        )
        return HarnessInfo(
            name=self.name,
            label=self.label,
            installed=True,
            authenticated=authed,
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

        path, _ = resolve_cli_binary(self.binary, "claude")
        if not path:
            raise HarnessError("Claude Code CLI not found on PATH")
        cmd: list[str] = [
            path,
            "-p",
            "--output-format",
            "stream-json",
            "--verbose",
            "--system-prompt",
            system_prompt,
            "--tools",
            "",
        ]
        if on_delta is not None:
            cmd.append("--include-partial-messages")
        target_model = model or self.model
        if target_model:
            cmd.extend(["--model", target_model])
        cmd.extend(self.extra_args)

        payload_text = user_text
        if images:
            payload_text += "\n\nAttached image files:\n" + "\n".join(f"- {p}" for p in images)

        try:
            rc, stdout, stderr = run_streaming_cli(
                cmd,
                input_text=payload_text,
                timeout=max(15, int(budget)),
                line_parser=_extract_claude_stream_delta,
                on_delta=on_delta,
            )
        except subprocess.TimeoutExpired as exc:
            raise HarnessError(f"Claude Code timed out after {budget}s") from exc
        except Exception as exc:
            raise HarnessError(f"Claude Code invocation failed: {exc}") from exc

        text = _extract_claude_text(stdout or "")
        if rc != 0 and not text:
            err = (stderr or stdout or "").strip()[:300]
            raise HarnessError(f"Claude Code exited with {rc}: {err}")
        if not text:
            raise HarnessError("Claude Code returned empty response")
        return text
