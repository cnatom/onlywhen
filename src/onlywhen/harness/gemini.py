"""Gemini CLI harness adapter (``gemini -p --output-format json``)."""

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
    subprocess_hidden_kwargs,
)


def _extract_gemini_text(stdout: str) -> str:
    """Extract assistant response from Gemini CLI JSON or plain stdout."""
    text = (stdout or "").strip()
    if not text:
        return ""
    try:
        obj = json.loads(text)
        if isinstance(obj, dict):
            for key in ("response", "text", "result", "content"):
                val = obj.get(key)
                if isinstance(val, str) and val.strip():
                    return val.strip()
    except json.JSONDecodeError:
        pass
    chunks: list[str] = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        try:
            ev = json.loads(s)
            if isinstance(ev, dict):
                for key in ("response", "delta", "text", "result"):
                    v = ev.get(key)
                    if isinstance(v, str) and v:
                        chunks.append(v)
                        break
        except json.JSONDecodeError:
            chunks.append(s)
    return "\n".join(chunks).strip()


class GeminiHarness:
    """Connects OnlyWhen to Google's Gemini CLI."""

    name = "gemini"
    label = "Gemini CLI"

    def __init__(
        self,
        *,
        binary: str = "gemini",
        model: str = "",
        extra_args: list[str] | None = None,
    ) -> None:
        self.binary = binary or "gemini"
        self.model = model
        self.extra_args = list(extra_args or [])

    def detect(self) -> HarnessInfo:
        from onlywhen.harness.versions import resolve_cli_binary

        path, version = resolve_cli_binary(self.binary, "gemini")
        if not path:
            return HarnessInfo(
                name=self.name,
                label=self.label,
                installed=False,
                authenticated=False,
                detail="未安装（npm install -g @google/gemini-cli）",
            )
        gdir = Path.home() / ".gemini"
        authed = gdir.is_dir() or bool(os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        detail = "已登录" if authed else "请运行 gemini 完成登录"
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

        path, _ = resolve_cli_binary(self.binary, "gemini")
        if not path:
            raise HarnessError("Gemini CLI 未安装")
        chosen_model = (model or self.model or "").strip()
        prompt = combine_prompt(system_prompt, user_text)
        if images:
            prompt += "\n\nAttached image files:\n" + "\n".join(f"- {p}" for p in images)
        cmd = [path, "-p", prompt, "--output-format", "json"]
        if chosen_model and chosen_model != "default":
            cmd.extend(["-m", chosen_model])
        cmd.extend(self.extra_args)
        from onlywhen.harness.shell_env import sync_system_proxy_env

        sync_system_proxy_env()
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=max(15, budget),
                **subprocess_hidden_kwargs(),
            )
        except subprocess.TimeoutExpired as exc:
            raise HarnessError(f"Gemini CLI 超时（{budget}s）") from exc
        except OSError as exc:
            raise HarnessError(f"无法启动 Gemini CLI: {exc}") from exc

        out = _extract_gemini_text(proc.stdout or "")
        if proc.returncode != 0 and not out:
            err = (proc.stderr or proc.stdout or "").strip()[:300]
            raise HarnessError(f"Gemini CLI 退出码 {proc.returncode}: {err}")
        if on_delta and out:
            on_delta(out)
        return out
