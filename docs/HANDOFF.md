# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-11）

- 当前基线为 `main`，传输层已彻底收敛为 **单一权威实现：纯 WebSocket 全双工 E2EE 长连接**，移除全部旧版 HTTP 短轮询降级代码与假在线状态。
- 官方中继 `https://onlywhen-relay.atengmu.top` 与唯一安装短链 `https://onlywhen.atengmu.top/install.{ps1,sh}` 均已在线运行。
- Python **95/95**、Ruff、`go vet` 和 TypeScript/Vite 构建全部通过。

## 2. 本轮结果（移除旧版 HTTP 短轮询 + 严格 Fail-Closed 在线判定）

- **单一传输层收敛（零旧版轮询残留）**：
  - `src/tomcat/relay.py`、`relay/self-hosted/main.go`、`relay/cloudflare-worker/worker.js` 全面移除 `/send`、`/poll`、`poll_via_relay`、`_run_http_poll_window` 与内存游标/队列，仅保留纯全双工 WebSocket 盲转发。
  - `src/tomcat/server/context.py` `proxy_remote_rpc()` 改为只要 WSS 未连接或 `peer_online` 不为真即秒级 fast-fail `503`。
- **严格 Fail-Closed 在线状态（消灭假绿点）**：
  - `get_relay_transport_status()` 与 `RelayBridge.transport_status()` 永远返回严格布尔值（绝不返回模糊的 `None`），并在断线 `_drop_ws()` 时立即广播离线 `peer_state`。
  - `src/tomcat/server/services/hosts_channels.py` 移除硬编码 `"online": True`，改为输出真实 WSS 对端在线状态。
  - `desktop/src/main.ts`、`pet_chat.ts`、`settings.ts`、`settings_hosts.ts` 四处 UI 统一按 `peer_online === true` 渲染在线绿点，离线时清晰显示「已离线」并保留只读缓存浏览。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 在 `Win11-OnlyWhen` 全新虚拟机实测 `install.ps1` | `open` | 直接在虚拟机 PowerShell 跑 `irm https://onlywhen.atengmu.top/install.ps1 | iex`，实测全链路连接 Mac。 |
| GitHub Actions 桌面端自动发版 | `open` | 补充 `.github/workflows/release.yml` 自动打包 Windows `.exe` / macOS `.dmg` 到 GitHub Releases。 |
| 纯净 macOS 虚拟机（`tart`） | `open` | 待 Windows 远端机验收后，用 `tart` 搭纯净 macOS 测双端全新体验。 |
| 仅支持网页登录授权的邮箱 | `deferred` | 本次收件箱走密码或授权码的加密 IMAP。OAuth2、POP 和 Exchange 需要各自的账户接入流程。 |

## 4. 环境事项

- 中继服务：`https://onlywhen-relay.atengmu.top`；一键安装短链：`https://onlywhen.atengmu.top/install.ps1` & `/install.sh`（均由 `ssh google` Caddy 托管，DNS 在 Cloudflare）。
- 本地 Windows 测试机：`~/Virtual Machines.localized/Win11-OnlyWhen.vmwarevm`（已打 `day0` 快照，账号 `atom` / `onlywhen`）。

## 5. 下一步

1. 在 `Win11-OnlyWhen` 虚拟机 PowerShell 里直接运行 `irm https://onlywhen.atengmu.top/install.ps1 | iex`，验收一键安装、开机自启与 Mac 端跨机 WSS 连接体验。
