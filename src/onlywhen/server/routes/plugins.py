"""Plugin UI asset serving, marketplace install/uninstall, and generic plugin API routing."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from onlywhen.server.context import ServerContext
from onlywhen.server.http import Request, Router


def register(router: Router, ctx: ServerContext) -> None:
    @router.get_prefix("/plugins/")
    def get_plugin_asset(req: Request) -> None:
        from onlywhen.plugins.base import plugin_ui_dir

        parts = req.path.split("/", 4)
        if len(parts) == 4 and parts[3].lower() == "skill.md":
            pid = parts[2]
            plug = ctx.find_plugin(pid)
            get_skill = getattr(plug, "get_skill_path", None) if plug is not None else None
            skill_file = Path(get_skill()) if callable(get_skill) else None
            if skill_file is None or not skill_file.is_file():
                req.send_json(404, {"ok": False, "error": f"plugin {pid!r} has no SKILL.md"})
                return
            req.send_bytes(200, skill_file.read_bytes(), "text/markdown; charset=utf-8")
            return

        if len(parts) < 4 or parts[3] != "ui":
            req.send_json(404, {"ok": False, "error": "plugin ui path invalid"})
            return
        pid = parts[2]
        rel = parts[4] if len(parts) > 4 and parts[4] else "index.html"
        plug = ctx.find_plugin(pid)
        ui_root = plugin_ui_dir(plug) if plug is not None else None
        if ui_root is None:
            req.send_json(404, {"ok": False, "error": f"plugin {pid!r} has no ui"})
            return
        target = (ui_root / rel).resolve()
        if not target.is_relative_to(ui_root) or not target.is_file():
            req.send_json(404, {"ok": False, "error": "asset not found"})
            return
        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype == "application/javascript":
            ctype += "; charset=utf-8"
        req.send_bytes(200, target.read_bytes(), ctype)

    @router.get("/api/plugins/marketplace")
    def get_marketplace(req: Request) -> None:
        from onlywhen.plugins.catalog import list_marketplace

        inst_set = ctx.installed_plugin_ids()
        inst_set.add("email")
        in_ov = ctx.store.get("input_switches")
        in_map = in_ov if isinstance(in_ov, dict) else {}
        en_set = {k for k, v in in_map.items() if v}
        req.send_json(200, {"ok": True, "plugins": list_marketplace(installed_ids=inst_set, enabled_ids=en_set)})

    @router.get_prefix("/api/plugins/")
    def get_plugin_api(req: Request) -> None:
        from onlywhen.relay import RelayClient, get_rpc_tunnel

        parts = req.path.split("/", 4)
        if len(parts) < 5 or not parts[4]:
            req.send_json(404, {"ok": False, "error": "plugin action required"})
            return
        pid, action = parts[3], parts[4]
        want_fresh = req.query_param("fresh") == "1"
        pairing = ctx.companion_pairing()
        if pairing:
            snap = ctx.store.get("remote_overview")
            has_cached = isinstance(snap, dict) and isinstance((snap.get("channels") or {}).get(pid), dict)
            if want_fresh or not has_cached:
                rpc_resp = get_rpc_tunnel().call(RelayClient(pairing), "GET", req.path, timeout=8.0)
                if isinstance(rpc_resp, dict) and int(rpc_resp.get("status") or 0) == 200:
                    rbody = rpc_resp.get("body")
                    if isinstance(rbody, dict):
                        req.send_json(200, rbody)
                        return
        plug = ctx.find_plugin(pid)
        handler_fn = getattr(plug, "handle_api", None) if plug is not None else None
        if not callable(handler_fn):
            req.send_json(404, {"ok": False, "error": f"plugin {pid!r} has no api handler"})
            return
        status_code, resp_data = handler_fn(action, "GET", {}, ctx.plugin_api_ctx(pid))
        req.send_json(status_code, resp_data)

    @router.post("/api/plugins/marketplace/install")
    def post_marketplace_install(req: Request) -> None:
        from onlywhen.plugins.catalog import install_marketplace_plugin

        body = req.read_json()
        pid = str(body.get("id") or "").strip()
        pkg = str(body.get("package") or "").strip()
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=15.0, offline_msg="远程设备无响应或已离线，安装未生效"
        )
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    r_inst = list(snap.get("installed_plugins") or [])
                    target_id = str(rbody.get("id") or pid)
                    if target_id and target_id not in r_inst:
                        r_inst.append(target_id)
                    snap["installed_plugins"] = r_inst
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        code, resp = install_marketplace_plugin(pid, package=pkg, store=ctx.store, plugins_dir=ctx.plugins_dir())
        req.send_json(code, resp)

    @router.post("/api/plugins/marketplace/uninstall")
    def post_marketplace_uninstall(req: Request) -> None:
        from onlywhen.plugins.catalog import uninstall_marketplace_plugin

        body = req.read_json()
        pid = str(body.get("id") or "").strip()
        proxied = ctx.proxy_remote_rpc(
            "POST", req.path, body, timeout=15.0, offline_msg="远程设备无响应或已离线，卸载未生效"
        )
        if proxied is not None:
            code, rbody = proxied
            if code == 200 and rbody.get("ok"):
                snap = ctx.store.get("remote_overview")
                if isinstance(snap, dict):
                    snap["installed_plugins"] = [
                        str(x) for x in (snap.get("installed_plugins") or []) if str(x) != pid
                    ]
                    if isinstance(snap.get("channels"), dict):
                        snap["channels"].pop(pid, None)
                    ctx.store.put("remote_overview", snap)
            req.send_json(code, rbody)
            return
        plug = ctx.find_plugin(pid, require_installed=False)
        code, resp = uninstall_marketplace_plugin(
            pid, store=ctx.store, plugins_dir=ctx.plugins_dir(), plugin_instance=plug
        )
        if code == 200 and resp.get("ok"):
            try:
                ctx.companion_engine.set_focus("", paused=False)
            except Exception as exc:
                if ctx.logger is not None:
                    ctx.logger.warning("plugin_uninstall_reset_focus_failed plugin=%s: %s", pid, exc)
        req.send_json(code, resp)

    @router.post_prefix("/api/plugins/")
    def post_plugin_api(req: Request) -> None:
        body = req.read_json()
        parts = req.path.split("/", 4)
        if len(parts) < 5 or not parts[4]:
            req.send_json(404, {"ok": False, "error": "plugin action required"})
            return
        pid, action = parts[3], parts[4]
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=15.0)
        if proxied is not None:
            req.send_json(*proxied)
            return
        plug = ctx.find_plugin(pid)
        handler_fn = getattr(plug, "handle_api", None) if plug is not None else None
        if not callable(handler_fn):
            req.send_json(404, {"ok": False, "error": f"plugin {pid!r} has no api handler"})
            return
        status_code, resp_data = handler_fn(action, "POST", body, ctx.plugin_api_ctx(pid))
        req.send_json(status_code, resp_data)
