"""Saved remote hosts management and E2EE device link pairing routes."""

from __future__ import annotations

import secrets
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlencode, urlparse

from tomcat.server.context import ServerContext
from tomcat.server.http import Request, Router


def _probe_direct_host(direct_url: str, token: str = "") -> tuple[bool, str]:
    parsed = urlparse(direct_url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        return False, "地址格式不正确，请检查连接码或地址"
    probe_url = direct_url.rstrip("/") + "/health"
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(probe_url, headers=headers, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=3.0) as resp:
            if 200 <= int(resp.status) < 300:
                return True, ""
            return False, f"设备返回异常状态（HTTP {resp.status}）"
    except urllib.error.HTTPError as exc:
        if exc.code in (401, 403):
            return False, "访问密钥不正确或未授权，请检查配置"
        return False, "无法连接该设备，请检查地址或确认对方已启动"
    except Exception:
        return False, "无法连接该设备，请检查地址或确认对方已启动"


def register(router: Router, ctx: ServerContext) -> None:
    @router.get("/api/hosts")
    def get_hosts(req: Request) -> None:
        req.send_json(200, {"ok": True, **ctx.build_hosts_payload()})

    @router.post("/api/hosts/select")
    def post_hosts_select(req: Request) -> None:
        from tomcat.relay import PAIRING_META_KEY

        body = req.read_json()
        target_id = str(body.get("id") or "local").strip()
        saved = ctx.load_saved_hosts()
        if target_id == "local":
            ctx.store.put("selected_host_id", "local")
            local_share = ctx.store.get("local_share_pairing")
            ctx.store.put(PAIRING_META_KEY, local_share if isinstance(local_share, dict) else None)
            ctx.reload_relay_bridge()
            req.send_json(200, {"ok": True, "selected": "local", "kind": "local", **ctx.build_hosts_payload()})
            return
        target = next((h for h in saved if h["id"] == target_id), None)
        if not target:
            req.send_json(404, {"ok": False, "error": f"未找到设备：{target_id}"})
            return
        ctx.store.put("selected_host_id", target_id)
        if target.get("kind") == "relay" and target.get("room_id") and target.get("secret"):
            ctx.store.put(
                PAIRING_META_KEY,
                {
                    "room_id": target["room_id"],
                    "secret": target["secret"],
                    "relay_url": target.get("relay_url") or "",
                    "direct_url": target.get("direct_url") or "",
                    "role": "companion",
                },
            )
        else:
            local_share = ctx.store.get("local_share_pairing")
            ctx.store.put(PAIRING_META_KEY, local_share if isinstance(local_share, dict) else None)
        ctx.reload_relay_bridge()
        req.send_json(
            200,
            {
                "ok": True,
                "selected": target_id,
                "kind": target.get("kind", "relay"),
                "direct_url": target.get("direct_url") or "",
                "token": target.get("token") or "",
                **ctx.build_hosts_payload(),
            },
        )

    @router.post("/api/hosts/add")
    def post_hosts_add(req: Request) -> None:
        from tomcat.relay import PAIRING_META_KEY

        body = req.read_json()
        uri = str(body.get("link_uri") or "").strip()
        name = str(body.get("name") or "").strip()
        direct_url = str(body.get("direct_url") or "").strip()
        token = str(body.get("token") or "").strip()
        room = str(body.get("room_id") or "").strip()
        secret = str(body.get("secret") or "").strip()
        relay_url = str(body.get("relay_url") or "").strip()

        if uri.startswith("onlywhen://"):
            qs = parse_qs(urlparse(uri).query)
            room = (qs.get("room") or [room])[0]
            secret = (qs.get("secret") or [secret])[0]
            relay_url = (qs.get("relay") or [relay_url])[0]
            direct_url = (qs.get("direct") or [direct_url])[0]

        is_relay = bool(room and secret)
        if not is_relay and not direct_url:
            req.send_json(400, {"ok": False, "error": "请填写完整的连接码或地址"})
            return

        if not is_relay and not body.get("skip_probe"):
            ok_probe, err_probe = _probe_direct_host(direct_url, token)
            if not ok_probe:
                req.send_json(400, {"ok": False, "error": err_probe})
                return

        saved = ctx.load_saved_hosts()
        hid = f"host:{room[:8]}" if is_relay else f"host:srv_{int(time.time()) % 100000}"
        entry = {
            "id": hid,
            "name": name
            or (
                f"远端设备 ({room[:6]})"
                if is_relay
                else direct_url.replace("https://", "").replace("http://", "")[:24]
            ),
            "kind": "relay" if is_relay else "direct",
            "room_id": room,
            "secret": secret,
            "relay_url": relay_url,
            "direct_url": direct_url,
            "token": token,
        }
        saved = [h for h in saved if h["id"] != hid]
        saved.append(entry)
        ctx.store.put("saved_hosts", saved)
        if body.get("activate", True):
            ctx.store.put("selected_host_id", hid)
            if is_relay:
                ctx.store.put(
                    PAIRING_META_KEY,
                    {
                        "room_id": room,
                        "secret": secret,
                        "relay_url": relay_url,
                        "direct_url": direct_url,
                        "role": "companion",
                    },
                )
            ctx.reload_relay_bridge()
        req.send_json(200, {"ok": True, "host": entry, **ctx.build_hosts_payload()})

    @router.post("/api/hosts/rename")
    def post_hosts_rename(req: Request) -> None:
        body = req.read_json()
        hid = str(body.get("id") or "").strip()
        new_name = str(body.get("name") or "").strip()
        if not hid or not new_name:
            req.send_json(400, {"ok": False, "error": "id and name are required"})
            return
        saved = ctx.load_saved_hosts()
        for h in saved:
            if h["id"] == hid:
                h["name"] = new_name
        ctx.store.put("saved_hosts", saved)
        req.send_json(200, {"ok": True, **ctx.build_hosts_payload()})

    @router.post("/api/hosts/remove")
    def post_hosts_remove(req: Request) -> None:
        from tomcat.relay import PAIRING_META_KEY

        body = req.read_json()
        hid = str(body.get("id") or "").strip()
        saved = [h for h in ctx.load_saved_hosts() if h["id"] != hid]
        ctx.store.put("saved_hosts", saved)
        if str(ctx.store.get("selected_host_id") or "") == hid:
            ctx.store.put("selected_host_id", "local")
            local_share = ctx.store.get("local_share_pairing")
            ctx.store.put(PAIRING_META_KEY, local_share if isinstance(local_share, dict) else None)
            ctx.reload_relay_bridge()
        req.send_json(200, {"ok": True, **ctx.build_hosts_payload()})

    @router.post("/api/link/init")
    def post_link_init(req: Request) -> None:
        from tomcat.relay import DEFAULT_RELAY_URL, PAIRING_META_KEY, detect_lan_url

        body = req.read_json()
        relay_url = str(body.get("relay_url") or "").strip().rstrip("/") or DEFAULT_RELAY_URL
        direct_url = str(body.get("direct_url") or "").strip().rstrip("/") or detect_lan_url(ctx.effective_port())
        regenerate = bool(body.get("regenerate"))
        if not relay_url and not direct_url:
            req.send_json(400, {"ok": False, "error": "请填写中继地址或局域网直连地址"})
            return
        existing_share = ctx.store.get("local_share_pairing")
        if (
            not regenerate
            and isinstance(existing_share, dict)
            and existing_share.get("room_id")
            and existing_share.get("secret")
        ):
            rec = {**existing_share, "relay_url": relay_url, "direct_url": direct_url, "role": "brain"}
        else:
            rec = {
                "room_id": secrets.token_hex(8),
                "secret": secrets.token_hex(16),
                "relay_url": relay_url,
                "direct_url": direct_url,
                "role": "brain",
            }
        # Save local sharing separately so it never overwrites an active remote host selection
        ctx.store.put("local_share_pairing", rec)
        if str(ctx.store.get("selected_host_id") or "local") == "local":
            ctx.store.put(PAIRING_META_KEY, rec)
        ctx.reload_relay_bridge()
        params = {"room": rec["room_id"], "secret": rec["secret"]}
        if rec["relay_url"]:
            params["relay"] = rec["relay_url"]
        if rec["direct_url"]:
            params["direct"] = rec["direct_url"]
        link_uri = "onlywhen://link?" + urlencode(params)
        req.send_json(200, {"ok": True, "link_uri": link_uri, "room_id": rec["room_id"]})

    @router.post("/api/link/join")
    def post_link_join(req: Request) -> None:
        from tomcat.relay import join_pairing

        body = req.read_json()
        uri = str(body.get("link_uri") or "").strip()
        room = str(body.get("room_id") or "").strip()
        secret = str(body.get("secret") or "").strip()
        relay_url = str(body.get("relay_url") or "").strip()
        direct_url = str(body.get("direct_url") or "").strip()
        name = str(body.get("name") or "").strip()
        if uri.startswith("onlywhen://"):
            qs = parse_qs(urlparse(uri).query)
            room = (qs.get("room") or [room])[0]
            secret = (qs.get("secret") or [secret])[0]
            relay_url = (qs.get("relay") or [relay_url])[0]
            direct_url = (qs.get("direct") or [direct_url])[0]
        if not room or not secret:
            req.send_json(400, {"ok": False, "error": "连接码格式无效，请粘贴完整的 onlywhen://link?... 连接码"})
            return
        rec = join_pairing(
            ctx.store, room_id=room, secret=secret, relay_url=relay_url, direct_url=direct_url, role="companion"
        )
        hid = f"host:{room[:8]}"
        saved = [h for h in ctx.load_saved_hosts() if h["id"] != hid]
        saved.append(
            {
                "id": hid,
                "name": name or f"远端设备 ({room[:6]})",
                "kind": "relay",
                "room_id": room,
                "secret": secret,
                "relay_url": relay_url,
                "direct_url": direct_url,
                "token": "",
            }
        )
        ctx.store.put("saved_hosts", saved)
        ctx.store.put("selected_host_id", hid)
        ctx.reload_relay_bridge()
        req.send_json(
            200,
            {"ok": True, "room_id": rec["room_id"], "relay_url": rec["relay_url"], **ctx.build_hosts_payload()},
        )

    @router.post("/api/link/disconnect")
    def post_link_disconnect(req: Request) -> None:
        from tomcat.relay import PAIRING_META_KEY

        ctx.store.put("selected_host_id", "local")
        local_share = ctx.store.get("local_share_pairing")
        ctx.store.put(PAIRING_META_KEY, local_share if isinstance(local_share, dict) else None)
        ctx.reload_relay_bridge()
        req.send_json(200, {"ok": True, **ctx.build_hosts_payload()})
