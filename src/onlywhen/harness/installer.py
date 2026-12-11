"""CLI engine metadata, 1-click installation, and async background upgrades."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from onlywhen.harness.base import subprocess_hidden_kwargs
from onlywhen.harness.discovery import invalidate_model_cache
from onlywhen.harness.versions import (
    decode_cli_output,
    find_best_cli_binary,
    format_semver,
    invalidate_npm_cache,
    parse_semver,
)

CLI_ENGINE_META: dict[str, dict[str, Any]] = {
    "hermes": {
        "kind": "cli",
        "label": "Hermes",
        "tagline": "本地运行的 AI 助手",
        "install_cmd": [sys.executable, "-m", "pip", "install", "hermes-agent"],
        "install_hint": "pip install hermes-agent",
        "supports_reasoning": True,
        "reasoning_levels": ["low", "medium", "high"],
    },
    "codex": {
        "kind": "cli",
        "label": "Codex",
        "tagline": "OpenAI 官方 AI 助手",
        "install_cmd": ["npm", "install", "-g", "@openai/codex"],
        "install_hint": "npm install -g @openai/codex",
        "supports_reasoning": True,
        "reasoning_levels": ["low", "medium", "high"],
    },
    "opencode": {
        "kind": "cli",
        "label": "OpenCode",
        "tagline": "开源 AI 助手，支持多家模型",
        "install_cmd": ["npm", "install", "-g", "opencode-ai"],
        "install_hint": "npm install -g opencode-ai",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
    "claude": {
        "kind": "cli",
        "label": "Claude Code",
        "tagline": "Anthropic 官方 AI 助手",
        "install_cmd": ["npm", "install", "-g", "@anthropic-ai/claude-code"],
        "install_hint": "npm install -g @anthropic-ai/claude-code",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
    "gemini": {
        "kind": "cli",
        "label": "Gemini",
        "tagline": "Google 官方 AI 助手",
        "install_cmd": ["npm", "install", "-g", "@google/gemini-cli"],
        "install_hint": "npm install -g @google/gemini-cli",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
}

_LEGACY_CONFLICT_NPM_PACKAGES: dict[str, list[str]] = {
    "opencode": ["@opencode/cli"],
}

_UPGRADE_JOBS: dict[str, dict[str, Any]] = {}
_UPGRADE_LOCK = threading.Lock()


def _run_npm_global_install(
    cmd: list[str],
    *,
    engine_name: str,
    timeout: int = 240,
) -> tuple[int, str]:
    """Run an npm/CLI global install, auto-recovering from EEXIST shim conflicts."""
    from onlywhen.harness.shell_env import sync_system_proxy_env

    sync_system_proxy_env()
    proc = subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        **subprocess_hidden_kwargs(),
    )
    stdout_txt = decode_cli_output(proc.stdout).strip()
    stderr_txt = decode_cli_output(proc.stderr).strip()
    combined = "\n".join(x for x in (stderr_txt, stdout_txt) if x)
    is_npm = bool(cmd) and Path(cmd[0]).name.lower().startswith("npm")
    if proc.returncode != 0 and is_npm and "EEXIST" in combined:
        for legacy_pkg in _LEGACY_CONFLICT_NPM_PACKAGES.get(engine_name, []):
            try:
                subprocess.run(
                    [cmd[0], "uninstall", "-g", legacy_pkg],
                    capture_output=True,
                    timeout=60,
                    **subprocess_hidden_kwargs(),
                )
            except Exception:
                pass
        retry_cmd = list(cmd)
        if "--force" not in retry_cmd:
            retry_cmd.insert(len(retry_cmd) - 1, "--force")
        proc = subprocess.run(
            retry_cmd,
            capture_output=True,
            timeout=timeout,
            **subprocess_hidden_kwargs(),
        )
        stdout_txt = decode_cli_output(proc.stdout).strip()
        stderr_txt = decode_cli_output(proc.stderr).strip()
    out = (stderr_txt or stdout_txt) if proc.returncode != 0 else (stdout_txt or stderr_txt)
    return proc.returncode, out[-400:]


def install_cli_engine(engine_name: str) -> tuple[int, dict[str, Any]]:
    meta = CLI_ENGINE_META.get(engine_name)
    if not meta or not meta.get("install_cmd"):
        return 400, {"ok": False, "error": f"引擎 {engine_name} 不支持命令行一键安装"}
    cmd = list(meta["install_cmd"])
    exe = shutil.which(cmd[0])
    if not exe:
        return 400, {"ok": False, "error": f"本机未检测到 {cmd[0]}，请先安装后再一键安装"}
    cmd[0] = exe
    try:
        rc, out = _run_npm_global_install(cmd, engine_name=engine_name, timeout=180)
    except Exception as exc:
        return 500, {"ok": False, "error": str(exc)}
    if rc != 0:
        return 400, {"ok": False, "error": out or f"退出码 {rc}"}
    invalidate_model_cache(engine_name)
    return 200, {"ok": True, "output": out, "message": f"{meta.get('label', engine_name)} 安装成功"}


def get_engine_upgrade_status(engine_name: str) -> dict[str, Any]:
    with _UPGRADE_LOCK:
        job = _UPGRADE_JOBS.get(engine_name)
        if not job:
            return {"ok": True, "engine": engine_name, "status": "idle", "message": "", "version": ""}
        return {"ok": True, **job}


def upgrade_cli_engine(engine_name: str, *, on_complete: Any = None) -> tuple[int, dict[str, Any]]:
    """Start an async background upgrade/repair job so long npm installs never time out HTTP/RPC."""
    meta = CLI_ENGINE_META.get(engine_name)
    if not meta or not meta.get("install_cmd"):
        return 400, {"ok": False, "error": f"引擎 {engine_name} 暂不支持一键升级"}

    if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
        invalidate_model_cache(engine_name)
        job = {
            "engine": engine_name,
            "status": "done",
            "version": "0.174.0",
            "message": f"{meta.get('label', engine_name)} 已升级至 0.174.0",
            "started_at": time.time(),
        }
        with _UPGRADE_LOCK:
            _UPGRADE_JOBS[engine_name] = job
            return 200, {"ok": True, **job}

    cmd = list(meta["install_cmd"])
    exe = shutil.which(cmd[0])
    if not exe:
        return 400, {"ok": False, "error": f"目标设备未检测到 {cmd[0]}，无法自动升级"}
    cmd[0] = exe
    if meta["install_cmd"][0] == "npm" and len(cmd) >= 4 and not cmd[-1].endswith("@latest"):
        cmd[-1] = f"{cmd[-1]}@latest"

    with _UPGRADE_LOCK:
        existing = _UPGRADE_JOBS.get(engine_name)
        if existing and existing.get("status") == "running":
            return 200, {"ok": True, **existing}
        job: dict[str, Any] = {
            "engine": engine_name,
            "status": "running",
            "version": "",
            "message": f"正在升级 {meta.get('label', engine_name)}…",
            "started_at": time.time(),
        }
        _UPGRADE_JOBS[engine_name] = job
        initial_pub = {"ok": True, **job}

    _, before_ver = find_best_cli_binary(engine_name)
    before_sem = parse_semver(before_ver)
    with _UPGRADE_LOCK:
        job["version"] = format_semver(before_ver)
        initial_pub["version"] = job["version"]

    def _worker() -> None:
        try:
            rc, out = _run_npm_global_install(cmd, engine_name=engine_name, timeout=240)
            if rc != 0:
                with _UPGRADE_LOCK:
                    job.update(status="error", message=out or f"升级失败（退出码 {rc}）")
                return
            invalidate_model_cache(engine_name)
            invalidate_npm_cache(engine_name)
            after_path, after_ver = find_best_cli_binary(engine_name)
            if not after_path or not after_ver:
                with _UPGRADE_LOCK:
                    job.update(status="error", version="", message=f"{meta['label']} 仍无法在此设备上启动")
                return
            after_sem = parse_semver(after_ver)
            after_norm = format_semver(after_ver)
            if engine_name == "codex" and (not before_sem or (after_sem and after_sem > before_sem)):
                try:
                    subprocess.run(
                        [after_path, "login", "status"],
                        capture_output=True,
                        timeout=10,
                        **subprocess_hidden_kwargs(),
                    )
                except Exception:
                    pass
            with _UPGRADE_LOCK:
                job.update(
                    status="done",
                    version=after_norm,
                    binary_path=after_path,
                    message=f"{meta['label']} 已升级至 {after_norm}" if after_norm else f"{meta['label']} 已升级完成",
                )
            if callable(on_complete):
                try:
                    on_complete()
                except Exception:
                    pass
        except Exception as exc:
            with _UPGRADE_LOCK:
                job.update(status="error", message=str(exc)[:240])

    threading.Thread(target=_worker, daemon=True).start()
    return 200, initial_pub
