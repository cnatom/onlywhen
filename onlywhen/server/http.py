"""Zero-dependency HTTP request/response wrapper and declarative Router."""

from __future__ import annotations

import hmac
import html
import json
import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler
from typing import Any
from urllib.parse import parse_qs, urlparse

log = logging.getLogger("onlywhen")

_PROXY_HEADERS = ("x-forwarded-for", "cf-connecting-ip", "x-real-ip", "forwarded")

_ALLOWED_CORS_HOSTS = {"localhost", "127.0.0.1", "::1", "tauri.localhost"}


def _is_allowed_cors_origin(origin: str) -> bool:
    if not origin:
        return False
    try:
        parsed = urlparse(origin)
    except Exception:
        return False
    if parsed.scheme == "tauri":
        return parsed.hostname in (None, "", "localhost")
    if parsed.scheme in ("http", "https"):
        return parsed.hostname in _ALLOWED_CORS_HOSTS
    return False


class PayloadTooLargeError(ValueError):
    """Raised when an incoming JSON request exceeds its allowed size limit."""


def render_page(title: str, detail: str, *, ok: bool = True) -> bytes:
    accent = "#0a66c2" if ok else "#b91c1c"
    body = (
        '<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{html.escape(title)}</title></head>"
        '<body style="margin:0;padding:24px;background:#f5f6f8;'
        "font-family:-apple-system,'PingFang SC',sans-serif;\">"
        '<div style="max-width:480px;margin:32px auto;background:#fff;border:1px solid #e5e7eb;'
        f'border-radius:14px;padding:24px;border-top:4px solid {accent};">'
        f'<h2 style="margin:0 0 12px;font-size:19px;color:#111827;">{html.escape(title)}</h2>'
        f'<p style="margin:0;font-size:15px;line-height:1.6;color:#374151;">{html.escape(detail)}</p>'
        "</div></body></html>"
    )
    return body.encode("utf-8")


def is_direct_localhost(handler: BaseHTTPRequestHandler) -> bool:
    """Allow /ui and /api ONLY from direct loopback, never via public reverse tunnels."""
    if handler.client_address[0] not in ("127.0.0.1", "::1"):
        return False
    lower_headers = {k.lower() for k in handler.headers.keys()}
    return not any(h in lower_headers for h in _PROXY_HEADERS)


class Request:
    """Clean request/response adapter around stdlib BaseHTTPRequestHandler."""

    def __init__(self, handler: BaseHTTPRequestHandler, method: str) -> None:
        self._handler = handler
        self.method = method
        self.full_path = handler.path
        parsed = urlparse(handler.path)
        self.path = parsed.path
        self._query_raw = parsed.query
        self._query_cache: dict[str, list[str]] | None = None
        self._json_cache: dict[str, Any] | None = None

    @property
    def query(self) -> dict[str, list[str]]:
        if self._query_cache is None:
            self._query_cache = parse_qs(self._query_raw)
        return self._query_cache

    def query_param(self, key: str, default: str = "") -> str:
        vals = self.query.get(key)
        return (vals[0] if vals else default) or default

    def read_json(self, *, max_bytes: int = 262_144) -> dict[str, Any]:
        if self._json_cache is None:
            length = int(self._handler.headers.get("Content-Length") or 0)
            if length < 0:
                raise ValueError("invalid Content-Length")
            if length > max_bytes:
                raise PayloadTooLargeError(f"request body exceeds {max_bytes} bytes")
            raw = self._handler.rfile.read(length) if length > 0 else b"{}"
            parsed = json.loads(raw.decode("utf-8", errors="replace"))
            if not isinstance(parsed, dict):
                raise ValueError("JSON request body must be an object")
            self._json_cache = parsed
        return self._json_cache

    def _cors_headers(self) -> None:
        origin = str(self._handler.headers.get("Origin") or "")
        if _is_allowed_cors_origin(origin):
            self._handler.send_header("Access-Control-Allow-Origin", origin)
            self._handler.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
            self._handler.send_header("Access-Control-Allow-Headers", "Content-Type, Authorization")

    def send_bytes(self, status: int, content: bytes, content_type: str = "text/html; charset=utf-8") -> None:
        self._handler.send_response(status)
        self._cors_headers()
        self._handler.send_header("Content-Type", content_type)
        self._handler.send_header("Content-Length", str(len(content)))
        self._handler.end_headers()
        self._handler.wfile.write(content)

    def send_html(self, status: int, content: bytes) -> None:
        self.send_bytes(status, content, "text/html; charset=utf-8")

    def send_json(self, status: int, data: dict[str, Any]) -> None:
        raw = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_bytes(status, raw, "application/json; charset=utf-8")

    def send_redirect(self, location: str, status: int = 302) -> None:
        self._handler.send_response(status)
        self._handler.send_header("Location", location)
        self._handler.end_headers()

    def send_no_content(self) -> None:
        self._handler.send_response(204)
        self._cors_headers()
        self._handler.end_headers()

    def begin_sse(self) -> None:
        self._handler.send_response(200)
        self._cors_headers()
        self._handler.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self._handler.send_header("Cache-Control", "no-cache")
        self._handler.send_header("Connection", "keep-alive")
        self._handler.end_headers()

    def write_raw(self, data: bytes) -> None:
        self._handler.wfile.write(data)
        self._handler.wfile.flush()

    def require_local(self) -> bool:
        if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1":
            return True
        if not is_direct_localhost(self._handler):
            self.send_html(403, render_page("仅限本机访问", "本地控制台禁止通过公网隧道访问。", ok=False))
            return False
        return True

    def require_local_or_link(self, store: Any) -> bool:
        """Allow direct localhost OR authenticated remote paired client (Bearer link_secret)."""
        if os.environ.get("ONLYWHEN_SANDBOX_MODE") == "1" or is_direct_localhost(self._handler):
            return True
        link_cfg = store.get("link_pairing")
        expected = str(link_cfg.get("secret") or "") if isinstance(link_cfg, dict) else ""
        if not expected:
            self.send_json(403, {"ok": False, "error": "remote access requires `owhen link` pairing"})
            return False
        auth = str(self._handler.headers.get("Authorization") or "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else ""
        if not token or not hmac.compare_digest(token, expected):
            self.send_json(401, {"ok": False, "error": "invalid link token"})
            return False
        return True


RouteHandler = Callable[[Request], None]


@dataclass(frozen=True)
class _RouteEntry:
    handler: RouteHandler
    auth: str  # "local" | "local_or_link" | "public"


class Router:
    """Declarative HTTP router supporting exact and prefix routes with auth gates."""

    def __init__(self, store: Any) -> None:
        self._store = store
        self._exact: dict[tuple[str, str], _RouteEntry] = {}
        self._prefixes: dict[str, list[tuple[str, _RouteEntry]]] = {"GET": [], "POST": []}
        self._get_fallback: RouteHandler | None = None

    def get(self, path: str, *, auth: str = "local") -> Callable[[RouteHandler], RouteHandler]:
        def _deco(fn: RouteHandler) -> RouteHandler:
            self._exact[("GET", path)] = _RouteEntry(fn, auth)
            return fn

        return _deco

    def post(self, path: str, *, auth: str = "local") -> Callable[[RouteHandler], RouteHandler]:
        def _deco(fn: RouteHandler) -> RouteHandler:
            self._exact[("POST", path)] = _RouteEntry(fn, auth)
            return fn

        return _deco

    def get_prefix(self, prefix: str, *, auth: str = "local") -> Callable[[RouteHandler], RouteHandler]:
        def _deco(fn: RouteHandler) -> RouteHandler:
            self._prefixes["GET"].append((prefix, _RouteEntry(fn, auth)))
            return fn

        return _deco

    def post_prefix(self, prefix: str, *, auth: str = "local") -> Callable[[RouteHandler], RouteHandler]:
        def _deco(fn: RouteHandler) -> RouteHandler:
            self._prefixes["POST"].append((prefix, _RouteEntry(fn, auth)))
            return fn

        return _deco

    def set_get_fallback(self, fn: RouteHandler) -> None:
        self._get_fallback = fn

    def _check_auth(self, req: Request, auth: str) -> bool:
        if auth == "public":
            return True
        if auth == "local_or_link":
            return req.require_local_or_link(self._store)
        return req.require_local()

    def _match(self, method: str, path: str) -> _RouteEntry | None:
        exact = self._exact.get((method, path))
        if exact is not None:
            return exact
        for prefix, entry in self._prefixes.get(method, ()):
            if path.startswith(prefix):
                return entry
        return None

    def dispatch(self, req: Request) -> None:
        if req.method == "POST" and not req.path.startswith("/api/"):
            req.send_json(404, {"ok": False, "error": "not found"})
            return

        entry = self._match(req.method, req.path)
        if entry is None:
            if req.method == "GET" and self._get_fallback is not None:
                self._get_fallback(req)
                return
            if req.method == "POST":
                if not req.require_local():
                    return
                req.send_json(404, {"ok": False, "error": "unknown api endpoint"})
                return
            req.send_html(404, render_page("未找到页面", "路径无效。", ok=False))
            return

        if not self._check_auth(req, entry.auth):
            return

        started = time.monotonic()
        try:
            entry.handler(req)
        except PayloadTooLargeError as exc:
            req.send_json(413, {"ok": False, "error": str(exc)})
        except json.JSONDecodeError as exc:
            req.send_json(400, {"ok": False, "error": f"invalid json: {exc}"})
        except ValueError as exc:
            req.send_json(400, {"ok": False, "error": str(exc)})
        except Exception as exc:
            log.exception("http_route_error method=%s path=%s", req.method, req.path)
            if req.path.startswith("/api/"):
                req.send_json(500, {"ok": False, "error": f"{type(exc).__name__}: {exc}"})
            else:
                req.send_html(500, render_page("服务内部错误", str(exc), ok=False))
        finally:
            elapsed_ms = (time.monotonic() - started) * 1000.0
            if elapsed_ms >= 500.0:
                log.info("http_slow_request method=%s path=%s ms=%.1f", req.method, req.path, elapsed_ms)
