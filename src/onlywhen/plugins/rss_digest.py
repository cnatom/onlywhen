"""Zero-dependency RSS 2.0 & Atom feed collector plugin (routed through Judge)."""

from __future__ import annotations

import datetime as dt
import hashlib
import urllib.request
import xml.etree.ElementTree as ET
from typing import Any

from onlywhen.core.store import Store


def parse_feed(xml_text: str, *, limit: int = 10) -> list[dict[str, str]]:
    """Parse RSS 2.0 or Atom XML into normalized ``{id, title, link, summary}`` items."""
    root = ET.fromstring((xml_text or "").strip())
    items: list[dict[str, str]] = []

    # RSS 2.0: <rss><channel><item>
    channel = root.find("channel")
    if channel is not None:
        for node in channel.findall("item")[:limit]:
            title = (node.findtext("title") or "").strip()
            link = (node.findtext("link") or "").strip()
            guid = (node.findtext("guid") or link or title).strip()
            desc = (node.findtext("description") or "").strip()[:400]
            if title or link:
                items.append({"id": guid, "title": title, "link": link, "summary": desc})
        return items

    # Atom: <feed xmlns="http://www.w3.org/2005/Atom"><entry>
    ns = {"a": "http://www.w3.org/2005/Atom"}
    entries = root.findall("a:entry", ns) or root.findall("entry")
    for node in entries[:limit]:
        title = (node.findtext("a:title", "", ns) or node.findtext("title", "")).strip()
        entry_id = (node.findtext("a:id", "", ns) or node.findtext("id", "")).strip()
        summary = (node.findtext("a:summary", "", ns) or node.findtext("summary", "")).strip()[:400]
        link_el = node.find("a:link", ns)
        if link_el is None:
            link_el = node.find("link")
        link = (link_el.attrib.get("href", "") if link_el is not None else "").strip()
        if title or link:
            items.append({"id": entry_id or link or title, "title": title, "link": link, "summary": summary})
    return items


class RssDigestPlugin:
    name = "rss_digest"
    deterministic_kinds: frozenset[str] = frozenset()

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        return bool(plugin_cfg.get("enabled", False) and plugin_cfg.get("feeds"))

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        poll_min = max(15, int(plugin_cfg.get("poll_min") or 60))
        last_ts = float(store.get("rss_last_poll_ts", 0) or 0)
        if last_ts and (now.timestamp() - last_ts) < poll_min * 60:
            return 0
        seen: set[str] = set(store.get("rss_seen_ids") or [])
        fresh: list[dict[str, str]] = []
        for url in plugin_cfg.get("feeds") or []:
            try:
                req = urllib.request.Request(str(url), headers={"User-Agent": "OnlyWhen-RSS/0.3"})
                with urllib.request.urlopen(req, timeout=15) as resp:
                    xml_text = resp.read().decode("utf-8", errors="replace")
                for item in parse_feed(xml_text, limit=int(plugin_cfg.get("per_feed_limit") or 5)):
                    key = hashlib.sha256(item["id"].encode()).hexdigest()[:16]
                    if key not in seen:
                        seen.add(key)
                        fresh.append(item)
            except Exception:
                continue
        store.put("rss_last_poll_ts", now.timestamp())
        store.put("rss_seen_ids", sorted(seen)[-500:])
        if not fresh:
            return 0
        ev_id = f"rss:{int(now.timestamp())}"
        added = store.enqueue(ev_id, "rss_digest", {"items": fresh[:15]}, now=now.timestamp())
        return 1 if added else 0

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        return None  # Filtered by Silence-First Judgment Layer
