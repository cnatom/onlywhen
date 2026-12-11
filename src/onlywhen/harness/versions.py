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
# Maps executable path -> (fingerprint, version_string) to avoid redundant `--version` spawns
_VERSION_FINGERPRINT_CACHE: dict[str, tuple[str, str]] = {}


def _binary_fingerprint(path: str) -> str:
    """Compute a lightweight file fingerprint (realpath:size:mtime_ns:ino)."""
    try:
        fp = Path(path).resolve()
        st = fp.stat()
        return f"{fp}:{st.st_size}:{st.st_mtime_ns}:{st.st_ino}"
    except OSError:
        return ""


def probe_version_cached(path: str) -> str:
    """Probe CLI version using file-fingerprint caching so unchanged binaries skip subprocess spawns."""
    from onlywhen.harness.base import probe_version

    if not path:
        return ""
    fp = _binary_fingerprint(path)
    if fp:
        cached = _VERSION_FINGERPRINT_CACHE.get(path)
        if cached is not None and cached[0] == fp:
            return cached[1]
    ver = probe_version(path)
    if fp:
        _VERSION_FINGERPRINT_CACHE[path] = (fp, ver)
    return ver


def invalidate_version_cache(path: str | None = None) -> None:
    if path is None:
        _VERSION_FINGERPRINT_CACHE.clear()
    else:
        _VERSION_FINGERPRINT_CACHE.pop(path, None)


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
    """Scan PATH and common CLI global bins, returning the highest-version executable."""
    from onlywhen.harness.shell_env import list_common_cli_dirs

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

    if os.environ.get("ONLYWHEN_SANDBOX_MODE") != "1":
        from onlywhen.harness.managed_tools import tools_bin_dirs

        is_win = os.name == "nt"
        names = [f"{binary_name}.cmd", f"{binary_name}.exe", binary_name] if is_win else [binary_name]
        for dir_str in [*tools_bin_dirs(), *list_common_cli_dirs()]:
            d = Path(dir_str)
            for n in names:
                _add(d / n)

    if not candidates:
        return None, ""
    if len(candidates) == 1:
        return candidates[0], probe_version_cached(candidates[0])

    best_path = candidates[0]
    best_ver_str = probe_version_cached(best_path)
    best_sem = parse_semver(best_ver_str) or (0, 0, 0)
    for cand in candidates[1:]:
        vstr = probe_version_cached(cand)
        vsem = parse_semver(vstr) or (0, 0, 0)
        if vsem > best_sem:
            best_path, best_ver_str, best_sem = cand, vstr, vsem
    return best_path, best_ver_str


def resolve_cli_binary(binary: str, default_name: str) -> tuple[str | None, str]:
    """Resolve a harness executable consistently across detect() and run()."""
    if not binary or binary == default_name:
        return find_best_cli_binary(default_name)
    if os.path.sep in binary or (os.altsep and os.altsep in binary):
        fp = Path(binary)
        if fp.is_file():
            return str(fp), probe_version_cached(str(fp))
        return None, ""
    hit = shutil.which(binary)
    return (hit, probe_version_cached(hit)) if hit else (None, "")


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
