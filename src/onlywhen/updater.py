"""GitHub self-updater (``owhen update``).

Safely tracks upstream commits on ``origin/<branch>``:
  * ``check_for_updates()`` fetches refs and reports ahead/behind commits without modifying files.
  * ``apply_update()`` verifies a clean working tree, fast-forwards with ``git pull --ff-only``,
    and reinstalls the editable package in the active environment.
  * ``maybe_check_on_tick()`` runs at most once per ``check_interval_hours`` inside ``run_once``.
"""

from __future__ import annotations

import logging
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from onlywhen.config import Config
from onlywhen.core.store import Store

_NO_WINDOW: dict[str, Any] = {"creationflags": 0x08000000} if os.name == "nt" else {}


class UpdateError(RuntimeError):
    pass


def _run_git(repo_dir: Path, *args: str, timeout: int = 30) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["git", "-C", str(repo_dir), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        **_NO_WINDOW,
    )


def find_repo_root(start: Path) -> Path | None:
    cur = start.expanduser().resolve()
    for candidate in (cur, *cur.parents):
        if (candidate / ".git").exists():
            return candidate
    return None


def is_working_tree_clean(repo_dir: Path) -> bool:
    proc = _run_git(repo_dir, "status", "--porcelain")
    if proc.returncode != 0:
        raise UpdateError(proc.stderr.strip() or "git status failed")
    return not proc.stdout.strip()


def check_for_updates(
    repo_dir: Path,
    *,
    remote: str = "origin",
    branch: str = "main",
    fetch: bool = True,
) -> dict[str, Any]:
    root = find_repo_root(repo_dir)
    if root is None:
        return {"ok": False, "error": f"not a git repository: {repo_dir}"}
    if fetch:
        proc = _run_git(root, "fetch", remote, branch, "--quiet")
        if proc.returncode != 0:
            return {"ok": False, "error": proc.stderr.strip() or f"git fetch {remote} {branch} failed"}

    local_sha = _run_git(root, "rev-parse", "--short", "HEAD").stdout.strip()
    remote_ref = f"{remote}/{branch}"
    remote_proc = _run_git(root, "rev-parse", "--short", remote_ref)
    if remote_proc.returncode != 0:
        return {"ok": False, "error": f"remote ref not found: {remote_ref}"}
    remote_sha = remote_proc.stdout.strip()

    behind_proc = _run_git(root, "log", "--oneline", f"HEAD..{remote_ref}")
    commits = [line.strip() for line in behind_proc.stdout.splitlines() if line.strip()]
    return {
        "ok": True,
        "repo": str(root),
        "local": local_sha,
        "remote": remote_sha,
        "up_to_date": len(commits) == 0,
        "behind": len(commits),
        "commits": commits[:20],
        "clean": is_working_tree_clean(root),
    }


def _reinstall_package(repo_dir: Path) -> tuple[bool, str]:
    uv_bin = shutil.which("uv")
    if uv_bin:
        cmd = [uv_bin, "pip", "install", "--python", sys.executable, "-e", str(repo_dir)]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "-e", str(repo_dir), "--no-build-isolation", "--no-deps"]
    proc = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
        **_NO_WINDOW,
    )
    if proc.returncode != 0:
        return False, (proc.stderr or proc.stdout).strip()[-400:]
    return True, " ".join(cmd)


def apply_update(
    repo_dir: Path,
    *,
    remote: str = "origin",
    branch: str = "main",
    reinstall: bool = True,
) -> dict[str, Any]:
    status = check_for_updates(repo_dir, remote=remote, branch=branch, fetch=True)
    if not status.get("ok"):
        return status
    if status["up_to_date"]:
        return {**status, "updated": False, "message": "already up to date"}
    if not status["clean"]:
        return {
            **status,
            "ok": False,
            "updated": False,
            "error": "working tree has uncommitted changes; commit or stash before updating",
        }
    root = Path(status["repo"])
    pull = _run_git(root, "pull", "--ff-only", remote, branch)
    if pull.returncode != 0:
        return {
            **status,
            "ok": False,
            "updated": False,
            "error": pull.stderr.strip() or "git pull --ff-only failed",
        }
    new_sha = _run_git(root, "rev-parse", "--short", "HEAD").stdout.strip()
    changed_files = _run_git(root, "diff", "--name-only", status["local"], new_sha).stdout.splitlines()
    needs_reinstall = reinstall and any(f.strip() == "pyproject.toml" for f in changed_files)
    reinstall_ok, reinstall_detail = (True, "skipped (editable source up to date)")
    if needs_reinstall:
        reinstall_ok, reinstall_detail = _reinstall_package(root)
    return {
        "ok": reinstall_ok,
        "updated": True,
        "previous": status["local"],
        "current": new_sha,
        "commits_applied": status["commits"],
        "reinstall": reinstall_detail,
    }


def maybe_check_on_tick(
    config: Config,
    store: Store,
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
    repo_root = find_repo_root(config.paths.home) or find_repo_root(Path(__file__).resolve())
    if repo_root is None:
        return None
    try:
        if ucfg.auto_apply:
            res = apply_update(repo_root, remote=ucfg.remote, branch=ucfg.branch)
        else:
            res = check_for_updates(repo_root, remote=ucfg.remote, branch=ucfg.branch)
        store.put("update_last_status", res)
        if logger and res.get("ok") and not res.get("up_to_date"):
            logger.info(
                "update_available behind=%s remote=%s auto_apply=%s",
                res.get("behind"), res.get("remote"), ucfg.auto_apply,
            )
        return res
    except Exception as exc:
        if logger:
            logger.warning("update_check_failed: %s", exc)
        return None
