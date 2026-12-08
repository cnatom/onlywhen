"""Pure-CLI engine catalog, real local model discovery, and 1-click CLI installation.

Every model list is discovered dynamically from the user's real installed CLI
(never hardcoded demo placeholders). Vision capability is inferred silently from
real CLI metadata or model family so the UI stays clean and uncluttered.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from tomcat.harness.base import subprocess_hidden_kwargs

VISION_HINTS = (
    "vl",
    "vision",
    "gpt-4o",
    "gpt-4.1",
    "gpt-5",
    "gpt-6",
    "o3",
    "o4",
    "claude",
    "gemini",
    "pixtral",
    "llava",
    "glm-4v",
    "qwen3.5",
)


def infer_model_vision(model_name: str) -> bool:
    low = (model_name or "").strip().lower()
    if not low:
        return False
    return any(h in low for h in VISION_HINTS)


CLI_ENGINE_META: dict[str, dict[str, Any]] = {
    "hermes": {
        "kind": "cli",
        "label": "Hermes Agent",
        "tagline": "Nous Research 本地多工具 Agent CLI",
        "install_cmd": [sys.executable, "-m", "pip", "install", "hermes-agent"],
        "install_hint": "pip install hermes-agent",
        "supports_reasoning": True,
        "reasoning_levels": ["low", "medium", "high"],
    },
    "codex": {
        "kind": "cli",
        "label": "Codex CLI",
        "tagline": "OpenAI 官方终端 Agent",
        "install_cmd": ["npm", "install", "-g", "@openai/codex"],
        "install_hint": "npm install -g @openai/codex",
        "supports_reasoning": True,
        "reasoning_levels": ["low", "medium", "high"],
    },
    "opencode": {
        "kind": "cli",
        "label": "OpenCode",
        "tagline": "开源多模型终端 Agent（支持本地与多厂商路由）",
        "install_cmd": ["npm", "install", "-g", "opencode-ai"],
        "install_hint": "npm install -g opencode-ai",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
    "claude": {
        "kind": "cli",
        "label": "Claude Code",
        "tagline": "Anthropic 官方终端 Agent",
        "install_cmd": ["npm", "install", "-g", "@anthropic-ai/claude-code"],
        "install_hint": "npm install -g @anthropic-ai/claude-code",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
    "gemini": {
        "kind": "cli",
        "label": "Gemini CLI",
        "tagline": "Google 官方终端 Agent",
        "install_cmd": ["npm", "install", "-g", "@google/gemini-cli"],
        "install_hint": "npm install -g @google/gemini-cli",
        "supports_reasoning": False,
        "reasoning_levels": [],
    },
}

_MODEL_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SEC = 60.0
_NPM_LATEST_CACHE: dict[str, tuple[float, str]] = {}
_NPM_CACHE_TTL_SEC = 6 * 3600.0
_SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")

NPM_PACKAGE_MAP: dict[str, str] = {
    "codex": "@openai/codex",
    "opencode": "opencode-ai",
    "claude": "@anthropic-ai/claude-code",
    "gemini": "@google/gemini-cli",
}


def _decode_cli_output(raw: bytes | str | None) -> str:
    """Decode subprocess bytes safely across macOS/Linux (UTF-8) and Chinese Windows (GBK/cp936)."""
    if raw is None:
        return ""
    if isinstance(raw, str):
        return raw
    for enc in ("utf-8", "gbk", "cp936"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def parse_semver(raw: str) -> tuple[int, int, int] | None:
    """Extract (major, minor, patch) from a version string like 'codex-cli 0.147.0'."""
    m = _SEMVER_RE.search(raw or "")
    if not m:
        return None
    return (int(m.group(1)), int(m.group(2)), int(m.group(3)))


def format_semver(raw: str) -> str:
    t = parse_semver(raw)
    return f"{t[0]}.{t[1]}.{t[2]}" if t else ""


def fetch_latest_npm_version(pkg: str, *, force: bool = False) -> str:
    """Query npm registry for the latest version of a CLI package (cached 6h, non-blocking fallback)."""
    import os
    import urllib.request

    if not pkg or os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1" or os.environ.get("ONLYWHEN_OFFLINE_VERSION_CHECK") == "1":
        return ""
    now = time.monotonic()
    if not force and pkg in _NPM_LATEST_CACHE:
        ts, ver = _NPM_LATEST_CACHE[pkg]
        if now - ts < _NPM_CACHE_TTL_SEC:
            return ver
    ver = ""
    try:
        encoded = pkg.replace("/", "%2F")
        url = f"https://registry.npmjs.org/{encoded}/latest"
        req = urllib.request.Request(url, headers={"User-Agent": "OnlyWhen-Desktop", "Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=2.5) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(data, dict) and data.get("version"):
            ver = str(data["version"]).strip()
    except Exception:
        ver = ""
    _NPM_LATEST_CACHE[pkg] = (now, ver)
    return ver


def find_best_cli_binary(binary_name: str) -> tuple[str | None, str]:
    """Scan PATH and common npm/Homebrew global bins, returning the highest-version executable."""
    import os

    from tomcat.harness.base import probe_version

    candidates: list[str] = []
    seen_real: set[str] = set()

    def _add(p: Path | str | None) -> None:
        if not p:
            return
        try:
            fp = Path(p)
            if not fp.is_file():
                return
            key = str(fp.resolve()).lower()
            if key not in seen_real:
                seen_real.add(key)
                candidates.append(str(fp))
        except Exception:
            pass

    which_hit = shutil.which(binary_name)
    if which_hit and not Path(which_hit).is_file():
        return which_hit, ""
    _add(which_hit)
    is_win = os.name == "nt"
    names = [f"{binary_name}.cmd", f"{binary_name}.exe", binary_name] if is_win else [binary_name]
    extra_dirs: list[Path] = []
    if is_win:
        appdata = os.environ.get("APPDATA")
        localapp = os.environ.get("LOCALAPPDATA")
        if appdata:
            extra_dirs.append(Path(appdata) / "npm")
        if localapp:
            extra_dirs.append(Path(localapp) / "Programs" / "nodejs")
    else:
        extra_dirs.extend([Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path.home() / ".local" / "bin"])

    for d in extra_dirs:
        if d.is_dir():
            for n in names:
                _add(d / n)

    if not candidates:
        return None, ""
    if len(candidates) == 1:
        return candidates[0], probe_version(candidates[0])

    best_path = candidates[0]
    best_ver_str = probe_version(best_path)
    best_sem = parse_semver(best_ver_str) or (0, 0, 0)
    for cand in candidates[1:]:
        vstr = probe_version(cand)
        vsem = parse_semver(vstr) or (0, 0, 0)
        if vsem > best_sem:
            best_path, best_ver_str, best_sem = cand, vstr, vsem
    return best_path, best_ver_str


def check_engine_update(
    engine_name: str,
    current_version: str,
    *,
    latest_override: str = "",
    force: bool = False,
) -> dict[str, Any]:
    """Compare current engine SemVer against latest npm version."""
    cur_norm = format_semver(current_version)
    latest = format_semver(latest_override) if latest_override else ""
    if not latest:
        pkg = NPM_PACKAGE_MAP.get(engine_name, "")
        latest = format_semver(fetch_latest_npm_version(pkg, force=force)) if pkg else ""
    cur_t = parse_semver(cur_norm)
    lat_t = parse_semver(latest)
    update_avail = bool(cur_t and lat_t and lat_t > cur_t)
    return {
        "current_version": cur_norm,
        "latest_version": latest,
        "update_available": update_avail,
    }


def _discover_codex_models() -> dict[str, Any]:
    """Read real models from ~/.codex/models_cache.json and default from ~/.codex/config.toml."""
    default_model = ""
    default_reasoning = ""
    cfg_path = Path.home() / ".codex" / "config.toml"
    if cfg_path.is_file():
        try:
            text = cfg_path.read_text(encoding="utf-8", errors="replace")
            m = re.search(r'^\s*model\s*=\s*"([^"]+)"', text, flags=re.MULTILINE)
            if m:
                default_model = m.group(1).strip()
            r = re.search(r'^\s*model_reasoning_effort\s*=\s*"([^"]+)"', text, flags=re.MULTILINE)
            if r:
                default_reasoning = r.group(1).strip()
        except Exception:
            pass

    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    cache_path = Path.home() / ".codex" / "models_cache.json"
    if cache_path.is_file():
        try:
            raw = json.loads(cache_path.read_text(encoding="utf-8", errors="replace"))
            items = raw.get("models") if isinstance(raw, dict) else (raw if isinstance(raw, list) else [])
            for it in items or []:
                if not isinstance(it, dict):
                    continue
                slug = str(it.get("slug") or it.get("id") or "").strip()
                if not slug or slug in seen:
                    continue
                if it.get("visibility") == "hide":
                    continue
                seen.add(slug)
                mods = it.get("input_modalities")
                vis = ("image" in mods) if isinstance(mods, list) else infer_model_vision(slug)
                levels_raw = it.get("supported_reasoning_levels") or []
                levels = [
                    str(x.get("effort") if isinstance(x, dict) else x)
                    for x in levels_raw
                    if (x.get("effort") if isinstance(x, dict) else x)
                ]
                models.append(
                    {
                        "id": slug,
                        "vision": bool(vis),
                        "reasoning_levels": levels,
                    }
                )
        except Exception:
            pass

    if default_model and default_model not in seen:
        models.insert(0, {"id": default_model, "vision": infer_model_vision(default_model), "reasoning_levels": []})

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": default_reasoning,
    }


def _discover_opencode_models() -> dict[str, Any]:
    """Read real callable models from `opencode models` and default from opencode.json."""
    default_model = ""
    for cand in (
        Path.home() / ".config" / "opencode" / "opencode.json",
        Path.home() / ".opencode" / "opencode.json",
    ):
        if cand.is_file():
            try:
                data = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, dict) and data.get("model"):
                    default_model = str(data["model"]).strip()
                    break
            except Exception:
                pass

    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    health_error = ""
    binary = find_best_cli_binary("opencode")[0] or shutil.which("opencode")
    if binary:
        try:
            proc = subprocess.run(
                [binary, "models"],
                capture_output=True,
                timeout=8,
                **subprocess_hidden_kwargs(),
            )
            stdout_txt = _decode_cli_output(proc.stdout)
            stderr_txt = _decode_cli_output(proc.stderr)
            if proc.returncode == 0:
                for line in stdout_txt.splitlines():
                    mid = line.strip()
                    if not mid or " " in mid or mid.startswith("#") or mid in seen:
                        continue
                    seen.add(mid)
                    models.append({"id": mid, "vision": infer_model_vision(mid)})
            else:
                err_msg = (stderr_txt or stdout_txt).strip()
                if err_msg:
                    health_error = err_msg.splitlines()[0][:180]
        except Exception as exc:
            health_error = str(exc)[:180]

    if default_model and default_model not in seen:
        models.insert(0, {"id": default_model, "vision": infer_model_vision(default_model)})

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": "",
        "health_error": health_error,
    }


def _discover_hermes_models() -> dict[str, Any]:
    """Read real configured model & fallbacks from ~/.hermes/config.yaml."""
    default_model = ""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(mid: str) -> None:
        m = (mid or "").strip().strip('"').strip("'")
        if not m or m in seen or m.startswith("#"):
            return
        seen.add(m)
        models.append({"id": m, "vision": infer_model_vision(m)})

    for cand in (
        Path.home() / ".hermes" / "config.yaml",
        Path.home() / "AppData" / "Local" / "hermes" / "config.yaml",
    ):
        if not cand.is_file():
            continue
        try:
            text = cand.read_text(encoding="utf-8", errors="replace")
            # Parse top-level model: block cleanly without requiring PyYAML
            in_model_block = False
            for line in text.splitlines():
                stripped = line.strip()
                if not stripped or stripped.startswith("#"):
                    continue
                if not line.startswith(" ") and not line.startswith("\t"):
                    in_model_block = stripped.startswith("model:")
                    continue
                if in_model_block:
                    m_def = re.match(r'^default\s*:\s*["\']?([^"\'#\s]+)', stripped)
                    if m_def and not default_model:
                        default_model = m_def.group(1).strip()
                        _add(default_model)
            # Also pick up configured fallback / custom model entries if present
            for fm in re.finditer(r'^\s*(?:-\s*)?model\s*:\s*["\']?([A-Za-z0-9_.:/-]+)', text, flags=re.MULTILINE):
                val = fm.group(1).strip()
                if val and val not in ("true", "false", "null", "none"):
                    _add(val)
            break
        except Exception:
            pass

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": "",
    }


def _discover_claude_models() -> dict[str, Any]:
    """Read real configured models from ~/.claude/settings.json."""
    default_model = ""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()

    def _add(mid: str) -> None:
        m = (mid or "").strip()
        if not m or m in seen:
            return
        seen.add(m)
        models.append({"id": m, "vision": infer_model_vision(m)})

    cfg_path = Path.home() / ".claude" / "settings.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict):
                if data.get("model"):
                    default_model = str(data["model"]).strip()
                    _add(default_model)
                env = data.get("env")
                if isinstance(env, dict):
                    for key in (
                        "ANTHROPIC_MODEL",
                        "ANTHROPIC_DEFAULT_SONNET_MODEL",
                        "ANTHROPIC_DEFAULT_OPUS_MODEL",
                        "ANTHROPIC_DEFAULT_HAIKU_MODEL",
                        "ANTHROPIC_DEFAULT_FABLE_MODEL",
                    ):
                        val = str(env.get(key) or "").strip()
                        if val:
                            if not default_model and key in ("ANTHROPIC_MODEL", "ANTHROPIC_DEFAULT_SONNET_MODEL"):
                                default_model = val
                            _add(val)
        except Exception:
            pass

    return {
        "models": models,
        "default_model": default_model or (models[0]["id"] if models else ""),
        "default_reasoning": "",
    }


def _discover_gemini_models() -> dict[str, Any]:
    """Read real configured model from ~/.gemini/settings.json."""
    default_model = ""
    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    cfg_path = Path.home() / ".gemini" / "settings.json"
    if cfg_path.is_file():
        try:
            data = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(data, dict):
                m = data.get("model")
                if isinstance(m, dict) and m.get("name"):
                    default_model = str(m["name"]).strip()
                elif isinstance(m, str) and m.strip():
                    default_model = m.strip()
        except Exception:
            pass
    if default_model:
        seen.add(default_model)
        models.append({"id": default_model, "vision": True})
    return {
        "models": models,
        "default_model": default_model,
        "default_reasoning": "",
    }


def discover_cli_models(engine_name: str, *, force: bool = False) -> dict[str, Any]:
    """Return real callable models for an installed CLI engine (cached 60s)."""
    now = time.monotonic()
    if not force and engine_name in _MODEL_CACHE:
        ts, cached = _MODEL_CACHE[engine_name]
        if now - ts < _CACHE_TTL_SEC:
            return cached

    if engine_name == "codex":
        res = _discover_codex_models()
    elif engine_name == "opencode":
        res = _discover_opencode_models()
    elif engine_name == "hermes":
        res = _discover_hermes_models()
    elif engine_name == "claude":
        res = _discover_claude_models()
    elif engine_name == "gemini":
        res = _discover_gemini_models()
    else:
        res = {"models": [], "default_model": "", "default_reasoning": ""}

    _MODEL_CACHE[engine_name] = (now, res)
    return res


_LEGACY_CONFLICT_NPM_PACKAGES: dict[str, list[str]] = {
    "opencode": ["@opencode/cli"],
}


def _run_npm_global_install(
    cmd: list[str],
    *,
    engine_name: str,
    timeout: int = 240,
) -> tuple[int, str]:
    """Run an npm/CLI global install, auto-recovering from EEXIST shim conflicts (e.g. legacy @opencode/cli)."""
    proc = subprocess.run(
        cmd,
        capture_output=True,
        timeout=timeout,
        **subprocess_hidden_kwargs(),
    )
    stdout_txt = _decode_cli_output(proc.stdout).strip()
    stderr_txt = _decode_cli_output(proc.stderr).strip()
    combined = "\n".join(x for x in (stderr_txt, stdout_txt) if x)
    is_npm = bool(cmd) and Path(cmd[0]).name.lower().startswith("npm")
    if proc.returncode != 0 and is_npm and "EEXIST" in combined:
        # Clean up known legacy conflicting global packages (best-effort)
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
        stdout_txt = _decode_cli_output(proc.stdout).strip()
        stderr_txt = _decode_cli_output(proc.stderr).strip()
        combined = "\n".join(x for x in (stderr_txt, stdout_txt) if x)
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
    _MODEL_CACHE.pop(engine_name, None)
    return 200, {"ok": True, "output": out, "message": f"{meta.get('label', engine_name)} 安装成功"}


_UPGRADE_JOBS: dict[str, dict[str, Any]] = {}


def get_engine_upgrade_status(engine_name: str) -> dict[str, Any]:
    job = _UPGRADE_JOBS.get(engine_name)
    if not job:
        return {"ok": True, "engine": engine_name, "status": "idle", "message": "", "version": ""}
    return {"ok": True, **job}


def upgrade_cli_engine(engine_name: str, *, on_complete: Any = None) -> tuple[int, dict[str, Any]]:
    """Start an async background upgrade/repair job so long npm installs never time out HTTP/RPC."""
    import os
    import threading

    meta = CLI_ENGINE_META.get(engine_name)
    if not meta or not meta.get("install_cmd"):
        return 400, {"ok": False, "error": f"引擎 {engine_name} 暂不支持一键升级"}

    existing = _UPGRADE_JOBS.get(engine_name)
    if existing and existing.get("status") == "running":
        return 200, {"ok": True, **existing}

    if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
        _MODEL_CACHE.pop(engine_name, None)
        job = {
            "engine": engine_name,
            "status": "done",
            "version": "0.174.0",
            "message": f"{meta.get('label', engine_name)} 已升级至 0.174.0",
            "started_at": time.time(),
        }
        _UPGRADE_JOBS[engine_name] = job
        return 200, {"ok": True, **job}

    cmd = list(meta["install_cmd"])
    exe = shutil.which(cmd[0])
    if not exe:
        return 400, {"ok": False, "error": f"目标设备未检测到 {cmd[0]}，无法自动升级"}
    cmd[0] = exe
    if meta["install_cmd"][0] == "npm" and len(cmd) >= 4 and not cmd[-1].endswith("@latest"):
        cmd[-1] = f"{cmd[-1]}@latest"

    before_path, before_ver = find_best_cli_binary(engine_name)
    before_sem = parse_semver(before_ver)
    job: dict[str, Any] = {
        "engine": engine_name,
        "status": "running",
        "version": format_semver(before_ver),
        "message": f"正在升级 {meta.get('label', engine_name)}…",
        "started_at": time.time(),
    }
    _UPGRADE_JOBS[engine_name] = job

    def _worker() -> None:
        try:
            rc, out = _run_npm_global_install(cmd, engine_name=engine_name, timeout=240)
            if rc != 0:
                job["status"] = "error"
                job["message"] = out or f"升级失败（退出码 {rc}）"
                return
            _MODEL_CACHE.pop(engine_name, None)
            _NPM_LATEST_CACHE.pop(NPM_PACKAGE_MAP.get(engine_name, ""), None)
            after_path, after_ver = find_best_cli_binary(engine_name)
            after_sem = parse_semver(after_ver)
            after_norm = format_semver(after_ver)
            if engine_name == "codex" and after_path and (not before_sem or (after_sem and after_sem > before_sem)):
                try:
                    subprocess.run(
                        [after_path, "login", "status"],
                        capture_output=True,
                        timeout=10,
                        **subprocess_hidden_kwargs(),
                    )
                except Exception:
                    pass
            job["status"] = "done"
            job["version"] = after_norm
            job["binary_path"] = after_path or before_path or ""
            job["message"] = (
                f"{meta.get('label', engine_name)} 已升级至 {after_norm}"
                if after_norm
                else f"{meta.get('label', engine_name)} 已升级完成"
            )
            if callable(on_complete):
                try:
                    on_complete()
                except Exception:
                    pass
        except Exception as exc:
            job["status"] = "error"
            job["message"] = str(exc)[:240]

    threading.Thread(target=_worker, daemon=True).start()
    return 200, {"ok": True, **job}


_AUTH_SESSIONS: dict[str, dict[str, Any]] = {}


def start_engine_device_auth(engine_name: str) -> tuple[int, dict[str, Any]]:
    """Start remote-friendly Device Code OAuth login (e.g. `codex login --device-auth`)."""
    import os
    import threading

    if engine_name != "codex":
        return 400, {"ok": False, "error": f"{engine_name} 暂不支持远程 Device-Code 登录"}

    if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
        sess = {
            "engine": engine_name,
            "status": "pending",
            "url": "https://auth.openai.com/codex/device",
            "code": "DEMO-8421",
            "message": "请在浏览器打开链接并输入上方验证码完成授权",
            "started_at": time.time(),
        }
        _AUTH_SESSIONS[engine_name] = sess
        return 200, {"ok": True, **sess}

    binary = shutil.which("codex")
    if not binary:
        return 400, {"ok": False, "error": "目标设备未安装 Codex CLI，请先安装"}

    # Terminate any stale auth process for this engine
    prev = _AUTH_SESSIONS.get(engine_name)
    if prev and prev.get("_proc") is not None:
        try:
            prev["_proc"].terminate()
        except Exception:
            pass

    try:
        proc = subprocess.Popen(
            [binary, "login", "--device-auth"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            **subprocess_hidden_kwargs(),
        )
    except Exception as exc:
        return 500, {"ok": False, "error": f"启动登录失败：{exc}"}

    sess: dict[str, Any] = {
        "engine": engine_name,
        "status": "starting",
        "url": "",
        "code": "",
        "message": "正在向 OpenAI 请求一次性登录验证码…",
        "started_at": time.time(),
        "_proc": proc,
    }
    _AUTH_SESSIONS[engine_name] = sess

    ready_ev = threading.Event()
    ansi_re = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
    url_re = re.compile(r"https://[^\s]+")
    code_re = re.compile(r"\b([A-Z0-9]{4,5}-[A-Z0-9]{4,5})\b")

    def _reader() -> None:
        lines: list[str] = []
        assert proc.stdout is not None
        for raw_line in proc.stdout:
            clean = ansi_re.sub("", raw_line).strip()
            if clean:
                lines.append(clean)
            if not sess["url"]:
                um = url_re.search(clean)
                if um:
                    sess["url"] = um.group(0).rstrip(".,)")
            if not sess["code"]:
                cm = code_re.search(clean)
                if cm:
                    sess["code"] = cm.group(1)
            if sess["url"] and sess["code"]:
                sess["status"] = "pending"
                sess["message"] = "请在浏览器打开链接并输入上方验证码完成授权"
                ready_ev.set()
        rc = proc.wait()
        if rc == 0:
            _MODEL_CACHE.pop(engine_name, None)
            sess["status"] = "done"
            sess["message"] = "登录成功，已自动刷新模型列表"
        else:
            sess["status"] = "error"
            sess["message"] = (lines[-1] if lines else f"登录进程退出（{rc}）")[:200]
        ready_ev.set()

    threading.Thread(target=_reader, daemon=True).start()
    ready_ev.wait(timeout=8.0)

    pub = {k: v for k, v in sess.items() if not k.startswith("_")}
    if sess["status"] == "error":
        return 400, {"ok": False, "error": sess["message"], **pub}
    return 200, {"ok": True, **pub}


def discover_engine_account(engine_name: str) -> dict[str, str]:
    """Return safe, non-secret account display info (email/plan/provider) for a CLI engine."""
    import base64
    import os

    if engine_name == "codex":
        auth_file = Path.home() / ".codex" / "auth.json"
        if auth_file.is_file():
            try:
                data = json.loads(auth_file.read_text(encoding="utf-8", errors="replace"))
                tokens = data.get("tokens") if isinstance(data.get("tokens"), dict) else {}
                id_tok = str(tokens.get("id_token") or "")
                if id_tok.count(".") == 2:
                    part = id_tok.split(".")[1]
                    part += "=" * (-len(part) % 4)
                    claims = json.loads(base64.urlsafe_b64decode(part).decode("utf-8", errors="replace"))
                    email = str(claims.get("email") or "").strip()
                    auth_obj = claims.get("https://api.openai.com/auth")
                    plan_raw = str(auth_obj.get("chatgpt_plan_type") or "").strip() if isinstance(auth_obj, dict) else ""
                    plan = plan_raw.capitalize() if plan_raw else ""
                    if email:
                        return {"account_label": email, "account_plan": plan}
                api_key = str(data.get("OPENAI_API_KEY") or "").strip()
                if api_key:
                    suffix = api_key[-4:] if len(api_key) >= 8 else ""
                    return {"account_label": f"API Key (…{suffix})" if suffix else "API Key", "account_plan": ""}
            except Exception:
                pass
        if os.environ.get("OPENAI_API_KEY") or os.environ.get("CODEX_API_KEY"):
            return {"account_label": "环境变量 API Key", "account_plan": ""}
        return {"account_label": "", "account_plan": ""}

    if engine_name == "opencode":
        for cand in (
            Path.home() / ".config" / "opencode" / "opencode.json",
            Path.home() / ".opencode" / "opencode.json",
        ):
            if cand.is_file():
                try:
                    data = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
                    provs = data.get("provider") if isinstance(data, dict) else None
                    if isinstance(provs, dict) and provs:
                        names = [str(k) for k in provs.keys() if k][:3]
                        return {"account_label": " / ".join(names), "account_plan": "已配置"}
                except Exception:
                    pass
        return {"account_label": "", "account_plan": ""}

    if engine_name == "claude":
        cfg = Path.home() / ".claude.json"
        if cfg.is_file():
            try:
                data = json.loads(cfg.read_text(encoding="utf-8", errors="replace"))
                oa = data.get("oauthAccount") if isinstance(data, dict) else None
                if isinstance(oa, dict) and oa.get("emailAddress"):
                    return {"account_label": str(oa["emailAddress"]), "account_plan": "Claude"}
            except Exception:
                pass
        return {"account_label": "", "account_plan": ""}

    if engine_name == "hermes":
        cfg = Path.home() / ".hermes" / "config.yaml"
        if cfg.is_file():
            try:
                txt = cfg.read_text(encoding="utf-8", errors="replace")
                m = re.search(r"^\s*provider:\s*([^\s#]+)", txt, flags=re.MULTILINE)
                if m:
                    return {"account_label": m.group(1).strip().strip('"').strip("'"), "account_plan": "本地配置"}
            except Exception:
                pass
        return {"account_label": "", "account_plan": ""}

    return {"account_label": "", "account_plan": ""}


def get_engine_device_auth_status(engine_name: str) -> dict[str, Any]:
    sess = _AUTH_SESSIONS.get(engine_name)
    if not sess:
        return {"ok": True, "engine": engine_name, "status": "idle"}
    out = {k: v for k, v in sess.items() if not k.startswith("_")}
    if out.get("status") == "done":
        acct = discover_engine_account(engine_name)
        out["account_label"] = acct.get("account_label", "")
        out["account_plan"] = acct.get("account_plan", "")
    return {"ok": True, **out}


def cancel_engine_device_auth(engine_name: str) -> dict[str, Any]:
    sess = _AUTH_SESSIONS.pop(engine_name, None)
    if sess and sess.get("_proc") is not None:
        try:
            sess["_proc"].terminate()
        except Exception:
            pass
    return {"ok": True, "engine": engine_name, "status": "idle"}


def configure_engine_credentials(
    engine_name: str,
    *,
    provider: str = "",
    api_key: str = "",
    base_url: str = "",
    model: str = "",
) -> tuple[int, dict[str, Any]]:
    """Write provider credentials cleanly for engines like OpenCode (CC-Switch style)."""
    key = api_key.strip()
    prov = (provider or "openai").strip().lower()
    if engine_name != "opencode":
        return 400, {"ok": False, "error": f"{engine_name} 暂不支持直接写入 API 凭证"}
    if not key:
        return 400, {"ok": False, "error": "请输入 API Key"}

    cfg_path = Path.home() / ".config" / "opencode" / "opencode.json"
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    data: dict[str, Any] = {}
    if cfg_path.is_file():
        try:
            loaded = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            if isinstance(loaded, dict):
                data = loaded
        except Exception:
            data = {}
    providers = dict(data.get("provider") or {}) if isinstance(data.get("provider"), dict) else {}
    p_entry = dict(providers.get(prov) or {}) if isinstance(providers.get(prov), dict) else {}
    opts = dict(p_entry.get("options") or {}) if isinstance(p_entry.get("options"), dict) else {}
    opts["apiKey"] = key
    if base_url.strip():
        opts["baseURL"] = base_url.strip()
    p_entry["options"] = opts
    providers[prov] = p_entry
    data["provider"] = providers
    if model.strip():
        data["model"] = model.strip() if "/" in model.strip() else f"{prov}/{model.strip()}"
    cfg_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    _MODEL_CACHE.pop(engine_name, None)
    return 200, {"ok": True, "message": "已保存 OpenCode 凭证并刷新模型"}
