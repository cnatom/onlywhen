"""Tests for built-in personal plugins (GitHub Trending, Wangda, Cert, WeChat)."""

from __future__ import annotations

import datetime as dt
import importlib.util
import json
import sqlite3
from pathlib import Path
from typing import Any

from onlywhen.core.store import Store
from onlywhen.plugins.github_trending import GitHubTrendingPlugin, parse_github_trending
from onlywhen.plugins.wechat import WeChatPlugin

_REPO_ROOT = Path(__file__).resolve().parent.parent


def _load_example_plugin(name: str) -> Any:
    path = _REPO_ROOT / "examples" / "plugins" / name / "plugin.py"
    spec = importlib.util.spec_from_file_location(f"example_plugin_{name}", path)
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.Plugin()

TZ = dt.timezone(dt.timedelta(hours=8))


def test_github_trending_parse_and_render() -> None:
    sample = """
    <article class="Box-row">
      <h2><a href="/openai/example">openai / example</a></h2>
      <p class="col-9">Fast agent toolkit</p>
      <span itemprop="programmingLanguage">Python</span>
      <span>1,234 stars today</span>
    </article>
    """
    items = parse_github_trending(sample, top_n=5)
    assert len(items) == 1
    assert items[0]["repo"] == "openai/example"
    assert items[0]["stars_today"] == 1234

    plugin = GitHubTrendingPlugin()
    rendered = plugin.render([{"id": "gh:1", "kind": "github_trending", "data": {"date": "2026-12-04", "items": items}}])
    assert rendered is not None
    subj, body = rendered
    assert "2026-12-04" in subj
    assert "openai/example" in body


def test_wangda_plugin_collect_and_render(store: Store, tmp_path: Path) -> None:
    state_dir = tmp_path / "wangda"
    state_dir.mkdir()
    (state_dir / "status.json").write_text(
        json.dumps({"status": "stalled", "course": "网络安全", "remaining_hours": 3.5, "message": "需要重新登录"}),
        encoding="utf-8",
    )
    plugin = _load_example_plugin("wangda")
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=TZ)
    assert plugin.collect(store, now, {"enabled": True, "state_dir": str(state_dir)}) == 1
    _rep, evs = store.next_report(now=now.timestamp())
    rendered = plugin.render(evs)
    assert rendered is not None
    assert "网络安全" in rendered[1]


def test_cert_plugin_collects_active_exams(store: Store) -> None:
    plugin = _load_example_plugin("cert")
    now = dt.datetime(2026, 12, 4, 20, 0, tzinfo=TZ)
    cfg = {
        "enabled": True,
        "time": "19:30",
        "exams": [{"name": "软考高项", "date": "2026-12-10", "exam_time": "09:00", "focus": "刷真题"}],
    }
    assert plugin.collect(store, now, cfg) == 1
    assert plugin.collect(store, now, cfg) == 0  # idempotent same day


def test_wechat_plugin_filters_signal_words(store: Store, tmp_path: Path) -> None:
    db_file = tmp_path / "wechat.sqlite3"
    con = sqlite3.connect(db_file)
    con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, ts REAL, chat TEXT, sender TEXT, content TEXT)")
    now = dt.datetime(2026, 12, 4, 15, 0, tzinfo=TZ)
    con.execute("INSERT INTO messages VALUES (1, ?, '工作群', '张三', '哈哈哈')", (now.timestamp() - 60,))
    con.execute("INSERT INTO messages VALUES (2, ?, '工作群', '李四', '明天上午十点开会评审')", (now.timestamp() - 30,))
    con.commit()
    con.close()

    plugin = WeChatPlugin()
    assert plugin.collect(store, now, {"enabled": True, "db_path": str(db_file)}) == 1
    _rep, evs = store.next_report(now=now.timestamp())
    assert len(evs[0]["data"]["messages"]) == 1
    assert "评审" in evs[0]["data"]["messages"][0]["content"]


def test_store_v1_to_v2_receipts_migration(tmp_path: Path) -> None:
    """Legacy telegram_receipt / weixin_receipt columns migrate cleanly into generic receipts JSON."""
    db_path = tmp_path / "legacy.sqlite3"
    con = sqlite3.connect(db_path)
    con.execute(
        """
        CREATE TABLE reports (
            id TEXT PRIMARY KEY,
            created REAL NOT NULL,
            body TEXT,
            subject TEXT,
            email_receipt TEXT,
            telegram_receipt TEXT,
            weixin_receipt TEXT,
            done INTEGER NOT NULL DEFAULT 0,
            attempts INTEGER NOT NULL DEFAULT 0,
            retry_at REAL NOT NULL DEFAULT 0,
            last_error TEXT
        )
        """
    )
    con.execute(
        "INSERT INTO reports(id, created, body, subject, telegram_receipt, weixin_receipt) VALUES (?,?,?,?,?,?)",
        ("rep-1", 1000.0, "hi", "sub", "tg:42", "wx:99"),
    )
    con.execute("PRAGMA user_version = 1")
    con.commit()
    con.close()

    migrated = Store(db_path)
    assert migrated.schema_version() == 2
    with migrated.connect() as db:
        cols = {r["name"] for r in db.execute("PRAGMA table_info(reports)")}
        assert "receipts" in cols
        assert "telegram_receipt" not in cols
        assert "weixin_receipt" not in cols
        row = db.execute("SELECT receipts FROM reports WHERE id='rep-1'").fetchone()
        assert json.loads(row["receipts"]) == {"telegram": "tg:42", "weixin": "wx:99"}
