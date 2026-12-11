"""AI engine (harness) listing, model/reasoning switching, installation, upgrades, and auth."""

from __future__ import annotations

from typing import Any

from onlywhen.server.context import ServerContext
from onlywhen.server.http import Request, Router


def register(router: Router, ctx: ServerContext) -> None:
    def _proxy_and_sync_snapshot(req: Request, body: dict[str, Any], *, timeout: float = 20.0) -> bool:
        proxied = ctx.proxy_remote_rpc("POST", req.path, body, timeout=timeout)
        if proxied is None:
            return False
        code, rbody = proxied
        if code == 200 and rbody.get("ok") and isinstance(rbody.get("harnesses_snapshot"), dict):
            snap = ctx.store.get("remote_overview")
            if isinstance(snap, dict):
                snap["harnesses"] = rbody["harnesses_snapshot"]
                ctx.store.put("remote_overview", snap)
        req.send_json(code, rbody)
        return True

    @router.get("/api/harnesses/upgrade/status")
    def get_upgrade_status(req: Request) -> None:
        from onlywhen.harness.catalog import get_engine_upgrade_status

        eng_name = req.query_param("name").strip()
        proxied = ctx.proxy_remote_rpc(
            "GET", req.full_path, None, timeout=8.0, offline_msg="远程设备无响应，无法获取升级状态"
        )
        if proxied is not None:
            req.send_json(*proxied)
            return
        req.send_json(200, get_engine_upgrade_status(eng_name))

    @router.get("/api/harnesses/auth/status")
    def get_auth_status(req: Request) -> None:
        from onlywhen.harness.catalog import get_engine_device_auth_status

        eng_name = req.query_param("name").strip()
        proxied = ctx.proxy_remote_rpc(
            "GET", req.full_path, None, timeout=8.0, offline_msg="远程设备无响应，无法获取登录状态"
        )
        if proxied is not None:
            req.send_json(*proxied)
            return
        req.send_json(200, get_engine_device_auth_status(eng_name))

    @router.get("/api/harnesses", auth="local_or_link")
    def get_harnesses(req: Request) -> None:
        from onlywhen.relay import get_pairing

        cfg_obj = ctx.config or ctx.load_effective_config()
        pairing = get_pairing(ctx.store)
        remote_snap = ctx.store.get("remote_overview") if (pairing and pairing.get("role") == "companion") else None
        if isinstance(remote_snap, dict) and isinstance(remote_snap.get("harnesses"), dict):
            req.send_json(200, {"ok": True, **remote_snap["harnesses"]})
            return
        req.send_json(200, {"ok": True, **ctx.build_harnesses_payload(cfg_obj)})

    @router.post("/api/harnesses/use")
    def post_use(req: Request) -> None:
        from onlywhen.harness.registry import BUILT_IN_HARNESSES, normalize_harness_name
        from onlywhen.harness.status_manager import update_harness_selection

        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body):
            return
        cfg_obj = ctx.config or ctx.load_effective_config()
        raw_prov = str(body.get("provider") or "").strip()
        norm = raw_prov if raw_prov.startswith("custom:") else normalize_harness_name(raw_prov)
        if norm != "auto" and not norm.startswith("custom:") and norm not in BUILT_IN_HARNESSES:
            req.send_json(400, {"ok": False, "error": f"unknown harness: {norm}"})
            return
        update_harness_selection(ctx.store, provider=norm)
        h_snap = ctx.build_harnesses_payload(cfg_obj)
        req.send_json(200, {"ok": True, "active": h_snap.get("active", norm), "harnesses_snapshot": h_snap})

    @router.post("/api/harnesses/model")
    def post_model(req: Request) -> None:
        from onlywhen.harness.status_manager import update_harness_selection

        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body):
            return
        cfg_obj = ctx.config or ctx.load_effective_config()
        name = str(body.get("name") or "").strip()
        model = str(body.get("model") or "").strip()
        reasoning = str(body.get("reasoning") or "").strip()
        if not name:
            req.send_json(400, {"ok": False, "error": "name is required"})
            return
        update_harness_selection(
            ctx.store,
            engine_name=name,
            model=model or None,
            reasoning=reasoning or None,
        )
        h_snap = ctx.build_harnesses_payload(cfg_obj)
        req.send_json(200, {"ok": True, "name": name, "model": model, "reasoning": reasoning, "harnesses_snapshot": h_snap})

    @router.post("/api/harnesses/visibility")
    def post_visibility(req: Request) -> None:
        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body):
            return
        cfg_obj = ctx.config or ctx.load_effective_config()
        name = str(body.get("name") or "").strip()
        visible = bool(body.get("visible", True))
        if not name:
            req.send_json(400, {"ok": False, "error": "name is required"})
            return
        ctx.store.update_meta(
            "harness_sidebar_visibility",
            lambda cur: {**(cur if isinstance(cur, dict) else {}), name: visible},
            default={},
        )
        h_snap = ctx.build_harnesses_payload(cfg_obj)
        req.send_json(200, {"ok": True, "name": name, "visible": visible, "harnesses_snapshot": h_snap})

    @router.post("/api/harnesses/refresh")
    def post_refresh(req: Request) -> None:
        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body):
            return
        cfg_obj = ctx.config or ctx.load_effective_config()
        target = str(body.get("name") or "").strip() or None
        h_snap = ctx.build_harnesses_payload(
            cfg_obj,
            refresh_models=True,
            target_engine=target,
            hydrate_path=target is None,
        )
        req.send_json(200, {"ok": True, "harnesses_snapshot": h_snap, **h_snap})

    @router.post("/api/harnesses/install")
    def post_install(req: Request) -> None:
        from onlywhen.harness.catalog import install_cli_engine

        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body, timeout=25.0):
            return
        cfg_obj = ctx.config or ctx.load_effective_config()
        name = str(body.get("name") or "").strip()

        def _on_installed() -> None:
            vm = dict(ctx.store.get("harness_sidebar_visibility") or {})
            vm[name] = True
            ctx.store.put("harness_sidebar_visibility", vm)

        code, resp = install_cli_engine(name, on_complete=_on_installed)
        if code == 200 and resp.get("status") == "done":
            _on_installed()
            resp["harnesses_snapshot"] = ctx.build_harnesses_payload(
                cfg_obj, refresh_models=True, target_engine=name
            )
        req.send_json(code, resp)

    @router.post("/api/harnesses/upgrade")
    def post_upgrade(req: Request) -> None:
        from onlywhen.harness.catalog import upgrade_cli_engine

        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body, timeout=180.0):
            return
        cfg_obj = ctx.config or ctx.load_effective_config()
        name = str(body.get("name") or "").strip()
        code, resp = upgrade_cli_engine(name)
        if code == 200 and resp.get("status") == "done":
            resp["harnesses_snapshot"] = ctx.build_harnesses_payload(
                cfg_obj, refresh_models=True, target_engine=name
            )
        req.send_json(code, resp)

    @router.post("/api/harnesses/auth/start")
    def post_auth_start(req: Request) -> None:
        from onlywhen.harness.catalog import start_engine_device_auth

        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body):
            return
        name = str(body.get("name") or "").strip()
        code, resp = start_engine_device_auth(name)
        req.send_json(code, resp)

    @router.post("/api/harnesses/auth/cancel")
    def post_auth_cancel(req: Request) -> None:
        from onlywhen.harness.catalog import cancel_engine_device_auth

        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body):
            return
        name = str(body.get("name") or "").strip()
        req.send_json(200, cancel_engine_device_auth(name))

    @router.post("/api/harnesses/auth/configure")
    def post_auth_configure(req: Request) -> None:
        from onlywhen.harness.catalog import configure_engine_credentials

        body = req.read_json()
        if _proxy_and_sync_snapshot(req, body):
            return
        cfg_obj = ctx.config or ctx.load_effective_config()
        name = str(body.get("name") or "").strip()
        code, resp = configure_engine_credentials(
            name,
            provider=str(body.get("provider") or ""),
            api_key=str(body.get("api_key") or ""),
            base_url=str(body.get("base_url") or ""),
            model=str(body.get("model") or ""),
        )
        if code == 200:
            resp["harnesses_snapshot"] = ctx.build_harnesses_payload(
                cfg_obj, refresh_models=True, target_engine=name
            )
        req.send_json(code, resp)
