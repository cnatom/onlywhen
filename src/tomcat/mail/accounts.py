"""Authoritative multi-account email inbox & reminder target resolution.

Merges primary ``config.toml`` mail credentials with SQLite ``meta`` records
(``email_inboxes``, ``email_targets``, ``email_inbox_secrets``, and primary
deletion tombstones) so API views, IMAP ``MailWatcher``, and ``EmailOutput``
always share one single source of truth.
"""

from __future__ import annotations

from typing import Any

from tomcat.config import MailConfig
from tomcat.core.store import Store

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
