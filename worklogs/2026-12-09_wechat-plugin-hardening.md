# 2026-12-09 微信插件 Fail-Closed、内建监听与确定性 Skill 沉淀

## 1. 状态
- **已完成并实测通过**。实现已随 `cfddad9` 和 `eb41d8c` 推送到主线，相关经验已补入插件创建规范。
- 本机 `OnlyWhen.app` 已联编重启，OpenCode 活体接入复测零残留、App 端自动出现账号、插件内建监听器在线接收实时消息。

## 2. 根因
1. **已删微信账号仍收消息 / 复活**：此前依赖 `wechat_deleted_accounts` 黑名单（tombstone）且入队入口非 fail-closed，外部旧进程推送会绕过或复活已删账号；`WeChatPlugin` 也未实现 `on_uninstall(store)`。
2. **卸载按钮点击无反应**：桌面端与插件 iframe 内多处调用 `window.confirm()`，在 macOS Tauri WKWebView 中被静默拦截。
3. **外部 AI 接入走弯路且产生大量系统残留**：旧版 `SKILL.md` 要求 AI 自己搭建外部增量监听，导致 OpenCode 创建了 19KB 桥接脚本、LaunchAgent、Sandbox 项目、全局 `~/.local/bin/owhen` 软链并直接查 `onlywhen.sqlite3`；且文档仍提及已停更的 `chatlog`，导致先试错 6 分钟。

## 3. 改动
- **Fail-Closed 与彻底卸载**：`feed.py` `POST /api/events/ingest` 建立插件安装 / 通道开关 / 账号白名单三层 fail-closed 门禁，删号改为硬删除；`WeChatPlugin.on_uninstall()` 停止内建监听线程并清空 `wechat_*` 与 `plugins/wechat/{keys,runtime}/`；`sdk.py` 校验器强制要求 `on_uninstall` 并禁止 `window.confirm/alert/prompt`。
- **内联二次确认**：桌面端与插件 UI 全部 6 处 `window.confirm()` 改为 4 秒自动复位内联确认（`armInlineConfirm`）。
- **插件内建只读增量监听 + 确定性 CLI/Skill**：新增零第三方依赖 `src/tomcat/plugins/wechat/reader.py`（macOS 原生 `CommonCrypto` 解密 SQLCipher4 + WAL）；`owhen plugin wechat` 固化 `doctor`（仅探测 `plugins/wechat/keys/`）、`import-key`、`register`、`verify`；重写 `src/tomcat/plugins/wechat/SKILL.md`（优先 `weflow-cli`、禁用 `chatlog` 与无 TTY `sudo`、严禁外部监听与残留）；优化 `wechat/ui/index.html` 持续轮询与 `window.focus` 刷新。
- **知识沉淀**：将「监听内建 / AI 一次性接入 / SSOT / Fail-Closed 白名单 / WKWebView 禁弹窗 / 防绕路 Skill」沉淀至 `skills/plugin-creator/SKILL.md` 与 `skills/plugin-creator/references/plugin-contract.md`。

## 4. 验证
- `uv run pytest -q`：**91/91** 通过；`uv run ruff check src/ tests/`：**0 错误**。
- `bash scripts/build_desktop.sh` 联编 `owhen-engine` + `OnlyWhen.app` 并重启，`http://127.0.0.1:18790/health` 返回 `{"ok": true}`。
- OpenCode 活体接入实测：Sandbox / LaunchAgents / `~/.local/bin` / `~/.hermes/memories/` / `$TMPDIR/opencode/` 全零残留；`~/.onlywhen/plugins/wechat/keys/personal.json`（`0600`）落盘；`watcher_running: true`，已实时收到微信消息。

## 5. 如何继续
- 双用户 Playwright E2E 已通过。后续插件变更可用 `e2e/run_e2e.sh` 复验微信暂停、删除和卸载。
