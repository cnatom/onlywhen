"""Reference OnlyWhen plugin package: multi-account WeChat with its own Web UI.

Demonstrates the full OnlyWhen plugin contract:
  - Declarative metadata (``label``, ``subtitle``, ``directions``, ``config_mode``)
  - Live multi-account status (``get_accounts``)
  - AI-Native prompt-based setup (``get_setup_prompt``)
  - Plugin-owned static UI directory (``get_ui_dir`` -> ``ui/index.html``)
  - Scoped plugin API handler (``handle_api`` -> ``/api/plugins/wechat/<action>``)
"""

from __future__ import annotations

import datetime as dt
import json
import logging
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path
from typing import Any

from tomcat.core.store import Store
from tomcat.plugins.wechat.reader import (
    WeChatSourceScanner,
    discover_wechat_account_dirs,
    import_key_file,
    probe_wechat_source,
)

log = logging.getLogger("onlywhen.plugin.wechat")

SIGNAL_WORDS = (
    "明天", "后天", "今天", "今晚", "下周", "本周", "截止", "ddl", "deadline",
    "会议", "开会", "评审", "汇报", "提交", "审批", "报销", "出差", "请假",
    "提醒", "帮我", "麻烦", "尽快", "确认", "回复", "发我", "地址", "几点",
    "安排", "约", "材料", "签字", "盖章", "合同", "付款", "发票", "体检", "考试",
)

URGENT_SELF_MENTION = re.compile(
    r"^\s*(?:[@＠]我[\s，,:：]+(?:紧急|加急)|(?:紧急|加急)\s*[@＠]我)(?=$|[\s，,:：！!])"
)


WECHAT_SKILL_URL = "https://raw.githubusercontent.com/cnatom/onlywhen/main/src/tomcat/plugins/wechat/SKILL.md"


def build_wechat_setup_prompt(
    ingest_url: str = "",
    *,
    accounts: list[dict[str, Any]] | None = None,
) -> str:
    """Return a single-sentence AI-Native setup prompt backed by the online plugin SKILL.md."""
    del ingest_url, accounts
    return f"请阅读 {WECHAT_SKILL_URL} ，帮我把当前设备的微信账号接入 OnlyWhen。"


def _plugin_data_dir(store: Store, home: Path | None = None) -> Path:
    if home is not None:
        return Path(home) / "plugins" / "wechat"
    p = Path(store.path)
    if p.parent.name == "userdata":
        return p.parent.parent / "plugins" / "wechat"
    return p.parent / "plugins" / "wechat"


def _plugin_keys_dir(store: Store, home: Path | None = None) -> Path:
    return _plugin_data_dir(store, home) / "keys"


def _plugin_runtime_dir(store: Store, home: Path | None = None) -> Path:
    return _plugin_data_dir(store, home) / "runtime"


def _list_plugin_keys(keys_dir: Path) -> list[dict[str, str]]:
    if not keys_dir.is_dir():
        return []
    out: list[dict[str, str]] = []
    for p in sorted(keys_dir.glob("*.json")):
        if p.is_file():
            out.append({"account": p.stem, "key_file": str(p.resolve())})
    return out


def upsert_wechat_account(
    store: Store,
    *,
    account_id: str,
    label: str = "",
    device: str = "",
    enabled: bool | None = None,
    db_dir: str | None = None,
    key_file: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Create or update a registered WeChat account (control-plane write)."""
    aid = account_id.strip()
    if not aid:
        raise ValueError("账号标识不能为空")
    raw = store.get("wechat_accounts")
    reg = dict(raw) if isinstance(raw, dict) else {}
    prev = dict(reg.get(aid) or {})
    entry: dict[str, Any] = {
        "id": aid,
        "label": label.strip() or prev.get("label") or aid,
        "device": device.strip() or prev.get("device") or "",
        "enabled": prev.get("enabled", True) if enabled is None else bool(enabled),
        "last_seen": float(prev.get("last_seen") or 0.0),
        "count": int(prev.get("count") or 0),
    }
    final_db_dir = prev.get("db_dir", "") if db_dir is None else db_dir.strip()
    final_key_file = prev.get("key_file", "") if key_file is None else key_file.strip()
    final_db_path = prev.get("db_path", "") if db_path is None else db_path.strip()
    if final_db_dir:
        entry["db_dir"] = final_db_dir
    if final_key_file:
        entry["key_file"] = final_key_file
    if final_db_path:
        entry["db_path"] = final_db_path
    reg[aid] = entry
    store.put("wechat_accounts", reg)
    # Clean up legacy tombstone key if present
    if store.get("wechat_deleted_accounts") is not None:
        store.put("wechat_deleted_accounts", [])
    return entry


def delete_wechat_account(store: Store, account_id: str) -> bool:
    """Hard-delete a WeChat account from the allowlist store."""
    aid = account_id.strip()
    if not aid:
        return False
    raw = store.get("wechat_accounts")
    reg = dict(raw) if isinstance(raw, dict) else {}
    reg.pop(aid, None)
    store.put("wechat_accounts", reg)
    # Clean up legacy tombstone key if present
    if store.get("wechat_deleted_accounts") is not None:
        store.put("wechat_deleted_accounts", [])
    return True


def is_wechat_account_enabled(store: Store, account_id: str) -> bool:
    """Fail-closed allowlist check: only explicitly registered and enabled accounts pass."""
    aid = (account_id or "default").strip() or "default"
    raw = store.get("wechat_accounts")
    if not isinstance(raw, dict):
        return False
    info = raw.get(aid)
    if not isinstance(info, dict):
        return False
    return info.get("enabled", True) is not False


def record_wechat_account_seen(
    store: Store,
    *,
    account_id: str = "default",
    label: str = "",
    device: str = "",
    now: float | None = None,
) -> dict[str, Any] | None:
    """Update live telemetry for an already-registered WeChat account (never resurrects deleted ones)."""
    ts = time.time() if now is None else now
    aid = (account_id or "default").strip() or "default"
    raw = store.get("wechat_accounts")
    if not isinstance(raw, dict) or not isinstance(raw.get(aid), dict):
        return None
    reg = dict(raw)
    prev = dict(reg[aid])
    entry = {
        "id": aid,
        "label": label.strip() or prev.get("label") or ("个人号" if aid == "personal" else "工作号" if aid == "work" else aid),
        "device": device.strip() or prev.get("device") or "",
        "enabled": prev.get("enabled", True) is not False,
        "last_seen": ts,
        "count": int(prev.get("count") or 0) + 1,
    }
    for k in ("db_dir", "key_file", "db_path"):
        if prev.get(k):
            entry[k] = prev[k]
    reg[aid] = entry
    store.put("wechat_accounts", reg)
    return entry


def list_wechat_accounts(
    store: Store,
    plugin_cfg: dict[str, Any] | None = None,
    *,
    now: float | None = None,
) -> list[dict[str, Any]]:
    """Aggregate configured and live-seen WeChat accounts with online/stale status."""
    ts = time.time() if now is None else now
    cfg = plugin_cfg or {}
    merged: dict[str, dict[str, Any]] = {}

    for item in cfg.get("accounts") or []:
        if not isinstance(item, dict):
            continue
        aid = str(item.get("id") or item.get("name") or "default").strip() or "default"
        dbp = str(item.get("db_path") or "").strip()
        mtime = 0.0
        if dbp:
            p = Path(dbp).expanduser()
            if p.is_file():
                mtime = p.stat().st_mtime
        merged[aid] = {
            "id": aid,
            "label": str(item.get("label") or aid),
            "device": str(item.get("device") or ""),
            "db_path": dbp,
            "last_seen": mtime,
            "count": 0,
        }

    if not merged and cfg.get("db_path"):
        dbp = str(cfg.get("db_path") or "").strip()
        p = Path(dbp).expanduser()
        mtime = p.stat().st_mtime if p.is_file() else 0.0
        merged["default"] = {
            "id": "default",
            "label": str(cfg.get("label") or "本地微信桥接"),
            "device": str(cfg.get("device") or ""),
            "db_path": dbp,
            "last_seen": mtime,
            "count": 0,
        }

    raw = store.get("wechat_accounts")
    if isinstance(raw, dict):
        for aid, info in raw.items():
            if not isinstance(info, dict):
                continue
            cur = merged.get(
                aid,
                {"id": aid, "label": aid, "device": "", "db_path": "", "enabled": True, "last_seen": 0.0, "count": 0},
            )
            cur["label"] = str(info.get("label") or cur["label"])
            if info.get("device"):
                cur["device"] = str(info.get("device"))
            if "enabled" in info:
                cur["enabled"] = bool(info["enabled"])
            for k in ("db_dir", "key_file", "db_path"):
                if info.get(k):
                    cur[k] = str(info[k])
            cur["last_seen"] = max(float(cur.get("last_seen") or 0.0), float(info.get("last_seen") or 0.0))
            cur["count"] = max(int(cur.get("count") or 0), int(info.get("count") or 0))
            merged[aid] = cur

    out: list[dict[str, Any]] = []
    for aid, info in merged.items():
        last_seen = float(info.get("last_seen") or 0.0)
        age = (ts - last_seen) if last_seen > 0 else 1e9
        if last_seen <= 0:
            status = "pending"
            seen_text = "等待消息"
        elif age < 900:
            status = "online"
            seen_text = "刚刚活跃" if age < 120 else f"{int(age // 60)} 分钟前"
        elif age < 3600:
            status = "idle"
            seen_text = f"{int(age // 60)} 分钟前"
        elif age < 86400:
            status = "idle"
            seen_text = f"{max(1, int(age // 3600))} 小时前"
        else:
            status = "stale"
            seen_text = dt.datetime.fromtimestamp(last_seen).strftime("%m-%d %H:%M")
        out.append(
            {
                "id": aid,
                "label": info["label"],
                "device": info.get("device") or "",
                "enabled": info.get("enabled", True) is not False,
                "status": status,
                "last_seen_text": seen_text,
                "last_seen": last_seen,
                "count": int(info.get("count") or 0),
                "has_local_source": bool((info.get("db_dir") and info.get("key_file")) or info.get("db_path")),
            }
        )
    return out


class WeChatPlugin:
    name = "wechat"
    label = "微信"
    subtitle = "多设备聊天记录接入与实时监听"
    tier = "3RD-PARTY"
    directions = ("INPUT", "OUTPUT")
    config_mode = "prompt"
    deterministic_kinds: frozenset[str] = frozenset()

    def __init__(self) -> None:
        self._watcher_lock = threading.Lock()
        self._watcher_stop = threading.Event()
        self._watcher_thread: threading.Thread | None = None
        self._watcher_scanners: dict[str, WeChatSourceScanner] = {}
        self._watcher_last_error: str = ""
        self._watcher_ingest_url: str = ""

    def _has_enabled_local_sources(self, store: Store) -> bool:
        raw = store.get("wechat_accounts")
        if not isinstance(raw, dict):
            return False
        for info in raw.values():
            if not isinstance(info, dict):
                continue
            if info.get("enabled", True) is False:
                continue
            if info.get("db_dir") and info.get("key_file"):
                return True
        return False

    def _is_watcher_running(self) -> bool:
        with self._watcher_lock:
            return self._watcher_thread is not None and self._watcher_thread.is_alive()

    def _ensure_watcher(self, store: Store, ingest_url: str = "") -> bool:
        if ingest_url:
            self._watcher_ingest_url = ingest_url
        if not self._has_enabled_local_sources(store):
            self._stop_watcher()
            return False
        with self._watcher_lock:
            if self._watcher_thread is not None and self._watcher_thread.is_alive():
                return True
            self._watcher_stop.clear()
            t = threading.Thread(
                target=self._watcher_loop,
                args=(store,),
                name="onlywhen-wechat-watcher",
                daemon=True,
            )
            self._watcher_thread = t
            t.start()
            return True

    def _stop_watcher(self) -> None:
        with self._watcher_lock:
            self._watcher_stop.set()
            t = self._watcher_thread
            self._watcher_thread = None
            self._watcher_scanners.clear()
        if t is not None and t.is_alive() and t is not threading.current_thread():
            t.join(timeout=2.0)

    def _watcher_loop(self, store: Store) -> None:
        while not self._watcher_stop.is_set():
            try:
                installed = store.get("installed_plugins")
                if isinstance(installed, list) and self.name not in installed:
                    break
                if not self._has_enabled_local_sources(store):
                    break
                switches = store.get("input_switches")
                if not (isinstance(switches, dict) and switches.get(self.name) is False):
                    self._poll_local_accounts_once(store)
            except Exception as exc:
                self._watcher_last_error = str(exc)
                log.debug("wechat watcher tick error: %s", exc)
            self._watcher_stop.wait(5.0)
        with self._watcher_lock:
            if self._watcher_thread is threading.current_thread():
                self._watcher_thread = None

    def _poll_local_accounts_once(self, store: Store) -> None:
        raw = store.get("wechat_accounts")
        if not isinstance(raw, dict):
            return
        rt_dir = _plugin_runtime_dir(store)
        active_ids: set[str] = set()
        for aid, info in raw.items():
            if not isinstance(info, dict) or info.get("enabled", True) is False:
                continue
            db_dir = str(info.get("db_dir") or "").strip()
            key_file = str(info.get("key_file") or "").strip()
            if not db_dir or not key_file:
                continue
            active_ids.add(aid)
            scanner = self._watcher_scanners.get(aid)
            if scanner is None or scanner.db_dir != db_dir or scanner.key_file != key_file:
                scanner = WeChatSourceScanner(
                    account_id=aid,
                    db_dir=db_dir,
                    key_file=key_file,
                    state_file=rt_dir / f"state_{aid}.json",
                )
                self._watcher_scanners[aid] = scanner
            try:
                msgs = scanner.poll()
            except Exception as exc:
                self._watcher_last_error = f"{aid}: {exc}"
                log.debug("wechat scan failed for %s: %s", aid, exc)
                continue
            self._watcher_last_error = ""
            for msg in msgs:
                self._dispatch_watched_message(
                    store,
                    account_id=aid,
                    label=str(info.get("label") or aid),
                    device=str(info.get("device") or ""),
                    msg=msg,
                )
        for stale in list(self._watcher_scanners.keys()):
            if stale not in active_ids:
                self._watcher_scanners.pop(stale, None)

    def _dispatch_watched_message(
        self,
        store: Store,
        *,
        account_id: str,
        label: str,
        device: str,
        msg: dict[str, Any],
    ) -> None:
        payload = {
            "source": "wechat",
            "account": account_id,
            "account_label": label,
            "device": device,
            "chat": str(msg.get("chat") or ""),
            "sender": str(msg.get("sender") or ""),
            "text": str(msg.get("text") or ""),
            "is_self": bool(msg.get("is_self")),
        }
        url = self._watcher_ingest_url
        if url:
            try:
                req = urllib.request.Request(
                    url,
                    data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                    headers={"Content-Type": "application/json"},
                    method="POST",
                )
                with urllib.request.urlopen(req, timeout=8) as resp:
                    resp.read()
                return
            except Exception as exc:
                log.debug("wechat watcher http ingest fallback (%s): %s", url, exc)
        now_ts = time.time()
        if self.on_event_ingest(payload, store=store, now=now_ts):
            store.enqueue(f"rt:wechat:{int(now_ts * 1000)}", "wechat", payload, now=now_ts)

    def get_ui_dir(self) -> Path:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            frozen = Path(meipass) / "tomcat" / "plugins" / "wechat" / "ui"
            if frozen.is_dir():
                return frozen
        return Path(__file__).resolve().parent / "ui"

    def get_skill_path(self) -> Path:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            frozen = Path(meipass) / "tomcat" / "plugins" / "wechat" / "SKILL.md"
            if frozen.is_file():
                return frozen
        return Path(__file__).resolve().parent / "SKILL.md"

    def get_accounts(self, store: Store, plugin_cfg: dict[str, Any]) -> list[dict[str, Any]]:
        return list_wechat_accounts(store, plugin_cfg)

    def get_setup_prompt(self, ingest_url: str, store: Store, plugin_cfg: dict[str, Any]) -> str:
        return build_wechat_setup_prompt(ingest_url, accounts=self.get_accounts(store, plugin_cfg))

    def handle_api(
        self,
        action: str,
        method: str,
        body: dict[str, Any],
        ctx: dict[str, Any],
    ) -> tuple[int, dict[str, Any]]:
        """Plugin-owned API endpoints mounted at ``/api/plugins/wechat/<action>``."""
        if action == "config" and method == "GET":
            ingest_url = str(ctx.get("ingest_url") or "http://127.0.0.1:18790/api/events/ingest")
            self._ensure_watcher(ctx["store"], ingest_url=ingest_url)
            accounts = ctx.get("accounts")
            if not isinstance(accounts, list):
                accounts = self.get_accounts(ctx["store"], ctx.get("plugin_cfg") or {})
            outs = ctx.get("outputs") or []
            wx_out = next((o for o in outs if o.get("name") == "weixin"), None)
            rem_ch = ctx.get("remote_channels") or {}
            rem_wx_ok = bool((rem_ch.get("wechat") or {}).get("configured"))
            out_configured = bool((wx_out or {}).get("configured")) or rem_wx_ok
            out_enabled = bool((wx_out or {}).get("enabled"))
            return 200, {
                "ok": True,
                "ingest_url": ingest_url,
                "accounts": accounts,
                "setup_prompt": build_wechat_setup_prompt(ingest_url, accounts=accounts),
                "skill_url": WECHAT_SKILL_URL,
                "local_skill_url": "/plugins/wechat/skill.md",
                "input_enabled": bool(ctx.get("input_enabled", True)),
                "output_enabled": out_enabled,
                "output_configured": out_configured,
                "focus": ctx.get("focus") or {},
                "pet_mode": str(ctx.get("pet_mode") or "silent"),
                "watcher_running": self._is_watcher_running(),
            }
        if action == "watcher/status" and method == "GET":
            ingest_url = str(ctx.get("ingest_url") or "http://127.0.0.1:18790/api/events/ingest")
            running = self._ensure_watcher(ctx["store"], ingest_url=ingest_url)
            return 200, {
                "ok": True,
                "watcher_running": running,
                "last_error": self._watcher_last_error,
            }
        if action == "accounts/save" and method == "POST":
            aid = str(body.get("id") or "").strip()
            label = str(body.get("label") or "").strip()
            device = str(body.get("device") or "").strip()
            enabled = body.get("enabled")
            db_dir = body.get("db_dir")
            key_file = body.get("key_file")
            db_path = body.get("db_path")
            if not aid:
                return 400, {"ok": False, "error": "缺少账号标识"}
            entry = upsert_wechat_account(
                ctx["store"],
                account_id=aid,
                label=label,
                device=device,
                enabled=None if enabled is None else bool(enabled),
                db_dir=None if db_dir is None else str(db_dir),
                key_file=None if key_file is None else str(key_file),
                db_path=None if db_path is None else str(db_path),
            )
            ingest_url = str(ctx.get("ingest_url") or "http://127.0.0.1:18790/api/events/ingest")
            watcher_running = self._ensure_watcher(ctx["store"], ingest_url=ingest_url)
            relay_fn = ctx.get("relay_control")
            if callable(relay_fn):
                relay_fn("wechat_account_save", {"id": aid, "label": entry["label"], "device": entry["device"]})
            return 200, {"ok": True, "account": entry, "watcher_running": watcher_running}
        if action == "accounts/delete" and method == "POST":
            aid = str(body.get("id") or "").strip()
            if not aid:
                return 400, {"ok": False, "error": "id is required"}
            delete_wechat_account(ctx["store"], aid)
            self._watcher_scanners.pop(aid, None)
            state_file = _plugin_runtime_dir(ctx["store"]) / f"state_{aid}.json"
            if state_file.is_file():
                try:
                    state_file.unlink()
                except OSError:
                    pass
            if not self._has_enabled_local_sources(ctx["store"]):
                self._stop_watcher()
            comp = ctx.get("companion_engine")
            if comp is not None and callable(getattr(comp, "get_status", None)) and callable(getattr(comp, "set_focus", None)):
                try:
                    st = comp.get_status()
                    if isinstance(st, dict) and str(st.get("focus_account") or "").strip() == aid:
                        comp.set_focus("", paused=False)
                except Exception:
                    pass
            relay_fn = ctx.get("relay_control")
            if callable(relay_fn):
                relay_fn("wechat_account_delete", {"id": aid})
            return 200, {"ok": True, "id": aid}
        if action == "install" and method == "POST":
            pkg = str(body.get("package") or "").strip()
            if not pkg or any(ch in pkg for ch in (";", "&", "|", "`", "$", "\n")):
                return 400, {"ok": False, "error": "请输入有效的插件包名或 Git 仓库地址"}
            uv_bin = shutil.which("uv")
            cmd = (
                [uv_bin, "pip", "install", "--python", sys.executable, pkg]
                if uv_bin
                else [sys.executable, "-m", "pip", "install", pkg]
            )
            proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180)
            return (200 if proc.returncode == 0 else 400), {
                "ok": proc.returncode == 0,
                "output": (proc.stdout or proc.stderr or "").strip()[-400:],
            }
        return 404, {"ok": False, "error": f"unknown wechat plugin action: {action}"}

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool:
        if not plugin_cfg.get("enabled", False):
            return False
        return bool(plugin_cfg.get("db_path") or plugin_cfg.get("accounts"))

    def _iter_db_sources(self, plugin_cfg: dict[str, Any]) -> list[tuple[str, Path]]:
        sources: list[tuple[str, Path]] = []
        for item in plugin_cfg.get("accounts") or []:
            if isinstance(item, dict) and item.get("db_path"):
                aid = str(item.get("id") or item.get("name") or "default").strip() or "default"
                sources.append((aid, Path(str(item["db_path"])).expanduser()))
        if not sources and plugin_cfg.get("db_path"):
            sources.append(("default", Path(str(plugin_cfg["db_path"])).expanduser()))
        return sources

    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int:
        total_added = 0
        raw_accts = store.get("wechat_accounts")
        acct_map = raw_accts if isinstance(raw_accts, dict) else {}
        for aid, db_path in self._iter_db_sources(plugin_cfg):
            info = acct_map.get(aid)
            if isinstance(info, dict) and info.get("enabled") is False:
                continue
            if not db_path.is_file():
                continue
            cursor_key = "wechat_last_ts" if aid == "default" else f"wechat_last_ts:{aid}"
            last_ts = float(store.get(cursor_key, 0) or (now.timestamp() - 3600))
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5)
            con.row_factory = sqlite3.Row
            try:
                cols = {r[1] for r in con.execute("PRAGMA table_info(messages)").fetchall()}
                if "account" in cols:
                    rows = con.execute(
                        "SELECT id, ts, chat, sender, content, account FROM messages WHERE ts>? ORDER BY ts LIMIT 100",
                        (last_ts,),
                    ).fetchall()
                else:
                    rows = con.execute(
                        "SELECT id, ts, chat, sender, content FROM messages WHERE ts>? ORDER BY ts LIMIT 100",
                        (last_ts,),
                    ).fetchall()
            except sqlite3.OperationalError:
                continue
            finally:
                con.close()
            if not rows:
                continue
            max_ts = max(float(r["ts"]) for r in rows)
            signals = [
                {
                    "account": (r["account"] if "account" in r.keys() and r["account"] else aid),
                    "chat": r["chat"],
                    "sender": r["sender"],
                    "content": str(r["content"] or "")[:300],
                    "ts": r["ts"],
                }
                for r in rows
                if any(w in str(r["content"] or "").lower() for w in SIGNAL_WORDS)
            ]
            store.put(cursor_key, max_ts)
            if not signals:
                continue
            event_id = f"wechat:{aid}:{int(max_ts)}"
            if store.enqueue(event_id, "wechat", {"account": aid, "messages": signals[:20]}, now=now.timestamp()):
                total_added += 1
        return total_added

    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None:
        return None  # Routed through Judge

    def on_uninstall(self, store: Store) -> None:
        """Stop in-process watcher and wipe all plugin DB state, keys, and runtime cursors."""
        self._stop_watcher()
        raw = store.get("wechat_accounts")
        if isinstance(raw, dict):
            for aid in list(raw.keys()):
                store.put(f"wechat_last_ts:{aid}", 0)
        store.put("wechat_accounts", {})
        store.put("wechat_deleted_accounts", [])
        store.put("wechat_last_ts", 0)
        for sub in (_plugin_keys_dir(store), _plugin_runtime_dir(store)):
            if sub.is_dir():
                shutil.rmtree(sub, ignore_errors=True)

    def on_event_ingest(self, payload: dict[str, Any], *, store: Store, now: float) -> bool:
        aid = str(payload.get("account") or "default")
        switches = store.get("input_switches")
        if (isinstance(switches, dict) and switches.get(self.name) is False) or not is_wechat_account_enabled(store, aid):
            return False
        if not payload.get("is_self") and URGENT_SELF_MENTION.match(str(payload.get("text") or "")):
            payload["urgent"] = True
        record_wechat_account_seen(
            store,
            account_id=aid,
            label=str(payload.get("account_label") or ""),
            device=str(payload.get("device") or ""),
            now=now,
        )
        return True

    def judge_prompt_hint(self, persona: Any) -> str:
        from tomcat.agent.prompts import build_wechat_patrol_prompt

        return build_wechat_patrol_prompt(persona)

    def get_channel_summary(
        self,
        store: Store,
        plugin_cfg: dict[str, Any],
        *,
        ingest_url: str = "",
        host_label: str = "",
    ) -> dict[str, Any]:
        self._ensure_watcher(store, ingest_url=ingest_url)
        accounts = list_wechat_accounts(store, plugin_cfg)
        for a in accounts:
            if not a.get("device") and host_label:
                a["device"] = host_label
        return {
            "config_mode": "prompt",
            "ingest_url": ingest_url,
            "configured": bool(plugin_cfg.get("enabled", False) or accounts),
            "accounts": accounts,
            "setup_prompt": build_wechat_setup_prompt(ingest_url, accounts=accounts),
        }

    def register_cli(self, subparsers: Any) -> None:
        p_doc = subparsers.add_parser("doctor", help="Inspect OS, WeChat dirs, plugin keys, and registered accounts")
        p_doc.set_defaults(plugin_handler=self._cli_doctor)

        p_imp = subparsers.add_parser("import-key", help="Validate and import a WeChat key JSON into plugins/wechat/keys")
        p_imp.add_argument("--account", required=True, help="Account ID (e.g. personal, work)")
        p_imp.add_argument("--from", dest="src", required=True, help="Path to extracted key JSON file")
        p_imp.add_argument("--db-dir", default="", help="Optional WeChat account dir to immediately test decryption")
        p_imp.set_defaults(plugin_handler=self._cli_import_key)

        p_reg = subparsers.add_parser("register", help="Register a WeChat account and start the built-in watcher")
        p_reg.add_argument("--id", required=True, help="Account ID (e.g. work, personal)")
        p_reg.add_argument("--label", default="", help="Display name (e.g. 工作号)")
        p_reg.add_argument("--device", default="", help="Device label (auto-detected if omitted)")
        p_reg.add_argument("--db-dir", default="", help="WeChat 4.x account directory (e.g. .../xwechat_files/wxid_xxx)")
        p_reg.add_argument("--key-file", default="", help="Path to key JSON (defaults to plugins/wechat/keys/<id>.json)")
        p_reg.add_argument("--db-path", default="", help="Optional plain SQLite database path")
        p_reg.set_defaults(plugin_handler=self._cli_register)

        p_ing = subparsers.add_parser("ingest", help="Push a decoded incremental WeChat message into OnlyWhen")
        p_ing.add_argument("--account", required=True, help="Account ID")
        p_ing.add_argument("--label", default="", help="Account display name")
        p_ing.add_argument("--device", default="", help="Device label")
        p_ing.add_argument("--chat", required=True, help="Chat or group name")
        p_ing.add_argument("--sender", required=True, help="Sender display name")
        p_ing.add_argument("--text", required=True, help="Decoded UTF-8 message text")
        p_ing.add_argument("--self", dest="is_self", action="store_true", help="Message sent by current user")
        p_ing.set_defaults(plugin_handler=self._cli_ingest)

        p_ver = subparsers.add_parser("verify", help="Verify account registration, watcher status, and DB readability")
        p_ver.add_argument("--account", required=True, help="Account ID to verify")
        p_ver.set_defaults(plugin_handler=self._cli_verify)

    def _cli_doctor(self, args: Any, ctx: dict[str, Any]) -> int:
        import platform as _plat

        del args
        sys_name = _plat.system().lower()
        wechat_dirs: list[str] = []
        if sys_name == "darwin":
            cands = [
                Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Library/Application Support/com.tencent.xinWeChat",
                Path.home() / "Library/Containers/com.tencent.xinWeChat/Data/Documents/xwechat_files",
            ]
        elif sys_name == "windows":
            cands = [Path.home() / "Documents/WeChat Files", Path.home() / "Documents/xwechat_files"]
        else:
            cands = []
        for c in cands:
            if c.exists():
                wechat_dirs.append(str(c))
        account_dirs = discover_wechat_account_dirs(wechat_dirs)
        keys_dir = _plugin_keys_dir(ctx["store"], ctx.get("home"))
        plugin_keys = _list_plugin_keys(keys_dir)
        decoders = {name: bool(shutil.which(name)) for name in ("chatlog", "weflow", "wxdump")}
        accounts = list_wechat_accounts(ctx["store"], ctx["config"].plugins.get("wechat", {}))
        next_step = "ready_to_register" if (account_dirs and plugin_keys) else "need_key_extraction"
        print(
            json.dumps(
                {
                    "ok": True,
                    "os": sys_name,
                    "host": _plat.node(),
                    "server": ctx.get("server"),
                    "wechat_dirs": wechat_dirs,
                    "account_dirs": account_dirs,
                    "keys_dir": str(keys_dir),
                    "plugin_keys": plugin_keys,
                    "decoders": decoders,
                    "accounts": accounts,
                    "next_step": next_step,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    def _cli_import_key(self, args: Any, ctx: dict[str, Any]) -> int:
        aid = str(args.account).strip()
        src = Path(str(args.src)).expanduser()
        db_dir = str(args.db_dir or "").strip()
        if not aid:
            print(json.dumps({"ok": False, "error": "account is required"}, ensure_ascii=False))
            return 1
        dest = _plugin_keys_dir(ctx["store"], ctx.get("home")) / f"{aid}.json"
        try:
            keymap = import_key_file(src, dest)
        except Exception as exc:
            print(json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False, indent=2))
            return 1
        probe = probe_wechat_source(db_dir=db_dir, key_file=str(dest)) if db_dir else None
        ok = True if probe is None else bool(probe.get("ok"))
        print(
            json.dumps(
                {
                    "ok": ok,
                    "account": aid,
                    "key_file": str(dest.resolve()),
                    "entries": len(keymap),
                    "probe": probe,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if ok else 1

    def _cli_register(self, args: Any, ctx: dict[str, Any]) -> int:
        import platform as _plat

        aid = str(args.id).strip()
        label = str(args.label or aid).strip()
        device = str(args.device or _plat.node() or _plat.system()).strip()
        db_dir = str(getattr(args, "db_dir", "") or "").strip()
        key_file = str(getattr(args, "key_file", "") or "").strip()
        db_path = str(getattr(args, "db_path", "") or "").strip()

        if db_dir and not key_file:
            default_kf = _plugin_keys_dir(ctx["store"], ctx.get("home")) / f"{aid}.json"
            if default_kf.is_file():
                key_file = str(default_kf.resolve())

        source_probe: dict[str, Any] | None = None
        if (db_dir and key_file) or db_path:
            source_probe = probe_wechat_source(db_dir=db_dir, key_file=key_file, db_path=db_path)
            if not source_probe.get("ok"):
                print(
                    json.dumps(
                        {"ok": False, "error": f"数据源校验失败: {source_probe.get('error')}", "source_probe": source_probe},
                        ensure_ascii=False,
                        indent=2,
                    )
                )
                return 1

        body: dict[str, Any] = {"id": aid, "label": label, "device": device}
        if db_dir:
            body["db_dir"] = str(Path(db_dir).expanduser().resolve())
        if key_file:
            body["key_file"] = str(Path(key_file).expanduser().resolve())
        if db_path:
            body["db_path"] = str(Path(db_path).expanduser().resolve())

        srv = ctx.get("server")
        if isinstance(srv, dict) and srv.get("base_url"):
            url = f"{srv['base_url'].rstrip('/')}/api/plugins/wechat/accounts/save"
            req = urllib.request.Request(
                url,
                data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            if source_probe is not None:
                data["source_probe"] = source_probe
            print(json.dumps(data, ensure_ascii=False, indent=2))
            return 0 if data.get("ok") else 1
        entry = upsert_wechat_account(
            ctx["store"],
            account_id=aid,
            label=label,
            device=device,
            db_dir=body.get("db_dir"),
            key_file=body.get("key_file"),
            db_path=body.get("db_path"),
        )
        print(
            json.dumps(
                {"ok": True, "account": entry, "offline": True, "source_probe": source_probe},
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    def _cli_ingest(self, args: Any, ctx: dict[str, Any]) -> int:
        import json as _json
        import platform as _plat
        import urllib.request as _ur

        payload = {
            "source": "wechat",
            "account": str(args.account).strip(),
            "account_label": str(args.label or "").strip(),
            "device": str(args.device or _plat.node() or "").strip(),
            "chat": str(args.chat).strip(),
            "sender": str(args.sender).strip(),
            "text": str(args.text).strip(),
            "is_self": bool(args.is_self),
        }
        srv = ctx.get("server")
        if isinstance(srv, dict) and srv.get("base_url"):
            url = f"{srv['base_url'].rstrip('/')}/api/events/ingest"
            req = _ur.Request(
                url,
                data=_json.dumps(payload, ensure_ascii=False).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with _ur.urlopen(req, timeout=8) as resp:
                data = _json.loads(resp.read().decode("utf-8"))
            print(_json.dumps(data, ensure_ascii=False, indent=2))
            return 0 if data.get("ok") else 1
        now_ts = time.time()
        if not self.on_event_ingest(payload, store=ctx["store"], now=now_ts):
            print(_json.dumps({"ok": True, "ignored": True, "reason": "account_disabled", "offline": True}, ensure_ascii=False))
            return 0
        ctx["store"].enqueue(f"rt:wechat:{int(now_ts * 1000)}", "wechat", payload, now=now_ts)
        print(_json.dumps({"ok": True, "offline": True}, ensure_ascii=False))
        return 0

    def _cli_verify(self, args: Any, ctx: dict[str, Any]) -> int:
        aid = str(args.account).strip()
        accounts = list_wechat_accounts(ctx["store"], ctx["config"].plugins.get("wechat", {}))
        hit = next((a for a in accounts if a.get("id") == aid), None)
        raw_accts = ctx["store"].get("wechat_accounts")
        raw_entry = raw_accts.get(aid) if isinstance(raw_accts, dict) and isinstance(raw_accts.get(aid), dict) else {}
        source_probe: dict[str, Any] | None = None
        if raw_entry.get("db_dir") or raw_entry.get("db_path"):
            source_probe = probe_wechat_source(
                db_dir=str(raw_entry.get("db_dir") or ""),
                key_file=str(raw_entry.get("key_file") or ""),
                db_path=str(raw_entry.get("db_path") or ""),
            )
        watcher_running = False
        srv = ctx.get("server")
        if isinstance(srv, dict) and srv.get("base_url"):
            try:
                url = f"{srv['base_url'].rstrip('/')}/api/plugins/wechat/watcher/status"
                with urllib.request.urlopen(url, timeout=5) as resp:
                    ws = json.loads(resp.read().decode("utf-8"))
                    watcher_running = bool(ws.get("watcher_running"))
            except Exception:
                pass
        ok = hit is not None and (source_probe is None or bool(source_probe.get("ok")))
        err = ""
        if hit is None:
            err = f"账号 {aid!r} 尚未注册"
        elif source_probe is not None and not source_probe.get("ok"):
            err = f"数据源不可读: {source_probe.get('error')}"
        print(
            json.dumps(
                {
                    "ok": ok,
                    "account": hit,
                    "server_running": bool(srv),
                    "watcher_running": watcher_running,
                    "source_probe": source_probe,
                    "error": err,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0 if ok else 1
