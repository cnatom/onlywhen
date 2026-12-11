"""Codex CLI harness adapter (headless JSONL via ``codex exec --json``)."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

from onlywhen.harness.base import (
    HarnessError,
    HarnessInfo,
    combine_prompt,
    probe_version,
    run_streaming_cli,
    subprocess_hidden_kwargs,
)

_CODEX_EXEC_FLAGS_CACHE: dict[str, set[str]] = {}


def _codex_supported_exec_flags(binary_path: str) -> set[str]:
    """Detect optional speedup flags supported by this Codex CLI build (cached per path)."""
    cached = _CODEX_EXEC_FLAGS_CACHE.get(binary_path)
    if cached is not None:
        return cached
    supported: set[str] = set()
    try:
        proc = subprocess.run(
            [binary_path, "exec", "--help"],
            capture_output=True,
            text=True,
            timeout=5,
            **subprocess_hidden_kwargs(),
        )
        help_txt = (proc.stdout or "") + (proc.stderr or "")
        for flag in ("--ephemeral", "--ignore-user-config"):
            if flag in help_txt:
                supported.add(flag)
    except Exception:
        pass
    _CODEX_EXEC_FLAGS_CACHE[binary_path] = supported
    return supported


def _extract_codex_text(stdout: str) -> str:
    """Extract the final assistant message from ``codex exec --json`` JSONL output."""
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
        # codex exec --json emits item.completed with item.type == "agent_message"
        item = ev.get("item")
        if isinstance(item, dict):
            itype = str(item.get("type") or "")
            if itype in ("agent_message", "message", "text") and item.get("text"):
                chunks.append(str(item["text"]))
                continue
            content = item.get("content")
            if isinstance(content, list):
                for part in content:
                    if isinstance(part, dict) and part.get("text"):
                        chunks.append(str(part["text"]))
        if ev_type in ("message", "agent_message", "text", "result") and ev.get("text"):
            chunks.append(str(ev["text"]))
        elif isinstance(ev.get("delta"), str):
            chunks.append(ev["delta"])
        elif isinstance(ev.get("result"), str):
            chunks.append(ev["result"])

    if chunks:
        return "\n".join(chunks).strip()
    return "\n".join(plain_lines).strip()


class CodexHarness:
    """Connects OnlyWhen to an existing local OpenAI Codex CLI installation."""

    name = "codex"
    label = "Codex CLI"

    def __init__(
        self,
        *,
        binary: str = "codex",
        model: str = "",
        sandbox: str = "read-only",
        extra_args: list[str] | None = None,
    ) -> None:
        self.binary = binary or "codex"
        self.model = model
        self.sandbox = sandbox or "read-only"
        self.extra_args = list(extra_args or [])

    def detect(self) -> HarnessInfo:
        from onlywhen.harness.catalog import find_best_cli_binary

        if self.binary == "codex":
            path, version = find_best_cli_binary("codex")
        else:
            path = shutil.which(self.binary)
            version = probe_version(path) if path else ""
        if not path:
            return HarnessInfo(
                name=self.name,
                label=self.label,
                installed=False,
                authenticated=False,
                detail="Not found on PATH (install with: npm i -g @openai/codex)",
            )
        auth_file = Path.home() / ".codex" / "auth.json"
        authed = auth_file.is_file() or bool(os.environ.get("OPENAI_API_KEY") or os.environ.get("CODEX_API_KEY"))
        detail = "Logged in via ~/.codex/auth.json" if auth_file.is_file() else (
            "Authenticated via environment key" if authed else "Run `codex login` to authenticate"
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
        from onlywhen.harness.catalog import find_best_cli_binary

        path = find_best_cli_binary("codex")[0] if self.binary == "codex" else shutil.which(self.binary)
        if not path:
            raise HarnessError("Codex CLI not found on PATH")
        target_model = model or self.model
        prompt = combine_prompt(system_prompt, user_text)

        # Fast path: use persistent `codex app-server` for real token-level streaming (~1-2s warm)
        # when running text turns (images fall back to `codex exec -i ...`).
        if not images and os.environ.get("ONLYWHEN_CODEX_DISABLE_APP_SERVER") != "1":
            effort = ""
            for idx, arg in enumerate(self.extra_args):
                if arg == "-c" and idx + 1 < len(self.extra_args):
                    val = self.extra_args[idx + 1]
                    if "model_reasoning_effort" in val and "=" in val:
                        effort = val.split("=", 1)[1].strip().strip('"').strip("'")
            try:
                from onlywhen.harness.codex_app_server import get_codex_app_server

                return get_codex_app_server(path).run_turn(
                    prompt,
                    model=target_model,
                    sandbox=self.sandbox,
                    effort=effort,
                    timeout=max(15, int(budget)),
                    on_delta=on_delta,
                )
            except Exception as app_exc:
                # If the persistent server timed out, surface immediately rather than hanging again.
                if "timed out" in str(app_exc).lower():
                    raise
                # Otherwise gracefully fall back to one-shot `codex exec` for older Codex CLIs.

        cmd: list[str] = [
            path,
            "exec",
            "--json",
            "--sandbox",
            self.sandbox,
            "--skip-git-repo-check",
        ]
        opt_flags = _codex_supported_exec_flags(path)
        if "--ephemeral" in opt_flags:
            cmd.append("--ephemeral")
        if "--ignore-user-config" in opt_flags:
            cmd.append("--ignore-user-config")
        if target_model:
            cmd.extend(["-m", target_model])
        for img in images or []:
            cmd.extend(["-i", img])
        cmd.extend(self.extra_args)
        cmd.append("-")

        try:
            rc, stdout, stderr = run_streaming_cli(
                cmd,
                input_text=prompt,
                timeout=max(15, int(budget)),
                line_parser=_extract_codex_text,
                on_delta=on_delta,
            )
        except subprocess.TimeoutExpired as exc:
            raise HarnessError(f"Codex timed out after {budget}s") from exc
        except Exception as exc:
            raise HarnessError(f"Codex invocation failed: {exc}") from exc

        text = _extract_codex_text(stdout or "")
        if rc != 0 and not text:
            err = (stderr or stdout or "").strip()[:300]
            raise HarnessError(f"Codex exited with {rc}: {err}")
        if not text:
            raise HarnessError("Codex returned empty response")
        return text
