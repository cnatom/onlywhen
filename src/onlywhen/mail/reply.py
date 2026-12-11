"""Email reply sentinel: detects user replies to OnlyWhen messages and enqueues ``reply`` events."""

from __future__ import annotations

import email
import hashlib
import imaplib
import logging
import re
import time

from onlywhen.config import Config
from onlywhen.core.store import Store
from onlywhen.mail.watch import decode_mime_header, extract_body_and_attachments

QUOTE_SPLIT_RE = re.compile(
    r"(?m)^(?:On .+ wrote:|在 .+ 写道：|-{4,}\s*原始邮件|From:\s+.+|发件人:\s+.+)"
)


def strip_quoted(text: str) -> str:
    """Remove quoted reply history so the conversation engine only sees the user's new message."""
    body = (text or "").replace("\r\n", "\n")
    match = QUOTE_SPLIT_RE.search(body)
    if match:
        body = body[: match.start()]
    lines = [line for line in body.splitlines() if not line.lstrip().startswith(">")]
    return "\n".join(lines).strip()


class ReplyWatcher:
    def __init__(self, config: Config, store: Store, *, logger: logging.Logger | None = None) -> None:
        self.config = config
        self.store = store
        self.logger = logger
        self.heartbeat_path = config.paths.state_dir / "mail_reply.heartbeat"

    def touch_heartbeat(self) -> None:
        self.heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        self.heartbeat_path.write_text(str(time.time()), encoding="utf-8")

    def poll_once(self) -> int:
        mcfg = self.config.mail
        host = mcfg.reply_imap_host or mcfg.imap_host
        user = mcfg.reply_imap_user or mcfg.bot_from
        pwd = mcfg.reply_imap_password
        if not host or not user or not pwd:
            return 0
        conn = imaplib.IMAP4_SSL(host, mcfg.reply_imap_port, timeout=30)
        added = 0
        try:
            conn.login(user, pwd)
            conn.select("INBOX", readonly=True)
            self.touch_heartbeat()
            status, uids_raw = conn.uid("search", None, "ALL")
            if status != "OK" or not uids_raw or not uids_raw[0]:
                return 0
            all_uids = [int(u) for u in uids_raw[0].split() if u.isdigit()]
            if not all_uids:
                return 0
            last_uid = int(self.store.get("mail_reply_last_uid", 0) or 0)
            if last_uid == 0:
                self.store.put("mail_reply_last_uid", max(all_uids))
                return 0
            for uid in [u for u in all_uids if u > last_uid][:20]:
                st, fetched = conn.uid("fetch", str(uid), "(RFC822)")
                if st != "OK" or not fetched or not isinstance(fetched[0], tuple):
                    continue
                msg = email.message_from_bytes(fetched[0][1])
                in_reply_to = str(msg.get("In-Reply-To") or "").strip()
                subject = decode_mime_header(msg.get("Subject"))
                sender = decode_mime_header(msg.get("From"))
                msg_id = str(msg.get("Message-ID") or f"reply-uid:{uid}")
                body, _ = extract_body_and_attachments(msg)
                clean = strip_quoted(body)
                if clean and (in_reply_to or subject.lower().startswith("re:")):
                    ev_id = "reply:" + hashlib.sha256(msg_id.encode()).hexdigest()[:20]
                    if self.store.enqueue(
                        ev_id,
                        "reply",
                        {
                            "from": sender,
                            "subject": subject,
                            "message_id": msg_id,
                            "in_reply_to": in_reply_to,
                            "body": clean[:3000],
                        },
                    ):
                        self.store.add_interaction(
                            f"in:{ev_id}",
                            "email",
                            "in",
                            time.time(),
                            subject=subject,
                            summary=clean[:300],
                            thread_key=in_reply_to or msg_id,
                        )
                        added += 1
                self.store.put("mail_reply_last_uid", uid)
            self.touch_heartbeat()
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return added
