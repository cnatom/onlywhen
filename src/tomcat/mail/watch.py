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
from typing import Any

from tomcat.config import Config
from tomcat.core.store import Store
from tomcat.mail.accounts import resolve_active_inboxes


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
        return self._connect_account(
            {
                "imap_host": mcfg.imap_host,
                "imap_port": mcfg.imap_port,
                "email": mcfg.imap_user,
                "password": mcfg.imap_password,
            }
        )

    def _connect_account(self, account: dict[str, Any]) -> imaplib.IMAP4_SSL:
        host = str(account.get("imap_host") or "").strip()
        user = str(account.get("email") or "").strip()
        password = str(account.get("password") or "")
        port = int(account.get("imap_port") or 993)
        if not host or not user or not password:
            raise RuntimeError("IMAP watcher credentials not configured")
        conn = imaplib.IMAP4_SSL(host, port, timeout=30)
        conn.login(user, password)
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

    def _watermark_key(self, account: dict[str, Any]) -> str:
        if account.get("is_primary"):
            return "mail_watch_last_uid"
        return f"mail_watch_last_uid:{account['id']}"

    def _poll_account(self, account: dict[str, Any]) -> int:
        conn = self._connect_account(account)
        added = 0
        wm_key = self._watermark_key(account)
        acct_label = str(account.get("email") or self.config.mail.account)
        try:
            self.touch_heartbeat()
            status, uids_raw = conn.uid("search", None, "ALL")
            if status != "OK" or not uids_raw or not uids_raw[0]:
                return 0
            all_uids = [int(u) for u in uids_raw[0].split() if u.isdigit()]
            if not all_uids:
                return 0
            last_uid = int(self.store.get(wm_key, 0) or 0)
            if last_uid == 0:
                # First run: set watermark to latest UID so we don't flood historical mail.
                self.store.put(wm_key, max(all_uids))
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
                msg_id = str(msg.get("Message-ID") or f"{acct_label}:uid:{uid}")
                body, attachments = extract_body_and_attachments(msg)
                if attachments:
                    self._archive_attachments(msg, subject)
                dedupe_seed = (
                    msg_id if self.config.mail.dedupe_message_id else f"{acct_label}:{uid}:{msg_id}"
                )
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
                if self.store.enqueue(event_id, "mail", {"account": acct_label, "items": [item]}):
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
                self.store.put(wm_key, uid)
            self.touch_heartbeat()
        finally:
            try:
                conn.logout()
            except Exception:
                pass
        return added

    def poll_once(self) -> int:
        """Fetch new UIDs across all enabled IMAP accounts and enqueue one event per message."""
        accounts = resolve_active_inboxes(self.config.mail, self.store)
        if not accounts:
            has_explicit = bool(
                self.store.get("email_inboxes") or self.store.get("email_deleted_primaries")
            )
            if has_explicit:
                self.touch_heartbeat()
                return 0
            raise RuntimeError("IMAP watcher credentials not configured")

        total_added = 0
        for account in accounts:
            try:
                total_added += self._poll_account(account)
            except Exception as exc:
                if self.logger:
                    self.logger.error(
                        "mail_watch_account_error account=%s err=%s",
                        account.get("email"),
                        exc,
                    )
                if len(accounts) == 1:
                    raise
        return total_added

    def run_forever(self, interval_sec: int = 30) -> None:
        while True:
            try:
                self.poll_once()
            except Exception as exc:
                if self.logger:
                    self.logger.error("mail_watch_error: %s", exc)
            time.sleep(max(5, interval_sec))
