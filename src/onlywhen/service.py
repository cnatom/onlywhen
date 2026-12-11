"""Cross-platform OS service installer (``owhen service install|uninstall|status``).

Generates and registers native background services with exact resolved paths so
new users never have to hand-edit plists, systemd units, or PowerShell scripts:
  * Windows : Scheduled Tasks (OnlyWhen-Run every 5m, OnlyWhen-Watch, OnlyWhen-ActionServer)
  * macOS   : LaunchAgents (com.onlywhen.run / watch / action-server)
  * Linux   : systemd --user units (onlywhen-run.timer + watch + action-server)
"""

from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any


def detect_platform() -> str:
    sys_name = platform.system().lower()
    if sys_name.startswith("win") or os.name == "nt":
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def _macos_plist(label: str, python_exe: str, home: Path, subcmd: str, *, interval: int | None = None) -> str:
    log_dir = home / "logs"
    extra = (
        f"  <key>StartInterval</key>\n  <integer>{interval}</integer>\n"
        if interval
        else "  <key>KeepAlive</key>\n  <true/>\n"
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
        '<plist version="1.0"><dict>\n'
        f"  <key>Label</key><string>{label}</string>\n"
        "  <key>ProgramArguments</key><array>\n"
        f"    <string>{python_exe}</string>\n"
        "    <string>-m</string>\n"
        "    <string>onlywhen.cli</string>\n"
        "    <string>--home</string>\n"
        f"    <string>{home}</string>\n"
        f"    <string>{subcmd}</string>\n"
        "  </array>\n"
        f"  <key>WorkingDirectory</key><string>{home}</string>\n"
        f"{extra}"
        "  <key>RunAtLoad</key><true/>\n"
        f"  <key>StandardOutPath</key><string>{log_dir / (label + '.out.log')}</string>\n"
        f"  <key>StandardErrorPath</key><string>{log_dir / (label + '.err.log')}</string>\n"
        "</dict></plist>\n"
    )


def _linux_service(desc: str, python_exe: str, home: Path, subcmd: str, *, oneshot: bool = False) -> str:
    svc_type = "oneshot" if oneshot else "simple"
    restart = "" if oneshot else "Restart=on-failure\nRestartSec=10\n"
    install_sec = "" if oneshot else "\n[Install]\nWantedBy=default.target\n"
    return (
        f"[Unit]\nDescription={desc}\n\n"
        f"[Service]\nType={svc_type}\n"
        f"WorkingDirectory={home}\n"
        f'ExecStart="{python_exe}" -m onlywhen.cli --home "{home}" {subcmd}\n'
        f"{restart}{install_sec}"
    )


def _linux_timer() -> str:
    return (
        "[Unit]\nDescription=Run OnlyWhen heartbeat every 5 minutes\n\n"
        "[Timer]\nOnBootSec=1min\nOnUnitActiveSec=5min\nPersistent=true\n\n"
        "[Install]\nWantedBy=timers.target\n"
    )


def render_service_files(
    home: Path,
    *,
    python_exe: str | None = None,
    target_os: str | None = None,
) -> dict[str, str]:
    """Return a map of ``{filename: content}`` for the target OS."""
    os_kind = target_os or detect_platform()
    py = python_exe or sys.executable
    home = home.expanduser().resolve()

    if os_kind == "macos":
        return {
            "com.onlywhen.run.plist": _macos_plist("com.onlywhen.run", py, home, "run", interval=300),
            "com.onlywhen.watch.plist": _macos_plist("com.onlywhen.watch", py, home, "watch"),
            "com.onlywhen.action-server.plist": _macos_plist("com.onlywhen.action-server", py, home, "action-server"),
        }
    if os_kind == "linux":
        return {
            "onlywhen-run.service": _linux_service("OnlyWhen heartbeat", py, home, "run", oneshot=True),
            "onlywhen-run.timer": _linux_timer(),
            "onlywhen-watch.service": _linux_service("OnlyWhen mail watcher", py, home, "watch"),
            "onlywhen-action-server.service": _linux_service(
                "OnlyWhen local action server & dashboard", py, home, "action-server"
            ),
        }
    # Windows PowerShell script — prefer pythonw.exe to avoid flashing console windows
    win_py = Path(py)
    if win_py.name.lower() == "python.exe":
        cand = win_py.with_name("pythonw.exe")
        if cand.exists() or target_os == "windows":
            py = str(cand)
    ps = (
        f'$ErrorActionPreference = "Stop"\n'
        f'$py = "{py}"\n'
        f'$homeDir = "{home}"\n'
        f'$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable\n'
        f'$runAct = New-ScheduledTaskAction -Execute $py -Argument "-m onlywhen.cli --home `"$homeDir`" run" -WorkingDirectory $homeDir\n'
        f'$runTrg = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)\n'
        f'Register-ScheduledTask -TaskName "OnlyWhen-Run" -Action $runAct -Trigger $runTrg -Settings $settings -Force | Out-Null\n'
        f'$logon = New-ScheduledTaskTrigger -AtLogOn\n'
        f'$watchAct = New-ScheduledTaskAction -Execute $py -Argument "-m onlywhen.cli --home `"$homeDir`" watch" -WorkingDirectory $homeDir\n'
        f'Register-ScheduledTask -TaskName "OnlyWhen-Watch" -Action $watchAct -Trigger $logon -Settings $settings -Force | Out-Null\n'
        f'$srvAct = New-ScheduledTaskAction -Execute $py -Argument "-m onlywhen.cli --home `"$homeDir`" action-server" -WorkingDirectory $homeDir\n'
        f'Register-ScheduledTask -TaskName "OnlyWhen-ActionServer" -Action $srvAct -Trigger $logon -Settings $settings -Force | Out-Null\n'
        f'Start-ScheduledTask -TaskName "OnlyWhen-ActionServer"\n'
        f'Start-ScheduledTask -TaskName "OnlyWhen-Watch"\n'
    )
    return {"install_tasks.ps1": ps}


def install_services(
    home: Path,
    *,
    dry_run: bool = False,
    target_os: str | None = None,
    python_exe: str | None = None,
) -> dict[str, Any]:
    os_kind = target_os or detect_platform()
    home = home.expanduser().resolve()
    files = render_service_files(home, python_exe=python_exe, target_os=os_kind)
    if dry_run:
        return {"ok": True, "dry_run": True, "os": os_kind, "files": list(files.keys()), "preview": files}

    (home / "logs").mkdir(parents=True, exist_ok=True)

    if os_kind == "windows":
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", files["install_tasks.ps1"]],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        return {
            "ok": proc.returncode == 0,
            "os": os_kind,
            "tasks": ["OnlyWhen-Run", "OnlyWhen-Watch", "OnlyWhen-ActionServer"],
            "error": proc.stderr.strip()[-400:] if proc.returncode != 0 else "",
        }

    if os_kind == "macos":
        agents_dir = Path.home() / "Library" / "LaunchAgents"
        agents_dir.mkdir(parents=True, exist_ok=True)
        written = []
        for name, content in files.items():
            dest = agents_dir / name
            dest.write_text(content, encoding="utf-8")
            subprocess.run(["launchctl", "unload", str(dest)], capture_output=True)
            subprocess.run(["launchctl", "load", "-w", str(dest)], capture_output=True)
            written.append(str(dest))
        return {"ok": True, "os": os_kind, "installed": written}

    # Linux systemd --user
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    unit_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for name, content in files.items():
        dest = unit_dir / name
        dest.write_text(content, encoding="utf-8")
        written.append(str(dest))
    subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    for unit in ("onlywhen-run.timer", "onlywhen-watch.service", "onlywhen-action-server.service"):
        subprocess.run(["systemctl", "--user", "enable", "--now", unit], capture_output=True)
    return {"ok": True, "os": os_kind, "installed": written}


def uninstall_services(*, target_os: str | None = None) -> dict[str, Any]:
    os_kind = target_os or detect_platform()
    if os_kind == "windows":
        ps = (
            'foreach ($n in @("OnlyWhen-Run","OnlyWhen-Watch","OnlyWhen-ActionServer")) {'
            ' Stop-ScheduledTask -TaskName $n -ErrorAction SilentlyContinue;'
            ' Unregister-ScheduledTask -TaskName $n -Confirm:$false -ErrorAction SilentlyContinue }'
        )
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
        return {"ok": proc.returncode == 0, "os": os_kind}
    if os_kind == "macos":
        agents_dir = Path.home() / "Library" / "LaunchAgents"
        removed = []
        for name in ("com.onlywhen.run.plist", "com.onlywhen.watch.plist", "com.onlywhen.action-server.plist"):
            p = agents_dir / name
            if p.exists():
                subprocess.run(["launchctl", "unload", str(p)], capture_output=True)
                p.unlink(missing_ok=True)
                removed.append(str(p))
        return {"ok": True, "os": os_kind, "removed": removed}
    unit_dir = Path.home() / ".config" / "systemd" / "user"
    for unit in ("onlywhen-run.timer", "onlywhen-watch.service", "onlywhen-action-server.service"):
        subprocess.run(["systemctl", "--user", "disable", "--now", unit], capture_output=True)
    for name in ("onlywhen-run.service", "onlywhen-run.timer", "onlywhen-watch.service", "onlywhen-action-server.service"):
        (unit_dir / name).unlink(missing_ok=True)
    subprocess.run(["systemctl", "--user", "daemon-reload"], capture_output=True)
    return {"ok": True, "os": os_kind}


def service_status(*, target_os: str | None = None) -> dict[str, Any]:
    os_kind = target_os or detect_platform()
    if os_kind == "windows":
        ps = (
            'Get-ScheduledTask -TaskName "OnlyWhen-*" -ErrorAction SilentlyContinue '
            '| ForEach-Object { "$($_.TaskName)=$($_.State)" }'
        )
        proc = subprocess.run(["powershell", "-NoProfile", "-Command", ps], capture_output=True, text=True)
        items = dict(line.split("=", 1) for line in proc.stdout.splitlines() if "=" in line)
        return {"ok": True, "os": os_kind, "services": items}
    if os_kind == "macos":
        proc = subprocess.run(["launchctl", "list"], capture_output=True, text=True)
        lines = [line for line in proc.stdout.splitlines() if "com.onlywhen." in line]
        return {"ok": True, "os": os_kind, "services": lines}
    proc = subprocess.run(
        ["systemctl", "--user", "is-active", "onlywhen-run.timer", "onlywhen-watch.service", "onlywhen-action-server.service"],
        capture_output=True,
        text=True,
    )
    return {"ok": True, "os": os_kind, "services": proc.stdout.splitlines()}
