"""Plugin Marketplace catalog for OnlyWhen Desktop App.

Lists official and community channel plugins with full detail metadata,
live installation state, and one-click install support.
"""

from __future__ import annotations

import shutil
import subprocess
import sys
from typing import Any

MARKETPLACE_CATALOG: list[dict[str, Any]] = [
    {
        "id": "wechat",
        "name": "微信多账号",
        "tagline": "多设备聊天记录解码接入与实时伴聊",
        "category": "即时通讯",
        "author": "OnlyWhen Official",
        "version": "1.2.0",
        "config_mode": "prompt",
        "install_type": "builtin",
        "package": "",
        "skill_url": "https://raw.githubusercontent.com/cnatom/onlywhen/main/src/tomcat/plugins/wechat/SKILL.md",
        "description": "通过直接读取本地或跨设备解码后的微信聊天记录，支持个人号、工作号等多微信号并行接入，统一汇聚到引擎端处理与沉淀长期记忆，严禁使用窗口截图或辅助功能。",
        "features": [
            "多微信号并行（如 Mac 工作号 + Windows 个人号）",
            "自动锁定当前活跃聊天窗口，过滤噪音群聊",
            "AI-Native 一句话 Skill 引导 Coding Agent 自动配通",
            "独立插件界面管理账号状态、伴聊焦点与推送开关",
        ],
        "privacy": "仅在你的本机与已配对设备间端到端加密同步，不上传第三方服务器。",
    },
    {
        "id": "email",
        "name": "邮箱 IMAP / SMTP",
        "tagline": "收件箱智能筛选与结构化卡片提醒",
        "category": "邮件与效率",
        "author": "OnlyWhen Official",
        "version": "1.1.0",
        "config_mode": "form",
        "install_type": "builtin",
        "package": "",
        "skill_url": "",
        "description": "监听常见邮箱服务商（iCloud、Gmail、QQ、163、企业邮箱及自定义 IMAP），自动过滤广告与低优通知，仅在需要你行动时提醒，并支持发送结构化卡片邮件。",
        "features": [
            "支持添加多个收件箱与多个提醒接收邮箱",
            "内置主流邮箱预设与 SMTP / IMAP 连接测试",
            "提醒邮件样式实时预览与快捷操作按钮",
        ],
        "privacy": "邮箱授权码仅保存在你的本机配置文件中。",
    },
]


def list_marketplace(
    *,
    installed_ids: set[str],
    enabled_ids: set[str],
) -> list[dict[str, Any]]:
    """Return marketplace catalog enriched with live installed/enabled flags."""
    items: list[dict[str, Any]] = []
    for raw in MARKETPLACE_CATALOG:
        pid = raw["id"]
        is_inst = pid in installed_ids or pid in ("wechat", "email")
        is_en = pid in enabled_ids
        items.append({**raw, "installed": is_inst, "enabled": is_en})
    return items


def install_marketplace_plugin(
    plugin_id: str,
    *,
    package: str = "",
    store: Any = None,
) -> tuple[int, dict[str, Any]]:
    """Install a plugin from the catalog or a custom pip/git package spec."""
    pkg = package.strip()
    if pkg:
        if any(ch in pkg for ch in (";", "&", "|", "`", "$", "\n")):
            return 400, {"ok": False, "error": "请输入有效的包名或 Git 仓库地址"}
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
