"""Harness Connector base seam: protocol, detection metadata, and cross-platform subprocess helpers."""

from __future__ import annotations

import os
import subprocess
import threading
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from onlywhen.agent.runner import ModelError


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
    works_without_auth: bool = False

    @property
    def ready(self) -> bool:
        return self.installed and (self.authenticated or self.works_without_auth)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "label": self.label,
            "installed": self.installed,
            "authenticated": self.authenticated,
            "binary_path": self.binary_path,
            "version": self.version,
            "detail": self.detail,
            "works_without_auth": self.works_without_auth,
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
        images: list[str] | None = None,
        on_delta: Callable[[str], None] | None = None,
    ) -> str: ...


def subprocess_hidden_kwargs() -> dict[str, Any]:
    """Return platform-safe subprocess kwargs that suppress console windows on Windows."""
    if os.name == "nt":
        return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}
    return {}


def probe_version(binary: str, args: list[str] | None = None, timeout: int = 5) -> str:
    """Best-effort CLI version probe (returns empty string if binary fails)."""
    try:
        proc = subprocess.run(
            [binary, *(args or ["--version"])],
            capture_output=True,
            timeout=timeout,
            **subprocess_hidden_kwargs(),
        )
        if proc.returncode != 0:
            return ""
        raw = proc.stdout or proc.stderr or b""
        try:
            out = raw.decode("utf-8").strip()
        except UnicodeDecodeError:
            out = raw.decode("gbk", errors="replace").strip()
        first = out.splitlines()[0].strip() if out else ""
        # Reject obvious Windows/shell error paths or replacement chars
        if not first or "\ufffd" in first or ":\\" in first:
            return ""
        return first[:80]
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


def run_streaming_cli(
    cmd: list[str],
    *,
    input_text: str | None = None,
    timeout: int = 60,
    line_parser: Callable[[str], str] | None = None,
    on_delta: Callable[[str], None] | None = None,
) -> tuple[int, str, str]:
    """Run a CLI subprocess while streaming stdout lines to ``on_delta`` in real time.

    When ``on_delta`` is omitted, uses ``subprocess.run`` directly for minimal overhead.
    """
    from onlywhen.harness.shell_env import sync_system_proxy_env

    sync_system_proxy_env()
    if on_delta is None:
        proc_r = subprocess.run(
            cmd,
            input=input_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=max(15, int(timeout)),
            **subprocess_hidden_kwargs(),
        )
        return proc_r.returncode, proc_r.stdout or "", proc_r.stderr or ""

    proc = subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE if input_text is not None else subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        **subprocess_hidden_kwargs(),
    )
    stderr_chunks: list[str] = []

    def _drain_stderr() -> None:
        if proc.stderr:
            try:
                stderr_chunks.append(proc.stderr.read())
            except Exception:
                pass

    err_thread = threading.Thread(target=_drain_stderr, daemon=True)
    err_thread.start()

    if input_text is not None and proc.stdin:
        try:
            proc.stdin.write(input_text)
            proc.stdin.close()
        except Exception:
            pass

    stdout_lines: list[str] = []
    timed_out = threading.Event()

    def _kill_on_timeout() -> None:
        timed_out.set()
        try:
            proc.kill()
        except Exception:
            pass

    timer = threading.Timer(max(15, int(timeout)), _kill_on_timeout)
    timer.daemon = True
    timer.start()
    try:
        if proc.stdout:
            for line in proc.stdout:
                stdout_lines.append(line)
                if on_delta and line_parser:
                    try:
                        chunk = line_parser(line)
                        if chunk:
                            on_delta(chunk)
                    except Exception:
                        pass
        proc.wait()
    finally:
        timer.cancel()
    err_thread.join(timeout=2)

    if timed_out.is_set():
        raise subprocess.TimeoutExpired(cmd, timeout)
    return proc.returncode, "".join(stdout_lines), "".join(stderr_chunks)
