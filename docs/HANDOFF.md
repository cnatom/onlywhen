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
| 在 `Win11-OnlyWhen` 全新虚拟机实测 `install.ps1` | `open` | 在虚拟机任意终端（CMD / PowerShell）跑 `powershell -c "irm https://onlywhen.atengmu.top/install.ps1 | iex"`，实测全链路连接 Mac。 |
| GitHub Actions 桌面端自动发版 | `open` | 补充 `.github/workflows/release.yml` 自动打包 Windows `.exe` / macOS `.dmg` 到 GitHub Releases。 |
| 纯净 macOS 虚拟机（`tart`） | `open` | 待 Windows 远端机验收后，用 `tart` 搭纯净 macOS 测双端全新体验。 |
| 仅支持网页登录授权的邮箱 | `deferred` | 本次收件箱走密码或授权码的加密 IMAP。OAuth2、POP 和 Exchange 需要各自的账户接入流程。 |

## 4. 环境事项

- 中继服务：`https://onlywhen-relay.atengmu.top`；一键安装短链：`https://onlywhen.atengmu.top/install.ps1` & `/install.sh`（均由 `ssh google` Caddy 托管，DNS 在 Cloudflare）。
- 本地 Windows 测试机：`~/Virtual Machines.localized/Win11-OnlyWhen.vmwarevm`（已打 `day0` 快照，账号 `atom` / `onlywhen`）。

## 5. 下一步

1. 在 `Win11-OnlyWhen` 虚拟机任意终端（CMD / PowerShell）运行 `powershell -c "irm https://onlywhen.atengmu.top/install.ps1 | iex"`，验收一键安装、开机自启与 Mac 端跨机 WSS 连接体验。
