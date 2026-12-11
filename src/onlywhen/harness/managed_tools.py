"""Self-hosted toolchain bootstrapper strictly contained under ``<home>/tools/``.

Guarantees that OnlyWhen can install any supported AI engine (Hermes, OpenCode,
Codex, Claude Code, Gemini) on a completely bare Windows, macOS, or Linux machine
with zero pre-installed pip, Python, Node.js, or npm — without admin rights and
without polluting global system directories.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import subprocess
import tarfile
import tempfile
import urllib.request
import zipfile
from collections.abc import Callable
from pathlib import Path

from onlywhen.config import resolve_home
from onlywhen.harness.base import subprocess_hidden_kwargs

ProgressFn = Callable[[str], None]

_NODE_FALLBACK_VERSION = "v22.14.0"


def tools_root(home: Path | None = None) -> Path:
    base = (home or resolve_home()).expanduser().resolve()
    return base / "tools"


def tools_bin_dirs(home: Path | None = None) -> list[str]:
    """Return managed executable directories in priority order for binary discovery."""
    root = tools_root(home)
    is_win = os.name == "nt"
    dirs = [
        root / "bin",
        root / "npm-global" if is_win else root / "npm-global" / "bin",
        root / "node" if is_win else root / "node" / "bin",
        Path.home() / ".local" / "bin",
    ]
    return [str(d) for d in dirs]


def _probe_url(url: str, timeout: float = 2.5) -> bool:
    try:
        req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "OnlyWhen/0.3"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return 200 <= resp.status < 400
    except Exception:
        return False


def resolve_pypi_index() -> str:
    for env_key in ("UV_DEFAULT_INDEX", "PIP_INDEX_URL"):
        val = (os.environ.get(env_key) or "").strip()
        if val:
            return val
    for candidate in (
        "https://pypi.org/simple/",
        "https://mirrors.aliyun.com/pypi/simple/",
        "https://pypi.tuna.tsinghua.edu.cn/simple/",
    ):
        if _probe_url(candidate, timeout=2.5):
            return candidate
    return "https://mirrors.aliyun.com/pypi/simple/"


def resolve_npm_registry() -> str:
    val = (os.environ.get("NPM_CONFIG_REGISTRY") or "").strip()
    if val:
        return val
    if _probe_url("https://registry.npmjs.org/opencode-ai", timeout=2.5):
        return "https://registry.npmjs.org"
    return "https://registry.npmmirror.com"


def _download_file(url: str, dest: Path, timeout: float = 120.0) -> None:
    req = urllib.request.Request(url, headers={"User-Agent": "OnlyWhen/0.3"})
    with urllib.request.urlopen(req, timeout=timeout) as resp, open(dest, "wb") as out:
        shutil.copyfileobj(resp, out, length=65536)


def _node_platform_arch() -> tuple[str, str, str]:
    """Return ``(os_tag, arch_tag, ext)`` matching official Node.js dist naming."""
    sys_name = platform.system().lower()
    mach = platform.machine().lower()
    if mach in ("arm64", "aarch64"):
        arch = "arm64"
    elif mach in ("amd64", "x86_64", "x64"):
        arch = "x64"
    else:
        arch = "x64"
    if sys_name.startswith("win") or os.name == "nt":
        return "win", arch, "zip"
    if sys_name == "darwin":
        return "darwin", arch, "tar.gz"
    return "linux", arch, "tar.gz"


def _resolve_latest_node_lts(mirror_base: str) -> str:
    try:
        req = urllib.request.Request(f"{mirror_base.rstrip('/')}/index.json", headers={"User-Agent": "OnlyWhen/0.3"})
        with urllib.request.urlopen(req, timeout=8.0) as resp:
            items = json.loads(resp.read().decode("utf-8", errors="replace"))
        for item in items:
            if item.get("lts") and str(item.get("version", "")).startswith("v22."):
                return str(item["version"])
        for item in items:
            if item.get("lts"):
                return str(item["version"])
    except Exception:
        pass
    return _NODE_FALLBACK_VERSION


def ensure_uv(home: Path | None = None, progress: ProgressFn | None = None) -> str:
    """Locate an existing ``uv`` executable or install one into ``<home>/tools/bin``."""
    root = tools_root(home)
    bin_dir = root / "bin"
    bin_dir.mkdir(parents=True, exist_ok=True)
    exe_name = "uv.exe" if os.name == "nt" else "uv"

    for cand in (
        bin_dir / exe_name,
        Path.home() / ".local" / "bin" / exe_name,
        Path.home() / ".cargo" / "bin" / exe_name,
    ):
        if cand.is_file():
            return str(cand)
    which_hit = shutil.which("uv")
    if which_hit:
        return which_hit

    if progress:
        progress("正在准备独立运行环境 (uv)…")

    env = dict(os.environ)
    env["UV_INSTALL_DIR"] = str(bin_dir)
    env["UV_NO_MODIFY_PATH"] = "1"

    if os.name == "nt":
        tmp_ps1 = Path(tempfile.gettempdir()) / "onlywhen-managed-uv.ps1"
        _download_file("https://astral.sh/uv/install.ps1", tmp_ps1, timeout=30.0)
        raw = tmp_ps1.read_bytes()
        if raw.startswith(b"\xef\xbb\xbf"):
            tmp_ps1.write_bytes(raw[3:])
        try:
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(tmp_ps1)],
                env=env,
                capture_output=True,
                timeout=120,
                **subprocess_hidden_kwargs(),
            )
            if proc.returncode != 0:
                raise RuntimeError(proc.stderr.decode("utf-8", errors="replace")[-300:] or "uv 安装失败")
        finally:
            tmp_ps1.unlink(missing_ok=True)
    else:
        proc = subprocess.run(
            ["sh", "-c", "curl -LsSf https://astral.sh/uv/install.sh | sh"],
            env=env,
            capture_output=True,
            timeout=120,
        )
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", errors="replace")[-300:] or "uv 安装失败")

    target = bin_dir / exe_name
    if target.is_file():
        return str(target)
    raise RuntimeError("未能自动安装 uv，请检查网络连接")


def ensure_node(home: Path | None = None, progress: ProgressFn | None = None) -> tuple[str, Path]:
    """Return ``(npm_executable, node_bin_dir)``, downloading portable Node LTS if needed."""
    root = tools_root(home)
    node_dir = root / "node"
    is_win = os.name == "nt"
    npm_name = "npm.cmd" if is_win else "npm"
    managed_bin = node_dir if is_win else node_dir / "bin"
    managed_npm = managed_bin / npm_name

    # Reuse managed Node if already present
    if managed_npm.is_file():
        return str(managed_npm), managed_bin

    # Reuse system npm if available
    sys_npm = shutil.which("npm")
    if sys_npm and Path(sys_npm).is_file():
        return sys_npm, Path(sys_npm).resolve().parent

    if progress:
        progress("目标设备未安装 Node.js，正在自动下载便携版运行时…")

    os_tag, arch_tag, ext = _node_platform_arch()
    mirror = "https://nodejs.org/dist" if _probe_url("https://nodejs.org/dist/index.json", timeout=2.5) else "https://npmmirror.com/mirrors/node"
    ver = _resolve_latest_node_lts(mirror)
    slug = f"node-{ver}-{os_tag}-{arch_tag}"
    url = f"{mirror}/{ver}/{slug}.{ext}"

    tmp_archive = Path(tempfile.gettempdir()) / f"onlywhen-{slug}.{ext}"
    tmp_extract = Path(tempfile.gettempdir()) / f"onlywhen-{slug}-extract"
    try:
        _download_file(url, tmp_archive, timeout=180.0)
        shutil.rmtree(tmp_extract, ignore_errors=True)
        tmp_extract.mkdir(parents=True, exist_ok=True)
        if ext == "zip":
            with zipfile.ZipFile(tmp_archive, "r") as zf:
                zf.extractall(tmp_extract)
        else:
            with tarfile.open(tmp_archive, "r:gz") as tf:
                tf.extractall(tmp_extract)
        extracted_root = tmp_extract / slug
        if not extracted_root.is_dir():
            extracted_root = next(p for p in tmp_extract.iterdir() if p.is_dir())
        shutil.rmtree(node_dir, ignore_errors=True)
        node_dir.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(extracted_root), str(node_dir))
    finally:
        tmp_archive.unlink(missing_ok=True)
        shutil.rmtree(tmp_extract, ignore_errors=True)

    if not managed_npm.is_file():
        raise RuntimeError(f"便携版 Node.js 解压后未找到 {npm_name}")
    return str(managed_npm), managed_bin


def build_managed_env(home: Path | None = None, *, extra_bins: list[Path] | None = None) -> dict[str, str]:
    """Build a subprocess environment with managed tool dirs prepended to PATH."""
    root = tools_root(home)
    env = dict(os.environ)
    prefix_dirs = [str(p) for p in (extra_bins or [])] + tools_bin_dirs(home)
    cur_path = env.get("PATH") or ""
    env["PATH"] = os.pathsep.join(prefix_dirs + ([cur_path] if cur_path else []))
    env["UV_TOOL_BIN_DIR"] = str(root / "bin")
    env["UV_TOOL_DIR"] = str(root / "uv-tools")
    env["PYTHONUTF8"] = "1"
    return env


def pick_opencode_free_model(opencode_bin: str) -> str:
    """Query ``opencode models`` and pick a live keyless free model."""
    if not opencode_bin:
        return ""
    try:
        proc = subprocess.run(
            [opencode_bin, "models"],
            capture_output=True,
            timeout=15,
            **subprocess_hidden_kwargs(),
        )
        out = proc.stdout.decode("utf-8", errors="replace")
    except Exception:
        return ""

    free_candidates: list[str] = []
    for raw in out.splitlines():
        token = raw.strip().split()[0] if raw.strip() else ""
        if not token or "/" not in token:
            continue
        low = token.lower()
        if "free" in low or low.startswith("opencode/big-pickle"):
            free_candidates.append(token)
    if not free_candidates:
        return ""
    for kw in ("deepseek", "nemotron", "big-pickle", "opencode/"):
        for cand in free_candidates:
            if kw in cand.lower():
                return cand
    return free_candidates[0]
