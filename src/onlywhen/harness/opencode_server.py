"""Persistent ``opencode serve`` v2 HTTP + SSE client for low-latency token streaming.

Mirrors T3 Code's ``OpenCode2Server`` + ``OpenCode2Client``:
- Spawns a private ``opencode serve`` process on a random localhost port with an
  in-memory random ``OPENCODE_PASSWORD`` (HTTP Basic Auth user ``opencode``).
- Maintains a persistent SSE subscriber on ``GET /api/event`` and reuses a warm
  session, streaming ``session.text.delta`` events in real time.
- Cleans up cleanly on process exit via ``atexit`` and falls back gracefully if
  the host runs an older OpenCode 1.x CLI.
"""

from __future__ import annotations

import atexit
import base64
import json
import logging
import os
import queue
import secrets
import socket
import subprocess
import threading
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from typing import Any

from onlywhen.harness.base import HarnessError, subprocess_hidden_kwargs
from onlywhen.harness.shell_env import sync_system_proxy_env

log = logging.getLogger("onlywhen")

_POOL_LOCK = threading.Lock()
_POOL: dict[str, OpenCodeServerClient] = {}
_LOCAL_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _pick_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _split_model_ref(model: str) -> tuple[str, str] | None:
    cleaned = (model or "").strip()
    if "/" not in cleaned:
        return None
    prov, mid = cleaned.split("/", 1)
    prov, mid = prov.strip(), mid.strip()
    if not prov or not mid:
        return None
    return prov, mid


class OpenCodeServerClient:
    """Thread-safe persistent client wrapping a managed ``opencode serve`` v2 process."""

    def __init__(self, binary_path: str, *, external_url: str = "") -> None:
        self.binary_path = binary_path
        self.external_url = (external_url or "").strip().rstrip("/")
        self._proc: subprocess.Popen[bytes] | None = None
        self._base_url: str = self.external_url
        self._auth_header: str = ""
        self._ready = False
        self._turn_lock = threading.Lock()
        self._sse_thread: threading.Thread | None = None
        self._sse_stop = threading.Event()
        self._sse_connected = threading.Event()
        self._active_queue: queue.Queue[dict[str, Any]] | None = None
        self._session_id: str = ""
        self._current_model: str = ""

    def is_alive(self) -> bool:
        if self.external_url:
            return self._ready
        return self._proc is not None and self._proc.poll() is None and self._ready

    def _http_json(
        self,
        method: str,
        path: str,
        body: dict[str, Any] | None = None,
        *,
        timeout: float = 10.0,
    ) -> tuple[int, Any]:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
        headers = {"Accept": "application/json"}
        if data is not None:
            headers["Content-Type"] = "application/json"
        if self._auth_header:
            headers["Authorization"] = self._auth_header
        req = urllib.request.Request(self._base_url + path, data=data, method=method, headers=headers)
        try:
            with _LOCAL_OPENER.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace").strip()
                return resp.status, (json.loads(raw) if raw else None)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:240]
            except Exception:
                pass
            raise HarnessError(f"OpenCode server HTTP {exc.code} on {path}: {err_body}") from exc

    def _ensure_started(self, *, timeout: float = 12.0) -> None:
        if self.is_alive() and self._sse_connected.is_set():
            return
        if not self.is_alive():
            self.close()
            self._sse_stop.clear()
            self._sse_connected.clear()
            sync_system_proxy_env()
            if not self.external_url:
                port = _pick_free_port()
                pw = secrets.token_urlsafe(24)
                env = {**os.environ, "OPENCODE_PASSWORD": pw}
                env.pop("OPENCODE_SERVER_PASSWORD", None)
                self._base_url = f"http://127.0.0.1:{port}"
                self._auth_header = "Basic " + base64.b64encode(f"opencode:{pw}".encode()).decode()
                self._proc = subprocess.Popen(
                    [self.binary_path, "serve", "--hostname", "127.0.0.1", "--port", str(port)],
                    stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    env=env,
                    **subprocess_hidden_kwargs(),
                )
            else:
                self._base_url = self.external_url
                self._auth_header = ""

            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                if self._proc is not None and self._proc.poll() is not None:
                    raise HarnessError("opencode serve exited prematurely")
                try:
                    st, info = self._http_json("GET", "/api/info", timeout=1.5)
                    if st == 200 and isinstance(info, dict):
                        self._ready = True
                        break
                except Exception:
                    time.sleep(0.2)
            if not self._ready:
                self.close()
                raise HarnessError("opencode serve did not become ready in time")

        if not self._sse_connected.is_set():
            self._sse_stop.clear()
            self._sse_thread = threading.Thread(
                target=self._sse_loop,
                name="owhen-opencode-sse",
                daemon=True,
            )
            self._sse_thread.start()
            if not self._sse_connected.wait(timeout=5.0):
                raise HarnessError("opencode serve SSE stream did not connect")

    def _sse_loop(self) -> None:
        while not self._sse_stop.is_set() and self.is_alive():
            headers = {"Accept": "text/event-stream"}
            if self._auth_header:
                headers["Authorization"] = self._auth_header
            req = urllib.request.Request(self._base_url + "/api/event", headers=headers)
            try:
                with _LOCAL_OPENER.open(req, timeout=65.0) as resp:
                    self._sse_connected.set()
                    for raw in resp:
                        if self._sse_stop.is_set():
                            return
                        line = raw.decode("utf-8", errors="replace").strip()
                        if not line.startswith("data:"):
                            continue
                        try:
                            ev = json.loads(line[5:].strip())
                        except json.JSONDecodeError:
                            continue
                        if isinstance(ev, dict):
                            q = self._active_queue
                            if q is not None:
                                q.put(ev)
            except Exception:
                self._sse_connected.clear()
                if self._sse_stop.is_set() or not self.is_alive():
                    break
                time.sleep(0.5)
        q = self._active_queue
        if q is not None:
            q.put({"_eof": True})

    def _ensure_session(self, *, model: str, timeout: float = 10.0) -> str:
        if not self._session_id:
            _, sess = self._http_json("POST", "/api/session", {}, timeout=timeout)
            sid = str(((sess or {}).get("data") or {}).get("id") or (sess or {}).get("id") or "").strip()
            if not sid:
                raise HarnessError("opencode POST /api/session returned empty session id")
            self._session_id = sid
            self._current_model = ""

        if model and model != self._current_model:
            ref = _split_model_ref(model)
            if ref is not None:
                prov, mid = ref
                self._http_json(
                    "POST",
                    f"/api/session/{self._session_id}/model",
                    {"model": {"providerID": prov, "id": mid}},
                    timeout=timeout,
                )
                self._current_model = model
        return self._session_id

    def run_turn(
        self,
        prompt: str,
        *,
        model: str = "",
        timeout: float = 60.0,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        """Send a prompt to the warm OpenCode v2 server and stream ``session.text.delta``."""
        with self._turn_lock:
            deadline = time.monotonic() + max(15.0, float(timeout))
            self._ensure_started(timeout=min(12.0, max(4.0, deadline - time.monotonic())))
            sid = self._ensure_session(
                model=model,
                timeout=min(10.0, max(4.0, deadline - time.monotonic())),
            )

            ev_q: queue.Queue[dict[str, Any]] = queue.Queue()
            self._active_queue = ev_q
            chunks: list[str] = []
            ended_fallback = ""
            try:
                self._http_json(
                    "POST",
                    f"/api/session/{sid}/prompt",
                    {"text": prompt},
                    timeout=min(12.0, max(4.0, deadline - time.monotonic())),
                )

                while True:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        raise HarnessError(f"OpenCode timed out after {int(timeout)}s")
                    try:
                        ev = ev_q.get(timeout=min(0.5, rem))
                    except queue.Empty:
                        if not self.is_alive():
                            raise HarnessError("opencode serve exited mid-turn") from None
                        continue

                    if ev.get("_eof"):
                        raise HarnessError("opencode serve SSE stream closed mid-turn")

                    etype = str(ev.get("type") or "")
                    data = ev.get("data") if isinstance(ev.get("data"), dict) else {}
                    ev_sid = str(data.get("sessionID") or "")
                    if ev_sid and ev_sid != sid:
                        continue

                    if etype == "session.text.delta":
                        delta = str(data.get("delta") or data.get("text") or "")
                        if delta:
                            chunks.append(delta)
                            if on_delta:
                                try:
                                    on_delta(delta)
                                except Exception:
                                    pass
                    elif etype == "session.text.ended":
                        txt = str(data.get("text") or "").strip()
                        if txt:
                            ended_fallback = txt
                    elif etype == "session.execution.succeeded":
                        break
                    elif etype in ("session.execution.failed", "session.execution.interrupted"):
                        err_obj = data.get("error")
                        msg = (
                            err_obj.get("message")
                            if isinstance(err_obj, dict) and err_obj.get("message")
                            else str(err_obj or f"OpenCode {etype}")
                        )
                        raise HarnessError(str(msg)[:300])
            except Exception:
                if not self.is_alive():
                    self.close()
                raise
            finally:
                self._active_queue = None

            final_text = "".join(chunks).strip() or ended_fallback.strip()
            if not final_text:
                raise HarnessError("OpenCode returned empty response")
            return final_text

    def close(self) -> None:
        self._sse_stop.set()
        self._sse_connected.clear()
        self._ready = False
        self._session_id = ""
        self._current_model = ""
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def get_opencode_server(binary_path: str, *, external_url: str = "") -> OpenCodeServerClient:
    key = f"{binary_path}|{external_url}"
    with _POOL_LOCK:
        client = _POOL.get(key)
        if client is None:
            client = OpenCodeServerClient(binary_path, external_url=external_url)
            _POOL[key] = client
        return client


def shutdown_opencode_servers() -> None:
    with _POOL_LOCK:
        clients = list(_POOL.values())
        _POOL.clear()
    for c in clients:
        try:
            c.close()
        except Exception:
            pass


atexit.register(shutdown_opencode_servers)
