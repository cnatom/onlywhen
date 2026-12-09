"""Tests for DreamCycle: readiness thresholds, backup, lock, read-only on open_loops."""

from __future__ import annotations

import datetime as dt
import json

from onlywhen.agent.dream import DreamCycle
from onlywhen.agent.runner import FakeRunner
from onlywhen.config import Config
from onlywhen.core.store import Store


def test_dream_thresholds_and_memory_backup_without_touching_loops(
    cfg: Config, store: Store, fixed_now: dt.datetime
) -> None:
    # Seed existing memory & an open loop (Dream must NOT close or alter it)
    cfg.secretary_memory_path.parent.mkdir(parents=True, exist_ok=True)
    cfg.secretary_memory_path.write_text("- 旧记忆（2026-12-01）\n", encoding="utf-8")
    loop_id = store.upsert_loop({"owner": "me", "who": "王五", "what": "项目跟进"}, now=fixed_now.timestamp())

    runner = FakeRunner(
        [
            json.dumps(
                {
                    "memory_md": "- 张三负责割接（2026-12-04）\n- 偏好简短事实化提醒（2026-12-04）",
                    "notes": "整理了两条事实",
                },
                ensure_ascii=False,
            )
        ]
    )
    dream = DreamCycle(cfg, store, runner)

    # Not enough material yet
    ok, reason, _ = dream.should_run(now=fixed_now)
    assert ok is False
    assert reason == "insufficient_material"

    # Add 12 interactions
    for i in range(12):
        store.add_interaction(f"int:{i}", "email", "in", fixed_now.timestamp() - 60 + i, subject=f"s{i}", summary=f"msg{i}")

    ok, reason, _ = dream.should_run(now=fixed_now)
    assert ok is True
    assert reason == "ready"

    result = dream.run(now=fixed_now)
    assert result["ok"] is True
    assert result["updated"] is True
    assert "张三负责割接" in cfg.secretary_memory_path.read_text(encoding="utf-8")

    # Backup created
    backups = list((cfg.paths.state_dir / "secretary-backups").glob("SECRETARY-*.md"))
    assert len(backups) == 1
    assert "旧记忆" in backups[0].read_text(encoding="utf-8")

    # Open loop untouched
    open_ids = [r["id"] for r in store.loops(now=fixed_now.timestamp())]
    assert open_ids == [loop_id]

    # Cooldown prevents immediate re-run
    ok2, reason2, _ = dream.should_run(now=fixed_now + dt.timedelta(minutes=30))
    assert ok2 is False
    assert reason2 == "cooldown"
