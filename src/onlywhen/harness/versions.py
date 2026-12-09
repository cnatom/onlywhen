"""CLI binary resolution, SemVer parsing, and npm version checking."""

from __future__ import annotations

import json
import os
import re
import shutil
import time
import urllib.request
from pathlib import Path
from typing import Any

NPM_PACKAGE_MAP: dict[str, str] = {
    "codex": "@openai/codex",
    "opencode": "opencode-ai",
    "claude": "@anthropic-ai/claude-code",
    "gemini": "@google/gemini-cli",
}

_NPM_LATEST_CACHE: dict[str, tuple[float, str]] = {}
_NPM_CACHE_TTL_SEC = 6 * 3600.0
_SEMVER_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")


def decode_cli_output(raw: bytes | str | None) -> str:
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


def invalidate_npm_cache(engine_name: str) -> None:
    pkg = NPM_PACKAGE_MAP.get(engine_name, "")
    if pkg:
        _NPM_LATEST_CACHE.pop(pkg, None)


def fetch_latest_npm_version(pkg: str, *, force: bool = False) -> str:
    """Query npm registry for the latest version of a CLI package (cached 6h, non-blocking fallback)."""
    if (
        not pkg
        or os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1"
        or os.environ.get("ONLYWHEN_OFFLINE_VERSION_CHECK") == "1"
    ):
        return ""
    now = time.monotonic()
    if not force:
        entry = _NPM_LATEST_CACHE.get(pkg)
        if entry is not None and now - entry[0] < _NPM_CACHE_TTL_SEC:
            return entry[1]
    ver = ""
    try:
        encoded = pkg.replace("/", "%2F")
        url = f"https://registry.npmjs.org/{encoded}/latest"
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "OnlyWhen-Desktop", "Accept": "application/json"},
        )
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
    from onlywhen.harness.base import probe_version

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
