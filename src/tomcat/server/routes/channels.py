"""Outputs, input switches, HTML digest preview, and channel overview configuration routes."""

from __future__ import annotations

import datetime as dt
from typing import Any

from tomcat.presets import MAIL_PRESETS
from tomcat.server.context import ServerContext
from tomcat.server.http import Request, Router
from tomcat.server.routes.email_channels import register as register_email_routes


def register(router: Router, ctx: ServerContext) -> None:
    @router.get("/api/outputs", auth="local_or_link")
    def get_outputs(req: Request) -> None:
        from tomcat.plugins.base import plugin_metadata
        from tomcat.relay import get_pairing

        pairing = get_pairing(ctx.store)
        remote_snap = ctx.store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
        local_ch = ctx.build_local_channels()
        remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None
        eff_ch = remote_ch if isinstance(remote_ch, dict) else local_ch

        outs = ctx.switchboard.list_outputs() if ctx.switchboard is not None else []
        if isinstance(remote_ch, dict):
            rem_email_ok = bool((remote_ch.get("email") or {}).get("configured"))
            rem_wx_ok = bool((remote_ch.get("wechat") or {}).get("configured"))
            for o in outs:
                if o.get("name") == "email" and rem_email_ok:
                    o["configured"] = True
                if o.get("name") == "weixin" and rem_wx_ok:
                    o["configured"] = True

        in_ov = (
            remote_snap.get("input_switches")
            if isinstance(remote_snap, dict) and isinstance(remote_snap.get("input_switches"), dict)
            else ctx.store.get("input_switches")
        )
        in_map = in_ov if isinstance(in_ov, dict) else {}
        email_in_default = bool((eff_ch.get("email") or {}).get("configured"))
        inputs = [
            {
                "name": "email",
                "label": "邮箱",
                "subtitle": "收件箱监听与卡片提醒",
                "tier": "OFFICIAL",
                "directions": ["INPUT", "OUTPUT"],
                "config_mode": "form",
                "has_ui": False,
                "ui_url": "",
                "accounts": (eff_ch.get("email") or {}).get("accounts") or [],
                "enabled": bool(in_map["email"]) if "email" in in_map else email_in_default,
            },
        ]
        installed_extra = ctx.installed_plugin_ids()
        seen_names = {"email"}
        for p in ctx.all_plugins():
            if not ctx.is_plugin_installed(p.name):
                continue
            seen_names.add(p.name)
            p_cfg = ctx.config.plugins.get(p.name, {}) if ctx.config is not None else {}
            ch_override = eff_ch.get(p.name) if isinstance(eff_ch, dict) else None
            accts_ov = ch_override.get("accounts") if isinstance(ch_override, dict) else None
            default_en = bool(ch_override.get("configured")) if isinstance(ch_override, dict) else p.is_enabled(p_cfg)
            enabled = bool(in_map[p.name]) if p.name in in_map else default_en
            inputs.append(
                plugin_metadata(p, store=ctx.store, plugin_cfg=p_cfg, enabled=enabled, accounts_override=accts_ov)
            )
        if installed_extra:
            from tomcat.plugins.catalog import MARKETPLACE_CATALOG

            for cat in MARKETPLACE_CATALOG:
                cid = cat["id"]
                if cid in installed_extra and cid not in seen_names:
                    seen_names.add(cid)
                    inputs.append(
                        {
                            "name": cid,
                            "label": cat["name"],
                            "subtitle": cat["tagline"],
                            "tier": "COMMUNITY",
                            "directions": ["INPUT"],
                            "config_mode": cat.get("config_mode", "prompt"),
                            "has_ui": False,
                            "ui_url": "",
                            "accounts": [],
                            "enabled": bool(in_map.get(cid, True)),
                        }
                    )
        req.send_json(200, {"ok": True, "outputs": outs, "inputs": inputs, "channels": eff_ch})

    @router.get("/api/outputs/html/preview")
    def get_html_preview(req: Request) -> None:
        from tomcat.outputs.html_feed import render_feed_html

        state_root = ctx.state_dir or (ctx.home / ".state" if ctx.home else None)
        html_file = (state_root / "feed.html") if state_root else None
        if html_file and html_file.is_file():
            req.send_html(200, html_file.read_bytes())
            return
        items: list[dict[str, Any]] = []
        for lp in ctx.store.list_open_loops(limit=12):
            items.append(
                {
                    "subject": lp.get("what") or "待处理事项",
                    "urgency": "normal",
                    "ts_iso": str(lp.get("due_at") or "待处理"),
                    "text_body": f"来源：{lp.get('owner') or 'OnlyWhen'}",
                }
            )
        for d in ctx.store.recent_decisions(limit=12):
            if d.get("decision") == "speak":
                items.append(
                    {
                        "subject": d.get("event_id") or "重点提醒",
                        "urgency": "normal",
                        "ts_iso": str(d.get("decided_at") or ""),
                        "text_body": str(d.get("reason") or ""),
                    }
                )
        req.send_html(200, render_feed_html(items, title="OnlyWhen · 网页简报").encode("utf-8"))

    @router.get("/api/channels/config")
    def get_channels_config(req: Request) -> None:
        from tomcat.relay import DEFAULT_RELAY_URL, RelayClient, detect_lan_url, get_pairing, get_rpc_tunnel

        pairing = get_pairing(ctx.store)
        local_ch = ctx.build_local_channels()
        remote_ch = None
        if pairing and pairing.get("role") == "companion" and pairing.get("relay_url"):
            rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "GET", "/api/channels/config", timeout=8.0)
            if isinstance(rpc_resp, dict) and int(rpc_resp.get("status") or 0) == 200:
                rbody = rpc_resp.get("body")
                if isinstance(rbody, dict) and rbody.get("ok"):
                    remote_ch = {k: v for k, v in rbody.items() if k not in ("ok", "mail_presets", "link")}
            if remote_ch is None:
                remote_snap = ctx.store.get("remote_overview")
                remote_ch = remote_snap.get("channels") if isinstance(remote_snap, dict) else None

        eff_email = (
            remote_ch.get("email") if isinstance(remote_ch, dict) and remote_ch.get("email") else local_ch["email"]
        )
        resp_payload: dict[str, Any] = {
            "ok": True,
            "mail_presets": MAIL_PRESETS,
            "email": eff_email,
            "html_digest": local_ch.get("html_digest") or {"max_items": 200, "preview_url": "/api/outputs/html/preview"},
            "link": {
                "paired": bool(pairing),
                "role": pairing.get("role") if pairing else "",
                "relay_url": (pairing.get("relay_url") if pairing else "") or DEFAULT_RELAY_URL,
                "default_relay_url": DEFAULT_RELAY_URL,
                "direct_url": pairing.get("direct_url") if pairing else "",
                "room_id": pairing.get("room_id") if pairing else "",
                "lan_url": detect_lan_url(ctx.effective_port()),
                "remote_skill_url": "https://raw.githubusercontent.com/cnatom/onlywhen/main/skills/remote-core/SKILL.md",
            },
        }
        for pname, pval in local_ch.items():
            if pname in ("email", "html_digest"):
                continue
            rval = remote_ch.get(pname) if isinstance(remote_ch, dict) else None
            resp_payload[pname] = dict(rval) if isinstance(rval, dict) else pval
        req.send_json(200, resp_payload)

    @router.post("/api/outputs/toggle")
    def post_output_toggle(req: Request) -> None:
        body = req.read_json()
        name = str(body.get("name") or "")
        if name != "pet":
            proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
            if proxied is not None:
                req.send_json(*proxied)
                return
        if ctx.switchboard is None:
            req.send_json(400, {"ok": False, "error": "switchboard not configured"})
            return
        enabled = bool(body.get("enabled", False))
        state = ctx.switchboard.set_enabled(name, enabled)
        req.send_json(200, {"ok": True, "output": state})

    @router.post("/api/outputs/test")
    def post_output_test(req: Request) -> None:
        from tomcat.outputs.base import OutputMessage

        if ctx.switchboard is None:
            req.send_json(400, {"ok": False, "error": "switchboard not configured"})
            return
        body = req.read_json()
        name = str(body.get("name") or "")
        adapter = ctx.switchboard.adapters.get(name)
        if adapter is None:
            req.send_json(404, {"ok": False, "error": f"unknown output: {name}"})
            return
        if not adapter.is_configured():
            req.send_json(400, {"ok": False, "error": f"output {name!r} is not configured"})
            return
        now_ts = dt.datetime.now(ctx.tz).timestamp()
        msg = OutputMessage(
            report_id=f"test-{int(now_ts)}",
            subject="OnlyWhen Test Signal",
            body_markdown="This is a live test signal from OnlyWhen.",
            html_body="<p>This is a live test signal from <strong>OnlyWhen</strong>.</p>",
            text_body="This is a live test signal from OnlyWhen.",
            urgency="urgent",
            timestamp=now_ts,
        )
        receipt = adapter.send(msg)
        req.send_json(200, {"ok": True, "output": name, "receipt": receipt})

    @router.post("/api/inputs/toggle")
    def post_input_toggle(req: Request) -> None:
        body = req.read_json()
        name = str(body.get("name") or "").strip()
        enabled = bool(body.get("enabled", False))
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok") and name:
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    sw = dict(snap.get("input_switches") or {})
                    sw[name] = enabled
                    snap["input_switches"] = sw
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        if not name:
            req.send_json(400, {"ok": False, "error": "name is required"})
            return
        ctx.store.update_meta(
            "input_switches",
            lambda cur: {**(cur if isinstance(cur, dict) else {}), name: enabled},
            default={},
        )
        req.send_json(200, {"ok": True, "name": name, "enabled": enabled})

    @router.post("/api/outputs/html/config")
    def post_html_config(req: Request) -> None:
        body = req.read_json()
        max_items = max(10, min(1000, int(body.get("max_items") or 200)))
        ctx.store.put("html_digest_config", {"max_items": max_items})
        req.send_json(200, {"ok": True, "max_items": max_items})

    register_email_routes(router, ctx)
