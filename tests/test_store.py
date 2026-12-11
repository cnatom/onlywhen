"""Tests for SQLite Store: schema, idempotent events, reports, loops, decisions."""

from __future__ import annotations

from onlywhen.core.models import SENT_FOLLOWUP_SOURCE
from onlywhen.core.store import Store


def test_event_idempotency_and_singleton_report_batching(store: Store) -> None:
    assert store.enqueue("mail:1", "mail", {"items": [{"subject": "A"}]}) is True
    assert store.enqueue("mail:1", "mail", {"items": [{"subject": "A"}]}) is False
    assert store.enqueue("mail:2", "mail", {"items": [{"subject": "B"}]}) is True

    rep1, evs1 = store.next_report()
    assert rep1 is not None
    assert len(evs1) == 1
    assert evs1[0]["id"] == "mail:1"

    store.update_report(rep1["id"], done=1)
    rep2, evs2 = store.next_report()
    assert rep2 is not None
    assert len(evs2) == 1
    assert evs2[0]["id"] == "mail:2"


def test_loops_filter_sent_and_snoozed(store: Store) -> None:
    now = 1_700_000_000.0
    id_normal = store.upsert_loop({"owner": "me", "who": "张三", "what": "回邮件", "due": "2026-12-05"}, now=now)
    id_sent = store.upsert_loop(
        {"owner": "me", "who": "李四", "what": "已发承诺", "source": SENT_FOLLOWUP_SOURCE}, now=now
    )

    visible = [r["id"] for r in store.loops(now=now)]
    assert id_normal in visible
    assert id_sent not in visible

    assert store.snooze_loop(id_normal, 24, now=now) is True
    assert store.loops(include_snoozed=False, now=now + 60) == []
    assert [r["id"] for r in store.loops(include_snoozed=True, now=now + 60)] == [id_normal]

    assert store.close_loop(id_normal, "done", now=now + 120) is True
    assert store.loops(include_snoozed=True, now=now + 120) == []
