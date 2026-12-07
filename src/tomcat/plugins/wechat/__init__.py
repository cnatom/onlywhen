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
import shutil
import sqlite3
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

from tomcat.core.store import Store

SIGNAL_WORDS = (
    "明天", "后天", "今天", "今晚", "下周", "本周", "截止", "ddl", "deadline",
    "会议", "开会", "评审", "汇报", "提交", "审批", "报销", "出差", "请假",
    "提醒", "帮我", "麻烦", "尽快", "确认", "回复", "发我", "地址", "几点",
    "安排", "约", "材料", "签字", "盖章", "合同", "付款", "发票", "体检", "考试",
)


def build_wechat_setup_prompt(
    ingest_url: str,
    *,
    accounts: list[dict[str, Any]] | None = None,
) -> str:
    """Return an AI-Native setup prompt covering local decoding, multi-account sync, and ingest."""
    existing = ""
    if accounts:
        lines = [
            f"- {a.get('label') or a.get('id')} (id={a.get('id')}, 设备={a.get('device') or 'unknown'}, 状态={a.get('status') or 'unknown'})"
            for a in accounts
        ]
        existing = "\n当前已登记的微信账号：\n" + "\n".join(lines) + "\n"
    return (
        "请帮我把本机/跨设备的微信聊天记录解码并接入 OnlyWhen 的多账号微信通道（禁止使用窗口截图或辅助功能读取，必须直接基于聊天记录本身做解码与增量同步）：\n"
        f"{existing}\n"
        "【步骤 1 · 勘察环境与聊天记录解码】\n"
        "1. 检查当前操作系统（macOS / Windows）、微信客户端数据目录，以及本机是否已安装开源聊天记录导出/解码工具（如 WeFlow、chatlog 等）或已有解密后的 SQLite 数据库。\n"
        "2. 如有多台设备登录不同微信号（例如 Mac 工作号 + Windows 个人号），请为每个账号建立独立增量通道，并支持汇总到引擎端统一解码、存储与沉淀长期记忆。\n"
        "3. 解码时请将消息正文还原为 UTF-8 明文，映射联系人备注/昵称与群聊名称，过滤无意义系统噪音，并准确标注 `is_self`（是否本人发出，用于自动锁定当前伴聊焦点）。\n\n"
        "【步骤 2 · 实时增量推送规范】\n"
        f"1. 推送地址：{ingest_url}（POST JSON，建议通过文件变动触发或 3~5 秒增量轮询）\n"
        "2. 每条新消息（包含我发出和对方发来的）按以下格式发送：\n"
        "   {\n"
        '     "source": "wechat",\n'
        '     "account": "work",          // 账号标识（如 work / personal）\n'
        '     "account_label": "工作号",  // 显示名\n'
        '     "device": "mac",            // 来源设备\n'
        '     "chat": "联系人或群名",\n'
        '     "sender": "发送人",\n'
        '     "text": "解码后的消息正文",\n'
        '     "is_self": true\n'
        "   }\n\n"
        "【步骤 3 · 自检验收】\n"
        "配置完成后，发送一条测试或真实增量 POST 到上述地址，确认返回 `{\"ok\": true}`，并告知我已在桌面端「通道 → WeChat」中可以看到对应账号亮绿灯在线。"
    )


def upsert_wechat_account(
    store: Store,
    *,
    account_id: str,
    label: str = "",
    device: str = "",
) -> dict[str, Any]:
    """Create or update a WeChat account entry and un-hide it if previously deleted."""
    aid = account_id.strip()
    if not aid:
        raise ValueError("账号标识不能为空")
    raw = store.get("wechat_accounts")
    reg = dict(raw) if isinstance(raw, dict) else {}
    prev = dict(reg.get(aid) or {})
    entry = {
        "id": aid,
        "label": label.strip() or prev.get("label") or aid,
        "device": device.strip() or prev.get("device") or "",
        "last_seen": float(prev.get("last_seen") or 0.0),
        "count": int(prev.get("count") or 0),
    }
    reg[aid] = entry
    store.put("wechat_accounts", reg)
    deleted = set(store.get("wechat_deleted_accounts") or [])
    if aid in deleted:
        deleted.discard(aid)
        store.put("wechat_deleted_accounts", sorted(deleted))
    return entry


def delete_wechat_account(store: Store, account_id: str) -> bool:
    """Delete a WeChat account entry (and hide it even if still declared in config.toml)."""
    aid = account_id.strip()
    if not aid:
        return False
    raw = store.get("wechat_accounts")
    reg = dict(raw) if isinstance(raw, dict) else {}
    reg.pop(aid, None)
    store.put("wechat_accounts", reg)
    deleted = set(store.get("wechat_deleted_accounts") or [])
    deleted.add(aid)
    store.put("wechat_deleted_accounts", sorted(deleted))
    return True


def record_wechat_account_seen(
    store: Store,
    *,
    account_id: str = "default",
    label: str = "",
    device: str = "",
    now: float | None = None,
) -> dict[str, Any]:
    """Record live activity for a WeChat account so the desktop UI shows its real status."""
    ts = time.time() if now is None else now
    aid = (account_id or "default").strip() or "default"
    raw = store.get("wechat_accounts")
    reg = dict(raw) if isinstance(raw, dict) else {}
    prev = dict(reg.get(aid) or {})
    entry = {
        "id": aid,
        "label": label.strip() or prev.get("label") or ("个人号" if aid == "personal" else "工作号" if aid == "work" else aid),
        "device": device.strip() or prev.get("device") or "",
        "last_seen": ts,
        "count": int(prev.get("count") or 0) + 1,
    }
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
            cur = merged.get(aid, {"id": aid, "label": aid, "device": "", "db_path": "", "last_seen": 0.0, "count": 0})
            cur["label"] = str(info.get("label") or cur["label"])
            if info.get("device"):
                cur["device"] = str(info.get("device"))
            cur["last_seen"] = max(float(cur.get("last_seen") or 0.0), float(info.get("last_seen") or 0.0))
            cur["count"] = max(int(cur.get("count") or 0), int(info.get("count") or 0))
            merged[aid] = cur

    deleted_ids = set(store.get("wechat_deleted_accounts") or [])
    out: list[dict[str, Any]] = []
    for aid, info in merged.items():
        if aid in deleted_ids:
            continue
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
                "status": status,
                "last_seen_text": seen_text,
                "last_seen": last_seen,
                "count": int(info.get("count") or 0),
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

    def get_ui_dir(self) -> Path:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            frozen = Path(meipass) / "tomcat" / "plugins" / "wechat" / "ui"
            if frozen.is_dir():
                return frozen
        return Path(__file__).resolve().parent / "ui"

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
                "input_enabled": bool(ctx.get("input_enabled", True)),
                "output_enabled": out_enabled,
                "output_configured": out_configured,
                "focus": ctx.get("focus") or {},
                "pet_mode": str(ctx.get("pet_mode") or "silent"),
            }
        if action == "accounts/save" and method == "POST":
            aid = str(body.get("id") or "").strip()
            label = str(body.get("label") or "").strip()
            device = str(body.get("device") or "").strip()
            if not aid:
                return 400, {"ok": False, "error": "请填写账号标识（如 work / personal）"}
            entry = upsert_wechat_account(ctx["store"], account_id=aid, label=label, device=device)
            relay_fn = ctx.get("relay_control")
            if callable(relay_fn):
                relay_fn("wechat_account_save", {"id": aid, "label": entry["label"], "device": entry["device"]})
            return 200, {"ok": True, "account": entry}
        if action == "accounts/delete" and method == "POST":
            aid = str(body.get("id") or "").strip()
            if not aid:
                return 400, {"ok": False, "error": "id is required"}
            delete_wechat_account(ctx["store"], aid)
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
        for aid, db_path in self._iter_db_sources(plugin_cfg):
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
