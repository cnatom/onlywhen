"""Authoritative multi-account email inbox & reminder target resolution.

Merges primary ``config.toml`` mail credentials with SQLite ``meta`` records
(``email_inboxes``, ``email_targets``, ``email_inbox_secrets``, and primary
deletion tombstones) so API views, IMAP ``MailWatcher``, and ``EmailOutput``
always share one single source of truth.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

from onlywhen.config import MailConfig
from onlywhen.core.store import Store

INBOX_SECRETS_META_KEY = "email_inbox_secrets"


def set_inbox_secret(store: Store, inbox_id: str, password: str) -> None:
    if not inbox_id or not password:
        return
    raw = store.get(INBOX_SECRETS_META_KEY)
    secrets_map = dict(raw) if isinstance(raw, dict) else {}
    secrets_map[str(inbox_id)] = str(password)
    store.put(INBOX_SECRETS_META_KEY, secrets_map)


def delete_inbox_secret(store: Store, inbox_id: str) -> None:
    if not inbox_id:
        return
    raw = store.get(INBOX_SECRETS_META_KEY)
    if not isinstance(raw, dict) or str(inbox_id) not in raw:
        return
    secrets_map = dict(raw)
    secrets_map.pop(str(inbox_id), None)
    store.put(INBOX_SECRETS_META_KEY, secrets_map)


def get_inbox_secret(store: Store, inbox_id: str) -> str:
    raw = store.get(INBOX_SECRETS_META_KEY)
    if not isinstance(raw, dict):
        return ""
    return str(raw.get(str(inbox_id)) or "")


def save_verified_inbox(
    store: Store, email: str, settings: dict[str, Any], password: str, initial_uid: int
) -> dict[str, Any]:
    """Commit the verified connection, secret and primary restore together."""
    address = email.lower()
    with store.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        data = {
            row["key"]: json.loads(row["value"])
            for row in db.execute(
                "SELECT key, value FROM meta WHERE key IN (?, ?, ?)",
                ("email_inboxes", INBOX_SECRETS_META_KEY, "email_deleted_primaries"),
            )
        }
        entries = [row for row in data.get("email_inboxes") or [] if isinstance(row, dict)]
        old = next((row for row in entries if str(row.get("email") or "").lower() == address), {})
        inbox_id = old.get("id") or "inbox:" + hashlib.sha256(address.encode()).hexdigest()[:24]
        entry = {
            **old,
            **settings,
            "id": inbox_id,
            "email": email,
            "label": old.get("label") or email.partition("@")[0],
            "enabled": True,
            "has_password": True,
            "verified": True,
        }
        db.executemany(
            "INSERT OR REPLACE INTO meta VALUES (?, ?)",
            (
                ("email_inboxes", json.dumps([row for row in entries if row.get("id") != inbox_id] + [entry])),
                (INBOX_SECRETS_META_KEY, json.dumps({**(data.get(INBOX_SECRETS_META_KEY) or {}), inbox_id: password})),
                ("email_deleted_primaries", json.dumps([
                    addr for addr in data.get("email_deleted_primaries") or [] if str(addr).lower() != address
                ])),
            ),
        )
        watermark = f"mail_watch_last_uid:{inbox_id}"
        if old.get("verified") and (
            old.get("imap_host"), old.get("imap_user")
        ) == (settings["imap_host"], settings["imap_user"]):
            db.execute("INSERT OR IGNORE INTO meta VALUES (?, ?)", (watermark, json.dumps(initial_uid)))
        else:
            db.execute("INSERT OR REPLACE INTO meta VALUES (?, ?)", (watermark, json.dumps(initial_uid)))
    return entry


def list_email_inboxes(
    mail_cfg: MailConfig | None,
    store: Store,
    *,
    host_label: str = "",
) -> list[dict[str, Any]]:
    """Return merged list of public inbox metadata (never includes raw passwords)."""
    deleted_primaries = {
        str(x).lower() for x in (store.get("email_deleted_primaries") or []) if isinstance(x, str)
    }
    inboxes: list[dict[str, Any]] = []
    raw_inboxes = store.get("email_inboxes")
    stored_inboxes = [dict(x) for x in raw_inboxes if isinstance(x, dict)] if isinstance(raw_inboxes, list) else []
    if (
        mail_cfg
        and mail_cfg.imap_host
        and mail_cfg.imap_user
        and mail_cfg.imap_user.lower() not in deleted_primaries
    ):
        if not any(str(x.get("email") or "").lower() == mail_cfg.imap_user.lower() for x in stored_inboxes):
            inboxes.append(
                {
                    "id": "inbox:primary",
                    "label": "主收件箱",
                    "email": mail_cfg.imap_user,
                    "imap_host": mail_cfg.imap_host,
                    "imap_port": mail_cfg.imap_port or 993,
                    "enabled": True,
                    "device": host_label,
                    "builtin": True,
                }
            )
    inboxes.extend(stored_inboxes)
    return inboxes


def resolve_active_inboxes(mail_cfg: MailConfig | None, store: Store) -> list[dict[str, Any]]:
    """Return enabled IMAP inboxes enriched with resolved credentials for runtime polling."""
    resolved: list[dict[str, Any]] = []
    for item in list_email_inboxes(mail_cfg, store):
        if not item.get("enabled", True):
            continue
        iid = str(item.get("id") or "")
        addr = str(item.get("email") or "").strip()
        imap_host = str(item.get("imap_host") or "").strip()
        imap_port = int(item.get("imap_port") or 993)
        password = get_inbox_secret(store, iid)
        if not password and mail_cfg and mail_cfg.imap_password:
            if iid == "inbox:primary" or (mail_cfg.imap_user and mail_cfg.imap_user.lower() == addr.lower()):
                password = mail_cfg.imap_password
        if not imap_host or not addr or not password:
            continue
        resolved.append(
            {
                "id": iid or f"inbox:{addr.lower()}",
                "label": str(item.get("label") or addr),
                "email": addr,
                "imap_host": imap_host,
                "imap_port": imap_port,
                "imap_user": str(item.get("imap_user") or addr),
                "imap_security": str(item.get("imap_security") or "tls"),
                "imap_auth": str(item.get("imap_auth") or "password"),
                "imap_public_only": bool(item.get("imap_public_only")),
                "verified": bool(item.get("verified")),
                "password": password,
                "is_primary": bool(
                    iid == "inbox:primary"
                    or (mail_cfg and mail_cfg.imap_user and mail_cfg.imap_user.lower() == addr.lower())
                ),
            }
        )
    return resolved


def list_email_targets(mail_cfg: MailConfig | None, store: Store) -> list[dict[str, Any]]:
    """Return merged list of configured reminder email targets."""
    deleted_target_primaries = {
        str(x).lower() for x in (store.get("email_deleted_target_primaries") or []) if isinstance(x, str)
    }
    targets: list[dict[str, Any]] = []
    raw_targets = store.get("email_targets")
    stored_targets = [dict(x) for x in raw_targets if isinstance(x, dict)] if isinstance(raw_targets, list) else []
    if mail_cfg and mail_cfg.smtp_host and (mail_cfg.email_to or mail_cfg.smtp_user):
        out_addr = mail_cfg.email_to or mail_cfg.smtp_user
        if (
            out_addr.lower() not in deleted_target_primaries
            and not any(str(x.get("email") or "").lower() == out_addr.lower() for x in stored_targets)
        ):
            targets.append(
                {
                    "id": "target:primary",
                    "label": "默认提醒邮箱",
                    "email": out_addr,
                    "smtp_host": mail_cfg.smtp_host,
                    "smtp_port": mail_cfg.smtp_port or 465,
                    "frequency": "urgent",
                    "include_actions": True,
                    "enabled": True,
                    "builtin": True,
                }
            )
    targets.extend(stored_targets)
    return targets


def resolve_active_targets(mail_cfg: MailConfig | None, store: Store | None) -> list[dict[str, Any]]:
    """Return enabled reminder email targets deduplicated by lowercase address."""
    if store is None:
        addr = (mail_cfg.email_to or mail_cfg.smtp_user) if mail_cfg else ""
        if not addr:
            return []
        return [
            {
                "id": "target:primary",
                "label": "默认提醒邮箱",
                "email": addr,
                "smtp_host": mail_cfg.smtp_host if mail_cfg else "",
                "smtp_port": (mail_cfg.smtp_port or 465) if mail_cfg else 465,
                "frequency": "urgent",
                "include_actions": True,
                "enabled": True,
            }
        ]

    seen: set[str] = set()
    active: list[dict[str, Any]] = []
    for item in list_email_targets(mail_cfg, store):
        if not item.get("enabled", True):
            continue
        addr = str(item.get("email") or "").strip()
        if not addr:
            continue
        key = addr.lower()
        if key in seen:
            continue
        seen.add(key)
        active.append(item)
    return active
