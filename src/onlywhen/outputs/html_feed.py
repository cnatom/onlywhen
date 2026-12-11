"""Zero-config HTML Feed output surface (writes ``feed.json`` + standalone ``feed.html``)."""

from __future__ import annotations

import datetime as dt
import html
import json
from pathlib import Path
from typing import Any

from onlywhen.outputs.base import OutputMessage


def render_feed_html(items: list[dict[str, Any]], *, title: str = "OnlyWhen · Feed") -> str:
    """Render a clean, standalone, zero-dependency HTML feed page."""
    cards: list[str] = []
    for item in items:
        urgency = str(item.get("urgency") or "normal")
        badge = '<span class="badge urgent">URGENT</span>' if urgency == "urgent" else ""
        subj = html.escape(str(item.get("subject") or "Signal"))
        ts_iso = html.escape(str(item.get("ts_iso") or ""))
        body_html = str(item.get("html_body") or "")
        text_fallback = html.escape(str(item.get("text_body") or ""))
        cards.append(
            f'<article class="card">'
            f'<header class="card-head"><div>{badge}<strong>{subj}</strong></div>'
            f'<time>{ts_iso}</time></header>'
            f'<div class="card-body">{body_html if body_html else f"<pre>{text_fallback}</pre>"}</div>'
            f"</article>"
        )
    content = "\n".join(cards) if cards else '<p class="empty">Silence holds. No signals have crossed the threshold yet.</p>'
    return (
        "<!DOCTYPE html><html lang='en'><head><meta charset='utf-8'>"
        "<meta name='viewport' content='width=device-width,initial-scale=1'>"
        f"<title>{html.escape(title)}</title>"
        "<style>"
        "body{margin:0;background:#f7f7f5;color:#111;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI','PingFang SC',sans-serif;line-height:1.6;}"
        ".wrap{max-width:780px;margin:0 auto;padding:40px 20px 80px;}"
        "h1{font-size:24px;font-weight:600;margin:0 0 6px;letter-spacing:-.02em;}"
        ".sub{color:#666;font-size:13px;margin-bottom:28px;}"
        ".card{background:#fff;border:1px solid #e5e5e0;border-radius:12px;margin-bottom:18px;overflow:hidden;}"
        ".card-head{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:12px 16px;border-bottom:1px solid #efefea;background:#fafaf8;font-size:14px;}"
        ".card-head time{color:#777;font-size:12px;white-space:nowrap;}"
        ".card-body{padding:16px;overflow-x:auto;}"
        ".badge.urgent{display:inline-block;background:#b91c1c;color:#fff;font-size:11px;padding:2px 6px;border-radius:4px;margin-right:8px;letter-spacing:.04em;}"
        ".empty{color:#777;text-align:center;padding:64px 0;font-size:14px;}"
        "</style></head><body><div class='wrap'>"
        f"<h1>{html.escape(title)}</h1>"
        "<div class='sub'>OnlyWhen HTML Output Surface · Generated locally</div>"
        f"{content}"
        "</div></body></html>"
    )


class HtmlFeedOutput:
    """Built-in, zero-config HTML output surface enabled by default."""

    name = "html"
    label = "HTML Feed"
    default_enabled = True

    def __init__(
        self,
        state_dir: Path,
        *,
        tz: dt.timezone = dt.timezone(dt.timedelta(hours=8)),
        min_urgency: str = "all",
        max_items: int = 200,
    ) -> None:
        self.state_dir = state_dir
        self.tz = tz
        self.min_urgency = min_urgency
        self.max_items = max(10, int(max_items))
        self.json_path = state_dir / "feed.json"
        self.html_path = state_dir / "feed.html"

    def is_configured(self) -> bool:
        return True

    def load_items(self) -> list[dict[str, Any]]:
        if not self.json_path.is_file():
            return []
        try:
            data = json.loads(self.json_path.read_text(encoding="utf-8", errors="replace"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def send(self, msg: OutputMessage) -> str:
        self.state_dir.mkdir(parents=True, exist_ok=True)
        items = self.load_items()
        ts = msg.timestamp or dt.datetime.now(self.tz).timestamp()
        ts_iso = dt.datetime.fromtimestamp(ts, self.tz).isoformat(timespec="minutes")
        entry = {
            "report_id": msg.report_id,
            "subject": msg.subject,
            "urgency": msg.urgency,
            "timestamp": ts,
            "ts_iso": ts_iso,
            "text_body": msg.text_body,
            "html_body": msg.html_body,
        }
        # Dedupe by report_id if re-sent
        items = [x for x in items if x.get("report_id") != msg.report_id]
        items.insert(0, entry)
        items = items[: self.max_items]
        self.json_path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")
        self.html_path.write_text(render_feed_html(items), encoding="utf-8")
        return f"html:{msg.report_id}"
