# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- 当前基线为 `main`，包含 T3 Code 风格全双工 WebSocket E2EE 远端连接架构、全量按钮同步 RPC、远端 AI 流式对话、收件箱自动配置与微信插件 fail-closed 三层门禁。
- Python **95/95**、Ruff 和 TypeScript/Vite 构建全部通过。

## 2. 本轮结果（T3 Code 风格远端连接与全量按钮体验升级）

- **Cloudflare Worker 升级为 Durable Object WebSocket Hibernation**：
  - `relay/cloudflare-worker/worker.js` 新增 `/room/:id/ws?role=brain|companion` 全双工长连接转发与 `peer_state` 在线感知；同时用 `Date.now() * 1000` 单调递增 `seq` 与 `since > this.seq` 自动重置彻底修复 DO 休眠重启后游标永久失步的 Bug。
- **零依赖 RFC 6455 WebSocket 客户端 + 连接复用**：
  - 新增 `src/tomcat/relay_ws.py`（纯 Python stdlib + `select`/`_io_lock` 全双工 SSL 安全读写），`src/tomcat/relay.py` 让 `RelayClient` 自动复用已建立的常驻 WSS 通道（0 额外 TLS 握手、0 短轮询等待），并在旧 Worker 上自动降级 HTTP 轮询。
  - `context.py` `proxy_remote_rpc()` 在 WSS 确认远端离线时立即 fast-fail `503`，不再干等 15 秒。
- **并发 RPC 派发 + 事件驱动即时快照推送**：
  - `src/tomcat/server/relay_bridge.py` 用 `ThreadPoolExecutor(max_workers=8)` 并发执行远端 RPC，消除队头阻塞；任何远端写操作成功或 Companion 上线后立即触发快照推送（60ms 合并防抖），Companion 侧同步推送 SSE `overview_updated` 与 `peer_state`。
- **全量后端路由与远端 AI 流式对话统一**：
  - `pet.py`：`POST /api/pet/reply`、`/api/pet/mode`、`/api/pet/focus` 全部改为同步 RPC；Brain 侧 `_reply_worker` 将 `chat_delta` 节流 120ms 实时经 WSS 推回 Mac，最终 `bubble` 带 `engine_label`/`model` 与重试兜底。
  - `feed.py`、`channels.py`：`decisions/{ack,unack,delete,feedback}`、`timers/{,cancel}`、`inputs/toggle` 全部走同步 RPC 并即时镜像更新 `remote_overview`（修复远端 `input_switches` 读本机的 Bug）。
- **全量前端按钮与防卡死体验优化**：
  - `pet_chat.ts`：新增 75 秒思考超时兜底 + 快照对账自动解除 `petThinking` + 实时 `chat_delta`/`overview_updated`/`peer_state` 响应 + 发送按钮防双击；`feed.ts`、`engines.ts`、`wechat/ui/index.html` 全面移除假乐观写入，统一为显式 loading + 失败回滚。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 部署新版 Cloudflare Worker | `open` | 需在 `relay/cloudflare-worker/` 执行 `npx wrangler deploy` 上线 WebSocket Hibernation 中继。 |
| 更新 Windows 端 OnlyWhen | `open` | Windows 端拉取最新代码并重启后即可启用双端 WSS 长连接与远端流式 `chat_delta`。 |
| 完整 Playwright E2E | `fixed-awaiting-qa` | 双用户套件已通过，待在新版中继上线后做跨机实测。 |
| 仅支持网页登录授权的邮箱 | `deferred` | 本次收件箱走密码或授权码的加密 IMAP。OAuth2、POP 和 Exchange 需要各自的账户接入流程。 |

## 4. 环境事项

- 日常实例为 `18790` 和 `~/.onlywhen`；活体 QA 默认端口 `18915` 与 `e2e/qa_real_home`。
- 本地无 Docker 跑双用户 E2E 时需同时设置 `ONLYWHEN_SANDBOX_MODE=1` 与 `ONLYWHEN_WEB_DIST="$PWD/desktop/dist"`，并对 `fresh` 隔离 `HOME` 与 `PATH`。

## 5. 下一步

1. 部署 `relay/cloudflare-worker`（`npx wrangler deploy`）并重启 Windows 端，实测 Mac ↔ Windows 的 WSS 秒级按钮响应与 AI 实时流式对话。
