"""Tests for one-click email action buttons, single-use tokens, and HTTP callback execution."""

from __future__ import annotations

import threading
import urllib.error
import urllib.request

from tomcat.core.store import Store
from tomcat.mail.action_server import execute_action, serve_actions
from tomcat.mail.actions import ActionTokenService, inject_buttons, parse_actions


def test_parse_actions_validates_and_drops_bad_entries() -> None:
    raw = (
        "<p>请处理</p>\n"
        '<!--ACTIONS: ['
        '{"label":"已完成","action":"close_loop","payload":{"loop":"loop:abc123"}},'
        '{"label":"恶意","action":"exec_cmd","payload":{}},'
        '{"label":"非法链接","action":"open_source","payload":{"url":"http://insecure"}}'
        "] -->"
    )
    clean, actions = parse_actions(raw)
    assert "<!--ACTIONS" not in clean
    assert len(actions) == 1
    assert actions[0]["action"] == "close_loop"


def test_token_single_use_and_http_callback(store: Store) -> None:
    loop_id = store.upsert_loop({"owner": "me", "who": "张三", "what": "交报告"})
    tokens = ActionTokenService(store, base_url="http://127.0.0.1:0")
    token = tokens.create("close_loop", {"loop": loop_id})

    # Inject buttons smoke check
    block, plain = tokens.render_buttons([{"label": "已完成", "action": "close_loop", "payload": {"loop": loop_id}}])
    doc = inject_buttons("<html><body><p>hi</p></body></html>", block)
    assert "/a/" in doc and "/a/" in plain

    # Spin up local ephemeral server
    server = serve_actions("127.0.0.1", 0, store, tokens)
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as resp:
            assert resp.status == 200

        # First click succeeds and closes loop
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/a/{token}", timeout=5) as resp:
            assert resp.status == 200
            assert "已关闭闭环" in resp.read().decode("utf-8")
        assert store.loops() == []

        # Second click returns 410 Gone
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/a/{token}", timeout=5)
            raise AssertionError("expected 410 on replay")
        except urllib.error.HTTPError as exc:
            assert exc.code == 410
    finally:
        server.shutdown()
        server.server_close()


def test_execute_action_snooze(store: Store) -> None:
    loop_id = store.upsert_loop({"owner": "me", "who": "李四", "what": "确认报价"})
    ok, msg, redir = execute_action(store, "snooze_loop", {"loop": loop_id, "hours": 12})
    assert ok is True
    assert "12 小时" in msg
    assert redir is None
