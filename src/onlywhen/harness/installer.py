"""CLI engine metadata and unified zero-prerequisite async installer/upgrader.

Installs Python-based harnesses (Hermes) via managed ``uv tool`` and Node-based
harnesses (OpenCode, Codex, Claude Code, Gemini) via managed portable Node.js
strictly contained under ``~/.onlywhen/tools/`` so remote installation works on
any bare Windows/macOS/Linux machine with no pre-installed pip or npm.
"""

from __future__ import annotations

import os
import subprocess
import threading
import time
from typing import Any

from onlywhen.harness.base import subprocess_hidden_kwargs
from onlywhen.harness.discovery import invalidate_model_cache
from onlywhen.harness.managed_tools import (
    ProgressFn,
    build_managed_env,
    ensure_node,
    ensure_uv,
    resolve_npm_registry,
    resolve_pypi_index,
    tools_root,
)
from onlywhen.harness.versions import (
    decode_cli_output,
    find_best_cli_binary,
    format_semver,
    invalidate_npm_cache,
    invalidate_version_cache,
    parse_semver,
)

CLI_ENGINE_META: dict[str, dict[str, Any]] = {
    "hermes": {
        "kind": "cli",
        "label": "Hermes",
        "tagline": "本地运行的 AI 助手",
        "installer_type": "uv_tool",
        "package": "hermes-agent",
        "install_hint": "uv tool install hermes-agent",
        "supports_reasoning": True,
        "reasoning_levels": ["low", "medium", "high"],
    },
    "codex": {
        "kind": "cli",
        "label": "Codex",
        "tagline": "OpenAI 官方 AI 助手",
        "installer_type": "npm",
        "package": "@openai/codex",
        "install_hint": "npm install -g @openai/codex",
        "supports_reasoning": True,
        "reasoning_levels": ["low", "medium", "high"],
    },
    "opencode": {
        "kind": "cli",
        "label": "OpenCode",
        "tagline": "开源 AI 助手，内置免费模型即开即用",
        "installer_type": "npm",
        "package": "opencode-ai",
        "install_hint": "npm install -g opencode-ai",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
    "claude": {
        "kind": "cli",
        "label": "Claude Code",
        "tagline": "Anthropic 官方 AI 助手",
        "installer_type": "npm",
        "package": "@anthropic-ai/claude-code",
        "install_hint": "npm install -g @anthropic-ai/claude-code",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
    "gemini": {
        "kind": "cli",
        "label": "Gemini",
        "tagline": "Google 官方 AI 助手",
        "installer_type": "npm",
        "package": "@google/gemini-cli",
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


def _install_via_uv_tool(package: str, *, progress: ProgressFn | None = None) -> tuple[int, str]:
    from onlywhen.harness.shell_env import sync_system_proxy_env

    sync_system_proxy_env()
    uv_exe = ensure_uv(progress=progress)
    pypi_idx = resolve_pypi_index()
    if progress:
        progress(f"正在通过独立环境安装 {package}…")
    env = build_managed_env()
    cmd = [uv_exe, "tool", "install", "--force", "--default-index", pypi_idx, package]
    proc = subprocess.run(cmd, env=env, capture_output=True, timeout=300, **subprocess_hidden_kwargs())
    stdout_txt = decode_cli_output(proc.stdout).strip()
    stderr_txt = decode_cli_output(proc.stderr).strip()
    out = (stderr_txt or stdout_txt) if proc.returncode != 0 else (stdout_txt or stderr_txt)
    return proc.returncode, out[-400:]


def _install_via_managed_npm(
    package: str,
    *,
    engine_name: str,
    upgrade: bool = False,
    progress: ProgressFn | None = None,
) -> tuple[int, str]:
    from onlywhen.harness.shell_env import sync_system_proxy_env

    sync_system_proxy_env()
    npm_exe, node_bin = ensure_node(progress=progress)
    registry = resolve_npm_registry()
    prefix_dir = tools_root() / "npm-global"
    prefix_dir.mkdir(parents=True, exist_ok=True)
    pkg_spec = f"{package}@latest" if upgrade and not package.endswith("@latest") else package

    if progress:
        progress(f"正在安装 {package}…")

    env = build_managed_env(extra_bins=[node_bin])
    cmd = [npm_exe, "install", "-g", "--prefix", str(prefix_dir), "--registry", registry, pkg_spec]
    proc = subprocess.run(cmd, env=env, capture_output=True, timeout=300, **subprocess_hidden_kwargs())
    stdout_txt = decode_cli_output(proc.stdout).strip()
    stderr_txt = decode_cli_output(proc.stderr).strip()
    combined = "\n".join(x for x in (stderr_txt, stdout_txt) if x)
    if proc.returncode != 0 and "EEXIST" in combined:
        for legacy_pkg in _LEGACY_CONFLICT_NPM_PACKAGES.get(engine_name, []):
            try:
                subprocess.run(
                    [npm_exe, "uninstall", "-g", "--prefix", str(prefix_dir), legacy_pkg],
                    env=env,
                    capture_output=True,
                    timeout=60,
                    **subprocess_hidden_kwargs(),
                )
            except Exception:
                pass
        retry_cmd = [*cmd[:-1], "--force", pkg_spec]
        proc = subprocess.run(retry_cmd, env=env, capture_output=True, timeout=300, **subprocess_hidden_kwargs())
        stdout_txt = decode_cli_output(proc.stdout).strip()
        stderr_txt = decode_cli_output(proc.stderr).strip()
    out = (stderr_txt or stdout_txt) if proc.returncode != 0 else (stdout_txt or stderr_txt)
    return proc.returncode, out[-400:]


def get_engine_upgrade_status(engine_name: str) -> dict[str, Any]:
    with _UPGRADE_LOCK:
        job = _UPGRADE_JOBS.get(engine_name)
        if not job:
            return {"ok": True, "engine": engine_name, "status": "idle", "message": "", "version": ""}
        return {"ok": True, **job}


def _start_engine_job(
    engine_name: str,
    *,
    upgrade: bool,
    on_complete: Any = None,
) -> tuple[int, dict[str, Any]]:
    meta = CLI_ENGINE_META.get(engine_name)
    if not meta or not meta.get("package"):
        return 400, {"ok": False, "error": f"引擎 {engine_name} 暂不支持一键安装"}

    verb = "升级" if upgrade else "安装"
    if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
        invalidate_model_cache(engine_name)
        job = {
            "engine": engine_name,
            "status": "done",
            "version": "0.174.0",
            "message": f"{meta['label']} 已{verb}至 0.174.0",
            "started_at": time.time(),
        }
        with _UPGRADE_LOCK:
            _UPGRADE_JOBS[engine_name] = job
            return 200, {"ok": True, **job}

    with _UPGRADE_LOCK:
        existing = _UPGRADE_JOBS.get(engine_name)
        if existing and existing.get("status") == "running":
            return 200, {"ok": True, **existing}
        job: dict[str, Any] = {
            "engine": engine_name,
            "status": "running",
            "version": "",
            "message": f"正在准备{verb} {meta['label']}…",
            "started_at": time.time(),
        }
        _UPGRADE_JOBS[engine_name] = job
        initial_pub = {"ok": True, **job}

    _, before_ver = find_best_cli_binary(engine_name)
    before_sem = parse_semver(before_ver)
    with _UPGRADE_LOCK:
        job["version"] = format_semver(before_ver)
        initial_pub["version"] = job["version"]

    def _set_msg(msg: str) -> None:
        with _UPGRADE_LOCK:
            job["message"] = msg

    def _worker() -> None:
        try:
            inst_type = str(meta.get("installer_type") or "npm")
            pkg = str(meta["package"])
            if inst_type == "uv_tool":
                rc, out = _install_via_uv_tool(pkg, progress=_set_msg)
            else:
                rc, out = _install_via_managed_npm(pkg, engine_name=engine_name, upgrade=upgrade, progress=_set_msg)

            if rc != 0:
                with _UPGRADE_LOCK:
                    job.update(status="error", message=out or f"{verb}失败（退出码 {rc}）")
                return

            from onlywhen.harness.managed_tools import tools_bin_dirs

            cur_path = os.environ.get("PATH") or ""
            cur_parts = [p for p in cur_path.split(os.pathsep) if p]
            add_parts = [d for d in tools_bin_dirs() if d not in cur_parts]
            if add_parts:
                os.environ["PATH"] = os.pathsep.join(add_parts + cur_parts)
            invalidate_model_cache(engine_name)
            invalidate_npm_cache(engine_name)
            invalidate_version_cache()
            after_path, after_ver = find_best_cli_binary(engine_name)
            if not after_path or (engine_name != "hermes" and not after_ver):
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
                    message=f"{meta['label']} 已{verb}至 {after_norm}" if after_norm else f"{meta['label']} 已{verb}完成",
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


def install_cli_engine(engine_name: str, *, on_complete: Any = None) -> tuple[int, dict[str, Any]]:
    """Start a zero-prerequisite async installation job for ``engine_name``."""
    return _start_engine_job(engine_name, upgrade=False, on_complete=on_complete)


def upgrade_cli_engine(engine_name: str, *, on_complete: Any = None) -> tuple[int, dict[str, Any]]:
    """Start a zero-prerequisite async upgrade job for ``engine_name``."""
    return _start_engine_job(engine_name, upgrade=True, on_complete=on_complete)
