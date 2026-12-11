"""Tests for interactive onboarding (``owhen init``)."""

from __future__ import annotations

from pathlib import Path

from onlywhen.config import load_config
from onlywhen.onboarding import run_onboarding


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
    assert "github_trending" not in cfg2.plugins
    assert list(tmp_path.glob("config.toml.bak.*"))
    env_text = (tmp_path / ".env").read_text(encoding="utf-8")
    assert "ONLYWHEN_API_KEY=sk-test-key" in env_text
    assert "ONLYWHEN_SMTP_PASSWORD=smtp-secret" in env_text



