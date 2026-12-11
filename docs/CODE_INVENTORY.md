# 代码资产索引与反膨胀登记（OnlyWhen）

本文件是 OnlyWhen 仓库的唯一代码资产索引：回答「某个概念现在唯一的权威实现在哪里」，并登记已知的待收敛项与退役项。新建任何文件、模块、目录或能力前，必须先查阅本文件并做全仓检索，给出「复用 / 扩展 / 新建」结论。

## 0. 使用约定

- 一个概念只允许有一个权威实现；发现第二处实现时必须并入权威实现或在此登记为 `candidate`。
- 禁止用 `_old`、`_v1`、`_legacy`、`_backup`、`copy` 命名保留旧实现；历史由 Git 保存。
- 状态字段取值：`active`（在用）、`candidate`（疑似重复/待收敛）、`deprecated`（已决定退役，待执行）、`retired`（已退役）。
- 本文档只登记「有什么、在哪里、什么状态」；详细运行态现场写在 `docs/HANDOFF.md`，阶段性任务过程写在 `worklogs/`。

## 1. 权威实现索引

| 概念 | 权威实现 | 栈 | 消费者 | 状态 |
| :--- | :--- | :--- | :--- | :--- |
| 统一数据目录、配置与环境解析 | `src/onlywhen/config.py` | Python | CLI / Server / Desktop | active |
| SQLite 持久化与原子元数据更新 | `src/onlywhen/core/store.py`（`SCHEMA_VERSION = 1`、`update_meta`、`list_open_loops`） | Python | 全后端 | active |
| 多账号邮箱收件箱与提醒目标解析 | `src/onlywhen/mail/accounts.py`（`list_email_inboxes`、`resolve_active_inboxes`、`list_email_targets`、`resolve_active_targets`） | Python | API / `MailWatcher` / `EmailOutput` | active |
| 收件箱自动配置与连接 | `src/onlywhen/mail/autoconfig.py`（发现、探测、验证）、`src/onlywhen/mail/imap.py`（同一套加密与认证） | Python | 收件箱 API / `MailWatcher` | active |
| HTTP 控制面路由与请求/CORS 校验 | `src/onlywhen/server/http.py`、`src/onlywhen/server/app.py` | Python | Desktop / Web / Companion | active |
| 服务依赖容器与远程 E2EE WebSocket 桥接 | `src/onlywhen/server/context.py`、`src/onlywhen/relay_ws.py`、`src/onlywhen/relay.py`、`src/onlywhen/server/relay_bridge.py`、`relay/self-hosted/main.go` | Python + Go | 全路由 / 中继 | active |
| HTTP 领域路由 | `src/onlywhen/server/routes/{system,feed,harnesses,channels,email_channels,plugins,pet,hosts}.py` | Python | Desktop / Web | active |
| 集中式 LLM 提示词配置与 Jinja2 渲染引擎 | `src/onlywhen/agent/prompts.yaml`、`src/onlywhen/agent/prompts.py` | YAML + Python | Pet / Companion / Judge / Dream / Converse / Harness | active |
| 后端领域服务（气泡上下文/引擎聚合/设备通道） | `src/onlywhen/server/services/{pet_context,harnesses,hosts_channels}.py` | Python | HTTP 路由 | active |
| CLI 入口、参数解析、生命周期卸载与插件子命令 | `src/onlywhen/cli.py`、`src/onlywhen/cli_parser.py`、`src/onlywhen/lifecycle.py`、`src/onlywhen/cli_plugins.py`（8 个核心命令） | Python | 用户 / AI 助手 / 安装脚本 | active |
| 版本检查、CLI/远端自更新与 Tauri 更新联动 | `src/onlywhen/updater.py`、`desktop/src-tauri/src/lib.rs`、`desktop/src/core/updater.ts` | Python + Rust + TS | CLI / Server / Desktop | active |
| 本地 LLM CLI 引擎目录、自托管工具链、环境还原、状态缓存、常驻流式与鉴权 | `src/onlywhen/harness/{managed_tools,shell_env,status_manager,codex_app_server,opencode_server,versions,discovery,installer,auth,catalog}.py` | Python | Server / Judge / Pet | active |
| 通用插件协议与 SDK | `src/onlywhen/plugins/{base,sdk,catalog}.py` | Python | 所有可选通道插件 | active |
| 微信可选通道插件（含独立 UI、账号存储与 CLI） | `src/onlywhen/plugins/wechat/{__init__,accounts,cli,reader}.py` | Python + HTML | 按需安装 | active |
| 桌面端核心层（类型/状态/API/DOM/平台抽象） | `desktop/src/core/{types,state,api,dom,platform}.ts` | TypeScript | Desktop / Web UI | active |
| 桌面端协调入口与样式 | `desktop/src/main.ts`、`desktop/src/styles.css` | TypeScript + CSS | Desktop / Web UI | active |
| 桌面端业务视图 | `desktop/src/views/{feed,pet_chat,channels,email_channel,marketplace,engines,engine_detail,engine_pollers,settings,settings_hosts,onboarding}.ts` | TypeScript | Desktop / Web UI | active |
| 桌面端与 Sidecar 联编构建 | `scripts/build_desktop.sh`（PyInstaller `owhen-engine` + Tauri `OnlyWhen.app`） | Bash | 本地构建与部署 | active |
| 单仓 Git Worktree 生命周期管理 | `scripts/worktree`、`docs/GIT_WORKTREE_STANDARD.md` | Python 3 (stdlib) | AI / 开发者并行开发 | active |
| 确定性 E2E 6 条硬门禁 | `e2e/test_e2e.mjs`、`e2e/run_e2e.sh`（Docker `fresh:18899` + `veteran:18900`） | Node + Playwright | CI / 回归门禁 | active |
| 物理机全真活体探索 QA 测试员 | `e2e/explore_qa.mjs`、`.agents/skills/onlywhen-qa-explorer/SKILL.md` | Node + OpenCode + Playwright MCP | 黑盒探索式 QA 与视觉巡逻 | active |
| AI 社交剧场（虚拟 IM 多人聊天模拟器） | `e2e/im_theater.mjs`（零工具 LLM + 微信 `ingest` 协议） | Node + OpenCode | 活体探索 Stage 2 | active |

## 2. 已知待收敛项 / 技术债登记

| 编号 | 项目 | 现状与目标 | 状态 |
| :--- | :--- | :--- | :--- |
| C1 | 多账号邮箱监听与提醒发送 | 已收敛到单一权威解析层 `src/onlywhen/mail/accounts.py`，`MailWatcher` 与 `EmailOutput` 已统一遍历 SQLite + 主配置启用的多账号。 | retired |
| C2 | 运行时中继桥接热重载 | 已在 `src/onlywhen/server/relay_bridge.py` 实现线程安全的 `RelayBridgeManager.sync()`，由 `hosts.py` 配对路由自动触发热切换并在服务关闭时回收。 | retired |
| C3 | `e2e/agentic_qa.mjs` 与 `e2e/explore_qa.mjs` | 离线版 `e2e/agentic_qa.mjs` 已退役删除，统一由 `e2e/explore_qa.mjs` 承担活体探索与视觉审计。 | retired |
| C4 | `src/onlywhen/mail/action_server.py` 门面 | 已将全仓引用迁移至 `onlywhen.server.app` 并删除 `action_server.py` 门面。 | retired |
| C5 | 旧品牌 `tomcat` 包目录与 Pre-launch 兼容层 | 已将 `src/tomcat/` 全面统一为 `src/onlywhen/`，清除全部旧 `TOMCAT_*` 环境变量、SQLite 迁移 shim、双写 meta key、死路由/死 CSS/死 E2E 文件与插件隔离泄漏。 | retired |

## 3. 非事实源目录保留策略

- `e2e/explorer_runs/`、`e2e/explorer_memory/`、`e2e/explorer_report.md`、`e2e/qa_real_home/`、`e2e/screenshots/` 均已加入 `.gitignore`，仅作本地运行与 QA 记忆载体，不入库。
- `worklogs/` 记录单次大任务交接现场与验证证据，不作为长期架构规范事实源。
