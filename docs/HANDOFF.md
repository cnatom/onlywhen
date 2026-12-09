# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- 当前基线为 `main`，已上线官方自托管 Go E2EE WebSocket 盲中继 `https://onlywhen-relay.atengmu.top`（部署于 `ssh google` + Caddy 自动 HTTPS，Cloudflare DNS 仅 DNS 模式）。
- OnlyWhen 已内置默认官方中继 `DEFAULT_RELAY_URL = "https://onlywhen-relay.atengmu.top"`，实现零配置一键共享连接码；`WSClient` 自动兼容系统/环境变量 HTTP CONNECT 代理（Clash/Surge 等）。
- Python 95/95、Ruff、Vite 构建与 `wss://onlywhen-relay.atengmu.top` 实网 E2EE RPC 压测全部通过。

## 2. 本轮结果

- **自建 Go E2EE 盲中继 (`relay/self-hosted/`)**：
  - 新增 `relay/self-hosted/main.go`（含每房间连接上限、2 MiB 单帧上限、60 msg/s 限频、纯内存零落盘转发）与 `Dockerfile`，已作为 `onlywhen-relay.service` + `caddy.service` 部署至 `personal-vps`（`34.3.97.249`，GCP 防火墙放行 80/443），`https://onlywhen-relay.atengmu.top/health` 正常返回 `{"ok":true,"ws":true,"protocol":2}`。
- **零配置默认中继 + 代理穿透**：
  - `src/tomcat/relay.py` 新增 `DEFAULT_RELAY_URL`；`hosts.py` `POST /api/link/init` 与 `channels.py` 自动默认使用该中继并支持 `regenerate` 重置连接码；`settings_hosts.ts` 开箱即可直接开启「允许其他设备连接这台电脑」生成连接码。
  - `src/tomcat/relay_ws.py` 新增 `urllib.request.getproxies()` + HTTP `CONNECT` 代理穿透，实测经本机 Clash 代理直连 `wss://onlywhen-relay.atengmu.top` 三次 E2EE RPC 均稳定 ~630ms。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 切换 Mac ↔ Windows 到新中继 | `open` | 需在 Windows 端拉取最新代码重启并重新生成连接码（或在 Mac 端连接新码），即可全程走 `wss://onlywhen-relay.atengmu.top` 与流式对话。 |
| 完整 Playwright E2E | `fixed-awaiting-qa` | 双用户套件已通过，待在双机切换新中继后做跨机活体实测。 |
| 仅支持网页登录授权的邮箱 | `deferred` | 本次收件箱走密码或授权码的加密 IMAP。OAuth2、POP 和 Exchange 需要各自的账户接入流程。 |

## 4. 环境事项

- 官方默认中继：`https://onlywhen-relay.atengmu.top`（`ssh google` 上 `onlywhen-relay.service` + `caddy.service`；DNS 在 Cloudflare 通过 `flarectl` 管理）。
- 日常实例为 `18790` 和 `~/.onlywhen`；活体 QA 默认端口 `18915` 与 `e2e/qa_real_home`。

## 5. 下一步

1. 在 Windows 端拉取最新代码并重启 OnlyWhen，用 `onlywhen-relay.atengmu.top` 的新连接码连接 Mac，验收毫秒级按钮与实时流式 AI 对话。
