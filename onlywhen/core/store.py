"""SQLite persistence layer — single source of truth for Tom Cat state.

Tables:
  - events        : idempotent incoming event queue
  - reports       : batched or singleton outbound deliveries + per-channel receipts
  - meta          : JSON key-value store for watermarks, snapshots, cooldowns
  - interactions  : unified log of inbound/outbound messages across channels
  - open_loops    : tracked commitments / waiting-on items (with snooze support)
  - decisions     : full audit trail of judgment-layer decisions
  - timers        : agent-managed SQLite timers (no OS scheduled tasks created)
  - timer_runs    : idempotent execution ledger per (timer_id, scheduled_at)
  - mail_actions  : HMAC-signed one-click email button tokens
"""

from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from onlywhen.core.models import SENT_FOLLOWUP_SOURCE, SINGLETON_EVENT_KINDS

SCHEMA_VERSION = 2

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS events (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    payload TEXT NOT NULL,
    created REAL NOT NULL,
    report_id TEXT
);
CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    body TEXT,
    subject TEXT,
    email_receipt TEXT,
    receipts TEXT NOT NULL DEFAULT '{}',
    done INTEGER NOT NULL DEFAULT 0,
    attempts INTEGER NOT NULL DEFAULT 0,
    retry_at REAL NOT NULL DEFAULT 0,
    created REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS interactions (
    id TEXT PRIMARY KEY,
    channel TEXT NOT NULL,
    direction TEXT NOT NULL,
    ts REAL NOT NULL,
    subject TEXT,
    summary TEXT,
    thread_key TEXT,
    meta TEXT
);
CREATE INDEX IF NOT EXISTS interactions_ts ON interactions(ts);
CREATE TABLE IF NOT EXISTS open_loops (
    id TEXT PRIMARY KEY,
    owner TEXT NOT NULL,
    who TEXT,
    what TEXT NOT NULL,
    due TEXT,
    source TEXT,
    status TEXT NOT NULL DEFAULT 'open',
    created REAL NOT NULL,
    updated REAL NOT NULL,
    closed_at REAL,
    snooze_until REAL
);
CREATE TABLE IF NOT EXISTS decisions (
    id TEXT PRIMARY KEY,
    ts REAL NOT NULL,
    trigger_kind TEXT,
    event_ids TEXT,
    report_id TEXT,
    decision TEXT,
    reason TEXT,
    actions TEXT,
    message_subject TEXT,
    model TEXT,
    elapsed_ms INTEGER,
    error TEXT
);
CREATE INDEX IF NOT EXISTS decisions_ts ON decisions(ts);
CREATE TABLE IF NOT EXISTS timers (
    id TEXT PRIMARY KEY,
    created REAL NOT NULL,
    updated REAL NOT NULL,
    next_at REAL NOT NULL,
    repeat_rule TEXT NOT NULL DEFAULT 'once',
    action TEXT NOT NULL DEFAULT 'agent_turn',
    payload TEXT NOT NULL,
    reason TEXT,
    created_by TEXT,
    status TEXT NOT NULL DEFAULT 'active',
    last_fired REAL NOT NULL DEFAULT 0,
    fires INTEGER NOT NULL DEFAULT 0,
    max_fires INTEGER,
    grace_sec INTEGER NOT NULL DEFAULT 7200
);
CREATE INDEX IF NOT EXISTS timers_due ON timers(status, next_at);
CREATE TABLE IF NOT EXISTS timer_runs (
    timer_id TEXT NOT NULL,
    scheduled_at REAL NOT NULL,
    fired_at REAL,
    status TEXT,
    event_id TEXT,
    error TEXT,
    PRIMARY KEY(timer_id, scheduled_at)
);
CREATE TABLE IF NOT EXISTS mail_actions (
    token TEXT PRIMARY KEY,
    action TEXT NOT NULL,
    payload TEXT NOT NULL,
    created REAL NOT NULL,
    expires REAL NOT NULL,
    used_at REAL
);
CREATE INDEX IF NOT EXISTS mail_actions_exp ON mail_actions(expires);
CREATE TABLE IF NOT EXISTS pet_messages (
    id TEXT PRIMARY KEY,
    role TEXT NOT NULL,
    text TEXT NOT NULL,
    title TEXT,
    ts REAL NOT NULL,
    quote TEXT
);
CREATE INDEX IF NOT EXISTS pet_messages_ts ON pet_messages(ts);
"""

_REPORT_FIELDS = frozenset(
    {
        "body",
        "subject",
        "email_receipt",
        "receipts",
        "done",
        "attempts",
        "retry_at",
    }
)


def _loads_receipts(raw: Any) -> dict[str, str]:
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {}
    return {str(k): str(v) for k, v in parsed.items()} if isinstance(parsed, dict) else {}


class Store:
    """Deep persistence module with automatic schema initialization and migration."""

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _init_schema(self) -> None:
        with self.connect() as db:
            db.executescript(SCHEMA_SQL)
            # Forward-compatible column migrations for existing DBs
            rep_cols = {r["name"] for r in db.execute("PRAGMA table_info(reports)")}
            self._migrate_report_receipts(db, rep_cols)
            if "subject" not in rep_cols:
                db.execute("ALTER TABLE reports ADD COLUMN subject TEXT")
            if "created" not in rep_cols:
                db.execute("ALTER TABLE reports ADD COLUMN created REAL NOT NULL DEFAULT 0")
            loop_cols = {r["name"] for r in db.execute("PRAGMA table_info(open_loops)")}
            if "snooze_until" not in loop_cols:
                db.execute("ALTER TABLE open_loops ADD COLUMN snooze_until REAL")
            dec_cols = {r["name"] for r in db.execute("PRAGMA table_info(decisions)")}
            if "trigger_kind" not in dec_cols and "trigger" in dec_cols:
                db.execute('ALTER TABLE decisions RENAME COLUMN "trigger" TO trigger_kind')
            if "feedback" not in dec_cols:
                db.execute("ALTER TABLE decisions ADD COLUMN feedback TEXT")
            cur_ver = int(db.execute("PRAGMA user_version").fetchone()[0])
            if cur_ver < SCHEMA_VERSION:
                db.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")

    @staticmethod
    def _migrate_report_receipts(db: sqlite3.Connection, rep_cols: set[str]) -> None:
        """v1 -> v2: fold per-channel receipt columns into the generic ``receipts`` JSON map."""
        if "receipts" not in rep_cols:
            db.execute("ALTER TABLE reports ADD COLUMN receipts TEXT NOT NULL DEFAULT '{}'")
        legacy = [c for c in ("telegram_receipt", "weixin_receipt") if c in rep_cols]
        if not legacy:
            return
        rows = db.execute(f"SELECT id, {', '.join(legacy)} FROM reports").fetchall()
        for row in rows:
            receipts = {col.removesuffix("_receipt"): row[col] for col in legacy if row[col]}
            if receipts:
                db.execute(
                    "UPDATE reports SET receipts=? WHERE id=?",
                    (json.dumps(receipts, ensure_ascii=False), row["id"]),
                )
        for col in legacy:
            db.execute(f"ALTER TABLE reports DROP COLUMN {col}")

    def schema_version(self) -> int:
        with self.connect() as db:
            return int(db.execute("PRAGMA user_version").fetchone()[0])

    @contextmanager
    def connect(self) -> Iterator[sqlite3.Connection]:
        db = sqlite3.connect(self.path, timeout=15)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    # -- Meta KV --

    def get(self, key: str, default: Any = None) -> Any:
        with self.connect() as db:
            row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
        return json.loads(row[0]) if row else default

    def put(self, key: str, value: Any) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO meta VALUES (?,?)",
                (key, json.dumps(value, ensure_ascii=False)),
            )

    def update_meta(self, key: str, fn: Callable[[Any], Any], *, default: Any = None) -> Any:
        """Atomically read-modify-write a JSON meta key inside a BEGIN IMMEDIATE transaction."""
        db = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        try:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
            current = json.loads(row[0]) if row else default
            updated = fn(current)
            db.execute(
                "INSERT OR REPLACE INTO meta VALUES (?,?)",
                (key, json.dumps(updated, ensure_ascii=False)),
            )
            db.execute("COMMIT")
            return updated
        except Exception:
            db.execute("ROLLBACK")
            raise
        finally:
            db.close()

    def delete_meta(self, *keys: str) -> None:
        if not keys:
            return
        placeholders = ",".join("?" for _ in keys)
        with self.connect() as db:
            db.execute(f"DELETE FROM meta WHERE key IN ({placeholders})", keys)

    # -- Events & Reports --

    def enqueue(self, key: str, kind: str, payload: dict[str, Any], *, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        with self.connect() as db:
            cur = db.execute(
                "INSERT OR IGNORE INTO events VALUES (?,?,?,?,NULL)",
                (key, kind, json.dumps(payload, ensure_ascii=False), ts),
            )
            return cur.rowcount > 0

    def pending_replies(self, limit: int = 20) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM events WHERE report_id IS NULL AND kind='reply' ORDER BY created LIMIT ?",
                (limit,),
            ).fetchall()
        return [{"id": r["id"], "kind": r["kind"], "data": json.loads(r["payload"])} for r in rows]

    def mark_event_handled(self, event_id: str, marker: str = "handled") -> None:
        with self.connect() as db:
            db.execute("UPDATE events SET report_id=? WHERE id=?", (marker, event_id))

    def next_report(
        self,
        *,
        now: float | None = None,
        singleton_kinds: frozenset[str] = SINGLETON_EVENT_KINDS,
    ) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
        ts = time.time() if now is None else now
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            report = db.execute(
                "SELECT * FROM reports WHERE done=0 AND retry_at<=? ORDER BY rowid LIMIT 1",
                (ts,),
            ).fetchone()
            if not report:
                events = db.execute(
                    "SELECT * FROM events WHERE report_id IS NULL AND kind!='reply' "
                    "ORDER BY created LIMIT 50"
                ).fetchall()
                if not events:
                    return None, []
                if events[0]["kind"] in singleton_kinds:
                    events = events[:1]
                key = hashlib.sha256("\n".join(e["id"] for e in events).encode()).hexdigest()[:24]
                if db.execute("SELECT 1 FROM reports WHERE id=?", (key,)).fetchone():
                    key = key[:18] + hashlib.sha256(f"{ts:.6f}".encode()).hexdigest()[:6]
                db.execute("INSERT INTO reports(id, created) VALUES (?,?)", (key, ts))
                db.executemany(
                    "UPDATE events SET report_id=? WHERE id=?",
                    [(key, e["id"]) for e in events],
                )
                report = db.execute("SELECT * FROM reports WHERE id=?", (key,)).fetchone()
            ev_rows = db.execute(
                "SELECT * FROM events WHERE report_id=? ORDER BY created",
                (report["id"],),
            ).fetchall()
        report_dict = dict(report)
        report_dict["receipts"] = _loads_receipts(report_dict.get("receipts"))
        return (
            report_dict,
            [{"id": e["id"], "kind": e["kind"], "data": json.loads(e["payload"])} for e in ev_rows],
        )

    def add_report_receipt(self, key: str, output_name: str, receipt: str) -> None:
        """Record one output's delivery receipt on a report (atomic read-modify-write)."""
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT receipts FROM reports WHERE id=?", (key,)).fetchone()
            if row is None:
                return
            receipts = _loads_receipts(row["receipts"])
            receipts[output_name] = receipt
            db.execute(
                "UPDATE reports SET receipts=? WHERE id=?",
                (json.dumps(receipts, ensure_ascii=False), key),
            )

    def update_report(self, key: str, **values: Any) -> None:
        if not values or not values.keys() <= _REPORT_FIELDS:
            raise ValueError(f"invalid report fields: {set(values) - _REPORT_FIELDS}")
        if isinstance(values.get("receipts"), dict):
            values["receipts"] = json.dumps(values["receipts"], ensure_ascii=False)
        cols = ",".join(f"{k}=?" for k in values)
        with self.connect() as db:
            db.execute(f"UPDATE reports SET {cols} WHERE id=?", (*values.values(), key))

    # -- Interactions --

    def add_interaction(
        self,
        key: str,
        channel: str,
        direction: str,
        ts: float,
        subject: str = "",
        summary: str = "",
        thread_key: str = "",
        meta: dict[str, Any] | None = None,
    ) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO interactions VALUES (?,?,?,?,?,?,?,?)",
                (
                    key,
                    channel,
                    direction,
                    ts,
                    subject or "",
                    summary or "",
                    thread_key or "",
                    json.dumps(meta, ensure_ascii=False) if meta else None,
                ),
            )

    def interactions_since(self, since: float, limit: int = 60) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM interactions WHERE ts>=? ORDER BY ts DESC LIMIT ?",
                (since, limit),
            ).fetchall()
        return [dict(r) for r in reversed(rows)]

    def search_interactions(
        self, query: str, *, since: float, limit: int = 15
    ) -> list[dict[str, Any]]:
        pat = f"%{query}%"
        with self.connect() as db:
            rows = db.execute(
                "SELECT ts, channel, direction, subject, summary FROM interactions "
                "WHERE ts>=? AND (subject LIKE ? OR summary LIKE ?) "
                "ORDER BY ts DESC LIMIT ?",
                (since, pat, pat, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    def recent_outbound(self, *, since: float, limit: int = 15) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT ts, channel, subject, summary FROM interactions "
                "WHERE direction='out' AND ts>=? ORDER BY ts DESC LIMIT ?",
                (since, limit),
            ).fetchall()
        return [dict(r) for r in rows]

    # -- Open Loops --

    def loops(
        self,
        status: str = "open",
        *,
        include_sent: bool = False,
        include_snoozed: bool = False,
        now: float | None = None,
    ) -> list[dict[str, Any]]:
        ts = time.time() if now is None else now
        today = time.strftime("%Y-%m-%d", time.localtime(ts))
        with self.connect() as db:
            rows = db.execute(
                "SELECT * FROM open_loops WHERE status=? "
                "AND (? OR COALESCE(source,'')!=?) "
                "AND (? OR COALESCE(snooze_until,0)<=?) "
                "ORDER BY CASE WHEN due IS NULL OR due='' THEN 2 "
                "WHEN due < ? THEN 1 ELSE 0 END, due, created",
                (status, include_sent, SENT_FOLLOWUP_SOURCE, include_snoozed, ts, today),
            ).fetchall()
        return [dict(r) for r in rows]

    def upsert_loop(self, item: dict[str, Any], *, now: float | None = None) -> str:
        ts = time.time() if now is None else now
        seed = "|".join(str(item.get(k, "")) for k in ("owner", "who", "what"))
        key = item.get("id") or ("loop:" + hashlib.sha256(seed.encode()).hexdigest()[:16])
        with self.connect() as db:
            row = db.execute("SELECT id FROM open_loops WHERE id=?", (key,)).fetchone()
            if row:
                db.execute(
                    "UPDATE open_loops SET who=COALESCE(?,who), what=COALESCE(?,what), "
                    "due=COALESCE(?,due), updated=? WHERE id=?",
                    (item.get("who"), item.get("what"), item.get("due"), ts, key),
                )
            else:
                db.execute(
                    "INSERT INTO open_loops(id,owner,who,what,due,source,status,created,updated) "
                    "VALUES (?,?,?,?,?,?,?,?,?)",
                    (
                        key,
                        item.get("owner") or "me",
                        item.get("who"),
                        item.get("what"),
                        item.get("due"),
                        item.get("source"),
                        "open",
                        ts,
                        ts,
                    ),
                )
        return key

    def close_loop(self, key: str, why: str = "", *, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        with self.connect() as db:
            cur = db.execute(
                "UPDATE open_loops SET status='closed', closed_at=?, updated=? WHERE id=?",
                (ts, ts, key),
            )
            return cur.rowcount > 0

    def reopen_loop(self, key: str, *, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        with self.connect() as db:
            cur = db.execute(
                "UPDATE open_loops SET status='open', closed_at=NULL, snooze_until=NULL, updated=? WHERE id=?",
                (ts, key),
            )
            return cur.rowcount > 0

    def delete_loop(self, key: str) -> bool:
        with self.connect() as db:
            cur = db.execute("DELETE FROM open_loops WHERE id=?", (key,))
            return cur.rowcount > 0

    def list_open_loops(self, limit: int = 50, *, include_snoozed: bool = True) -> list[dict[str, Any]]:
        return self.loops(include_snoozed=include_snoozed)[:limit]

    def list_closed_loops(self, limit: int = 50) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT id, owner, who, what, due, source, status, created, updated, closed_at "
                "FROM open_loops WHERE status='closed' ORDER BY COALESCE(closed_at, updated) DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def snooze_loop(self, key: str, hours: int, *, now: float | None = None) -> bool:
        ts = time.time() if now is None else now
        until = ts + max(1, min(168, int(hours))) * 3600
        with self.connect() as db:
            cur = db.execute(
                "UPDATE open_loops SET snooze_until=?, updated=? WHERE id=?",
                (until, ts, key),
            )
            return cur.rowcount > 0

    # -- Decisions --

    def record_decision(
        self,
        *,
        decision_id: str,
        ts: float,
        trigger_kind: str,
        event_ids: list[str],
        report_id: str,
        decision: str,
        reason: str,
        actions: list[dict[str, Any]],
        message_subject: str,
        model: str,
        elapsed_ms: int,
        error: str = "",
    ) -> None:
        with self.connect() as db:
            db.execute(
                "INSERT OR REPLACE INTO decisions("
                "id,ts,trigger_kind,event_ids,report_id,decision,reason,actions,"
                "message_subject,model,elapsed_ms,error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    decision_id,
                    ts,
                    trigger_kind,
                    json.dumps(event_ids, ensure_ascii=False),
                    report_id,
                    decision,
                    reason[:500],
                    json.dumps(actions, ensure_ascii=False),
                    message_subject[:120],
                    model,
                    elapsed_ms,
                    error[:500],
                ),
            )

    def recent_decisions(self, limit: int = 5) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT id, ts, trigger_kind, decision, reason, actions, message_subject, "
                "elapsed_ms, error, feedback "
                "FROM decisions ORDER BY ts DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    def set_decision_feedback(self, decision_id: str, vote: str) -> bool:
        if vote not in ("noisy", "helpful"):
            raise ValueError(f"invalid feedback vote: {vote}")
        with self.connect() as db:
            cur = db.execute(
                "UPDATE decisions SET feedback=? WHERE id=?",
                (vote, decision_id),
            )
            return cur.rowcount > 0

    def recent_feedback(self, limit: int = 15) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT id, ts, trigger_kind, decision, reason, message_subject, feedback "
                "FROM decisions WHERE feedback IS NOT NULL AND feedback!='' "
                "ORDER BY ts DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [dict(r) for r in rows]

    # -- Dream counters --

    def dream_counts(self, since: float, now: float) -> tuple[int, int, int, int]:
        with self.connect() as db:
            interactions = db.execute(
                "SELECT COUNT(*) FROM interactions WHERE ts>?", (since,)
            ).fetchone()[0]
            reports = db.execute(
                "SELECT COUNT(*) FROM reports WHERE created>? AND done=1", (since,)
            ).fetchone()[0]
            pending_events = db.execute(
                "SELECT COUNT(*) FROM events WHERE report_id IS NULL AND kind!='reply'"
            ).fetchone()[0]
            pending_reports = db.execute(
                "SELECT COUNT(*) FROM reports WHERE done=0 AND retry_at<=?", (now,)
            ).fetchone()[0]
        return int(interactions), int(reports), int(pending_events), int(pending_reports)

    # -- Pet chat history (bidirectional bubble + main window chat) --

    def add_pet_message(
        self,
        role: str,
        text: str,
        *,
        title: str = "",
        quote: dict[str, Any] | None = None,
        images: list[str] | None = None,
        ts: float | None = None,
        msg_id: str | None = None,
    ) -> dict[str, Any]:
        now_ts = time.time() if ts is None else float(ts)
        mid = (msg_id or "").strip() or f"pm_{int(now_ts * 1000)}_{hashlib.sha1(f'{role}:{text}:{now_ts}'.encode()).hexdigest()[:6]}"
        q_clean: dict[str, Any] | None = dict(quote) if isinstance(quote, dict) and quote else None
        img_list = [str(u) for u in (images or []) if str(u).strip()]
        if img_list:
            q_clean = dict(q_clean or {})
            q_clean["_images"] = img_list
        q_json = json.dumps(q_clean, ensure_ascii=False) if q_clean else None
        with self.connect() as db:
            db.execute(
                "INSERT OR IGNORE INTO pet_messages(id, role, text, title, ts, quote) VALUES(?,?,?,?,?,?)",
                (mid, role, text, title or "", now_ts, q_json),
            )
        ret_quote = {k: v for k, v in (q_clean or {}).items() if k != "_images"} or None
        return {
            "id": mid,
            "role": role,
            "text": text,
            "title": title or "",
            "ts": now_ts,
            "quote": ret_quote,
            "images": img_list,
        }

    def list_pet_messages(self, limit: int = 100) -> list[dict[str, Any]]:
        with self.connect() as db:
            rows = db.execute(
                "SELECT id, role, text, title, ts, quote FROM pet_messages ORDER BY ts DESC LIMIT ?",
                (limit,),
            ).fetchall()
        out: list[dict[str, Any]] = []
        for r in reversed(rows):
            q_raw = r["quote"]
            q_obj = None
            imgs: list[str] = []
            if q_raw:
                try:
                    parsed = json.loads(q_raw)
                    if isinstance(parsed, dict):
                        raw_imgs = parsed.pop("_images", None)
                        if isinstance(raw_imgs, list):
                            imgs = [str(x) for x in raw_imgs if str(x).strip()]
                        q_obj = parsed or None
                except Exception:
                    q_obj = None
            out.append(
                {
                    "id": r["id"],
                    "role": r["role"],
                    "text": r["text"],
                    "title": r["title"] or "",
                    "ts": float(r["ts"]),
                    "quote": q_obj,
                    "images": imgs,
                }
            )
        return out
