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
| SQLite 持久化与原子元数据更新 | `src/onlywhen/core/store.py`（`SCHEMA_VERSION = 2`、通用 `receipts` JSON 列、`update_meta`、`list_open_loops`） | Python | 全后端 | active |
| HTTP 控制面路由与请求/CORS 校验 | `src/onlywhen/server/http.py`、`src/onlywhen/server/app.py` | Python | Desktop / Web / Companion | active |
| 服务依赖容器与远程 E2EE RPC 代理 | `src/onlywhen/server/context.py`、`src/onlywhen/server/relay_bridge.py` | Python | 全路由 / 中继 | active |
| HTTP 领域路由 | `src/onlywhen/server/routes/{system,feed,harnesses,channels,plugins,pet,hosts}.py` | Python | Desktop / Web | active |
| 后端领域服务（气泡上下文/引擎聚合/设备通道） | `src/onlywhen/server/services/{pet_context,harnesses,hosts_channels}.py` | Python | HTTP 路由 | active |
| CLI 入口与子命令分发 | `src/onlywhen/cli.py`（`owhen` / `onlywhen` / `tomcat`） | Python | 用户 / AI 助手 | active |
| 本地 LLM CLI 引擎目录、发现、安装与鉴权 | `src/onlywhen/harness/{versions,discovery,installer,auth,catalog}.py` | Python | Server / Judge / Pet | active |
| 输出通道总控与统一测试发送 | `src/onlywhen/outputs/{switchboard,base,email_out,html_feed,pet_out,telegram,webhook}.py` | Python | Dispatcher / Server / CLI | active |
| 插件协议、Hooks、SDK 与目录插件加载 | `src/onlywhen/plugins/{__init__,base,hooks,sdk,catalog}.py` | Python | 所有可选/第三方插件 | active |
| 微信可选通道插件（含独立 UI、输出与 CLI） | `src/onlywhen/plugins/wechat/`（含 `output.py`） | Python + HTML | 按需安装 | active |
| 独立示例插件（Wangda / Cert） | `examples/plugins/{wangda,cert}/` | Python + JSON | `owhen plugin install` | active |
| 桌面端核心层（类型/状态/API/DOM/平台抽象） | `desktop/src/core/{types,state,api,dom,platform}.ts` | TypeScript | Desktop / Web UI | active |
| 桌面端协调入口与样式 | `desktop/src/main.ts`、`desktop/src/styles.css` | TypeScript + CSS | Desktop / Web UI | active |
| 桌面端业务视图 | `desktop/src/views/{feed,pet_chat,channels,email_channel,marketplace,engines,settings,onboarding}.ts` | TypeScript | Desktop / Web UI | active |
| 桌面端与 Sidecar 联编构建 | `scripts/build_desktop.sh`（PyInstaller `owhen-engine` + Tauri `OnlyWhen.app`） | Bash | 本地构建与部署 | active |
| 确定性 E2E 6 条硬门禁 | `e2e/test_e2e.mjs`、`e2e/run_e2e.sh`（Docker `fresh:18899` + `veteran:18900`） | Node + Playwright | CI / 回归门禁 | active |
| 离线多模态视觉审计 | `e2e/agentic_qa.mjs` | Node + OpenCode | 按需视觉走查 | active |
| 物理机全真活体探索 QA 测试员 | `e2e/explore_qa.mjs`、`.agents/skills/onlywhen-qa-explorer/SKILL.md` | Node + OpenCode + Playwright MCP | 黑盒探索式 QA | active |
| AI 社交剧场（虚拟 IM 多人聊天模拟器） | `e2e/im_theater.mjs`（零工具 LLM + 微信 `ingest` 协议） | Node + OpenCode | 活体探索 Stage 2 | active |

## 2. 已知待收敛项 / 技术债登记

| 编号 | 项目 | 现状与目标 | 状态 |
| :--- | :--- | :--- | :--- |
| C1 | 多账号邮箱监听与提醒发送 | `email_inboxes` / `email_targets` 已持久化在 SQLite `meta`，但 `watch.py` 与 `email_out.py` 仍主要读取主 `config.toml` 邮箱配置；后续应收敛为统一遍历 SQLite 多账号列表。 | candidate |
| C2 | 运行时中继桥接热重载 | `src/onlywhen/server/relay_bridge.py` 在服务启动时绑定配对态，运行时切换配对需重启服务；后续可补充动态热重载。 | candidate |
| C3 | `e2e/agentic_qa.mjs` 与 `e2e/explore_qa.mjs` | 离线看图审计与活体 Playwright MCP 探索目前并存；待活体探索稳定覆盖视觉巡逻后，可评估是否退役离线版。 | candidate |
| C4 | `src/onlywhen/mail/action_server.py` 门面与 `src/onlywhen/channels/` 冗余抽象 | 已在 `refactor/engineering-baseline` 彻底移除（`channels/telegram.py` → `outputs/telegram.py`，`channels/weixin.py` → `plugins/wechat/output.py`，`channels_out.py` 与 `action_server.py` 删除）。 | retired |

## 3. 非事实源目录保留策略

- `e2e/explorer_runs/`、`e2e/explorer_memory/`、`e2e/explorer_report.md`、`e2e/qa_real_home/`、`e2e/screenshots/` 均已加入 `.gitignore`，仅作本地运行与 QA 记忆载体，不入库。
- `worklogs/` 记录单次大任务交接现场与验证证据，不作为长期架构规范事实源。
