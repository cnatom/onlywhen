"""Tests for interactive onboarding (``owhen init``) and GitHub self-updater (``owhen update``)."""

from __future__ import annotations

import subprocess
from pathlib import Path

from onlywhen.cli import main as cli_main
from onlywhen.config import load_config
from onlywhen.onboarding import run_onboarding
from onlywhen.updater import apply_update, check_for_updates


def test_onboarding_non_interactive_and_interactive(tmp_path: Path) -> None:
    # 1. Non-interactive creates valid config.toml, .env, and sqlite db
    res = run_onboarding(tmp_path, non_interactive=True)
    assert res["ok"] is True
    cfg = load_config(home=tmp_path)
    assert cfg.persona.bot_name == "汤姆猫"
    assert cfg.paths.db_path.is_file()
    assert cfg.update.check_enabled is True

    # Re-running non-interactive without --force refuses to clobber
    res2 = run_onboarding(tmp_path, non_interactive=True)
    assert res2["ok"] is False

    # 2. Interactive simulation overwrites after backup
    answers = iter(
        [
            "y",                        # confirm backup & overwrite
            "小明",                      # user_name
            "小猫",                      # bot_name
            "上海",                      # city
            "dev-mac",                  # host_name
            "https://api.example/v1",   # base_url
            "gpt-4o",                   # model_name
            "me@example.com",           # email_to
            "smtp.example.com",         # smtp_host
            "465",                      # smtp_port
            "bot@example.com",          # smtp_user
            "bot@example.com",          # bot_from
            "n",                        # imap watcher
            "n",                        # calendar
            "y",                        # github trending plugin
            "y",                        # update check
            "n",                        # auto apply
        ]
    )
    secrets = iter(["sk-test-key", "smtp-secret"])
    res3 = run_onboarding(
        tmp_path,
        input_fn=lambda _p: next(answers),
        secret_fn=lambda _p: next(secrets),
        print_fn=lambda _m: None,
    )
    assert res3["ok"] is True
    cfg2 = load_config(home=tmp_path)
    assert cfg2.persona.user_name == "小明"
    assert cfg2.persona.bot_name == "小猫"
    assert cfg2.plugins["github_trending"]["enabled"] is True
    assert list((tmp_path / "config").glob("config.toml.bak.*"))
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "TOMCAT_API_KEY=sk-test-key" in env_text
    assert "TOMCAT_SMTP_PASSWORD=smtp-secret" in env_text


def _git(cwd: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True)


def test_updater_check_dirty_guard_and_fast_forward(tmp_path: Path) -> None:
    remote = tmp_path / "remote.git"
    seed = tmp_path / "seed"
    client = tmp_path / "client"
    remote.mkdir()
    seed.mkdir()

    _git(remote, "init", "--bare", "-b", "main")
    _git(seed, "init", "-b", "main")
    _git(seed, "config", "user.email", "test@example.com")
    _git(seed, "config", "user.name", "Test")
    (seed / "README.md").write_text("v1\n", encoding="utf-8")
    _git(seed, "add", ".")
    _git(seed, "commit", "-m", "v1")
    _git(seed, "remote", "add", "origin", str(remote))
    _git(seed, "push", "-u", "origin", "main")

    _git(tmp_path, "clone", str(remote), str(client))
    st0 = check_for_updates(client)
    assert st0["ok"] is True
    assert st0["up_to_date"] is True

    # Push upstream v2
    (seed / "README.md").write_text("v2\n", encoding="utf-8")
    _git(seed, "commit", "-am", "v2 release")
    _git(seed, "push", "origin", "main")

    st1 = check_for_updates(client)
    assert st1["ok"] is True
    assert st1["up_to_date"] is False
    assert st1["behind"] == 1

    # Dirty working tree blocks apply_update
    (client / "dirty.txt").write_text("uncommitted", encoding="utf-8")
    blocked = apply_update(client, reinstall=False)
    assert blocked["ok"] is False
    assert "uncommitted" in blocked["error"]
    (client / "dirty.txt").unlink()

    # Clean tree fast-forwards smoothly
    applied = apply_update(client, reinstall=False)
    assert applied["ok"] is True
    assert applied["updated"] is True
    assert (client / "README.md").read_text(encoding="utf-8") == "v2\n"


def test_cli_init_non_interactive(tmp_path: Path) -> None:
    assert cli_main(["--home", str(tmp_path), "init", "--non-interactive"]) == 0
    assert (tmp_path / "config" / "config.toml").is_file()
