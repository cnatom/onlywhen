# 架构债清理与核心模块瘦身（C1–C4 + 模块拆分）

## 状态

已完成 `CODE_INVENTORY.md` 登记的 C1–C4 全部收敛项、根目录 `onlywhen/` 幽灵 `.pyc` 目录清理，以及 4 个偏重前后端核心文件的模块化拆分；单测、类型检查、Lint、E2E 与桌面联编均验证中/通过。

## 根因

1. **C1 多账号邮箱脱节**：`email_inboxes` / `email_targets` 虽已持久化在 SQLite，但未保存非主收件箱凭证，且 `MailWatcher` / `EmailOutput` 仅读取主 `config.toml`。
2. **C2 中继桥接静态绑定**：`start_relay_bridge_if_paired` 只在服务启动时创建后台线程，运行期间配对或切换设备必须重启服务。
3. **C3/C4 历史冗余**：离线版 `e2e/agentic_qa.mjs` 与活体版 `e2e/explore_qa.mjs` 并存；`src/tomcat/mail/action_server.py` 废弃门面与根目录残留 `onlywhen/` 纯 `.pyc` 缓存目录仍在仓库中。
4. **单文件膨胀**：`channels.py`、`cli.py`、`engines.ts`、`settings.ts` 均在 530–730 行，职责混杂。

## 改动

- **C1**：新增权威模块 `src/tomcat/mail/accounts.py`（统一合并 `config.toml` 与 SQLite 多账号及 `email_inbox_secrets` 独立密钥存储）；`hosts_channels.py`、`email_channels.py`、`watch.py`（多账号独立水位线轮询与单账号容错）、`email_out.py` & `dispatcher.py`（多目标投递与停用/删除生效）全部收敛到该模块。新增 `tests/test_multi_account_email.py`。
- **C2**：`src/tomcat/relay.py` 为 `RelayBridge` 增加 `threading.Event` 即时停止；`src/tomcat/server/relay_bridge.py` 实现线程安全的 `RelayBridgeManager`（幂等 `sync()` 热重载 + `stop()`）；挂载至 `ServerContext` 与 `_ReusableHTTPServer.server_close()`，在 `hosts.py` 所有配对/切机/断开路由与 `cli.py` 启动路径复用同一管理器。新增 `tests/test_relay_hot_reload.py`。
- **C3/C4 & 环境清理**：迁移 `demo.py` 及 4 个测试文件至 `tomcat.server.app` 并删除 `src/tomcat/mail/action_server.py`、`src/tomcat/mail/__init__.py` 懒转发及 `e2e/agentic_qa.mjs`；更新 `AGENTS.md` 与 `docs/CODE_INVENTORY.md`；删除根目录残留 `onlywhen/` 纯 `.pyc` 目录。
- **核心文件拆分**：
  - `src/tomcat/server/routes/channels.py`（620→234 行）拆出 `email_channels.py`（424 行）。
  - `src/tomcat/cli.py`（632→354 行）拆出 `cli_parser.py`（142 行）与 `cli_plugins.py`（171 行）。
  - `desktop/src/views/engines.ts`（732→179 行）拆出 `engine_pollers.ts`（143 行）与 `engine_detail.ts`（459 行）。
  - `desktop/src/views/settings.ts`（537→170 行）拆出 `settings_hosts.ts`（395 行）。

## 验证

- `.venv/bin/pytest -q`：77 项全部通过（含新增 C1 3 项、C2 2 项）。
- `.venv/bin/ruff check src tests`：0 错误。
- `cd desktop && npx tsc --noEmit && npm run build`：零错误通过。
- `scripts/build_desktop.sh`：`owhen-engine` sidecar（9.2 MB）与 `OnlyWhen.app`（42.36 MiB）联编成功；`node e2e/test_e2e.mjs --frozen-engine ...` 通过。
- 双用户确定性 Playwright E2E（`ONLYWHEN_SANDBOX_MODE=1` 隔离双实例）：31/31 次交互审计、8/8 `data-e2e` 契约与几何门禁全绿通过。

## 如何继续

继续推进 `docs/HANDOFF.md` 中的实机跨设备联调（Windows OpenCode 修复验证、真实 Cloudflare 中继验收）与上轮 23 项活体 QA 剩余条目核销。
