"""Device-code OAuth login, account display discovery, and provider credential configuration."""

from __future__ import annotations

import base64
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any

from onlywhen.harness.base import subprocess_hidden_kwargs
from onlywhen.harness.discovery import invalidate_model_cache

_AUTH_SESSIONS: dict[str, dict[str, Any]] = {}
_AUTH_LOCK = threading.Lock()
_CONFIG_LOCK = threading.Lock()


def start_engine_device_auth(engine_name: str) -> tuple[int, dict[str, Any]]:
    """Start remote-friendly Device Code OAuth login (e.g. `codex login --device-auth`)."""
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

    with _AUTH_LOCK:
        prev = _AUTH_SESSIONS.get(engine_name)
        if prev and prev.get("_proc") is not None:
            try:
                prev["_proc"].terminate()
            except Exception:
                pass

        from onlywhen.harness.shell_env import sync_system_proxy_env

        sync_system_proxy_env()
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
            invalidate_model_cache(engine_name)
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
                    plan_raw = (
                        str(auth_obj.get("chatgpt_plan_type") or "").strip()
                        if isinstance(auth_obj, dict)
                        else ""
                    )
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
            Path.home() / ".opencode" / "config.json",
        ):
            if cand.is_file():
                try:
                    data = json.loads(cand.read_text(encoding="utf-8", errors="replace"))
                    provs = data.get("provider") if isinstance(data, dict) else None
                    if isinstance(provs, dict) and provs:
                        names = [str(k) for k in provs.keys() if k][:3]
                        if names:
                            return {"account_label": " / ".join(names), "account_plan": "已配置"}
                except Exception:
                    pass
        auth_files: list[Path] = [Path.home() / ".local" / "share" / "opencode" / "auth.json"]
        for env_dir in ("XDG_DATA_HOME", "LOCALAPPDATA", "APPDATA"):
            base_dir = os.environ.get(env_dir, "").strip()
            if base_dir:
                auth_files.append(Path(base_dir) / "opencode" / "auth.json")
        for auth_file in auth_files:
            if auth_file.is_file():
                try:
                    data = json.loads(auth_file.read_text(encoding="utf-8", errors="replace"))
                    if isinstance(data, dict):
                        names = [str(k) for k, v in data.items() if k and v][:3]
                        if names:
                            return {"account_label": " / ".join(names), "account_plan": "已登录"}
                except Exception:
                    pass
        if (
            os.environ.get("OPENAI_API_KEY")
            or os.environ.get("ANTHROPIC_API_KEY")
            or os.environ.get("OPENROUTER_API_KEY")
        ):
            return {"account_label": "环境变量 API Key", "account_plan": ""}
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
    with _AUTH_LOCK:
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
    with _AUTH_LOCK:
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
    """Write provider credentials safely and atomically for engines like OpenCode."""
    key = api_key.strip()
    prov = (provider or "openai").strip().lower()
    if engine_name != "opencode":
        return 400, {"ok": False, "error": f"{engine_name} 暂不支持直接写入 API 凭证"}
    if not key:
        return 400, {"ok": False, "error": "请输入 API Key"}

    cfg_path = Path.home() / ".config" / "opencode" / "opencode.json"
    with _CONFIG_LOCK:
        cfg_path.parent.mkdir(parents=True, exist_ok=True)
        data: dict[str, Any] = {}
        if cfg_path.is_file():
            try:
                loaded = json.loads(cfg_path.read_text(encoding="utf-8", errors="replace"))
            except Exception as exc:
                return 400, {"ok": False, "error": f"现有 OpenCode 配置文件无法解析，已中止写入以防覆盖：{exc}"}
            if not isinstance(loaded, dict):
                return 400, {"ok": False, "error": "现有 OpenCode 配置文件格式无效，已中止写入"}
            data = loaded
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

        tmp_path = cfg_path.with_suffix(".json.tmp")
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
            os.replace(tmp_path, cfg_path)
        except Exception:
            tmp_path.unlink(missing_ok=True)
            raise
    invalidate_model_cache(engine_name)
    return 200, {"ok": True, "message": "已保存 OpenCode 凭证并刷新模型"}
