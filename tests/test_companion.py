"""Tests for focused-chat real-time companion tracking and debouncing."""

from __future__ import annotations

import threading
import time

from onlywhen.companion import CompanionEngine


def test_background_group_is_silent_until_user_speaks() -> None:
    eng = CompanionEngine(focus_ttl_sec=600, debounce_sec=0)
    # Random noisy group message when user hasn't spoken -> silent
    react, _ = eng.should_react({"chat": "工作大群", "sender": "张三", "text": "收到"}, now=100.0)
    assert react is False
    assert eng.get_status(now=100.0)["focus_chat"] == ""

    # User speaks in private chat "阿腾木" -> locks focus & reacts
    react, chat = eng.should_react(
        {"chat": "阿腾木", "sender": "我", "text": "明天出去吃饭吧", "is_self": True},
        now=101.0,
    )
    assert react is True
    assert chat == "阿腾木"
    assert eng.get_status(now=101.0)["focus_chat"] == "阿腾木"

    # Other group still stays silent
    react, _ = eng.should_react({"chat": "工作大群", "sender": "李四", "text": "+1"}, now=102.0)
    assert react is False

    # Reply in focused chat reacts
    react, chat = eng.should_react({"chat": "阿腾木", "sender": "阿腾木", "text": "好啊吃火锅"}, now=105.0)
    assert react is True
    assert chat == "阿腾木"


def test_explicit_active_chat_overrides_focus() -> None:
    eng = CompanionEngine(focus_ttl_sec=600, debounce_sec=0)
    react, _ = eng.should_react(
        {"chat": "摸鱼群", "sender": "A", "text": "哈哈", "active_chat": "Sonder"},
        now=200.0,
    )
    assert react is False

    react, chat = eng.should_react(
        {"chat": "Sonder", "sender": "Sonder", "text": "下班见", "active_chat": "Sonder"},
        now=201.0,
    )
    assert react is True
    assert chat == "Sonder"


def test_debounce_coalesces_burst_messages() -> None:
    eng = CompanionEngine(focus_ttl_sec=600, debounce_sec=0.12)
    done = threading.Event()
    batches: list[list[dict]] = []

    def _cb(chat: str, batch: list[dict], ctx: list[dict]) -> None:
        batches.append(batch)
        done.set()

    for i, txt in enumerate(("在吗", "明天有空吗", "一起吃饭")):
        ev = {"chat": "Sonder", "sender": "Sonder", "text": txt, "is_self": i == 0}
        eng.should_react(ev)
        eng.submit_debounced("Sonder", ev, _cb)
        time.sleep(0.02)

    assert done.wait(timeout=1.5)
    assert len(batches) == 1
    assert [m["text"] for m in batches[0]] == ["在吗", "明天有空吗", "一起吃饭"]
