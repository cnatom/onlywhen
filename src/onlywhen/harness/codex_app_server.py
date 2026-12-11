"""Persistent ``codex app-server`` JSON-RPC client for low-latency token streaming.

Mirrors T3 Code's ``CodexProvider`` approach: keeps a warm ``codex app-server``
process alive over stdio JSON-RPC so subsequent turns stream real
``item/agentMessage/delta`` tokens in ~1-2s instead of cold-starting
``codex exec`` (~15-28s with zero streaming).
"""

from __future__ import annotations

import atexit
import json
import logging
import queue
import subprocess
import threading
import time
from collections.abc import Callable
from typing import Any

from onlywhen.harness.base import HarnessError, subprocess_hidden_kwargs
from onlywhen.harness.shell_env import sync_system_proxy_env

log = logging.getLogger("onlywhen")

_POOL_LOCK = threading.Lock()
_POOL: dict[str, CodexAppServerClient] = {}


class CodexAppServerClient:
    """Thread-safe persistent JSON-RPC client wrapping a single ``codex app-server`` process."""

    def __init__(self, binary_path: str) -> None:
        self.binary_path = binary_path
        self._proc: subprocess.Popen[str] | None = None
        self._reader_thread: threading.Thread | None = None
        self._write_lock = threading.Lock()
        self._turn_lock = threading.Lock()
        self._req_lock = threading.Lock()
        self._next_id = 1
        self._pending: dict[int, tuple[threading.Event, dict[str, Any]]] = {}
        self._notif_queue: queue.Queue[dict[str, Any]] | None = None
        self._initialized = False
        self._closed = False
        self._cached_thread_key: tuple[str, str] | None = None
        self._cached_thread_id: str = ""

    def is_alive(self) -> bool:
        return self._proc is not None and self._proc.poll() is None and self._initialized

    def _ensure_started(self, *, timeout: float = 12.0) -> None:
        if self.is_alive():
            return
        self.close()
        self._closed = False
        sync_system_proxy_env()
        proc = subprocess.Popen(
            [self.binary_path, "app-server"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            **subprocess_hidden_kwargs(),
        )
        self._proc = proc
        self._reader_thread = threading.Thread(
            target=self._reader_loop,
            args=(proc,),
            name="owhen-codex-app-server-reader",
            daemon=True,
        )
        self._reader_thread.start()

        resp = self._request(
            "initialize",
            {"clientInfo": {"name": "onlywhen", "version": "0.3.0"}},
            timeout=timeout,
        )
        if resp.get("error"):
            self.close()
            raise HarnessError(f"codex app-server initialize failed: {resp['error']}")
        self._notify("initialized", {})
        self._initialized = True

    def _reader_loop(self, proc: subprocess.Popen[str]) -> None:
        try:
            assert proc.stdout is not None
            for raw in proc.stdout:
                line = raw.strip()
                if not line:
                    continue
                try:
                    msg = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if not isinstance(msg, dict):
                    continue
                if "id" in msg and "method" not in msg:
                    rid = msg.get("id")
                    with self._req_lock:
                        waiter = self._pending.pop(rid, None)
                    if waiter is not None:
                        ev, box = waiter
                        box["msg"] = msg
                        ev.set()
                else:
                    nq = self._notif_queue
                    if nq is not None:
                        nq.put(msg)
        except Exception:
            pass
        finally:
            # Wake all pending waiters on EOF/crash
            with self._req_lock:
                for ev, box in self._pending.values():
                    box["eof"] = True
                    ev.set()
                self._pending.clear()
            nq = self._notif_queue
            if nq is not None:
                nq.put({"_eof": True})

    def _send_raw(self, payload: dict[str, Any]) -> None:
        proc = self._proc
        if proc is None or proc.stdin is None or proc.poll() is not None:
            raise HarnessError("codex app-server process is not running")
        data = json.dumps(payload, ensure_ascii=False) + "\n"
        with self._write_lock:
            proc.stdin.write(data)
            proc.stdin.flush()

    def _notify(self, method: str, params: dict[str, Any]) -> None:
        self._send_raw({"jsonrpc": "2.0", "method": method, "params": params})

    def _request(self, method: str, params: dict[str, Any], *, timeout: float = 15.0) -> dict[str, Any]:
        ev = threading.Event()
        box: dict[str, Any] = {}
        with self._req_lock:
            rid = self._next_id
            self._next_id += 1
            self._pending[rid] = (ev, box)
        try:
            self._send_raw({"jsonrpc": "2.0", "id": rid, "method": method, "params": params})
        except Exception:
            with self._req_lock:
                self._pending.pop(rid, None)
            raise
        if not ev.wait(timeout=timeout):
            with self._req_lock:
                self._pending.pop(rid, None)
            raise HarnessError(f"codex app-server {method} timed out after {timeout:.0f}s")
        if box.get("eof"):
            raise HarnessError(f"codex app-server exited unexpectedly during {method}")
        return dict(box.get("msg") or {})

    def _ensure_thread(self, *, model: str, sandbox: str, timeout: float = 15.0) -> str:
        key = (model, sandbox)
        if self._cached_thread_key == key and self._cached_thread_id:
            return self._cached_thread_id
        params: dict[str, Any] = {
            "approvalPolicy": "never",
            "sandbox": sandbox or "read-only",
            "ephemeral": True,
        }
        if model:
            params["model"] = model
        resp = self._request("thread/start", params, timeout=timeout)
        if resp.get("error"):
            raise HarnessError(f"codex thread/start failed: {resp['error']}")
        tid = str(((resp.get("result") or {}).get("thread") or {}).get("id") or "").strip()
        if not tid:
            raise HarnessError("codex thread/start returned empty thread id")
        self._cached_thread_key = key
        self._cached_thread_id = tid
        return tid

    def run_turn(
        self,
        prompt: str,
        *,
        model: str = "",
        sandbox: str = "read-only",
        effort: str = "",
        timeout: float = 60.0,
        on_delta: Callable[[str], None] | None = None,
    ) -> str:
        """Execute a single turn on the warm app-server, streaming real token deltas."""
        with self._turn_lock:
            deadline = time.monotonic() + max(15.0, float(timeout))
            self._ensure_started(timeout=min(15.0, max(5.0, deadline - time.monotonic())))
            thread_id = self._ensure_thread(
                model=model,
                sandbox=sandbox,
                timeout=min(15.0, max(5.0, deadline - time.monotonic())),
            )

            nq: queue.Queue[dict[str, Any]] = queue.Queue()
            self._notif_queue = nq
            chunks: list[str] = []
            completed_fallback = ""
            turn_id = ""
            try:
                turn_params: dict[str, Any] = {
                    "threadId": thread_id,
                    "input": [{"type": "text", "text": prompt}],
                }
                if effort:
                    turn_params["effort"] = effort
                resp = self._request(
                    "turn/start",
                    turn_params,
                    timeout=min(15.0, max(5.0, deadline - time.monotonic())),
                )
                if resp.get("error"):
                    # Reset thread cache on stale thread error
                    self._cached_thread_id = ""
                    raise HarnessError(f"codex turn/start failed: {resp['error']}")
                turn_id = str(((resp.get("result") or {}).get("turn") or {}).get("id") or "")

                while True:
                    rem = deadline - time.monotonic()
                    if rem <= 0:
                        if turn_id:
                            try:
                                self._notify("turn/interrupt", {"threadId": thread_id, "turnId": turn_id})
                            except Exception:
                                pass
                        raise HarnessError(f"Codex timed out after {int(timeout)}s")
                    try:
                        ev = nq.get(timeout=min(0.5, rem))
                    except queue.Empty:
                        if not self.is_alive():
                            raise HarnessError("codex app-server exited mid-turn") from None
                        continue

                    if ev.get("_eof"):
                        raise HarnessError("codex app-server closed stream mid-turn")

                    method = str(ev.get("method") or "")
                    params = ev.get("params") if isinstance(ev.get("params"), dict) else {}
                    ev_tid = str(params.get("threadId") or "")
                    if ev_tid and ev_tid != thread_id:
                        continue

                    if method == "item/agentMessage/delta":
                        delta = str(params.get("delta") or "")
                        if delta:
                            chunks.append(delta)
                            if on_delta:
                                try:
                                    on_delta(delta)
                                except Exception:
                                    pass
                    elif method == "item/completed":
                        item = params.get("item") if isinstance(params.get("item"), dict) else {}
                        if str(item.get("type") or "") in ("agentMessage", "agent_message"):
                            txt = str(item.get("text") or "").strip()
                            if txt:
                                completed_fallback = txt
                    elif method == "turn/completed":
                        turn = params.get("turn") if isinstance(params.get("turn"), dict) else {}
                        status = str(turn.get("status") or "")
                        err_obj = turn.get("error")
                        if status == "failed" or err_obj:
                            msg = (
                                err_obj.get("message")
                                if isinstance(err_obj, dict) and err_obj.get("message")
                                else str(err_obj or "Codex turn failed")
                            )
                            raise HarnessError(str(msg)[:300])
                        break
            except Exception:
                # If the process died, clean up so next call restarts fresh
                if not self.is_alive():
                    self.close()
                raise
            finally:
                self._notif_queue = None

            final_text = "".join(chunks).strip() or completed_fallback.strip()
            if not final_text:
                raise HarnessError("Codex returned empty response")
            return final_text

    def close(self) -> None:
        self._closed = True
        self._initialized = False
        self._cached_thread_id = ""
        self._cached_thread_key = None
        proc = self._proc
        self._proc = None
        if proc is not None:
            try:
                if proc.stdin:
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.terminate()
                proc.wait(timeout=2)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def get_codex_app_server(binary_path: str) -> CodexAppServerClient:
    with _POOL_LOCK:
        client = _POOL.get(binary_path)
        if client is None:
            client = CodexAppServerClient(binary_path)
            _POOL[binary_path] = client
        return client


def shutdown_codex_app_servers() -> None:
    with _POOL_LOCK:
        clients = list(_POOL.values())
        _POOL.clear()
    for c in clients:
        try:
            c.close()
        except Exception:
            pass


atexit.register(shutdown_codex_app_servers)
