"""Argument parser definition for the OnlyWhen CLI (``owhen`` / ``onlywhen``).

Keep the public CLI minimal (8 core commands):
  start | stop | status | autostart | link | plugin | update | uninstall
"""

from __future__ import annotations

import argparse


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="owhen",
        description="OnlyWhen — 只在真正重要时打扰你的 AI 助手",
    )
    parser.add_argument("--config", help="指定配置文件路径 (config.toml)")
    parser.add_argument("--home", help="指定数据根目录 (默认 ~/.onlywhen)")
    parser.add_argument("--json", dest="as_json", action="store_true", help="以 JSON 格式输出（供脚本或 AI 调用）")
    sub = parser.add_subparsers(dest="cmd", required=True, metavar="<命令>")

    p_start = sub.add_parser("start", help="启动后台服务")
    p_start.add_argument("--foreground", action="store_true", help="在前台运行服务（不退到后台）")
    p_start.add_argument("--host", default="", help="监听地址（默认 127.0.0.1）")
    p_start.add_argument("--port", type=int, default=0, help="监听端口（默认 18790）")
    p_start.add_argument("--desktop-owned", action="store_true", help=argparse.SUPPRESS)

    sub.add_parser("stop", help="停止后台服务")
    sub.add_parser("status", help="查看运行状态、开机自启与跨设备连接")

    p_auto = sub.add_parser("autostart", help="开启或关闭登录开机自启 (on / off)")
    p_auto.add_argument("state", choices=("on", "off"), help="on 开启 / off 关闭")

    p_link = sub.add_parser("link", help="查看本机连接码，或粘贴远端连接码配对")
    p_link.add_argument("uri", nargs="?", default="", help="可选：传入 onlywhen://link?... 连接另一台设备")
    p_link.add_argument("--relay", default="", help="可选：自定义中继地址")

    p_plg = sub.add_parser("plugin", help="管理插件或调用已安装插件命令")
    plg_sub = p_plg.add_subparsers(dest="plugin_cmd", required=True)
    plg_sub.add_parser("list", help="列出所有插件")
    plg_inst = plg_sub.add_parser("install", help="安装插件")
    plg_inst.add_argument("target", help="插件 ID（如 wechat）、本地目录或 github:owner/repo")
    plg_uninst = plg_sub.add_parser("uninstall", help="卸载插件")
    plg_uninst.add_argument("plugin_id", help="要卸载的插件 ID")
    plg_init = plg_sub.add_parser("init", help="初始化新插件脚手架")
    plg_init.add_argument("plugin_id", help="插件 ID")
    plg_init.add_argument("--dir", default=".", help="创建目录")
    plg_init.add_argument("--name", default="", help="显示名称")
    plg_val = plg_sub.add_parser("validate", help="校验插件规范")
    plg_val.add_argument("path", help="插件目录路径")
    plg_val.add_argument("--strict", action="store_true", help="启用严格发布级校验")
    plg_pub = plg_sub.add_parser("publish-info", help="生成商店发布信息")
    plg_pub.add_argument("path", help="插件目录路径")
    plg_pub.add_argument("--tag", default="", help="发布版本号 (如 v0.1.0)")

    p_upd = sub.add_parser("update", help="检查并更新 OnlyWhen 到最新版本")
    p_upd.add_argument("--check", action="store_true", help="仅检查更新，不执行安装")
    p_upd.add_argument("--yes", "-y", action="store_true", help="跳过交互确认")
    p_upd.add_argument("--force", action="store_true", help="即使版本一致也强制重新安装")
    p_upd.add_argument("--delay", type=float, default=0.0, help=argparse.SUPPRESS)

    p_un = sub.add_parser("uninstall", help="卸载 OnlyWhen（加 --purge 同时清空本地数据）")
    p_un.add_argument("--purge", action="store_true", help="同时删除本地数据与配置 (~/.onlywhen)")
    p_un.add_argument("--yes", "-y", action="store_true", help="跳过交互确认")

    return parser
