"""Deterministic email action buttons with single-use hashed tokens.

Parses ``<!--ACTIONS: [...] -->`` comments from model output, validates every
action against a strict whitelist, persists hashed tokens in ``Store``, and
renders email-safe inline buttons.
"""

from __future__ import annotations

import hashlib
import html
import json
import re
import secrets
import time
from typing import Any

from onlywhen.core.store import Store

DEFAULT_TTL = 1800
MAX_ACTIONS = 3
ALLOWED_ACTIONS = frozenset(
    {"open_source", "close_loop", "snooze_loop", "test", "undo_calendar", "feedback"}
)
LOOP_ID_RE = re.compile(r"^[A-Za-z0-9:_\-]{3,80}$")
SNOOZE_MAX_HOURS = 168

ACTION_BLOCK_RE = re.compile(r"<!--\s*ACTIONS:\s*(\[.*?\])\s*-->", re.S | re.I)
TAG_BLOCK_RE = re.compile(r"<actions>\s*(\[.*?\])\s*</actions>", re.S | re.I)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _clean_payload(action: str, payload: dict[str, Any]) -> dict[str, Any] | None:
    if action == "open_source":
        url = str(payload.get("url") or "").strip()
        if not url.startswith("https://") or len(url) > 500:
            return None
        return {"url": url}
    if action in ("close_loop", "snooze_loop"):
        loop = str(payload.get("loop") or payload.get("id") or "").strip()
        if not LOOP_ID_RE.match(loop):
            return None
        if action == "close_loop":
            return {"loop": loop}
        try:
            hours = int(payload.get("hours") or 24)
        except Exception:
            return None
        if not 1 <= hours <= SNOOZE_MAX_HOURS:
            return None
        return {"loop": loop, "hours": hours}
    if action == "undo_calendar":
        uid = str(payload.get("uid") or "").strip()
        if not uid or len(uid) > 200:
            return None
        return {"uid": uid}
    if action == "feedback":
        dec_id = str(payload.get("decision_id") or "").strip()
        vote = str(payload.get("vote") or "").strip().lower()
        if not LOOP_ID_RE.match(dec_id) or vote not in ("noisy", "helpful"):
            return None
        return {"decision_id": dec_id, "vote": vote}
    return dict(payload)


def parse_actions(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Strip the ACTIONS comment block and return ``(clean_body, validated_actions)``."""
    body = text or ""
    actions: list[dict[str, Any]] = []
    match = ACTION_BLOCK_RE.search(body) or TAG_BLOCK_RE.search(body)
    if match:
        raw = match.group(0)
        try:
            data = json.loads(match.group(1))
        except Exception:
            data = []
        if isinstance(data, list):
            for item in data[:MAX_ACTIONS]:
                if not isinstance(item, dict):
                    continue
                action = str(item.get("action") or "").strip()
                label = str(item.get("label") or "").strip()
                payload = item.get("payload")
                if action not in ALLOWED_ACTIONS or not label:
                    continue
                cleaned = _clean_payload(action, payload if isinstance(payload, dict) else {})
                if cleaned is None:
                    continue
                actions.append({"label": label[:24], "action": action, "payload": cleaned})
        body = body.replace(raw, "")
    dangling = re.search(r"<!--\s*ACTIONS\s*:.*$", body, re.S | re.I)
    if dangling:
        body = body[: dangling.start()]
    return body.strip(), actions


def _button_html(label: str, url: str, *, muted: bool = False) -> str:
    if muted:
        style = (
            "display:inline-block;padding:8px 14px;background:#f3f4f6;color:#4b5563;"
            "border:1px solid #e5e7eb;text-decoration:none;border-radius:8px;"
            "font-size:13px;font-weight:500;line-height:1.2;"
        )
    else:
        style = (
            "display:inline-block;padding:10px 18px;background:#0a66c2;color:#ffffff;"
            "text-decoration:none;border-radius:8px;font-size:15px;font-weight:600;line-height:1.2;"
        )
    return (
        '<table role="presentation" cellspacing="0" cellpadding="0" border="0" '
        'style="margin:0 0 8px;"><tr><td>'
        f'<a href="{html.escape(url, quote=True)}" style="{style}">{html.escape(label)}</a>'
        "</td></tr></table>"
    )


def inject_buttons(document_html: str, block: str) -> str:
    if not block:
        return document_html
    if re.search(r"</body>", document_html, re.I):
        return re.sub(r"</body>", block + "</body>", document_html, count=1, flags=re.I)
    return document_html + block


class ActionTokenService:
    """Issues, resolves, and consumes single-use action tokens backed by ``Store``."""

    def __init__(self, store: Store, base_url: str = "http://127.0.0.1:18790", ttl: int = DEFAULT_TTL) -> None:
        self.store = store
        self.base_url = base_url.rstrip("/")
        self.ttl = ttl

    def create(
        self,
        action: str,
        payload: dict[str, Any] | None = None,
        *,
        ttl: int | None = None,
        now: float | None = None,
    ) -> str:
        if action not in ALLOWED_ACTIONS:
            raise ValueError(f"action not allowed: {action}")
        token = secrets.token_urlsafe(32)
        ts = time.time() if now is None else now
        exp = ts + (self.ttl if ttl is None else ttl)
        with self.store.connect() as db:
            db.execute(
                "INSERT INTO mail_actions(token,action,payload,created,expires,used_at) VALUES (?,?,?,?,?,NULL)",
                (_token_hash(token), action, json.dumps(payload or {}, ensure_ascii=False), ts, exp),
            )
        return token

    def resolve(self, token: str) -> dict[str, Any] | None:
        with self.store.connect() as db:
            row = db.execute(
                "SELECT * FROM mail_actions WHERE token=?", (_token_hash(token),)
            ).fetchone()
        if not row:
            return None
        item = dict(row)
        item["payload"] = json.loads(item["payload"])
        return item

    def consume(self, token: str, *, now: float | None = None) -> tuple[bool, str, dict[str, Any] | None]:
        ts = time.time() if now is None else now
        hashed = _token_hash(token)
        with self.store.connect() as db:
            row = db.execute("SELECT * FROM mail_actions WHERE token=?", (hashed,)).fetchone()
            if not row:
                return False, "not_found", None
            if row["used_at"] is not None:
                return False, "already_used", None
            if float(row["expires"]) < ts:
                return False, "expired", None
            cur = db.execute(
                "UPDATE mail_actions SET used_at=? WHERE token=? AND used_at IS NULL",
                (ts, hashed),
            )
            if cur.rowcount == 0:
                return False, "already_used", None
        item = dict(row)
        item["payload"] = json.loads(item["payload"])
        return True, "ok", item

    def render_buttons(self, actions: list[dict[str, Any]], *, now: float | None = None) -> tuple[str, str]:
        if not actions:
            return "", ""
        rows: list[str] = []
        plain: list[str] = []
        for item in actions[:MAX_ACTIONS]:
            try:
                token = self.create(item["action"], item.get("payload") or {}, now=now)
            except (KeyError, ValueError):
                continue
            url = f"{self.base_url}/a/{token}"
            label = item.get("label") or "打开"
            rows.append(_button_html(label, url, muted=(item["action"] == "feedback")))
            plain.append(f"{label}: {url}")
        if not rows:
            return "", ""
        return '<div style="margin:18px 0 4px;">' + "".join(rows) + "</div>", "\n".join(plain)
