# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- 当前基线为 `main`，包含收件箱自动配置、微信插件 fail-closed 三层门禁、内联二次确认、插件内置只读增量监听器和 `skills/plugin-creator` 规范。
- `scripts/build_desktop.sh` 已完成 `owhen-engine` sidecar 与 `OnlyWhen.app` 联编并重启上线（`http://127.0.0.1:18790/health` 正常）。
- Python **92/92**、Ruff 和 TypeScript/Vite 构建通过。微信插件的 OpenCode 活体接入已验证，内建监听已在线收消息。

## 2. 本轮结果

- **自动添加收件箱**：默认仅输入邮箱和密码或授权码。选中的设备并行读取本地 Autoconfig XML、邮箱服务商配置、ISPDB 和 MX 托管商配置，再按优先级取用。没有配置时探测常见加密 IMAP 服务。验证成功后将连接参数、凭据和初始 UID 原子写入 SQLite，后台监听复用已验证的连接参数。
- **邮箱验收**：山东移动域名实测发现 IMAP 993/TLS，未使用真实账号凭据。新版桌面包已重启并通过健康检查。隔离 TLS 邮箱验证了打包引擎的拒绝错误密码、成功保存和首次新邮件入队。细节见 `worklogs/2026-12-09_inbox-autoconfig.md`。

- **微信账号删除与卸载 Fail-Closed**：
  - `feed.py` `POST /api/events/ingest` 建立 L1（插件安装）/ L2（通道总开关）/ L3（账号白名单，异常默认拒收）三层 fail-closed 门禁；移除 `wechat_deleted_accounts` 黑名单，改为硬删除 + 白名单。
  - `WeChatPlugin.on_uninstall()` 停止内置监听线程并清空 `wechat_*` 键及 `plugins/wechat/keys/`、`plugins/wechat/runtime/`；卸载与删号同步清理 `companion_engine` 焦点。
  - `sdk.py` 与 `skills/plugin-creator` 校验器强制要求 `on_uninstall` 且静态禁止 `window.confirm/alert/prompt`。
- **WKWebView 卸载/删除按钮失效修复**：
  - 移除桌面端与插件 UI 全部 6 处 `window.confirm()`，统一改为 4 秒自动复位的内联二次确认（`armInlineConfirm`）；`e2e/test_e2e.mjs` 同步改为遇原生弹窗即失败。
- **微信插件内置只读增量监听 + 确定性 CLI/Skill 实测闭环**：
  - 新增 `src/tomcat/plugins/wechat/reader.py`（零第三方依赖，macOS 原生 `CommonCrypto` 解密 SQLCipher4 + WAL 尾事务）。
  - `owhen plugin wechat` 固化 `doctor`（仅认 `plugins/wechat/keys/` 为唯一 key 源）、`import-key`、`register`（注册即启动 5 秒进程内轮询）、`verify`；`SKILL.md` 明确优先 `weflow-cli`、禁用已停更 `chatlog` 与无 TTY `sudo`。
  - OpenCode 实测零残留（Sandbox / LaunchAgents / `~/.local/bin` / `$TMPDIR` 全空），账号在 App 自动出现且内建监听已实时收消息；经验已沉淀至 `skills/plugin-creator/` 与 `worklogs/2026-12-09_wechat-plugin-hardening.md`。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 完整 Playwright E2E | `fixed-awaiting-qa` | 双用户套件已通过，覆盖收件箱自动配置失败后的手动设置、字段回传、取消清空及零写入。 |
| 仅支持网页登录授权的邮箱 | `deferred` | 本次收件箱走密码或授权码的加密 IMAP。OAuth2、POP 和 Exchange 需要各自的账户接入流程。 |
| Windows OpenCode 实机修复 | `open` | 需 Windows 端恢复在线后，从新版 Mac 桌面包执行修复并验证实际启动。 |
| 真实 Cloudflare 中继与跨设备连接码 | `deferred` | 热重载已就绪，待部署真实外网中继并完成跨机实测。 |

## 4. 环境事项

- 日常实例为 `18790` 和 `~/.onlywhen`；活体 QA 默认端口 `18915` 与 `e2e/qa_real_home`。
- 本地无 Docker 跑双用户 E2E 时需同时设置 `ONLYWHEN_SANDBOX_MODE=1` 与 `ONLYWHEN_WEB_DIST="$PWD/desktop/dist"`，并对 `fresh` 隔离 `HOME` 与 `PATH`。

## 5. 下一步

1. 用实际企业邮箱授权码在日常应用里验收首次添加和后续新邮件监听。
