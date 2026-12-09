"""IMAP single-connection UID incremental mail watcher + optional attachment archiver."""

from __future__ import annotations

import email
import email.header
import hashlib
import imaplib
import logging
import re
import shutil
import time
from pathlib import Path

from onlywhen.config import Config
from onlywhen.core.store import Store


def decode_mime_header(value: str | None) -> str:
    if not value:
        return ""
    parts = []
    for chunk, enc in email.header.decode_header(value):
        if isinstance(chunk, bytes):
            parts.append(chunk.decode(enc or "utf-8", errors="replace"))
        else:
            parts.append(str(chunk))
    return "".join(parts).strip()


def extract_body_and_attachments(msg: email.message.Message) -> tuple[str, list[str]]:
    text_parts: list[str] = []
    attachments: list[str] = []
    if msg.is_multipart():
        for part in msg.walk():
            disp = str(part.get("Content-Disposition") or "")
            filename = part.get_filename()
            if filename or "attachment" in disp.lower():
                if filename:
                    attachments.append(decode_mime_header(filename))
                continue
            ctype = part.get_content_type()
            if ctype == "text/plain":
                payload = part.get_payload(decode=True)
                if payload:
                    charset = part.get_content_charset() or "utf-8"
                    text_parts.append(payload.decode(charset, errors="replace"))
    else:
        payload = msg.get_payload(decode=True)
        if payload:
            charset = msg.get_content_charset() or "utf-8"
            text_parts.append(payload.decode(charset, errors="replace"))
    body = "\n".join(text_parts).strip()
    return body, attachments


class MailWatcher:
    """Watches an IMAP inbox using UID incremental polling and enqueues ``mail`` events."""

    def __init__(self, config: Config, store: Store, *, logger: logging.Logger | None = None) -> None:
        self.config = config
        self.store = store
        self.logger = logger
        self.heartbeat_path = config.paths.state_dir / "mail_watch.heartbeat"

    def touch_heartbeat(self) -> None:
        self.heartbeat_path.parent.mkdir(parents=True, exist_ok=True)
        self.heartbeat_path.write_text(str(time.time()), encoding="utf-8")

    def _connect(self) -> imaplib.IMAP4_SSL:
        mcfg = self.config.mail
        if not mcfg.imap_host or not mcfg.imap_user or not mcfg.imap_password:
            raise RuntimeError("IMAP watcher credentials not configured")
        conn = imaplib.IMAP4_SSL(mcfg.imap_host, mcfg.imap_port, timeout=30)
        conn.login(mcfg.imap_user, mcfg.imap_password)
        conn.select("INBOX", readonly=True)
        return conn

    def _archive_attachments(self, msg: email.message.Message, subject: str) -> None:
        attach_dir = self.config.mail.attach_dir
        if not attach_dir:
            return
        root = Path(attach_dir).expanduser()
        root.mkdir(parents=True, exist_ok=True)
        usage = shutil.disk_usage(root)
        if usage.free < self.config.mail.attach_min_free_gb * (1024**3):
            if self.logger:
                self.logger.warning("attach_skip_low_disk free_gb=%.2f", usage.free / (1024**3))
            return
        safe_subj = re.sub(r'[\\/:*?"<>|\r\n]+', "_", subject)[:40] or "mail"
        month_dir = root / time.strftime("%Y-%m") / f"{time.strftime('%Y%m%d-%H%M')}_{safe_subj}"
        for part in msg.walk():
            filename = part.get_filename()
            if not filename:
                continue
            name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", decode_mime_header(filename))
            data = part.get_payload(decode=True)
            if not data:
                continue
            month_dir.mkdir(parents=True, exist_ok=True)
            (month_dir / name).write_bytes(data)

    def poll_once(self) -> int:
        """Fetch new UIDs since watermark and enqueue one event per message."""
        conn = self._connect()
        added = 0
        try:
            self.touch_heartbeat()
            status, uids_raw = conn.uid("search", None, "ALL")
            if status != "OK" or not uids_raw or not uids_raw[0]:
                return 0
            all_uids = [int(u) for u in uids_raw[0].split() if u.isdigit()]
            if not all_uids:
                return 0
            last_uid = int(self.store.get("mail_watch_last_uid", 0) or 0)
            if last_uid == 0:
                # First run: set watermark to latest UID so we don't flood historical mail.
                self.store.put("mail_watch_last_uid", max(all_uids))
                return 0
            new_uids = [u for u in all_uids if u > last_uid][:25]
            for uid in new_uids:
                st, fetched = conn.uid("fetch", str(uid), "(RFC822)")
                if st != "OK" or not fetched or not isinstance(fetched[0], tuple):
                    continue
                msg = email.message_from_bytes(fetched[0][1])
                subject = decode_mime_header(msg.get("Subject"))
                sender = decode_mime_header(msg.get("From"))
                to_hdr = decode_mime_header(msg.get("To"))
                date_hdr = str(msg.get("Date") or "")
                msg_id = str(msg.get("Message-ID") or f"uid:{uid}")
                body, attachments = extract_body_and_attachments(msg)
                if attachments:
                    self._archive_attachments(msg, subject)
                dedupe_seed = msg_id if self.config.mail.dedupe_message_id else f"{uid}:{msg_id}"
                event_id = "mail:" + hashlib.sha256(dedupe_seed.encode()).hexdigest()[:20]
                item = {
                    "uid": uid,
                    "message_id": msg_id,
                    "from": sender,
                    "to": to_hdr,
                    "subject": subject,
                    "date": date_hdr,
                    "attachments": attachments,
                    "body": body[:4000] if self.config.mail.save_body else "",
                }
                if self.store.enqueue(event_id, "mail", {"account": self.config.mail.account, "items": [item]}):
                    self.store.add_interaction(
                        f"in:{event_id}",
                        "email",
                        "in",
                        time.time(),
                        subject=subject,
                        summary=f"{sender}: {body[:300]}",
                        thread_key=msg_id,
                    )
                    added += 1
                self.store.put("mail_watch_last_uid", uid)
            self.touch_heartbeat()
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return added

    def run_forever(self, interval_sec: int = 30) -> None:
        while True:
            try:
                self.poll_once()
            except Exception as exc:
                if self.logger:
                    self.logger.error("mail_watch_error: %s", exc)
            time.sleep(max(5, interval_sec))
