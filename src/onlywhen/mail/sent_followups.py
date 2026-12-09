"""Opt-in local-only tracking of explicit commitments in the Sent mailbox.

Entries created here are tagged with ``source=SENT_FOLLOWUP_SOURCE`` so generic
open-loop prompts never accidentally leak private sent-mail commitments unless
explicitly requested.
"""

from __future__ import annotations

import hashlib
import re
import time

from onlywhen.core.models import SENT_FOLLOWUP_SOURCE
from onlywhen.core.store import Store

COMMITMENT_PATTERNS = (
    re.compile(r"(?:我|这边)(?:明天|后天|本周|下周|今天|尽快|稍后|晚点)(?:发你|给你|提交|回复|处理|确认|安排)[^。！？\n]{0,60}"),
    re.compile(r"(?:请|麻烦)[^。！？\n]{1,30}(?:确认|回复|反馈|提供|发我)[^。！？\n]{0,40}"),
)
DATE_RE = re.compile(r"\b(20\d{2}-\d{2}-\d{2})\b")


def extract_commitments(text: str) -> list[dict[str, str]]:
    found: list[dict[str, str]] = []
    seen: set[str] = set()
    date_match = DATE_RE.search(text or "")
    due = date_match.group(1) if date_match else ""
    for pat in COMMITMENT_PATTERNS:
        for m in pat.finditer(text or ""):
            snippet = m.group(0).strip()
            digest = hashlib.sha256(snippet.encode()).hexdigest()[:12]
            if digest in seen:
                continue
            seen.add(digest)
            found.append({"what": snippet[:200], "due": due})
    return found


def ingest_sent_message(
    store: Store,
    *,
    subject: str,
    recipient: str,
    body: str,
    now: float | None = None,
) -> list[str]:
    ts = time.time() if now is None else now
    created_ids: list[str] = []
    for item in extract_commitments(body):
        loop_id = store.upsert_loop(
            {
                "owner": "me",
                "who": recipient[:80],
                "what": f"[{subject[:40]}] {item['what']}" if subject else item["what"],
                "due": item["due"] or None,
                "source": SENT_FOLLOWUP_SOURCE,
            },
            now=ts,
        )
        created_ids.append(loop_id)
    return created_ids
