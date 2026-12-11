"""WeChat plugin account allowlist CRUD, local data directory helpers, and setup prompt."""

from __future__ import annotations

import datetime as dt
import time
from pathlib import Path
from typing import Any

from onlywhen.core.store import Store

WECHAT_SKILL_URL = "https://raw.githubusercontent.com/cnatom/onlywhen/main/src/onlywhen/plugins/wechat/SKILL.md"


def build_wechat_setup_prompt(
    ingest_url: str = "",
    *,
    accounts: list[dict[str, Any]] | None = None,
) -> str:
    """Return a single-sentence AI-Native setup prompt backed by the online plugin SKILL.md."""
    return f"请阅读 {WECHAT_SKILL_URL} ，帮我把当前设备的微信账号接入 OnlyWhen。"


def plugin_data_dir(store: Store, home: Path | None = None) -> Path:
    if home is not None:
        return Path(home) / "plugins" / "wechat"
    p = Path(store.path)
    if p.parent.name == "userdata":
        return p.parent.parent / "plugins" / "wechat"
    return p.parent / "plugins" / "wechat"


def plugin_keys_dir(store: Store, home: Path | None = None) -> Path:
    return plugin_data_dir(store, home) / "keys"


def plugin_runtime_dir(store: Store, home: Path | None = None) -> Path:
    return plugin_data_dir(store, home) / "runtime"


def list_plugin_keys(keys_dir: Path) -> list[dict[str, str]]:
    if not keys_dir.is_dir():
        return []
    return [
        {"account": p.stem, "key_file": str(p.resolve())}
        for p in sorted(keys_dir.glob("*.json"))
        if p.is_file()
    ]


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
