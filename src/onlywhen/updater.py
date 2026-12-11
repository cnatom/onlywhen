"""Self-update manifest checking, atomic source upgrades, and remote daemon restarts."""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from onlywhen import __version__
from onlywhen.lifecycle import (
    _detached_child_env,
    _probe_health,
    _read_runtime_json,
    _windows_hidden_popen_kwargs,
    detect_platform,
    start_background_server,
    stop_server,
)

DEFAULT_MANIFEST_URL = "https://onlywhen.atengmu.top/latest.json"
FALLBACK_MANIFEST_URL = "https://github.com/cnatom/onlywhen/releases/latest/download/latest.json"
DEFAULT_SOURCE_ZIP_URL = "https://onlywhen.atengmu.top/onlywhen-main.zip"
FALLBACK_SOURCE_ZIP_URL = "https://github.com/cnatom/onlywhen/archive/refs/heads/main.zip"
_CACHE_TTL_SECONDS = 900.0

_CACHE_LOCK = threading.Lock()
_CHECK_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}


def _parse_version(raw: str) -> tuple[int, ...]:
    cleaned = re.sub(r"^v", "", (raw or "").strip(), flags=re.IGNORECASE)
    parts = re.findall(r"\d+", cleaned)
    return tuple(int(p) for p in parts[:4]) if parts else (0,)


def _is_newer_version(latest: str, current: str) -> bool:
    a = _parse_version(latest)
    b = _parse_version(current)
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def _resolve_venv_python(home: Path) -> Path | None:
    for cand in (
        home / "venv" / "Scripts" / "python.exe",
        home / "venv" / "bin" / "python",
        home / "venv" / "bin" / "python3",
    ):
        if cand.is_file():
            return cand
    return None


def _read_current_commit(home: Path) -> str:
    marker = home / "src" / ".onlywhen-commit"
    if marker.is_file():
        return marker.read_text(encoding="utf-8", errors="replace").strip()[:12]
    repo_root = Path(__file__).resolve().parents[2]
    if (repo_root / ".git").exists():
        try:
            proc = subprocess.run(
                ["git", "rev-parse", "--short=8", "HEAD"],
                cwd=str(repo_root),
                capture_output=True,
                text=True,
                timeout=3,
            )
            if proc.returncode == 0:
                return proc.stdout.strip()[:12]
        except Exception:
            pass
    return ""


def get_build_info(home: Path) -> dict[str, Any]:
    """Return current version, commit marker, and installation mode."""
    home = home.expanduser().resolve()
    if getattr(sys, "frozen", False):
        install_mode = "sidecar"
    elif (home / "src").is_dir() and _resolve_venv_python(home) is not None:
        install_mode = "managed"
    else:
        install_mode = "editable"
    return {
        "current_version": __version__,
        "current_commit": _read_current_commit(home),
        "install_mode": install_mode,
        "can_self_update": install_mode == "managed",
    }


def _fetch_json(url: str, *, timeout: float = 10.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": f"OnlyWhen/{__version__}"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read().decode("utf-8", errors="replace")
    data = json.loads(raw)
    if not isinstance(data, dict):
        raise ValueError("Invalid update manifest JSON")
    return data


def _fetch_manifest(manifest_url: str = "") -> dict[str, Any]:
    primary = (manifest_url or os.environ.get("ONLYWHEN_UPDATE_MANIFEST_URL") or DEFAULT_MANIFEST_URL).strip()
    urls = [primary]
    if not manifest_url and not os.environ.get("ONLYWHEN_UPDATE_MANIFEST_URL"):
        urls.append(FALLBACK_MANIFEST_URL)
    last_exc: Exception | None = None
    for url in urls:
        try:
            return _fetch_json(url)
        except Exception as exc:
            last_exc = exc
    raise RuntimeError(f"无法获取更新清单：{last_exc}")


def check_for_update(
    home: Path,
    *,
    manifest_url: str = "",
    force: bool = False,
) -> dict[str, Any]:
    """Check R2 / GitHub ``latest.json`` and compare against the running build."""
    home = home.expanduser().resolve()
    info = get_build_info(home)

    if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
        return {
            "ok": True,
            **info,
            "latest_version": info["current_version"],
            "latest_commit": info["current_commit"],
            "update_available": False,
            "release_notes": "",
            "source_url": DEFAULT_SOURCE_ZIP_URL,
            "source_sha256": "",
            "checked_at": time.time(),
        }

    cache_key = f"{home}:{manifest_url}"
    now = time.time()
    if not force:
        with _CACHE_LOCK:
            cached = _CHECK_CACHE.get(cache_key)
            if cached and (now - cached[0]) < _CACHE_TTL_SECONDS:
                return dict(cached[1])

    try:
        manifest = _fetch_manifest(manifest_url)
    except Exception as exc:
        return {
            "ok": False,
            **info,
            "latest_version": info["current_version"],
            "latest_commit": "",
            "update_available": False,
            "release_notes": "",
            "source_url": "",
            "source_sha256": "",
            "checked_at": now,
            "error": str(exc),
        }

    latest_version = str(manifest.get("version") or info["current_version"]).strip().lstrip("v")
    latest_commit = str(manifest.get("commit") or "").strip()[:12]
    notes = str(manifest.get("notes") or "").strip()
    src_obj = manifest.get("source_zip") if isinstance(manifest.get("source_zip"), dict) else {}
    source_url = str(src_obj.get("url") or DEFAULT_SOURCE_ZIP_URL).strip()
    source_sha256 = str(src_obj.get("sha256") or "").strip().lower()

    has_newer_ver = _is_newer_version(latest_version, info["current_version"])
    has_newer_commit = (
        _parse_version(latest_version) == _parse_version(info["current_version"])
        and bool(latest_commit)
        and bool(info["current_commit"])
        and latest_commit != info["current_commit"]
    )
    result = {
        "ok": True,
        **info,
        "latest_version": latest_version,
        "latest_commit": latest_commit,
        "update_available": bool(has_newer_ver or has_newer_commit),
        "release_notes": notes,
        "source_url": source_url,
        "source_sha256": source_sha256,
        "checked_at": now,
    }
    with _CACHE_LOCK:
        _CHECK_CACHE[cache_key] = (now, dict(result))
    return result


def _download_with_sha256(url: str, dest: Path, *, expected_sha256: str = "", timeout: float = 60.0) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": f"OnlyWhen/{__version__}"})
    hasher = hashlib.sha256()
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as out:
        while True:
            chunk = resp.read(65536)
            if not chunk:
                break
            hasher.update(chunk)
            out.write(chunk)
    actual = hasher.hexdigest().lower()
    if expected_sha256 and actual != expected_sha256.lower():
        raise RuntimeError(f"下载文件 SHA256 校验失败（期望 {expected_sha256[:12]}，实际 {actual[:12]}）")
    return actual


def _safe_extract_zip(zip_path: Path, target_dir: Path) -> Path:
    """Safely extract zip archive preventing ZipSlip and return extracted source root."""
    target_dir = target_dir.resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        for member in zf.infolist():
            dest = (target_dir / member.filename).resolve()
            if not str(dest).startswith(str(target_dir) + os.sep) and dest != target_dir:
                raise RuntimeError(f"非法压缩包路径：{member.filename}")
        zf.extractall(target_dir)
    children = [p for p in target_dir.iterdir() if p.is_dir() and not p.name.startswith("__")]
    if len(children) == 1 and (children[0] / "pyproject.toml").is_file():
        return children[0]
    if (target_dir / "pyproject.toml").is_file():
        return target_dir
    raise RuntimeError("更新包结构无效：未找到 pyproject.toml")


def _find_uv_binary() -> str:
    found = shutil.which("uv")
    if found:
        return found
    for cand in (
        Path.home() / ".local" / "bin" / "uv",
        Path.home() / ".local" / "bin" / "uv.exe",
        Path.home() / ".cargo" / "bin" / "uv",
        Path.home() / ".cargo" / "bin" / "uv.exe",
    ):
        if cand.is_file():
            return str(cand)
    return ""


def _reinstall_package(venv_python: Path, src_dir: Path, *, sync_deps: bool) -> None:
    uv_bin = _find_uv_binary()
    if uv_bin:
        cmd = [uv_bin, "pip", "install", "--python", str(venv_python)]
        if not sync_deps:
            cmd.append("--no-deps")
        cmd.extend(["--reinstall-package", "onlywhen", str(src_dir)])
    else:
        cmd = [str(venv_python), "-m", "pip", "install", "--force-reinstall"]
        if not sync_deps:
            cmd.append("--no-deps")
        cmd.append(str(src_dir))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RuntimeError(f"依赖安装失败：{err}")


def apply_self_update(
    home: Path,
    *,
    manifest_url: str = "",
    force: bool = False,
    restart: bool = True,
) -> dict[str, Any]:
    """Download, verify, atomically swap ``<home>/src``, reinstall, and restart server if running."""
    home = home.expanduser().resolve()
    check = check_for_update(home, manifest_url=manifest_url, force=True)
    if not check.get("ok"):
        return check

    mode = str(check.get("install_mode") or "")
    if mode == "sidecar":
        return {**check, "ok": False, "error": "当前由桌面端内嵌引擎运行，请在桌面端点击「重启更新」"}
    if mode != "managed":
        return {**check, "ok": False, "error": "当前为源码开发模式，请直接使用 git pull 更新"}

    if not force and not check.get("update_available"):
        return {**check, "ok": True, "updated": False, "message": f"已是最新版本 v{check['current_version']}"}

    venv_python = _resolve_venv_python(home)
    if venv_python is None:
        return {**check, "ok": False, "error": f"未找到托管虚拟环境：{home / 'venv'}"}

    rt = _read_runtime_json(home)
    was_running = bool(rt.get("url") and _probe_health(str(rt["url"])))
    host = str(rt.get("host") or "127.0.0.1")
    port = int(rt.get("port") or 18790)

    src_dir = home / "src"
    prev_dir = home / ".src_prev"
    old_pyproject = (src_dir / "pyproject.toml").read_bytes() if (src_dir / "pyproject.toml").is_file() else b""

    with tempfile.TemporaryDirectory(prefix="owhen-update-", dir=str(home)) as tmp:
        tmp_path = Path(tmp)
        zip_path = tmp_path / "onlywhen-update.zip"
        source_url = str(check.get("source_url") or DEFAULT_SOURCE_ZIP_URL)
        expected_sha = str(check.get("source_sha256") or "")
        try:
            _download_with_sha256(source_url, zip_path, expected_sha256=expected_sha)
        except Exception as primary_exc:
            if source_url != FALLBACK_SOURCE_ZIP_URL and not manifest_url:
                _download_with_sha256(FALLBACK_SOURCE_ZIP_URL, zip_path, expected_sha256="")
            else:
                return {**check, "ok": False, "error": f"下载更新包失败：{primary_exc}"}

        extracted_root = _safe_extract_zip(zip_path, tmp_path / "extracted")
        latest_commit = str(check.get("latest_commit") or "").strip()
        if latest_commit:
            (extracted_root / ".onlywhen-commit").write_text(latest_commit + "\n", encoding="utf-8")

        new_pyproject = (extracted_root / "pyproject.toml").read_bytes()
        sync_deps = new_pyproject != old_pyproject

        if restart and was_running:
            stop_server(home)
            time.sleep(0.5)

        if prev_dir.exists():
            shutil.rmtree(prev_dir, ignore_errors=True)
        moved_old = False
        try:
            if src_dir.exists():
                shutil.move(str(src_dir), str(prev_dir))
                moved_old = True
            shutil.move(str(extracted_root), str(src_dir))
            _reinstall_package(venv_python, src_dir, sync_deps=sync_deps)
        except Exception as exc:
            if src_dir.exists():
                shutil.rmtree(src_dir, ignore_errors=True)
            if moved_old and prev_dir.exists():
                shutil.move(str(prev_dir), str(src_dir))
            if restart and was_running:
                start_background_server(home, host=host, port=port)
            return {**check, "ok": False, "error": str(exc)}
        finally:
            if prev_dir.exists():
                shutil.rmtree(prev_dir, ignore_errors=True)

    restarted = False
    if restart and was_running:
        res = start_background_server(home, host=host, port=port, wait_seconds=25.0)
        if not res.get("ok"):
            return {**check, "ok": False, "updated": True, "restarted": False, "error": str(res.get("error") or "重启失败")}
        restarted = True

    with _CACHE_LOCK:
        _CHECK_CACHE.clear()

    return {
        "ok": True,
        "updated": True,
        "restarted": restarted,
        "previous_version": check["current_version"],
        "current_version": check["latest_version"],
        "current_commit": check["latest_commit"],
        "message": f"已更新至 v{check['latest_version']}" + (" 并重启后台服务" if restarted else ""),
    }


def trigger_background_update(home: Path, *, manifest_url: str = "") -> tuple[int, dict[str, Any]]:
    """Spawn a detached ``owhen update --yes --delay 1`` process so remote RPCs flush before restart."""
    home = home.expanduser().resolve()
    if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
        return 200, {"ok": True, "status": "up_to_date", "message": f"已是最新版本 v{__version__}"}

    check = check_for_update(home, manifest_url=manifest_url, force=True)
    if not check.get("ok"):
        return 502, check
    if not check.get("can_self_update"):
        msg = (
            "当前由桌面端内嵌引擎运行，请在桌面端点击更新"
            if check.get("install_mode") == "sidecar"
            else "当前为源码开发模式，请通过 git pull 更新"
        )
        return 400, {**check, "ok": False, "error": msg}
    if not check.get("update_available"):
        return 200, {**check, "ok": True, "status": "up_to_date", "message": f"已是最新版本 v{check['current_version']}"}

    venv_python = _resolve_venv_python(home)
    if venv_python is None:
        return 500, {"ok": False, "error": f"未找到托管虚拟环境：{home / 'venv'}"}

    cmd = [str(venv_python), "-m", "onlywhen.cli", "--home", str(home), "update", "--yes", "--delay", "1"]
    log_path = home / "update.log"
    log_fh = open(log_path, "ab")
    try:
        kwargs: dict[str, Any] = {
            "stdin": subprocess.DEVNULL,
            "stdout": log_fh,
            "stderr": log_fh,
            "cwd": str(home),
            "env": _detached_child_env(),
        }
        if detect_platform() == "windows":
            kwargs.update(_windows_hidden_popen_kwargs())
        else:
            kwargs["start_new_session"] = True
        subprocess.Popen(cmd, **kwargs)
    finally:
        log_fh.close()

    return 200, {
        "ok": True,
        "status": "updating",
        "target_version": check["latest_version"],
        "message": f"正在后台更新至 v{check['latest_version']} 并重启服务…",
    }


def maybe_check_on_tick(
    config: Any,
    store: Any,
    *,
    now: float | None = None,
    logger: logging.Logger | None = None,
) -> dict[str, Any] | None:
    """Rate-limited update check invoked during ``run_once``."""
    ucfg = config.update
    if not ucfg.check_enabled:
        return None
    ts = time.time() if now is None else now
    last_ts = float(store.get("update_last_check_ts", 0) or 0)
    if last_ts and (ts - last_ts) < ucfg.check_interval_hours * 3600:
        return None
    store.put("update_last_check_ts", ts)
    try:
        res = check_for_update(config.paths.home, force=True)
        store.put("update_last_status", res)
        if res.get("ok") and res.get("update_available"):
            if logger:
                logger.info(
                    "update_available current=%s latest=%s auto_apply=%s",
                    res.get("current_version"),
                    res.get("latest_version"),
                    ucfg.auto_apply,
                )
            if ucfg.auto_apply and res.get("can_self_update"):
                trigger_background_update(config.paths.home)
        return res
    except Exception as exc:
        if logger:
            logger.warning("update_check_failed: %s", exc)
        return None
