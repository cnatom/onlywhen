"""Tests for scripts/worktree single-repo worktree lifecycle manager."""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "worktree"


def _git(cwd: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
        check=True,
    )
    return proc.stdout.strip()


def _run_wt(cwd: Path, *args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(SCRIPT_PATH), *args],
        cwd=str(cwd),
        capture_output=True,
        text=True,
    )


def _init_repo(root: Path) -> Path:
    repo = root / "onlywhen"
    repo.mkdir()
    _git(repo, "init", "-b", "main")
    _git(repo, "config", "user.name", "Test Agent")
    _git(repo, "config", "user.email", "agent@example.com")
    (repo / "README.md").write_text("hello\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "chore: init")
    return repo


def test_new_status_list_and_doctor_happy_path(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)

    res = _run_wt(repo, "new", "--branch", "feat/parallel-dev", "--no-bootstrap")
    assert res.returncode == 0, res.stderr

    wt_path = (tmp_path / "onlywhen.wt-parallel-dev").resolve()
    assert wt_path.is_dir()

    status_main = _run_wt(repo, "status", "--json")
    assert status_main.returncode == 0
    assert json.loads(status_main.stdout)["is_linked"] is False

    status_wt = _run_wt(wt_path, "status", "--json")
    assert status_wt.returncode == 0
    payload = json.loads(status_wt.stdout)
    assert payload["is_linked"] is True
    assert payload["branch"] == "feat/parallel-dev"

    listed = _run_wt(repo, "list", "--json")
    assert listed.returncode == 0
    items = json.loads(listed.stdout)
    assert len(items) == 2
    assert all(item["standard_layout"] for item in items)

    doctor = _run_wt(repo, "doctor")
    assert doctor.returncode == 0
    assert "OK:" in doctor.stdout


def test_new_rejects_invalid_branch_and_dirty_main(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)

    bad_branch = _run_wt(repo, "new", "--branch", "feature/Bad_Name", "--no-bootstrap")
    assert bad_branch.returncode == 1
    assert "Invalid branch name" in bad_branch.stderr

    (repo / "dirty.txt").write_text("uncommitted\n", encoding="utf-8")
    dirty_main = _run_wt(repo, "new", "--branch", "fix/clean-check", "--no-bootstrap")
    assert dirty_main.returncode == 1
    assert "Main worktree is dirty" in dirty_main.stderr


def test_merge_rebases_fast_forwards_and_removes_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    assert _run_wt(repo, "new", "--branch", "feat/add-note", "--no-bootstrap").returncode == 0
    wt_path = tmp_path / "onlywhen.wt-add-note"

    # Advance main independently to verify rebase happens before ff-only merge.
    (repo / "main_only.txt").write_text("main\n", encoding="utf-8")
    _git(repo, "add", "main_only.txt")
    _git(repo, "commit", "-m", "chore: advance main")

    (wt_path / "feature.txt").write_text("feature\n", encoding="utf-8")
    _git(wt_path, "add", "feature.txt")
    _git(wt_path, "commit", "-m", "feat: add feature file")

    merged = _run_wt(repo, "merge", "--worktree", str(wt_path), "--target", "main")
    assert merged.returncode == 0, merged.stderr
    assert not wt_path.exists()
    assert (repo / "feature.txt").read_text(encoding="utf-8") == "feature\n"
    # Local source branch is preserved by default.
    branches = _git(repo, "branch", "--list", "feat/add-note")
    assert "feat/add-note" in branches


def test_merge_aborts_on_rebase_conflict_and_preserves_worktree(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    assert _run_wt(repo, "new", "--branch", "fix/conflict", "--no-bootstrap").returncode == 0
    wt_path = tmp_path / "onlywhen.wt-conflict"

    (repo / "README.md").write_text("main change\n", encoding="utf-8")
    _git(repo, "add", "README.md")
    _git(repo, "commit", "-m", "chore: edit readme on main")

    (wt_path / "README.md").write_text("branch change\n", encoding="utf-8")
    _git(wt_path, "add", "README.md")
    _git(wt_path, "commit", "-m", "fix: edit readme on branch")

    merged = _run_wt(repo, "merge", "--worktree", str(wt_path), "--target", "main")
    assert merged.returncode == 1
    assert "aborted automatically" in merged.stderr
    assert wt_path.exists()
    # Rebase state should be cleanly aborted (no in-progress ops).
    status_wt = json.loads(_run_wt(wt_path, "status", "--json").stdout)
    assert status_wt["in_progress_ops"] == []


def test_remove_merged_and_discard_unmerged_guards(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    assert _run_wt(repo, "new", "--branch", "chore/temp-work", "--no-bootstrap").returncode == 0
    wt_path = tmp_path / "onlywhen.wt-temp-work"

    (wt_path / "unmerged.txt").write_text("wip\n", encoding="utf-8")
    _git(wt_path, "add", "unmerged.txt")
    _git(wt_path, "commit", "-m", "chore: add unmerged file")

    # Cannot remove unmerged with --merged-into.
    refused = _run_wt(repo, "remove", "--worktree", str(wt_path), "--merged-into", "main")
    assert refused.returncode == 1
    assert "NOT merged" in refused.stderr

    # Cannot discard with mismatched branch name.
    wrong_branch = _run_wt(
        repo,
        "remove",
        "--worktree",
        str(wt_path),
        "--discard-unmerged",
        "--branch",
        "chore/other",
    )
    assert wrong_branch.returncode == 1
    assert "Branch mismatch" in wrong_branch.stderr

    # Cannot remove main worktree.
    refuse_main = _run_wt(repo, "remove", "--worktree", str(repo), "--merged-into", "main")
    assert refuse_main.returncode == 1
    assert "main worktree" in refuse_main.stderr

    # Explicit discard with --delete-branch removes worktree and local branch.
    discarded = _run_wt(
        repo,
        "remove",
        "--worktree",
        str(wt_path),
        "--discard-unmerged",
        "--branch",
        "chore/temp-work",
        "--delete-branch",
    )
    assert discarded.returncode == 0, discarded.stderr
    assert not wt_path.exists()
    assert _git(repo, "branch", "--list", "chore/temp-work") == ""


def test_doctor_reports_error_on_missing_worktree_path(tmp_path: Path) -> None:
    repo = _init_repo(tmp_path)
    assert _run_wt(repo, "new", "--branch", "docs/missing-dir", "--no-bootstrap").returncode == 0
    wt_path = tmp_path / "onlywhen.wt-missing-dir"
    shutil.rmtree(wt_path)

    doctor = _run_wt(repo, "doctor")
    assert doctor.returncode == 1
    assert "ERROR:" in doctor.stdout
