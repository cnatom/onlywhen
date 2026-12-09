"""GitHub Trending daily collector & deterministic HTML card renderer."""

from __future__ import annotations

import datetime as dt
import html
import re
import urllib.request
from typing import Any

from onlywhen.core.store import Store

TRENDING_URL = "https://github.com/trending?since=daily"
ARTICLE_RE = re.compile(r"<article\b[^>]*class=\"[^\"]*Box-row[^\"]*\"[^>]*>(.*?)</article>", re.S | re.I)
REPO_RE = re.compile(r"<h2[^>]*>.*?<a[^>]*href=\"/([^\"]+)\"", re.S | re.I)
DESC_RE = re.compile(r"<p[^>]*class=\"[^\"]*col-9[^\"]*\"[^>]*>(.*?)</p>", re.S | re.I)
LANG_RE = re.compile(r"itemprop=\"programmingLanguage\"[^>]*>(.*?)</span>", re.S | re.I)
STARS_TODAY_RE = re.compile(r"([\d,]+)\s+stars\s+today", re.I)


def _strip_tags(raw: str) -> str:
    return html.unescape(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", raw or ""))).strip()


def parse_github_trending(page_html: str, top_n: int = 10) -> list[dict[str, Any]]:
    items: list[dict[str, Any]] = []
    for block in ARTICLE_RE.findall(page_html or ""):
        repo_m = REPO_RE.search(block)
        if not repo_m:
            continue
        repo = repo_m.group(1).strip()
        desc_m = DESC_RE.search(block)
        lang_m = LANG_RE.search(block)
        today_m = STARS_TODAY_RE.search(block)
        items.append(
            {
                "repo": repo,
                "url": f"https://github.com/{repo}",
                "description": _strip_tags(desc_m.group(1)) if desc_m else "",
                "language": _strip_tags(lang_m.group(1)) if lang_m else "",
                "stars_today": int(today_m.group(1).replace(",", "")) if today_m else 0,
            }
        )
        if len(items) >= top_n:
            break
    return items


class GitHubTrendingPlugin:
    name = "github_trending"
    deterministic_kinds = frozenset({"github_trending"})
    singleton_kinds = frozenset({"github_trending"})

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        return bool(plugin_cfg.get("enabled", False))

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        target_hhmm = str(plugin_cfg.get("time") or "09:00")
        today = now.strftime("%Y-%m-%d")
        if now.strftime("%H:%M") < target_hhmm:
            return 0
        if store.get("github_trending_last_day") == today:
            return 0
        top_n = max(1, min(int(plugin_cfg.get("top_n") or 10), 25))
        req = urllib.request.Request(TRENDING_URL, headers={"User-Agent": "OnlyWhen/0.3"})
        with urllib.request.urlopen(req, timeout=20) as resp:
            page = resp.read().decode("utf-8", errors="replace")
        items = parse_github_trending(page, top_n=top_n)
        if not items:
            return 0
        event_id = f"github_trending:{today}"
        added = store.enqueue(event_id, "github_trending", {"date": today, "items": items}, now=now.timestamp())
        store.put("github_trending_last_day", today)
        return 1 if added else 0

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        ev = next((e for e in events if e["kind"] == "github_trending"), None)
        if not ev:
            return None
        data = ev["data"]
        date = data.get("date", "")
        items = data.get("items") or []
        rows = []
        for idx, item in enumerate(items, 1):
            repo = html.escape(item.get("repo", ""))
            url = html.escape(item.get("url", ""), quote=True)
            desc = html.escape((item.get("description") or "")[:140])
            lang = html.escape(item.get("language") or "")
            stars = int(item.get("stars_today") or 0)
            meta = " · ".join(p for p in (lang, f"+{stars} today" if stars else "") if p)
            rows.append(
                f'<li style="margin:0 0 10px;font-size:14px;line-height:1.6;color:#1f2937;">'
                f'<strong>{idx}. <a href="{url}" style="color:#0a66c2;text-decoration:none;">{repo}</a></strong>'
                + (f' <span style="font-size:12px;color:#6b7280;">({meta})</span>' if meta else "")
                + (f'<div style="color:#374151;margin-top:2px;">{desc}</div>' if desc else "")
                + "</li>"
            )
        card = (
            '<div style="max-width:640px;width:100%;margin:0 auto;background:#ffffff;'
            'border:1px solid #e5e7eb;border-radius:14px;padding:24px;'
            "font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;\">"
            f'<div style="font-size:12px;color:#6b7280;margin-bottom:6px;">GitHub Trending · {html.escape(date)}</div>'
            f'<h2 style="margin:0 0 12px;font-size:19px;font-weight:600;color:#111827;">今日 GitHub 热榜 Top {len(items)}</h2>'
            '<hr style="border:0;border-top:1px solid #eceef2;margin:12px 0 16px;">'
            f'<ol style="margin:0;padding-left:18px;list-style:none;">{"".join(rows)}</ol>'
            "</div>"
        )
        return f"GitHub 热榜 {date}", card
