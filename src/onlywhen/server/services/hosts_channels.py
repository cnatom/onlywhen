"""Saved host discovery and local channel summary aggregation."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from onlywhen.server.context import ServerContext

log = logging.getLogger("onlywhen")


def load_saved_hosts(ctx: ServerContext) -> list[dict[str, Any]]:
    from onlywhen.relay import get_pairing

    raw = ctx.store.get("saved_hosts")
    hosts = [dict(x) for x in raw if isinstance(x, dict) and x.get("id")] if isinstance(raw, list) else []
    pairing = get_pairing(ctx.store)
    if pairing and pairing.get("role") == "companion" and pairing.get("room_id"):
        rid = str(pairing["room_id"])
        if not any(str(h.get("room_id") or "") == rid for h in hosts):
            hosts.append(
                {
                    "id": f"host:{rid[:8]}",
                    "name": "远程设备",
                    "kind": "relay",
                    "room_id": rid,
                    "secret": str(pairing.get("secret") or ""),
                    "relay_url": str(pairing.get("relay_url") or ""),
                    "direct_url": str(pairing.get("direct_url") or ""),
                    "token": "",
                }
            )
            ctx.store.put("saved_hosts", hosts)
    return hosts


def build_hosts_payload(ctx: ServerContext) -> dict[str, Any]:
    from onlywhen.relay import build_link_uri, get_pairing, get_relay_transport_status

    saved = load_saved_hosts(ctx)
    sel = str(ctx.store.get("selected_host_id") or "").strip()
    pairing = get_pairing(ctx.store)
    if not sel:
        if pairing and pairing.get("role") == "companion" and pairing.get("room_id"):
            match = next((h for h in saved if str(h.get("room_id") or "") == str(pairing["room_id"])), None)
            sel = str(match["id"]) if match else "local"
        else:
            sel = "local"
    if sel != "local" and not any(h["id"] == sel for h in saved):
        sel = "local"

    relay_status = get_relay_transport_status(pairing) if (pairing and pairing.get("role") == "companion") else {}
    active_relay_online = bool(relay_status.get("connected") and relay_status.get("peer_online"))

    local_override = str(ctx.store.get("local_host_name") or "").strip()
    if local_override:
        local_name = local_override
    else:
        local_name = "本机"
        host_nm = str(getattr(ctx.config.persona, "host_name", "") or "").strip() if ctx.config is not None else ""
        if host_nm and host_nm not in ("本机", "localhost", "127.0.0.1"):
            local_name = f"本机（{host_nm}）"
    all_hosts: list[dict[str, Any]] = [{"id": "local", "name": local_name, "kind": "local", "online": True}]
    for h in saved:
        kind = str(h.get("kind") or ("relay" if h.get("relay_url") else "direct"))
        is_selected = h["id"] == sel
        is_online = active_relay_online if (is_selected and kind == "relay") else False
        room_id = str(h.get("room_id") or "")
        secret = str(h.get("secret") or "")
        relay_url = str(h.get("relay_url") or "")
        direct_url = str(h.get("direct_url") or "")
        link_uri = (
            build_link_uri(room_id, secret, relay_url=relay_url, direct_url=direct_url)
            if kind == "relay"
            else direct_url
        )
        all_hosts.append(
            {
                "id": h["id"],
                "name": str(h.get("name") or h["id"]),
                "kind": kind,
                "room_id": room_id,
                "relay_url": relay_url,
                "direct_url": direct_url,
                "link_uri": link_uri,
                "has_token": bool(h.get("token")),
                "online": is_online,
            }
        )
    active_obj = next((h for h in all_hosts if h["id"] == sel), all_hosts[0])
    return {
        "active_host_id": sel,
        "active_host_name": active_obj["name"],
        "hosts": all_hosts,
    }


def build_local_channels(ctx: ServerContext) -> dict[str, Any]:
    cfg_obj = ctx.load_effective_config()
    mcfg = cfg_obj.mail if cfg_obj is not None else None
    host_str = ctx.effective_host()
    port_num = ctx.effective_port()
    ingest_url = f"http://{host_str}:{port_num}/api/events/ingest"
    host_label = cfg_obj.persona.host_name if cfg_obj is not None else ""

    from onlywhen.mail.accounts import list_email_inboxes, list_email_targets

    inboxes = list_email_inboxes(mcfg, ctx.store, host_label=host_label)
    targets = list_email_targets(mcfg, ctx.store)

    email_accounts: list[dict[str, Any]] = [
        {"id": x["id"], "label": x["email"], "role": "收件箱", "status": "online" if x.get("enabled", True) else "off"}
        for x in inboxes
    ] + [
        {"id": x["id"], "label": x["email"], "role": "提醒邮箱", "status": "online" if x.get("enabled", True) else "off"}
        for x in targets
    ]

    html_cfg = ctx.store.get("html_digest_config")
    html_max = int(html_cfg.get("max_items") or 200) if isinstance(html_cfg, dict) else 200
    result: dict[str, Any] = {
        "email": {
            "config_mode": "form",
            "configured": bool(inboxes or targets),
            "address": mcfg.email_to if mcfg else "",
            "imap_user": mcfg.imap_user if mcfg else "",
            "smtp_host": mcfg.smtp_host if mcfg else "",
            "smtp_port": mcfg.smtp_port if mcfg else 465,
            "imap_host": mcfg.imap_host if mcfg else "",
            "accounts": email_accounts,
            "inboxes": inboxes,
            "targets": targets,
        },
        "html_digest": {
            "max_items": html_max,
            "preview_url": "/api/outputs/html/preview",
        },
    }
    for p in ctx.all_plugins():
        pname = getattr(p, "name", "")
        if not pname or not ctx.is_plugin_installed(pname):
            continue
        summary_fn = getattr(p, "get_channel_summary", None)
        if callable(summary_fn):
            p_cfg = cfg_obj.plugins.get(pname, {}) if cfg_obj is not None else {}
            try:
                result[pname] = summary_fn(ctx.store, p_cfg, ingest_url=ingest_url, host_label=host_label)
            except Exception as exc:
                log.warning("plugin_channel_summary_failed plugin=%s err=%s", pname, exc)
                continue
    return result
