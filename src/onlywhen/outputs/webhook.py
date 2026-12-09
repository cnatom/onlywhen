"""Generic HTTP Webhook output adapter (Bark, ntfy, Feishu, Slack, Discord, Shortcuts, etc.)."""

from __future__ import annotations

import json
import urllib.request

from onlywhen.outputs.base import OutputMessage


class WebhookOutput:
    """Delivers JSON payloads to any HTTP/HTTPS webhook endpoint."""

    name = "webhook"
    label = "Webhook"
    default_enabled = False

    def __init__(
        self,
        url: str = "",
        *,
        headers: dict[str, str] | None = None,
        min_urgency: str = "normal",
        timeout: int = 15,
    ) -> None:
        self.url = (url or "").strip()
        self.headers = dict(headers or {})
        self.min_urgency = min_urgency
        self.timeout = timeout

    def is_configured(self) -> bool:
        return self.url.startswith("http://") or self.url.startswith("https://")

    def send(self, msg: OutputMessage) -> str:
        if not self.is_configured():
            raise RuntimeError("Webhook URL is not configured")
        payload = {
            "report_id": msg.report_id,
            "subject": msg.subject,
            "text": msg.text_body,
            "markdown": msg.body_markdown,
            "urgency": msg.urgency,
            "timestamp": msg.timestamp,
        }
        req_headers = {"Content-Type": "application/json", **self.headers}
        req = urllib.request.Request(
            self.url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers=req_headers,
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=self.timeout) as resp:
            return f"webhook:{resp.status}"
