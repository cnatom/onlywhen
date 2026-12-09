# OnlyWhen 移交状态（HANDOFF）

> 本文件采用**覆盖式维护**，严格控制在 **120 行以内**。只保留当前运行基线、活跃待办/待复验项、环境暗礁与下一步行动；历史任务细节请查阅 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- **当前分支**：`refactor/engineering-baseline`（基于 `main` @ `069924b`）
- **自动化验证**：`.venv/bin/pytest` **71 passed**；`.venv/bin/ruff check src tests` **0 errors**；`cd desktop && npx tsc --noEmit && npm run build` **0 errors**；`owhen plugin validate --strict examples/plugins/{wangda,cert}` **passed**
- **本地 App 路径**：`desktop/src-tauri/target/debug/bundle/macos/OnlyWhen.app`（**不在 `/Applications/`**；日常端口 `18790`，`~/.onlywhen`）

## 2. 本轮刚完成（`refactor/engineering-baseline`）

- 彻底退役 `mail.action_server` 门面与 `src/onlywhen/channels/` 冗余抽象层（`telegram` 归入 `outputs/telegram.py`，`weixin` 归入 `plugins/wechat/output.py`，删除 `outputs/channels_out.py`）。
- 彻底完成插件与核心解耦：新增 `src/onlywhen/plugins/hooks.py`（`PluginHooks`），将插件专属 prompt / `singleton_kinds` / `must_speak_kinds` 迁出核心；将 `wangda` / `cert` 转为独立标准插件移至 `examples/plugins/`；`discover_plugins` 支持直接加载 `<home>/plugins` 目录插件。
- `Store` 升级至 `SCHEMA_VERSION = 2`：将 `telegram_receipt` / `weixin_receipt` 迁移收敛为通用 `receipts` JSON 列（保留存量数据并补充迁移回归单测）。
- 统一 `OutputSwitchboard.send_test` 消除 CLI 与 HTTP 路由重复实现；`doctor` 与远程配置镜像消除对具体插件名的硬编码。

## 3. 活跃队列与待复验项（Active Queue）

| 项 | 状态 | 说明 |
| :--- | :--- | :--- |
| 将 `refactor/engineering-baseline` 合入 `main` 并推送 | `open` | 等你确认后即可快进/合并回 `main` 并推远端 |
| 上轮 23 条 QA 缺陷修复（端口自洽/邮箱/远程探活/气泡/深色/Toast/确认弹窗等） | `fixed-awaiting-qa` | 待用 `node e2e/explore_qa.mjs --fresh-memory`（含 `im_theater.mjs`）回归核销 |
| Playwright 确定性 E2E（`e2e/run_e2e.sh`） | `open` | 待启动 Colima/Docker 跑全量 6 门禁回归 |
| 真实 Cloudflare 中继与跨设备连接码实测 | `deferred` | 需部署 Cloudflare 加密中继，暂未获授权部署 |
| 多账号邮箱 watcher 接入 & 运行时 relay 热重载 | `deferred` | 已在 `docs/CODE_INVENTORY.md` 登记为 C1/C2 |

## 4. 环境暗礁（Gotchas）

1. **隔离测试绝不碰 `18790` / `~/.onlywhen`**：日常 `OnlyWhen.app` 跑在 `18790` + `~/.onlywhen`；活体 QA 固定使用 `18915` + `--home e2e/qa_real_home`。
2. **OpenCode v2.4.3 权限沙箱**：必须用 `agents.build.permissions` 数组，命令行动作名是 **`shell`**（不是 `bash`）。
3. **Herdr 高清截图预览**：`explore_qa.mjs` 使用 Kitty Graphics Protocol；需在 `~/.config/herdr/config.toml` 启用 `kitty_graphics = true` 并重启 Herdr。
4. **Codex CLI CR 参数**：`codex exec -m gpt-6.2-sol -c 'model_reasoning_effort="medium"' -s read-only ...`。
5. **未跟踪临时目录**：`e2e/e2e/`、`e2e/interaction_audit.json`、`e2e/package-lock.json`、`e2e/qa_report.md` 勿误提交。

## 5. 下一位接手者的第一步（Next Action）

1. 确认并合并 `refactor/engineering-baseline` 到 `main`。
2. 跑一轮 `node e2e/explore_qa.mjs --fresh-memory`（含 `e2e/im_theater.mjs` 4 幕 AI 社交剧场与 `SHELL_BLOCKED` 严格沙箱），复验 23 项修复并验证新版插件解耦与 `Store` v2 迁移。
