# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-11）

- 当前基线为 `main`，已按 `AGENTS.md` 硬规则完成全仓重构与旧品牌 `tomcat` 全面清空（包目录统一为 `src/onlywhen/`，移除全部 Pre-launch 迁移 shim、双写状态、死代码与插件隔离泄漏）。
- 官方中继 `https://onlywhen-relay.atengmu.top` 与唯一安装短链 `https://onlywhen.atengmu.top/install.{ps1,sh}` 均已在线运行。
- Python **95/95**、Ruff、`go vet`、TypeScript（0 错误）和 Vite 构建全部通过，桌面端 `OnlyWhen.app` 已随新 sidecar 联编并重启验证。

## 2. 本轮结果（全仓软件工程重构 + 清空 `tomcat` 旧品牌）

- **包名与品牌彻底统一**：`src/tomcat/` 全面迁入 `src/onlywhen/`，移除 `pyproject.toml` 中的 `tomcat` 脚本别名、`TOMCAT_*` 环境变量及部署模板旧名。
- **死代码与 Pre-launch 兼容层清零**：删除 `sent_followups.py`、`e2e/test_fresh_user.mjs`、7 个 0 引用 HTTP 路由、65 行死 CSS、不可达设置分支、`store.py` 6 处 `ALTER TABLE` 迁移 shim、`harness_override` 双写与 100% 死路径 `relay_control` / `_CONTROL_ROUTES`。
- **插件隔离与真实 Bug 修复**：清除核心代码中的 `wechat`/`cert` 硬编码泄漏；修复桌面气泡切主机字段名 `host_id` → `id` Bug、聊天视图全局 `document` 监听器泄漏、远端 RPC 吞错假成功及 `LinkInfo` 4 处 TS 编译错误。
- **去重与巨型模块拆分**：拆分 `plugins/wechat/__init__.py`（966 行 → `__init__.py` / `accounts.py` / `cli.py`）；合并 `dream.py`、`judge.py`、`hosts.py`、`marketplace.ts`、`feed.ts` 重复逻辑。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 在 `Win11-OnlyWhen` 全新虚拟机实测 `install.ps1` | `done` | 已通过 `vmrun` 实测 CMD 一键命令 `powershell -c "irm https://onlywhen.atengmu.top/install.ps1 | iex"` 全程跑通并生成连接码。 |
| GitHub Actions + Cloudflare R2 自动发版基础设施 | `done` | `onlywhen.atengmu.top` 已迁至 Cloudflare R2（`onlywhen-dist`），合并为唯一 `.github/workflows/release.yml`（仅监听 `release` 分支，按 `pyproject.toml` 版本自动同步 GitHub Releases Latest + R2 + `latest.json`）。 |
| 纯净 macOS 虚拟机（`tart`） | `open` | 待 Windows 远端机验收后，用 `tart` 搭纯净 macOS 测双端全新体验。 |
| 仅支持网页登录授权的邮箱 | `deferred` | 本次收件箱走密码或授权码的加密 IMAP。OAuth2、POP 和 Exchange 需要各自的账户接入流程。 |

## 4. 环境事项

- 中继服务：`https://onlywhen-relay.atengmu.top`（`ssh google` Go 中继 + Caddy）；一键安装与发版分发：`https://onlywhen.atengmu.top`（Cloudflare R2 `onlywhen-dist` + GitHub Actions 自动同步）。
- 本地 Windows 测试机：`~/Virtual Machines.localized/Win11-OnlyWhen.vmwarevm`（已打 `day0` 快照，账号 `atom` / `onlywhen`）。

## 5. 下一步

1. 在 Mac OnlyWhen 里粘贴 `Win11-OnlyWhen` 虚拟机生成的连接码，实测 Mac ↔ Win11 跨机 WSS RPC、AI 对话流式输出与微信插件。
2. 推送 `main` 与 `release` 分支后，`release.yml` 将自动构建 `v0.3.0`（`.dmg` + `.exe`）并同步至 GitHub Releases（Latest）与 Cloudflare R2。
