"""Process-level shell PATH hydration (macOS/Linux GUI & Windows fallback).

Inspired by T3 Code's ``os-jank.ts`` / ``shared/shell.ts``: when OnlyWhen.app
starts from Finder/Spotlight/Dock, macOS gives the embedded ``owhen-engine`` a
minimal ``PATH`` (``/usr/bin:/bin:/usr/sbin:/sbin``) missing user-installed CLI
tools (``~/.opencode/bin``, ``~/.local/bin``, Homebrew, nvm, bun, etc.).

Hydrating ``os.environ["PATH"]`` once at startup (and on explicit engine
rescan) fixes detection, model discovery, and subprocess execution (including
``#!/usr/bin/env node`` shims) uniformly for every engine and plugin.
"""

from __future__ import annotations

import os
import subprocess
import sys
import threading
import urllib.request
from pathlib import Path

from onlywhen.harness.base import subprocess_hidden_kwargs

_PATH_START = "__OWHEN_ENV_PATH_START__"
_PATH_END = "__OWHEN_ENV_PATH_END__"
_PROXY_ENV_NAMES = (
    "http_proxy",
    "https_proxy",
    "all_proxy",
    "no_proxy",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "ALL_PROXY",
    "NO_PROXY",
)
_LOOPBACK_NO_PROXY = ("localhost", "127.0.0.1", "::1")
_HYDRATE_LOCK = threading.Lock()
_HYDRATED_ONCE = False
_MANAGED_PROXY_KEYS: set[str] = set()


def _merge_path_entries(primary: str, secondary: str, *, sep: str | None = None) -> str:
    """Merge two PATH strings preserving order and removing duplicates."""
    delim = sep or os.pathsep
    is_win = os.name == "nt"
    seen: set[str] = set()
    merged: list[str] = []
    for raw in (primary, secondary):
        if not raw:
            continue
        for entry in raw.split(delim):
            cleaned = entry.strip()
            if not cleaned:
                continue
            key = cleaned.lower() if is_win else cleaned
            if key not in seen:
                seen.add(key)
                merged.append(cleaned)
    return delim.join(merged)


def list_common_cli_dirs(home: Path | None = None) -> list[str]:
    """Return existing common user/global CLI binary directories on this OS."""
    h = home or Path.home()
    candidates: list[Path] = []
    if os.name == "nt":
        appdata = os.environ.get("APPDATA", "")
        localapp = os.environ.get("LOCALAPPDATA", "")
        if appdata:
            candidates.append(Path(appdata) / "npm")
        if localapp:
            candidates.append(Path(localapp) / "Programs" / "nodejs")
        candidates.extend(
            [
                h / ".local" / "bin",
                h / ".opencode" / "bin",
                h / ".bun" / "bin",
                h / ".volta" / "bin",
            ]
        )
    else:
        candidates.extend(
            [
                h / ".local" / "bin",
                h / ".opencode" / "bin",
                h / ".bun" / "bin",
                h / ".npm-global" / "bin",
                h / ".volta" / "bin",
                h / ".asdf" / "shims",
                h / ".local" / "share" / "mise" / "shims",
                Path("/opt/homebrew/bin"),
                Path("/opt/homebrew/sbin"),
                Path("/usr/local/bin"),
            ]
        )
        # Include the newest nvm-managed Node bin dir if present
        nvm_versions = h / ".nvm" / "versions" / "node"
        if nvm_versions.is_dir():
            try:
                node_bins = sorted(
                    (p / "bin" for p in nvm_versions.iterdir() if (p / "bin").is_dir()),
                    key=lambda p: p.parent.name,
                    reverse=True,
                )
                candidates.extend(node_bins[:2])
            except OSError:
                pass
    existing: list[str] = []
    seen: set[str] = set()
    for p in candidates:
        try:
            if p.is_dir():
                s = str(p)
                key = s.lower() if os.name == "nt" else s
                if key not in seen:
                    seen.add(key)
                    existing.append(s)
        except OSError:
            continue
    return existing


def _extract_sentinel_value(stdout: str, start: str = _PATH_START, end: str = _PATH_END) -> str:
    """Extract captured env value between start/end sentinels, ignoring shell motd noise."""
    s_idx = stdout.rfind(start)
    if s_idx == -1:
        return ""
    body_start = s_idx + len(start)
    e_idx = stdout.find(end, body_start)
    if e_idx == -1:
        return ""
    return stdout[body_start:e_idx].strip()


def _login_shell_candidates() -> list[str]:
    out: list[str] = []
    env_shell = (os.environ.get("SHELL") or "").strip()
    if env_shell and Path(env_shell).is_file():
        out.append(env_shell)
    for fallback in ("/bin/zsh", "/bin/bash", "/bin/sh"):
        if fallback not in out and Path(fallback).is_file():
            out.append(fallback)
    return out


def _read_env_from_login_shell(*, timeout: float = 4.0) -> dict[str, str]:
    """Query the user's POSIX login shell for PATH and proxy env vars using sentinel markers."""
    if os.name == "nt":
        return {}
    for shell in _login_shell_candidates():
        shell_name = Path(shell).name.lower()
        if shell_name.startswith("nu"):
            continue
        if shell_name == "fish":
            parts = [f'printf "{_PATH_START}%s{_PATH_END}" (string join ":" $PATH)']
            for name in _PROXY_ENV_NAMES:
                parts.append(f'printf "__OWHEN_ENV_{name}_START__%s__OWHEN_ENV_{name}_END__" "${name}"')
            cmd_str = "; ".join(parts)
        else:
            parts = [f'printf "{_PATH_START}%s{_PATH_END}" "$PATH"']
            for name in _PROXY_ENV_NAMES:
                parts.append(f'printf "__OWHEN_ENV_{name}_START__%s__OWHEN_ENV_{name}_END__" "${name}"')
            cmd_str = "; ".join(parts)
        flags = ["-lc", cmd_str] if shell_name == "sh" else ["-ilc", cmd_str]
        try:
            proc = subprocess.run(
                [shell, *flags],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                **subprocess_hidden_kwargs(),
            )
            if proc.returncode == 0 and proc.stdout:
                captured_path = _extract_sentinel_value(proc.stdout)
                if captured_path:
                    res: dict[str, str] = {"PATH": captured_path}
                    for name in _PROXY_ENV_NAMES:
                        val = _extract_sentinel_value(
                            proc.stdout,
                            f"__OWHEN_ENV_{name}_START__",
                            f"__OWHEN_ENV_{name}_END__",
                        )
                        if val:
                            res[name] = val
                    return res
        except Exception:
            continue
    return {}


def _read_path_from_launchctl(*, timeout: float = 2.0) -> str:
    """macOS fallback: query launchctl for the user session PATH."""
    if sys.platform != "darwin":
        return ""
    try:
        proc = subprocess.run(
            ["/bin/launchctl", "getenv", "PATH"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        if proc.returncode == 0:
            return (proc.stdout or "").strip()
    except Exception:
        pass
    return ""


def _merge_no_proxy(existing: str) -> str:
    """Ensure localhost/127.0.0.1/::1 are always excluded from proxying."""
    items: list[str] = []
    seen: set[str] = set()
    for part in [*existing.split(","), *_LOOPBACK_NO_PROXY]:
        cleaned = part.strip()
        if not cleaned:
            continue
        key = cleaned.lower()
        if key not in seen:
            seen.add(key)
            items.append(cleaned)
    return ",".join(items)


def read_os_system_proxies() -> dict[str, str]:
    """Read live OS system proxy settings (macOS SystemConfiguration / Windows Registry)."""
    try:
        if sys.platform == "darwin" and hasattr(urllib.request, "getproxies_macosx_sysconf"):
            raw = urllib.request.getproxies_macosx_sysconf()
        elif os.name == "nt" and hasattr(urllib.request, "getproxies_registry"):
            raw = urllib.request.getproxies_registry()
        else:
            return {}
        return {str(k).lower(): str(v).strip() for k, v in (raw or {}).items() if v}
    except Exception:
        return {}


def sync_system_proxy_env() -> dict[str, str]:
    """Synchronize live OS system proxy settings into ``os.environ`` for all subprocesses.

    - Dynamically follows OS proxy toggles (Clash/Surge/V2Ray/Windows proxy) without restart.
    - Always keeps ``localhost,127.0.0.1,::1`` in ``NO_PROXY`` / ``no_proxy`` so local
      loopback IPC (``127.0.0.1:18790``) is never hijacked by a proxy.
    """
    if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
        return {}

    proxies = read_os_system_proxies()
    http_url = proxies.get("http") or ""
    https_url = proxies.get("https") or http_url
    socks_raw = proxies.get("socks") or ""
    socks_url = ""
    if socks_raw:
        if "://" in socks_raw:
            _, rest = socks_raw.split("://", 1)
            socks_url = f"socks5://{rest}"
        else:
            socks_url = f"socks5://{socks_raw}"

    desired: dict[str, str] = {}
    if http_url:
        desired["http_proxy"] = http_url
        desired["HTTP_PROXY"] = http_url
    if https_url:
        desired["https_proxy"] = https_url
        desired["HTTPS_PROXY"] = https_url
    if socks_url:
        desired["all_proxy"] = socks_url
        desired["ALL_PROXY"] = socks_url
    elif http_url:
        desired["all_proxy"] = http_url
        desired["ALL_PROXY"] = http_url

    with _HYDRATE_LOCK:
        if desired:
            for k, v in desired.items():
                if not os.environ.get(k) or k in _MANAGED_PROXY_KEYS:
                    os.environ[k] = v
                    _MANAGED_PROXY_KEYS.add(k)
            # Clear stale managed keys that are no longer present
            for stale in list(_MANAGED_PROXY_KEYS):
                if stale not in desired and stale not in ("NO_PROXY", "no_proxy"):
                    os.environ.pop(stale, None)
                    _MANAGED_PROXY_KEYS.discard(stale)
        else:
            # OS system proxy turned off: remove any proxy vars we injected earlier
            for stale in list(_MANAGED_PROXY_KEYS):
                if stale not in ("NO_PROXY", "no_proxy"):
                    os.environ.pop(stale, None)
                    _MANAGED_PROXY_KEYS.discard(stale)

        # Always guarantee loopback bypass whenever any proxy is active
        if any(os.environ.get(k) for k in ("http_proxy", "https_proxy", "HTTP_PROXY", "HTTPS_PROXY", "all_proxy", "ALL_PROXY")):
            merged_no = _merge_no_proxy(os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "")
            os.environ["NO_PROXY"] = merged_no
            os.environ["no_proxy"] = merged_no
            _MANAGED_PROXY_KEYS.update({"NO_PROXY", "no_proxy"})

    return desired


def hydrate_process_path(*, force: bool = False) -> str:
    """Hydrate ``os.environ['PATH']`` and OS system proxy env for the current process.

    Skipped when ``ONLYWHEN_SANDBOX_MODE=1`` or ``ONLYWHEN_SKIP_SHELL_PATH=1``
    so isolated E2E and unit tests are never polluted by host binaries.
    """
    global _HYDRATED_ONCE
    if (
        os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1"
        or os.environ.get("ONLYWHEN_SKIP_SHELL_PATH") == "1"
    ):
        return os.environ.get("PATH", "")

    # Always sync live OS system proxy first (takes priority over stale shell exports)
    sync_system_proxy_env()

    with _HYDRATE_LOCK:
        if _HYDRATED_ONCE and not force:
            return os.environ.get("PATH", "")

        current = os.environ.get("PATH", "")
        shell_path = ""
        if os.name != "nt":
            shell_env = _read_env_from_login_shell()
            shell_path = shell_env.get("PATH", "")
            for name in _PROXY_ENV_NAMES:
                if not os.environ.get(name) and shell_env.get(name):
                    os.environ[name] = shell_env[name]
            if not shell_path:
                shell_path = _read_path_from_launchctl()

        from onlywhen.harness.managed_tools import tools_bin_dirs

        managed_dirs = os.pathsep.join(tools_bin_dirs())
        common_dirs = os.pathsep.join(list_common_cli_dirs())
        # Priority: managed ~/.onlywhen/tools > login shell PATH > existing process PATH > static common CLI dirs
        merged = _merge_path_entries(managed_dirs, shell_path)
        merged = _merge_path_entries(merged, current)
        merged = _merge_path_entries(merged, common_dirs)
        if merged:
            os.environ["PATH"] = merged
        _HYDRATED_ONCE = True
        return os.environ.get("PATH", "")
