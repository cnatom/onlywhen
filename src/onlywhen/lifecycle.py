"""Authoritative lifecycle management for OnlyWhen (start / stop / status / autostart / uninstall).

Single source of truth for all external OS integration footprints outside ``~/.onlywhen/``:
  1. Autostart entries (macOS LaunchAgent, Windows Startup VBS, Linux systemd --user)
  2. Desktop app bundles (/Applications/OnlyWhen.app, Windows LocalAppData install dirs)
  3. CLI entrypoints (~/.local/bin/owhen, Windows User PATH)
  4. Running background processes (tracked via <home>/runtime.json)

Every internal artifact (venv, src, tools, plugins, userdata, logs) stays strictly inside ``<home>``.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

MACOS_LAUNCH_AGENT_LABEL = "com.onlywhen.server"
LINUX_SYSTEMD_UNIT = "onlywhen.service"
WINDOWS_STARTUP_VBS = "OnlyWhen.vbs"


def detect_platform() -> str:
    sys_name = platform.system().lower()
    if sys_name.startswith("win") or os.name == "nt":
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def _resolve_owhen_command() -> list[str]:
    """Return the best command vector to launch OnlyWhen CLI."""
    if getattr(sys, "frozen", False):
        return [sys.executable]
    exe = shutil.which("owhen")
    if exe:
        return [exe]
    scripts_dir = Path(sys.executable).resolve().parent
    for name in ("owhen.exe", "owhen"):
        cand = scripts_dir / name
        if cand.is_file():
            return [str(cand)]
    return [sys.executable, "-m", "onlywhen.cli"]


def _windows_startup_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def _desktop_app_candidates(target_os: str) -> list[Path]:
    if target_os == "macos":
        return [Path("/Applications/OnlyWhen.app")]
    if target_os == "windows":
        local_app = Path(os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local"))
        prog_files = Path(os.environ.get("ProgramFiles") or r"C:\Program Files")
        return [
            local_app / "Programs" / "OnlyWhen",
            local_app / "OnlyWhen",
            prog_files / "OnlyWhen",
        ]
    return []


def _find_desktop_executable(target_os: str) -> Path | None:
    if target_os == "macos":
        app = Path("/Applications/OnlyWhen.app")
        return app if app.exists() else None
    if target_os == "windows":
        for d in _desktop_app_candidates("windows"):
            for exe_name in ("onlywhen-desktop.exe", "OnlyWhen.exe"):
                exe = d / exe_name
                if exe.is_file():
                    return exe
    return None


def external_footprint_paths(home: Path, *, target_os: str | None = None) -> dict[str, list[Path]]:
    """Authoritative registry of all OS paths OnlyWhen may touch outside ``<home>``."""
    os_kind = target_os or detect_platform()
    if os_kind == "macos":
        return {
            "autostart": [Path.home() / "Library" / "LaunchAgents" / f"{MACOS_LAUNCH_AGENT_LABEL}.plist"],
            "desktop": _desktop_app_candidates("macos"),
            "cli_shims": [Path.home() / ".local" / "bin" / "owhen"],
        }
    if os_kind == "windows":
        return {
            "autostart": [_windows_startup_dir() / WINDOWS_STARTUP_VBS],
            "desktop": _desktop_app_candidates("windows"),
            "cli_shims": [],
        }
    return {
        "autostart": [Path.home() / ".config" / "systemd" / "user" / LINUX_SYSTEMD_UNIT],
        "desktop": [],
        "cli_shims": [Path.home() / ".local" / "bin" / "owhen"],
    }


def _read_runtime_json(home: Path) -> dict[str, Any]:
    rt = home / "runtime.json"
    if not rt.is_file():
        return {}
    try:
        data = json.loads(rt.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _probe_health(url: str, timeout: float = 1.5) -> bool:
    try:
        with urllib.request.urlopen(f"{url.rstrip('/')}/health", timeout=timeout) as resp:
            if resp.status != 200:
                return False
            body = json.loads(resp.read().decode("utf-8", errors="replace"))
            return bool(body.get("ok"))
    except Exception:
        return False


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if detect_platform() == "windows":
        try:
            proc = subprocess.run(
                ["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                capture_output=True,
                text=True,
                timeout=5,
            )
            return str(pid) in proc.stdout
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _terminate_pid(pid: int) -> bool:
    if pid <= 0 or not _pid_alive(pid):
        return False
    if detect_platform() == "windows":
        subprocess.run(
            ["taskkill", "/PID", str(pid), "/T", "/F"],
            capture_output=True,
            timeout=10,
        )
        time.sleep(0.5)
        return True
    try:
        os.kill(pid, signal.SIGTERM)
    except OSError:
        return False
    for _ in range(20):
        if not _pid_alive(pid):
            return True
        time.sleep(0.15)
    try:
        os.kill(pid, signal.SIGKILL)
    except OSError:
        pass
    return True


def is_autostart_enabled(home: Path, *, target_os: str | None = None) -> bool:
    os_kind = target_os or detect_platform()
    paths = external_footprint_paths(home, target_os=os_kind)["autostart"]
    return any(p.exists() for p in paths)


def set_autostart(
    home: Path,
    enabled: bool,
    *,
    target_os: str | None = None,
    owhen_cmd: list[str] | None = None,
) -> dict[str, Any]:
    """Enable or disable user-level logon autostart (zero UAC / zero sudo)."""
    os_kind = target_os or detect_platform()
    home = home.expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    cmd = list(owhen_cmd or _resolve_owhen_command())
    desktop_exe = _find_desktop_executable(os_kind)

    if os_kind == "macos":
        plist = external_footprint_paths(home, target_os="macos")["autostart"][0]
        if not enabled:
            if plist.exists():
                subprocess.run(["launchctl", "unload", str(plist)], capture_output=True, timeout=10)
                plist.unlink(missing_ok=True)
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    'tell application "System Events" to delete (every login item whose name is "OnlyWhen")',
                ],
                capture_output=True,
                timeout=10,
            )
            return {"ok": True, "autostart": False, "os": os_kind}

        if desktop_exe is not None:
            if plist.exists():
                subprocess.run(["launchctl", "unload", str(plist)], capture_output=True, timeout=10)
                plist.unlink(missing_ok=True)
            subprocess.run(
                [
                    "osascript",
                    "-e",
                    f'tell application "System Events" to make login item at end with properties {{path:"{desktop_exe}", hidden:false}}',
                ],
                capture_output=True,
                timeout=10,
            )
            # Also write lightweight LaunchAgent only when desktop app is not installed;
            # here desktop app handles starting the sidecar on logon.
            return {"ok": True, "autostart": True, "os": os_kind, "mode": "desktop_login_item", "target": str(desktop_exe)}

        plist.parent.mkdir(parents=True, exist_ok=True)
        prog_args = "\n".join(f"    <string>{a}</string>" for a in (*cmd, "--home", str(home), "start", "--foreground"))
        log_path = home / "server.log"
        plist.write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
            '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
            '<plist version="1.0"><dict>\n'
            f"  <key>Label</key><string>{MACOS_LAUNCH_AGENT_LABEL}</string>\n"
            f"  <key>ProgramArguments</key><array>\n{prog_args}\n  </array>\n"
            f"  <key>WorkingDirectory</key><string>{home}</string>\n"
            "  <key>RunAtLoad</key><true/>\n"
            "  <key>KeepAlive</key><true/>\n"
            f"  <key>StandardOutPath</key><string>{log_path}</string>\n"
            f"  <key>StandardErrorPath</key><string>{log_path}</string>\n"
            "</dict></plist>\n",
            encoding="utf-8",
        )
        subprocess.run(["launchctl", "unload", str(plist)], capture_output=True, timeout=10)
        subprocess.run(["launchctl", "load", "-w", str(plist)], capture_output=True, timeout=10)
        return {"ok": True, "autostart": True, "os": os_kind, "mode": "launch_agent", "path": str(plist)}

    if os_kind == "windows":
        vbs_path = external_footprint_paths(home, target_os="windows")["autostart"][0]
        runner_vbs = home / "start-onlywhen.vbs"
        if not enabled:
            vbs_path.unlink(missing_ok=True)
            runner_vbs.unlink(missing_ok=True)
            return {"ok": True, "autostart": False, "os": os_kind}

        vbs_path.parent.mkdir(parents=True, exist_ok=True)
        if desktop_exe is not None:
            vbs = f'CreateObject("WScript.Shell").Run """{desktop_exe}""", 0, False\r\n'
        else:
            joined = " ".join(f'""{a}""' if " " in a else a for a in (*cmd, "--home", str(home), "start", "--foreground"))
            vbs = f'CreateObject("WScript.Shell").Run "{joined}", 0, False\r\n'
        runner_vbs.write_text(vbs, encoding="ascii", errors="replace")
        vbs_path.write_text(vbs, encoding="ascii", errors="replace")
        return {"ok": True, "autostart": True, "os": os_kind, "path": str(vbs_path)}

    # Linux (systemd --user)
    unit = external_footprint_paths(home, target_os="linux")["autostart"][0]
    if not enabled:
        if shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "disable", "--now", LINUX_SYSTEMD_UNIT], capture_output=True, timeout=10)
        unit.unlink(missing_ok=True)
        if shutil.which("systemctl"):
            subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=10)
        return {"ok": True, "autostart": False, "os": os_kind}

    unit.parent.mkdir(parents=True, exist_ok=True)
    exec_start = " ".join(f'"{a}"' if " " in a else a for a in (*cmd, "--home", str(home), "start", "--foreground"))
    unit.write_text(
        "[Unit]\n"
        "Description=OnlyWhen Local Engine\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "Type=simple\n"
        f"WorkingDirectory={home}\n"
        f"ExecStart={exec_start}\n"
        "Restart=always\n"
        "RestartSec=3\n\n"
        "[Install]\n"
        "WantedBy=default.target\n",
        encoding="utf-8",
    )
    if shutil.which("systemctl"):
        subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True, timeout=10)
        subprocess.run(["systemctl", "--user", "enable", "--now", LINUX_SYSTEMD_UNIT], capture_output=True, timeout=10)
    return {"ok": True, "autostart": True, "os": os_kind, "path": str(unit)}


def _detached_child_env() -> dict[str, str]:
    """Return a child environment detached from any parent PyInstaller temp dir.

    A frozen ``owhen-engine start`` spawns ``owhen-engine start --foreground`` and exits.
    Without ``PYINSTALLER_RESET_ENVIRONMENT=1``, PyInstaller's bootloader reuses the
    parent's ``_MEI*`` directory, which the parent deletes on exit — breaking lazy imports.
    """
    env = os.environ.copy()
    for key in (
        "_MEIPASS2",
        "_PYI_APPLICATION_HOME_DIR",
        "_PYI_ARCHIVE_FILE",
        "_PYI_PARENT_PROCESS_LEVEL",
        "_PYI_SPLASH_IPC",
    ):
        env.pop(key, None)
    if getattr(sys, "frozen", False):
        env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def _windows_hidden_popen_kwargs() -> dict[str, Any]:
    """Return Popen kwargs that launch a Windows background process with zero console window."""
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    kwargs: dict[str, Any] = {"creationflags": flags}
    si_cls = getattr(subprocess, "STARTUPINFO", None)
    if si_cls is not None:
        si = si_cls()
        si.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
        si.wShowWindow = 0  # SW_HIDE
        kwargs["startupinfo"] = si
    return kwargs


def start_background_server(
    home: Path,
    *,
    host: str = "127.0.0.1",
    port: int = 18790,
    wait_seconds: float = 20.0,
) -> dict[str, Any]:
    """Start OnlyWhen server detached in the background and wait for ``/health``."""
    home = home.expanduser().resolve()
    home.mkdir(parents=True, exist_ok=True)
    url = f"http://{host}:{port}"

    rt = _read_runtime_json(home)
    existing_url = str(rt.get("url") or url)
    if _probe_health(existing_url):
        return {"ok": True, "already_running": True, "url": existing_url, "pid": rt.get("pid")}

    cmd = [*_resolve_owhen_command(), "--home", str(home), "start", "--foreground", "--host", host, "--port", str(port)]
    log_path = home / "server.log"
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
        proc = subprocess.Popen(cmd, **kwargs)
    finally:
        log_fh.close()

    deadline = time.monotonic() + wait_seconds
    while time.monotonic() < deadline:
        if _probe_health(url):
            return {"ok": True, "already_running": False, "url": url, "pid": proc.pid}
        if proc.poll() is not None:
            break
        time.sleep(0.4)
    return {"ok": False, "error": f"服务未能在 {int(wait_seconds)} 秒内就绪 ({url})，请查看 {log_path}"}


def stop_server(home: Path) -> dict[str, Any]:
    """Stop the running OnlyWhen server for ``<home>``."""
    home = home.expanduser().resolve()
    rt = _read_runtime_json(home)
    pid = int(rt.get("pid") or 0)
    stopped = False
    if pid > 0:
        stopped = _terminate_pid(pid)
    if not stopped and detect_platform() == "linux" and shutil.which("systemctl"):
        res = subprocess.run(["systemctl", "--user", "stop", LINUX_SYSTEMD_UNIT], capture_output=True, timeout=10)
        stopped = res.returncode == 0
    rt_path = home / "runtime.json"
    if rt_path.exists():
        rt_path.unlink(missing_ok=True)
    return {"ok": True, "stopped": stopped, "pid": pid or None}


def get_status(home: Path, *, default_port: int = 18790) -> dict[str, Any]:
    """Inspect live health, PID, autostart state, and desktop app presence."""
    home = home.expanduser().resolve()
    os_kind = detect_platform()
    rt = _read_runtime_json(home)
    url = str(rt.get("url") or f"http://127.0.0.1:{default_port}")
    pid = int(rt.get("pid") or 0)
    running = _probe_health(url)
    desktop_exe = _find_desktop_executable(os_kind)
    return {
        "ok": True,
        "home": str(home),
        "os": os_kind,
        "running": running,
        "url": url if running else "",
        "pid": pid if running else None,
        "autostart": is_autostart_enabled(home, target_os=os_kind),
        "desktop_installed": desktop_exe is not None,
        "desktop_path": str(desktop_exe) if desktop_exe else "",
    }


def _remove_windows_user_path_entry(target_dir: Path) -> None:
    if detect_platform() != "windows":
        return
    try:
        ps = (
            f"$t = '{target_dir}'.TrimEnd('\\');"
            "$cur = [Environment]::GetEnvironmentVariable('Path', 'User');"
            "if ($cur) {"
            "  $next = ($cur -split ';' | Where-Object { $_ -and $_.TrimEnd('\\') -ine $t }) -join ';';"
            "  [Environment]::SetEnvironmentVariable('Path', $next, 'User')"
            "}"
        )
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, timeout=15)
    except Exception:
        pass


def _stop_desktop_app(target_os: str) -> None:
    if target_os == "macos":
        subprocess.run(["osascript", "-e", 'tell application "OnlyWhen" to quit'], capture_output=True, timeout=10)
        subprocess.run(["pkill", "-f", "owhen-engine"], capture_output=True, timeout=5)
    elif target_os == "windows":
        self_pid = os.getpid()
        for proc_name in ("onlywhen-desktop.exe", "OnlyWhen.exe", "owhen-engine.exe"):
            subprocess.run(
                ["taskkill", "/IM", proc_name, "/FI", f"PID ne {self_pid}", "/F"],
                capture_output=True,
                timeout=10,
            )


def uninstall_onlywhen(
    home: Path,
    *,
    purge: bool = False,
    target_os: str | None = None,
) -> dict[str, Any]:
    """Cleanly uninstall OnlyWhen processes, autostart, desktop app, CLI shims, and runtime dirs.

    When ``purge=True``, deletes the entire ``<home>`` directory including ``userdata/`` and ``plugins/``.
    """
    os_kind = target_os or detect_platform()
    home = home.expanduser().resolve()
    removed: list[str] = []

    # 1. Stop running processes & disable autostart
    stop_server(home)
    _stop_desktop_app(os_kind)
    set_autostart(home, False, target_os=os_kind)

    # 2. Remove desktop app bundles
    for app_path in external_footprint_paths(home, target_os=os_kind)["desktop"]:
        if not app_path.exists():
            continue
        if os_kind == "windows":
            uninst = app_path / "uninstall.exe"
            if uninst.is_file():
                subprocess.run([str(uninst), "/S"], capture_output=True, timeout=60)
        shutil.rmtree(app_path, ignore_errors=True)
        removed.append(str(app_path))

    # 3. Remove CLI shims / Windows User PATH entry
    for shim in external_footprint_paths(home, target_os=os_kind)["cli_shims"]:
        if shim.exists() or shim.is_symlink():
            shim.unlink(missing_ok=True)
            removed.append(str(shim))
    if os_kind == "windows":
        _remove_windows_user_path_entry(home / "bin")
        _remove_windows_user_path_entry(home / "venv" / "Scripts")

    # 4. Remove internal directories inside <home>
    deferred_self_cleanup = False
    running_inside_home = False
    try:
        Path(sys.executable).resolve().relative_to(home)
        running_inside_home = True
    except ValueError:
        running_inside_home = False

    if purge:
        if os_kind == "windows" and running_inside_home:
            safe_path = str(home).replace("'", "''")
            subprocess.Popen(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-Command",
                    (
                        "Start-Sleep -Seconds 2; "
                        f"Get-CimInstance Win32_Process -ErrorAction SilentlyContinue | "
                        f"Where-Object {{ $_.ExecutablePath -and $_.ExecutablePath.StartsWith('{safe_path}', [System.StringComparison]::OrdinalIgnoreCase) }} | "
                        "ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }; "
                        "Start-Sleep -Milliseconds 500; "
                        f"Remove-Item -LiteralPath '{safe_path}' -Recurse -Force -ErrorAction SilentlyContinue"
                    ),
                ],
                cwd=tempfile.gettempdir(),
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                **_windows_hidden_popen_kwargs(),
            )
            deferred_self_cleanup = True
        elif home.exists():
            shutil.rmtree(home, ignore_errors=True)
        removed.append(str(home))
    else:
        for sub_name in ("bin", "venv", "src", "tools", "logs", "server.log", "install.log", "runtime.json", "start-onlywhen.vbs"):
            target = home / sub_name
            if not target.exists():
                continue
            if os_kind == "windows" and sub_name == "venv" and running_inside_home:
                safe_target = str(target).replace("'", "''")
                subprocess.Popen(
                    [
                        "powershell.exe",
                        "-NoProfile",
                        "-Command",
                        f"Start-Sleep -Seconds 2; Remove-Item -LiteralPath '{safe_target}' -Recurse -Force -ErrorAction SilentlyContinue",
                    ],
                    cwd=tempfile.gettempdir(),
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **_windows_hidden_popen_kwargs(),
                )
                deferred_self_cleanup = True
            elif target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
            else:
                target.unlink(missing_ok=True)
            removed.append(str(target))

    return {
        "ok": True,
        "os": os_kind,
        "purge": purge,
        "removed": removed,
        "deferred_self_cleanup": deferred_self_cleanup,
        "data_preserved": not purge,
    }
