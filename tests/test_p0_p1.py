"""Tests for P0 (doctor --verify, welcome mail, service installer) and P1 (feedback loop, /ui dashboard)."""

from __future__ import annotations

import datetime as dt
import json
import threading
import urllib.error
import urllib.request
from pathlib import Path

from onlywhen.agent.dream import DreamCycle
from onlywhen.agent.runner import FakeRunner
from onlywhen.config import Config
from onlywhen.core.store import Store
from onlywhen.doctor import run_doctor, send_welcome_email
from onlywhen.mail.actions import ActionTokenService
from onlywhen.mail.transport import MemoryMailTransport
from onlywhen.runtime.orchestrator import Orchestrator
from onlywhen.scheduling.calendar_caldav import MemoryCalendarProvider
from onlywhen.scheduling.timers import TimerService
from onlywhen.server.app import execute_action, serve_actions
from onlywhen.service import install_services, render_service_files

TZ = dt.timezone(dt.timedelta(hours=8))


def test_doctor_verify_and_welcome_email(
    cfg: Config, store: Store, calendar: MemoryCalendarProvider, mail: MemoryMailTransport
) -> None:
    runner = FakeRunner(["OK"])
    rep = run_doctor(cfg, store, runner=runner, calendar=calendar, verify=True)
    assert rep["verify"]["calendar"]["ok"] is True

    tokens = ActionTokenService(store, base_url="http://127.0.0.1:8788")
    res = send_welcome_email(cfg, mail, tokens)
    assert res["ok"] is True
    assert len(mail.sent) == 1
    assert "点我验证按钮" in mail.sent[0]["html"]
    assert "/a/" in mail.sent[0]["html"]


def test_service_installer_dry_run_all_platforms(tmp_path: Path) -> None:
    for os_kind, expected_file in (
        ("windows", "install_tasks.ps1"),
        ("macos", "com.onlywhen.run.plist"),
        ("linux", "onlywhen-run.timer"),
    ):
        files = render_service_files(tmp_path, python_exe="/usr/bin/python3", target_os=os_kind)
        assert expected_file in files
        dry = install_services(tmp_path, dry_run=True, target_os=os_kind, python_exe="/usr/bin/python3")
        assert dry["ok"] is True
        assert dry["dry_run"] is True


def test_feedback_button_injected_on_non_must_speak_and_fed_to_dream(tmp_path: Path) -> None:
    now = dt.datetime(2026, 12, 4, 11, 0, tzinfo=TZ)
    cfg = Config.for_testing(tmp_path)
    mail = MemoryMailTransport()
    runner = FakeRunner(
        [
            json.dumps(
                {
                    "decision": "speak",
                    "reason": "微信群里提到周五聚餐",
                    "message": {"subject": "周五聚餐通知", "html": "<p>群里约了周五聚餐。</p>"},
                    "actions": [],
                },
                ensure_ascii=False,
            )
        ]
    )
    orch = Orchestrator(cfg, runner=runner, mail=mail, notifiers=(), plugins=())
    orch.store.enqueue("wechat:100", "wechat", {"messages": [{"sender": "A", "content": "周五约饭"}]}, now=now.timestamp())

    res = orch.run_once(now=now, spawn_dream=False)
    assert res["delivered"] == 1
    assert "这次不用提醒" in mail.sent[0]["html"]

    # Record noisy feedback via execute_action
    dec_id = orch.store.recent_decisions(1)[0]["id"]
    ok, msg, _ = execute_action(orch.store, "feedback", {"decision_id": dec_id, "vote": "noisy"})
    assert ok is True
    assert "少打扰" in msg

    # Verify Dream receives recent_feedback in its prompt payload
    dream_runner = FakeRunner([json.dumps({"memory_md": "- 群里聚餐类消息不需要主动提醒（2026-12-04）", "notes": "吸收降噪反馈"}, ensure_ascii=False)])
    dream = DreamCycle(cfg, orch.store, dream_runner)
    d_res = dream.run(now=now, force=True)
    assert d_res["ok"] is True
    assert "noisy" in dream_runner.calls[0]["user"]
    assert "周五聚餐通知" in dream_runner.calls[0]["user"]


def test_dashboard_local_only_and_crud_apis(cfg: Config, store: Store, timers: TimerService) -> None:
    tokens = ActionTokenService(store, base_url="http://127.0.0.1:0")
    server = serve_actions(
        "127.0.0.1",
        0,
        store,
        tokens,
        timers=timers,
        memory_path=cfg.secretary_memory_path,
        state_dir=cfg.paths.state_dir,
        tz=cfg.tz,
    )
    port = server.server_address[1]
    t = threading.Thread(target=server.serve_forever, daemon=True)
    t.start()
    try:
        # 1. Direct localhost GET /api/overview succeeds (Web UI removed; pure Headless API)
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=5) as resp:
            assert resp.status == 200
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        # 2. Reverse-proxied request with X-Forwarded-For is blocked with 403
        proxied = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/overview", headers={"X-Forwarded-For": "203.0.113.10"}
        )
        try:
            urllib.request.urlopen(proxied, timeout=5)
            raise AssertionError("expected 403 for proxied /api/overview request")
        except urllib.error.HTTPError as exc:
            assert exc.code == 403

        # 3. Create loop & save memory via JSON API
        req_loop = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/loops",
            data=json.dumps({"who": "张三", "what": "确认方案"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_loop, timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        req_mem = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/memory",
            data=json.dumps({"content": "- 偏好简短表达\n"}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req_mem, timeout=5) as resp:
            assert json.loads(resp.read().decode("utf-8"))["ok"] is True

        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/overview", timeout=5) as resp:
            overview = json.loads(resp.read().decode("utf-8"))
            assert len(overview["loops"]) == 1
            assert "偏好简短表达" in overview["memory"]
    finally:
        server.shutdown()
        server.server_close()
