#!/usr/bin/env python3
"""Build the standalone OnlyWhen sidecar engine binary for Tauri v2 bundling.

Outputs ``desktop/src-tauri/binaries/owhen-engine-<target-triple>[.exe]`` so
``tauri build`` embeds it directly inside the standalone ``.dmg`` / ``.exe``
installer with zero Python requirement on the user's machine.
"""

from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BIN_DIR = ROOT / "desktop" / "src-tauri" / "binaries"
ENTRY = ROOT / "src" / "onlywhen" / "engine_entry.py"


def detect_target_triple() -> str:
    env_triple = os.environ.get("TAURI_TARGET_TRIPLE", "").strip()
    if env_triple:
        return env_triple
    try:
        out = subprocess.check_output(["rustc", "-vV"], text=True)
        for line in out.splitlines():
            if line.startswith("host:"):
                return line.split(":", 1)[1].strip()
    except Exception:
        pass
    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    if sys_name == "darwin":
        return "aarch64-apple-darwin" if machine in ("arm64", "aarch64") else "x86_64-apple-darwin"
    if sys_name == "windows":
        return "x86_64-pc-windows-msvc"
    return "x86_64-unknown-linux-gnu"


def main() -> int:
    triple = detect_target_triple()
    is_win = "windows" in triple
    ext = ".exe" if is_win else ""
    out_name = f"owhen-engine-{triple}"
    BIN_DIR.mkdir(parents=True, exist_ok=True)

    sep = ";" if is_win else ":"
    prompts_yaml = ROOT / "src" / "onlywhen" / "agent" / "prompts.yaml"
    wechat_ui = ROOT / "src" / "onlywhen" / "plugins" / "wechat" / "ui"
    wechat_skill = ROOT / "src" / "onlywhen" / "plugins" / "wechat" / "SKILL.md"
    work_dir = ROOT / "build" / "sidecar"
    work_dir.mkdir(parents=True, exist_ok=True)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        # Extract Python modules at launch so lazy imports keep working if a
        # desktop rebuild replaces the executable at its original path.
        "--debug",
        "noarchive",
        "--name",
        out_name,
        "--distpath",
        str(BIN_DIR),
        "--workpath",
        str(work_dir / "work"),
        "--specpath",
        str(work_dir),
        "--paths",
        str(ROOT / "src"),
        "--collect-data",
        "certifi",
        "--collect-data",
        "tldextract",
        "--add-data",
        f"{prompts_yaml}{sep}onlywhen/agent",
        "--add-data",
        f"{wechat_ui}{sep}onlywhen/plugins/wechat/ui",
        "--add-data",
        f"{wechat_skill}{sep}onlywhen/plugins/wechat",
        "--hidden-import",
        "onlywhen.plugins.wechat",
        "--hidden-import",
        "onlywhen.harness.codex",
        "--hidden-import",
        "onlywhen.harness.opencode",
        "--hidden-import",
        "onlywhen.harness.hermes",
        "--hidden-import",
        "onlywhen.harness.claude",
        "--hidden-import",
        "onlywhen.harness.direct",
        str(ENTRY),
    ]
    print("Building sidecar:", " ".join(cmd))
    subprocess.run(cmd, check=True)
    target = BIN_DIR / f"{out_name}{ext}"
    if not target.is_file():
        raise RuntimeError(f"Expected sidecar binary not found: {target}")
    if not is_win:
        target.chmod(0o755)
    size_mb = target.stat().st_size / (1024 * 1024)
    print(f"Sidecar ready: {target} ({size_mb:.1f} MB)")
    shutil.rmtree(work_dir, ignore_errors=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
