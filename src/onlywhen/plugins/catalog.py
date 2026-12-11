"""Plugin Marketplace catalog for OnlyWhen Desktop App.

Lists official and community channel plugins with full detail metadata,
live installation state, and one-click install support.
"""

from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Any

from onlywhen.plugins.sdk import validate_plugin_dir

DEFAULT_MARKETPLACE_URL = "https://raw.githubusercontent.com/cnatom/onlywhen-plugins/main/marketplace.json"

MARKETPLACE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "wechat",
        "name": "微信",
        "tagline": "只读监听多账号微信聊天记录与实时跟进",
        "category": "即时通讯",
        "author": "OnlyWhen Official",
        "tier": "official",
        "version": "1.3.0",
        "config_mode": "prompt",
        "install_type": "official",
        "package": "",
        "permissions": ["events.ingest", "storage.plugin"],
        "skill_url": "https://raw.githubusercontent.com/cnatom/onlywhen/main/src/onlywhen/plugins/wechat/SKILL.md",
        "description": "读取本地或跨设备解码后的微信聊天记录，支持个人号、工作号等多微信号并行接入，不使用窗口截图或辅助功能。可随时卸载，卸载后不再显示任何微信相关界面。",
        "features": [
            "多微信号并行（如 Mac 工作号 + Windows 个人号）",
            "自动跟进当前活跃会话，其他群聊保持安静",
            "复制一句指令交给 AI 助手即可完成接入",
            "标准插件隔离，随时一键安装或卸载",
        ],
        "privacy": "仅在你的本机与已配对设备间端到端加密同步，不上传第三方服务器。",
    },
    {
        "id": "email",
        "name": "邮箱",
        "tagline": "收件箱智能筛选与结构化卡片提醒",
        "category": "邮件与效率",
        "author": "OnlyWhen Official",
        "tier": "official",
        "version": "1.1.0",
        "config_mode": "form",
        "install_type": "core",
        "package": "",
        "permissions": ["mail.imap", "mail.smtp"],
        "skill_url": "",
        "description": "监听常见邮箱服务商（iCloud、Gmail、QQ、163、企业邮箱及自定义 IMAP），自动过滤广告与低优通知，仅在需要你行动时提醒。",
        "features": [
            "支持添加多个收件箱与多个提醒接收邮箱",
            "内置主流邮箱预设与自动连接校验",
            "提醒邮件样式预览与快捷操作",
        ],
        "privacy": "邮箱授权码仅保存在你的本机配置文件中。",
    },
]


def _load_remote_marketplace(timeout: float = 2.0) -> list[dict[str, Any]]:
    """Fetch curated marketplace entries from ``cnatom/onlywhen-plugins`` with offline fallback."""
    url = os.environ.get("ONLYWHEN_MARKETPLACE_URL", DEFAULT_MARKETPLACE_URL).strip()
    if not url or os.environ.get("ONLYWHEN_OFFLINE_MARKETPLACE") == "1":
        return []
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "OnlyWhen-Desktop"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        plugins = data.get("plugins") if isinstance(data, dict) else None
        revoked = set(data.get("revoked") or []) if isinstance(data, dict) else set()
        if isinstance(plugins, list):
            return [p for p in plugins if isinstance(p, dict) and p.get("id") and p["id"] not in revoked]
    except Exception as exc:
        logging.getLogger("onlywhen").warning("marketplace_remote_fetch_failed url=%s: %s", url, exc)
    return []


def list_marketplace(
    *,
    installed_ids: set[str],
    enabled_ids: set[str],
    include_remote: bool = False,
) -> list[dict[str, Any]]:
    """Return marketplace catalog enriched with live installed/enabled/uninstallable flags."""
    merged: dict[str, dict[str, Any]] = {x["id"]: dict(x) for x in MARKETPLACE_CATALOG}
    if include_remote:
        for item in _load_remote_marketplace():
            pid = str(item.get("id") or "").strip()
            if pid and pid not in merged:
                merged[pid] = dict(item)

    items: list[dict[str, Any]] = []
    for pid, raw in merged.items():
        is_core = pid == "email"
        is_inst = is_core or (pid in installed_ids)
        is_en = pid in enabled_ids
        items.append(
            {
                **raw,
                "installed": is_inst,
                "enabled": is_en,
                "uninstallable": not is_core,
            }
        )
    return items


def _install_local_dir(src_dir: Path, *, plugins_dir: Path, store: Any) -> tuple[int, dict[str, Any]]:
    ok, errors, manifest = validate_plugin_dir(src_dir, strict=False)
    if not ok:
        return 400, {"ok": False, "error": "插件校验未通过：" + "；".join(errors)}
    pid = str(manifest["id"])
    plugins_dir.mkdir(parents=True, exist_ok=True)
    dest = plugins_dir / pid
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src_dir, dest, ignore=shutil.ignore_patterns("__pycache__", ".git", "*.pyc"))
    if store is not None:
        raw_inst = store.get("installed_plugins")
        inst_list = list(raw_inst) if isinstance(raw_inst, list) else []
        if pid not in inst_list:
            inst_list.append(pid)
            store.put("installed_plugins", inst_list)
        raw_sw = store.get("input_switches")
        sw_map = dict(raw_sw) if isinstance(raw_sw, dict) else {}
        sw_map[pid] = True
        store.put("input_switches", sw_map)
    return 200, {
        "ok": True,
        "id": pid,
        "name": manifest.get("name", pid),
        "message": f"已安装插件「{manifest.get('name', pid)}」",
    }


def _install_github_spec(spec: str, *, plugins_dir: Path, store: Any) -> tuple[int, dict[str, Any]]:
    # Supports github:owner/repo[@tag] or https://github.com/owner/repo
    clean = spec.strip()
    if clean.startswith("https://github.com/"):
        clean = clean[len("https://github.com/") :].strip("/")
    elif clean.startswith("github:"):
        clean = clean[len("github:") :].strip("/")
    ref = "main"
    if "@" in clean:
        clean, ref = clean.split("@", 1)
    parts = [p for p in clean.split("/") if p]
    if len(parts) < 2:
        return 400, {"ok": False, "error": "GitHub 插件格式应为 github:owner/repo 或完整仓库链接"}
    owner, repo = parts[0], parts[1].removesuffix(".git")
    zip_url = f"https://github.com/{owner}/{repo}/archive/refs/heads/{ref}.zip"
    if ref.startswith("v") or "." in ref:
        zip_url = f"https://github.com/{owner}/{repo}/archive/refs/tags/{ref}.zip"
    with tempfile.TemporaryDirectory() as tmp:
        zpath = Path(tmp) / "plugin.zip"
        try:
            req = urllib.request.Request(zip_url, headers={"User-Agent": "OnlyWhen-Plugin-Installer"})
            with urllib.request.urlopen(req, timeout=30) as resp:
                zpath.write_bytes(resp.read())
            with zipfile.ZipFile(zpath) as zf:
                zf.extractall(tmp)
        except Exception as exc:
            return 400, {"ok": False, "error": f"下载 GitHub 插件失败：{exc}"}
        candidates = [p.parent for p in Path(tmp).rglob("plugin.json")]
        if not candidates:
            return 400, {"ok": False, "error": "仓库中未找到有效的 plugin.json"}
        return _install_local_dir(candidates[0], plugins_dir=plugins_dir, store=store)


def install_marketplace_plugin(
    plugin_id: str,
    *,
    package: str = "",
    store: Any = None,
    plugins_dir: Path | None = None,
) -> tuple[int, dict[str, Any]]:
    """Install a plugin from the official catalog, a local directory, GitHub repo, or pip spec."""
    pkg = package.strip()
    target_plugins_dir = plugins_dir or (Path.home() / ".onlywhen" / "plugins")

    if pkg:
        if any(ch in pkg for ch in (";", "&", "|", "`", "$", "\n")):
            return 400, {"ok": False, "error": "请输入有效的本地路径或 GitHub 仓库地址"}
        local_cand = Path(pkg).expanduser()
        if local_cand.is_dir() and (local_cand / "plugin.json").is_file():
            return _install_local_dir(local_cand.resolve(), plugins_dir=target_plugins_dir, store=store)
        if pkg.startswith(("github:", "https://github.com/")):
            return _install_github_spec(pkg, plugins_dir=target_plugins_dir, store=store)
        uv_bin = shutil.which("uv")
        cmd = (
            [uv_bin, "pip", "install", "--python", sys.executable, pkg]
            if uv_bin
            else [sys.executable, "-m", "pip", "install", pkg]
        )
        proc = subprocess.run(
            cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=180
        )
        if proc.returncode != 0:
            return 400, {"ok": False, "error": (proc.stderr or proc.stdout or "安装失败").strip()[-350:]}
        return 200, {
            "ok": True,
            "id": plugin_id or pkg,
            "output": (proc.stdout or "").strip()[-350:],
            "message": "插件包安装成功",
        }

    entry = next((x for x in MARKETPLACE_CATALOG if x["id"] == plugin_id), None)
    if entry is None:
        return 404, {"ok": False, "error": f"未找到插件：{plugin_id}"}

    if store is not None:
        raw_inst = store.get("installed_plugins")
        inst_list = list(raw_inst) if isinstance(raw_inst, list) else []
        if plugin_id not in inst_list:
            inst_list.append(plugin_id)
            store.put("installed_plugins", inst_list)
        raw_sw = store.get("input_switches")
        sw_map = dict(raw_sw) if isinstance(raw_sw, dict) else {}
        sw_map[plugin_id] = True
        store.put("input_switches", sw_map)

    return 200, {
        "ok": True,
        "id": plugin_id,
        "name": entry["name"],
        "message": f"已安装并启用「{entry['name']}」",
    }


def uninstall_marketplace_plugin(
    plugin_id: str,
    *,
    store: Any = None,
    plugins_dir: Path | None = None,
    plugin_instance: Any = None,
) -> tuple[int, dict[str, Any]]:
    """Uninstall a plugin cleanly so it disappears from UI, API, and CLI."""
    pid = plugin_id.strip()
    if not pid:
        return 400, {"ok": False, "error": "缺少插件 ID"}
    if pid == "email":
        return 400, {"ok": False, "error": "邮箱为核心基础通道，不支持卸载"}

    if store is not None:
        raw_inst = store.get("installed_plugins")
        inst_list = [str(x) for x in raw_inst if str(x) != pid] if isinstance(raw_inst, list) else []
        store.put("installed_plugins", inst_list)
        raw_sw = store.get("input_switches")
        if isinstance(raw_sw, dict) and pid in raw_sw:
            sw_map = dict(raw_sw)
            sw_map.pop(pid, None)
            store.put("input_switches", sw_map)

    on_uninst = getattr(plugin_instance, "on_uninstall", None) if plugin_instance is not None else None
    if callable(on_uninst) and store is not None:
        try:
            on_uninst(store)
        except Exception as exc:
            logging.getLogger("onlywhen").warning("plugin_on_uninstall_failed plugin=%s: %s", pid, exc)

    if plugins_dir is not None:
        ext_dir = Path(plugins_dir) / pid
        if ext_dir.is_dir():
            shutil.rmtree(ext_dir, ignore_errors=True)

    return 200, {
        "ok": True,
        "id": pid,
        "message": f"已卸载插件「{pid}」",
    }
