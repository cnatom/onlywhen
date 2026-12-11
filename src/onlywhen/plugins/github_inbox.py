"""Zero-dependency GitHub Notifications collector plugin (mentions, reviews, assignments)."""

from __future__ import annotations

import datetime as dt
import json
import os
import urllib.request
from typing import Any

from onlywhen.core.store import Store

ACTIONABLE_REASONS = frozenset({"review_requested", "mention", "assign", "author", "ci_activity"})


def parse_notifications(raw_items: list[dict[str, Any]]) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    for item in raw_items:
        reason = str(item.get("reason") or "")
        if reason not in ACTIONABLE_REASONS:
            continue
        subj = item.get("subject") or {}
        repo = (item.get("repository") or {}).get("full_name") or ""
        api_url = str(subj.get("url") or "")
        html_url = api_url.replace("https://api.github.com/repos/", "https://github.com/").replace("/pulls/", "/pull/")
        out.append(
            {
                "id": str(item.get("id") or ""),
                "repo": str(repo),
                "reason": reason,
                "type": str(subj.get("type") or ""),
                "title": str(subj.get("title") or ""),
                "url": html_url,
                "updated_at": str(item.get("updated_at") or ""),
            }
        )
    return out


class GitHubInboxPlugin:
    name = "github_inbox"
    deterministic_kinds: frozenset[str] = frozenset()

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        token_env = str(plugin_cfg.get("token_env") or "GITHUB_TOKEN")
        return bool(plugin_cfg.get("enabled", False) and os.environ.get(token_env))

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        token_env = str(plugin_cfg.get("token_env") or "GITHUB_TOKEN")
        token = os.environ.get(token_env, "")
        if not token:
            return 0
        poll_min = max(5, int(plugin_cfg.get("poll_min") or 15))
        last_ts = float(store.get("gh_inbox_last_ts", 0) or 0)
        if last_ts and (now.timestamp() - last_ts) < poll_min * 60:
            return 0
        req = urllib.request.Request(
            "https://api.github.com/notifications?participating=true",
            headers={
                "Authorization": f"Bearer {token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "OnlyWhen/0.1",
            },
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        store.put("gh_inbox_last_ts", now.timestamp())
        seen: set[str] = set(store.get("gh_inbox_seen") or [])
        fresh = [
            it for it in parse_notifications(raw if isinstance(raw, list) else [])
            if f"{it['id']}:{it['updated_at']}" not in seen
        ]
        for it in fresh:
            seen.add(f"{it['id']}:{it['updated_at']}")
        store.put("gh_inbox_seen", sorted(seen)[-500:])
        if not fresh:
            return 0
        ev_id = f"gh_inbox:{int(now.timestamp())}"
        added = store.enqueue(ev_id, "github_inbox", {"items": fresh[:15]}, now=now.timestamp())
        return 1 if added else 0

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        return None
