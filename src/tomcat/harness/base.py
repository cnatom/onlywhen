"""Harness Connector base seam: protocol, detection metadata, and cross-platform subprocess helpers."""

from __future__ import annotations

import os
import subprocess
from dataclasses import dataclass
from typing import Any, Protocol

from tomcat.agent.runner import ModelError


class HarnessError(ModelError):
    """Raised when an external agent harness fails to execute or returns unusable output."""


@dataclass(frozen=True)
class HarnessInfo:
    """Discovery & readiness snapshot for a local or remote agent harness."""

    name: str
    label: str
    installed: bool
    authenticated: bool
    binary_path: str = ""
    version: str = ""
    detail: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "installed": self.installed,
            "authenticated": self.authenticated,
            "binary_path": self.binary_path,
            "version": self.version,
            "detail": self.detail,
        }


class HarnessAdapter(Protocol):
    """Provider-agnostic seam bridging external harnesses (Codex, OpenCode, Hermes, Claude, Direct API).

    Conforms to ``ModelRunner`` so Judge, Dream, and ConversationEngine can drive any
    connected harness without knowing its wire protocol.
    """

    name: str
    label: str

    def detect(self) -> HarnessInfo: ...

    def run(
        self,
        system_prompt: str,
        user_text: str,
        *,
        budget: int = 60,
        model: str | None = None,
    ) -> str: ...


def subprocess_hidden_kwargs() -> dict[str, Any]:
    """Return platform-safe subprocess kwargs that suppress console windows on Windows."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def probe_version(binary: str, args: list[str] | None = None, timeout: int = 5) -> str:
    """Best-effort CLI version probe."""
    try:
        proc = subprocess.run(
            [binary, *(args or ["--version"])],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **subprocess_hidden_kwargs(),
        )
        out = (proc.stdout or proc.stderr or "").strip()
        return out.splitlines()[0][:80] if out else ""
    except Exception:
        return ""


def combine_prompt(system_prompt: str, user_text: str) -> str:
    """Format a clear system + input payload for headless CLI harnesses."""
    return (
        "<system_instructions>\n"
        f"{system_prompt.strip()}\n"
        "</system_instructions>\n\n"
        "<input>\n"
        f"{user_text.strip()}\n"
        "</input>\n\n"
        "Respond strictly following the system instructions. Do not run shell commands or modify files."
    )
