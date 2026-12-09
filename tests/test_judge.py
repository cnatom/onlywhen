"""Tests for Judge: read-only tool loop, envelope normalization, action whitelist, must_speak."""

from __future__ import annotations

import datetime as dt
import json

from onlywhen.agent.judge import Judge, must_speak
from onlywhen.agent.runner import FakeRunner
from onlywhen.config import Config
from onlywhen.core.store import Store
from onlywhen.scheduling.reminders import ReminderService
from onlywhen.scheduling.timers import TimerService


def test_judge_tool_loop_and_action_execution(
    cfg: Config,
    store: Store,
    timers: TimerService,
    reminders: ReminderService,
    fixed_now: dt.datetime,
) -> None:
    runner = FakeRunner(
        [
            json.dumps({"tool": "timer_list", "args": {"status": "active"}}),
            json.dumps(
                {
                    "decision": "speak",
                    "reason": "新邮件需要跟进",
                    "message": {"subject": "张三催反馈", "html": "<p>张三在等结果。</p>"},
                    "actions": [
                        {"tool": "loop_add", "args": {"owner": "me", "who": "张三", "what": "回复进度", "due": "2026-12-05"}},
                        {"tool": "timer_create", "args": {"at": "2026-12-04 17:00", "repeat": "once", "intent": "检查张三反馈"}},
                        {"tool": "reminder_create", "args": {"at": "2026-12-04 18:00", "title": "带钥匙", "lead_min": 15}},
                        {"tool": "evil_shell", "args": {"cmd": "rm -rf /"}},
                    ],
                },
                ensure_ascii=False,
            ),
        ]
    )
    judge = Judge(cfg, store, runner, timers, reminders)
    events = [{"id": "mail:1", "kind": "mail", "data": {"items": [{"from": "张三", "subject": "进度", "body": "请回复"}]}}]
    out = judge.decide(events, now=fixed_now)

    assert out.startswith("主题：张三催反馈")
    assert len(runner.calls) == 2
    assert len(store.loops(now=fixed_now.timestamp())) == 1
    assert len(timers.list(status="active")) == 1
    assert len(store.recent_decisions(5)) == 1


def test_judge_silent_for_non_must_speak_event(
    cfg: Config, store: Store, timers: TimerService, fixed_now: dt.datetime
) -> None:
    runner = FakeRunner([json.dumps({"decision": "silent", "reason": "闲聊无需打扰", "message": None, "actions": []})])
    judge = Judge(cfg, store, runner, timers)
    events = [{"id": "wechat:1", "kind": "wechat", "data": {"messages": [{"sender": "同事", "content": "哈哈"}]}}]
    assert must_speak(events) is False
    assert judge.decide(events, now=fixed_now) == "[SILENT]"


def test_judge_forces_speak_when_must_speak_violated(
    cfg: Config, store: Store, timers: TimerService, fixed_now: dt.datetime
) -> None:
    runner = FakeRunner(
        [
            json.dumps({"decision": "silent", "reason": "想偷懒", "message": None, "actions": []}),
            "主题：兜底提醒\n\n<p>必须播报的邮件内容</p>",
        ]
    )
    judge = Judge(cfg, store, runner, timers)
    events = [{"id": "mail:9", "kind": "mail", "data": {"items": [{"from": "老板", "subject": "紧急", "body": "立刻处理"}]}}]
    assert must_speak(events) is True
    out = judge.decide(events, now=fixed_now)
    assert out != "[SILENT]"
    assert "兜底提醒" in out
    assert store.recent_decisions(1)[0]["decision"] == "forced_speak"


def test_judge_preview_has_no_side_effects(
    cfg: Config, store: Store, timers: TimerService, fixed_now: dt.datetime
) -> None:
    runner = FakeRunner(
        [
            json.dumps(
                {
                    "decision": "speak",
                    "reason": "预览测试",
                    "message": {"subject": "预览", "html": "<p>ok</p>"},
                    "actions": [{"tool": "loop_add", "args": {"who": "A", "what": "不应该写入"}}],
                }
            )
        ]
    )
    judge = Judge(cfg, store, runner, timers)
    res = judge.preview([{"id": "t:1", "kind": "timer", "data": {"intent": "test"}}], now=fixed_now)
    assert res["ok"] is True
    assert store.loops(now=fixed_now.timestamp()) == []
    assert store.recent_decisions(5) == []
