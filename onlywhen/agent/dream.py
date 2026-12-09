"""Dream: idle-gap memory consolidation between conversation cycles.

Design invariants:
  * Runs only in an idle gap (no pending events/reports, >= min_hours elapsed,
    and enough new interactions or completed reports).
  * Protected by a stale-aware PID lock so two consolidations never overlap.
  * Backs up ``memories/SECRETARY.md`` before every rewrite.
  * Strictly read-only on ``open_loops``: Dream only consolidates memory and
    never closes or creates loops.
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

from onlywhen.agent.prompts import DREAM_PROMPT
from onlywhen.agent.runner import ModelRunner
from onlywhen.config import Config
from onlywhen.core.lock import StalePidLock
from onlywhen.core.store import Store

LOCK_STALE_SEC = 1800


def _loads_json(text: str) -> dict[str, Any]:
    raw = (text or "").strip()
    if raw.startswith("```"):
        raw = re.sub(r"^```[a-zA-Z]*\s*", "", raw).rstrip("`").strip()
    start, end = raw.find("{"), raw.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no json object in dream output")
    parsed = json.loads(raw[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("dream output must be a json object")
    return parsed


class DreamCycle:
    def __init__(
        self,
        config: Config,
        store: Store,
        runner: ModelRunner,
        *,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.runner = runner
        self.logger = logger
        self.lock = StalePidLock(config.paths.state_dir / "dream.lock", stale_sec=LOCK_STALE_SEC)

    @property
    def memory_path(self) -> Path:
        return self.config.secretary_memory_path

    def _read_memory(self) -> str:
        try:
            return self.memory_path.read_text(encoding="utf-8")
        except OSError:
            return ""

    def _backup_memory(self, old_text: str, now: dt.datetime) -> Path | None:
        if not old_text:
            return None
        backup_dir = self.config.paths.state_dir / "secretary-backups"
        backup_dir.mkdir(parents=True, exist_ok=True)
        dest = backup_dir / f"SECRETARY-{now.strftime('%Y%m%d-%H%M%S')}.md"
        dest.write_text(old_text, encoding="utf-8")
        return dest

    def should_run(self, *, now: dt.datetime | None = None) -> tuple[bool, str, dict[str, Any]]:
        dcfg = self.config.dream
        ref = now or dt.datetime.now(self.config.tz)
        ts = ref.timestamp()
        if not dcfg.enabled:
            return False, "disabled", {}
        if self.lock.is_held(now=ts):
            return False, "locked", {}
        last_ts = float(self.store.get("dream_last_ts", 0) or 0)
        elapsed_h = (ts - last_ts) / 3600.0 if last_ts else 999.0
        interactions, reports, pending_events, pending_reports = self.store.dream_counts(last_ts, ts)
        stats = {
            "elapsed_hours": round(elapsed_h, 2),
            "interactions": interactions,
            "reports": reports,
            "pending_events": pending_events,
            "pending_reports": pending_reports,
        }
        if pending_events > 0 or pending_reports > 0:
            return False, "busy", stats
        if elapsed_h < dcfg.min_hours:
            return False, "cooldown", stats
        if interactions < dcfg.min_interactions and reports < dcfg.min_reports:
            return False, "insufficient_material", stats
        return True, "ready", stats

    def status(self, *, now: dt.datetime | None = None) -> dict[str, Any]:
        ok, reason, stats = self.should_run(now=now)
        return {
            "ready": ok,
            "reason": reason,
            "locked": self.lock.is_held(),
            "last_ts": self.store.get("dream_last_ts", 0),
            "last_notes": self.store.get("dream_last_notes", ""),
            "memory_exists": self.memory_path.is_file(),
            "stats": stats,
        }

    def run(self, *, now: dt.datetime | None = None, force: bool = False) -> dict[str, Any]:
        ref = now or dt.datetime.now(self.config.tz)
        ts = ref.timestamp()
        if not force:
            ok, reason, stats = self.should_run(now=ref)
            if not ok:
                return {"ok": False, "skipped": True, "reason": reason, "stats": stats}
        if not self.lock.try_acquire(now=ts):
            return {"ok": False, "skipped": True, "reason": "locked"}
        try:
            last_ts = float(self.store.get("dream_last_ts", 0) or 0)
            since = max(last_ts, ts - 7 * 86400) if last_ts else ts - 3 * 86400
            recent = self.store.interactions_since(since, limit=120)
            loops = self.store.loops(include_snoozed=True, now=ts)
            old_memory = self._read_memory()
            payload = {
                "today": ref.strftime("%Y-%m-%d"),
                "current_memory": old_memory[: self.config.dream.max_memory_chars],
                "existing_loops": [
                    {"id": r["id"], "owner": r["owner"], "who": r["who"], "what": r["what"], "due": r["due"]}
                    for r in loops[:40]
                ],
                "recent_feedback": [
                    {
                        "trigger": r["trigger_kind"],
                        "subject": r.get("message_subject") or "",
                        "reason": (r.get("reason") or "")[:120],
                        "vote": r.get("feedback"),
                    }
                    for r in self.store.recent_feedback(15)
                ],
                "interactions": [
                    {
                        "ts": dt.datetime.fromtimestamp(r["ts"], self.config.tz).isoformat(timespec="minutes"),
                        "channel": r["channel"],
                        "direction": r["direction"],
                        "subject": (r.get("subject") or "")[:120],
                        "summary": (r.get("summary") or "")[:300],
                    }
                    for r in recent
                ],
            }
            raw = self.runner.run(
                DREAM_PROMPT,
                json.dumps(payload, ensure_ascii=False)[:28000],
                budget=self.config.dream.model_budget,
            )
            parsed = _loads_json(raw)
            new_memory = str(parsed.get("memory_md") or "").strip()
            notes = str(parsed.get("notes") or "").strip()[:300]
            updated = False
            if new_memory:
                lines = new_memory.splitlines()[: self.config.dream.max_memory_lines]
                trimmed = "\n".join(lines)[: self.config.dream.max_memory_chars].strip() + "\n"
                self._backup_memory(old_memory, ref)
                self.memory_path.parent.mkdir(parents=True, exist_ok=True)
                self.memory_path.write_text(trimmed, encoding="utf-8")
                updated = True
            self.store.put("dream_last_ts", ts)
            self.store.put("dream_last_notes", notes)
            if self.logger:
                self.logger.info(
                    "dream_done interactions=%d updated=%s chars=%d notes=%s",
                    len(recent), updated, len(new_memory), notes[:120],
                )
            return {
                "ok": True,
                "updated": updated,
                "interactions": len(recent),
                "chars": len(new_memory),
                "notes": notes,
            }
        finally:
            self.lock.release()

    def maybe_spawn(self, *, now: dt.datetime | None = None) -> bool:
        ok, _reason, _stats = self.should_run(now=now)
        if not ok:
            return False
        kwargs: dict[str, Any] = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000 | 0x00000008  # CREATE_NO_WINDOW | DETACHED_PROCESS
        else:
            kwargs["start_new_session"] = True
        py = sys.executable
        if os.name == "nt":
            cand = Path(py).with_name("pythonw.exe")
            if cand.exists():
                py = str(cand)
        subprocess.Popen(
            [py, "-m", "onlywhen.cli", "dream", "run"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            stdin=subprocess.DEVNULL,
            **kwargs,
        )
        return True
