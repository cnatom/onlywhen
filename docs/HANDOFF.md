# OnlyWhen 移交状态（HANDOFF）

> 本文件采用**覆盖式维护**，严格控制在 **120 行以内**。只保留当前运行基线、活跃待办/待复验项、环境暗礁与下一步行动；历史任务细节请查阅 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- **分支与提交**：`main` @ `a80e944`（已同步 `origin/main`）
- **自动化验证**：`.venv/bin/pytest` **70 passed**；`.venv/bin/ruff check src tests` **0 errors**；`cd desktop && npx tsc --noEmit && npm run build` **0 errors**
- **本地部署状态**：已通过 `bash scripts/build_desktop.sh` 同步重打 `owhen-engine` sidecar（9.1 MB）与 `OnlyWhen.app`（42.19 MiB）；本地已重启，`http://127.0.0.1:18790/health` 返回 `{"ok": true}`
- **本地 App 路径**：`desktop/src-tauri/target/debug/bundle/macos/OnlyWhen.app`（**不在 `/Applications/`**）

## 2. 本轮刚完成

- 建成项目专用活体探索 QA Skill（`.agents/skills/onlywhen-qa-explorer/SKILL.md` + `e2e/explore_qa.mjs`）与 AI 社交剧场（`e2e/im_theater.mjs`），实跑完整 3 阶段物理机全真探索并邮件发送结果至 `cnatom@icloud.com`。
- 一次性修复本轮活体探索发现的 **全部 23 条缺陷**（9 P1 + 14 P2），详见 `worklogs/2026-12-09_qa-explorer-and-23-fixes.md`。

## 3. 活跃队列与待复验项（Active Queue）

| 项 | 状态 | 说明 |
| :--- | :--- | :--- |
| 本轮 23 条 QA 缺陷修复（端口自洽/邮箱校验与墓碑/远程探活/气泡上下文/深色对比度/Toast/确认弹窗/模型搜索等） | `fixed-awaiting-qa` | 代码、单测与打包已完成，待下轮用 `onlywhen-qa-explorer`（含 `im_theater.mjs`）回归复验后标记 `verified` |
| Playwright 确定性 E2E（`e2e/run_e2e.sh`） | `open` | 已在 `e2e/test_e2e.mjs` 补齐 `dialog` 自动确认，待启动 Colima/Docker 后跑一遍全量 6 门禁回归 |
| 真实 Cloudflare 中继与跨设备连接码实测 | `deferred` | 需部署 Cloudflare 加密中继，暂未获授权部署 |
| 多账号邮箱 watcher 接入 & 运行时 relay 热重载 | `deferred` | 已在 `docs/CODE_INVENTORY.md` 登记为 C1/C2 |

## 4. 环境暗礁（Gotchas）

1. **隔离测试绝不碰 `18790` / `~/.onlywhen`**：日常 `OnlyWhen.app` 跑在 `18790` + `~/.onlywhen`；活体 QA 固定使用 `18915` + `--home e2e/qa_real_home`，退出自动清理进程。
2. **OpenCode v2.4.3 权限沙箱写法**：必须用 `agents.build.permissions` 数组，且命令行工具动作名叫 **`shell`**（不是 `bash`）；已实测 `SHELL_BLOCKED` 生效。
3. **Herdr 高清截图预览**：`explore_qa.mjs` 已切为 Kitty Graphics Protocol；需取消 `~/.config/herdr/config.toml` 中 `# kitty_graphics = true` 注释并重启 Herdr，外层终端需支持 Kitty Graphics。
4. **Codex CLI CR 参数**：本机 Codex CLI 为 `0.174.0`，调用模型参数为 `codex exec -m gpt-6.2-sol -c 'model_reasoning_effort="medium"' -s read-only ...`。
5. **未跟踪临时目录**：`e2e/e2e/`、`e2e/interaction_audit.json`、`e2e/package-lock.json`、`e2e/qa_report.md` 为历史 E2E 运行残留，勿误提交。

## 5. 下一位接手者的第一步（Next Action）

1. 跑一轮带 **AI 社交剧场（`e2e/im_theater.mjs`）+ `SHELL_BLOCKED` 严格沙箱** 的活体回归验证（`node e2e/explore_qa.mjs --fresh-memory`），逐条核销上述 `fixed-awaiting-qa` 的 23 条修复，并重点验证 Silence-First 水群零误报与紧急 `@我` 实时入信号流。
2. 可选：启动 Colima 后跑 `bash e2e/run_e2e.sh` 校验 6 条确定性 E2E 硬门禁。
