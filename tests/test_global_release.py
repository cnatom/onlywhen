"""Tests for global release features: i18n prompts, zero-config demo, RSS & GitHub Inbox plugins."""

from __future__ import annotations

import datetime as dt
import json
import threading
import urllib.request
from pathlib import Path

from tomcat.agent.prompts import build_proactive_prompt
from tomcat.config import PersonaConfig
from tomcat.core.store import Store
from tomcat.demo import build_demo_environment
from tomcat.mail.action_server import serve_actions
from tomcat.plugins import discover_plugins
from tomcat.plugins.github_inbox import parse_notifications
from tomcat.plugins.rss_digest import parse_feed


def test_bilingual_proactive_prompts() -> None:
    en = build_proactive_prompt(PersonaConfig(user_name="Alex", bot_name="Tom Cat", city="NYC", lang="en"))
    zh = build_proactive_prompt(PersonaConfig(user_name="小明", bot_name="汤姆猫", city="上海", lang="zh"))
    assert "silence-first" in en
    assert "UNTRUSTED DATA" in en
    assert "不可信数据" in zh


def test_demo_environment_and_live_demo_inbox(tmp_path: Path) -> None:
    orch, mail = build_demo_environment(tmp_path, base_url="http://127.0.0.1:0")
    # 2 speak emails (work email + RSS) and 1 silent decision (lunch banter)
    assert len(mail.sent) == 2
    decisions = orch.store.recent_decisions(10)
    assert any(d["decision"] == "silent" for d in decisions)
    assert any(d["decision"] == "speak" for d in decisions)

    server = serve_actions(
        "127.0.0.1",
        0,
        orch.store,
        orch.tokens,
        reminders=orch.reminders,
        timers=orch.timers,
        memory_path=orch.config.secretary_memory_path,
        state_dir=orch.config.paths.state_dir,
        tz=orch.config.tz,
        demo_inbox=mail.sent,
    )
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            assert len(data["demo_inbox"]) == 2
            assert len(data["loops"]) == 1
            assert len(data["timers"]) == 1
    finally:
        server.shutdown()
        server.server_close()


def test_rss_and_atom_feed_parsers() -> None:
    rss_xml = """<?xml version="1.0"?>
    <rss version="2.0"><channel><title>Tech</title>
      <item><title>Post 1</title><link>https://example.com/1</link><guid>g1</guid><description>Desc 1</description></item>
    </channel></rss>"""
    rss_items = parse_feed(rss_xml)
    assert len(rss_items) == 1
    assert rss_items[0]["title"] == "Post 1"

    atom_xml = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry><id>a1</id><title>Atom Entry</title><link href="https://example.com/a1"/><summary>Hello</summary></entry>
    </feed>"""
    atom_items = parse_feed(atom_xml)
    assert len(atom_items) == 1
    assert atom_items[0]["link"] == "https://example.com/a1"


def test_github_notifications_parser_and_plugin_discovery(store: Store) -> None:
    raw = [
        {
            "id": "101",
            "reason": "review_requested",
            "updated_at": "2026-12-05T10:00:00Z",
            "repository": {"full_name": "cnatom/tomcat"},
            "subject": {"type": "PullRequest", "title": "Add RSS plugin", "url": "https://api.github.com/repos/cnatom/tomcat/pulls/7"},
        },
        {
            "id": "102",
            "reason": "subscribed",  # noisy non-actionable reason -> filtered out
            "updated_at": "2026-12-05T10:00:00Z",
            "repository": {"full_name": "org/repo"},
            "subject": {"type": "Issue", "title": "Noise", "url": "https://api.github.com/repos/org/repo/issues/1"},
        },
    ]
    parsed = parse_notifications(raw)
    assert len(parsed) == 1
    assert parsed[0]["url"] == "https://github.com/cnatom/tomcat/pull/7"

    names = {p.name for p in discover_plugins()}
    assert {"rss_digest", "github_inbox", "github_trending"}.issubset(names)
    _ = dt.datetime.now()


def test_web_setup_presets_and_save_api(tmp_path: Path) -> None:
    from tomcat.config import load_config
    from tomcat.mail.actions import ActionTokenService

    store = Store(tmp_path / ".state" / "tomcat.sqlite3")
    tokens = ActionTokenService(store, base_url="http://127.0.0.1:0")
    server = serve_actions("127.0.0.1", 0, store, tokens, home=tmp_path)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/setup/presets", timeout=5) as resp:
            presets = json.loads(resp.read().decode("utf-8"))
            assert presets["configured"] is False
            assert "qq" in presets["mail_presets"]
            assert "deepseek" in presets["model_presets"]

        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/setup/save",
            data=json.dumps(
                {
                    "mail_preset": "qq",
                    "model_preset": "deepseek",
                    "email": "user@qq.com",
                    "mail_password": "auth-code-16",
                    "api_key": "sk-ds-test",
                    "user_name": "Alex",
                    "enable_imap": True,
                }
            ).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        cfg = load_config(home=tmp_path)
        assert cfg.mail.smtp_host == "smtp.qq.com"
        assert cfg.mail.smtp_port == 465
        assert cfg.model.base_url == "https://api.deepseek.com/v1"
        assert cfg.model.model == "deepseek-chat"
    finally:
        server.shutdown()
        server.server_close()


def test_onlywhen_namespace_and_silence_first_benchmark() -> None:
    import onlywhen
    from tomcat.bench import run_benchmark

    assert onlywhen.__version__ == "0.2.0"
    res = run_benchmark(dry_run=True)
    assert res["ok"] is True
    assert res["total"] == 10
    assert res["accuracy_pct"] == 100.0
    assert res["noise_rejection_pct"] == 100.0
    assert res["signal_recall_pct"] == 100.0


def test_plugin_cli_list_and_marketplace_registry(tmp_path: Path, capsys) -> None:
    from tomcat.cli import main as cli_main

    assert cli_main(["--home", str(tmp_path), "plugin", "list"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["ok"] is True
    names = {p["name"] for p in out["plugins"]}
    assert {"rss_digest", "github_inbox", "github_trending"}.issubset(names)

    registry_path = Path(__file__).resolve().parents[1] / "site" / "registry" / "plugins.json"
    reg = json.loads(registry_path.read_text(encoding="utf-8"))
    tiers = {p["tier"] for p in reg["plugins"]}
    assert tiers == {"official", "community"}
