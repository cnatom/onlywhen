---
name: onlywhen-qa-explorer
description: >
  OnlyWhen 项目专用物理机全真活体探索 QA 测试员 Skill。使用 OpenCode（opencode-go/deepseek-v4.1-flash）+
  Playwright MCP，在物理机拉起独立后台隔离实例（--home e2e/qa_real_home，端口 18915，完全不影响日常 ~/.onlywhen 与 18790），
  以单一连续用户旅程从 Day-0 新用户一路实测真实邮箱 IMAP/SMTP、真实本机 LLM CLI、真实微信全链路及跨业务联动，
  并用极简本地文件目录（e2e/explorer_memory/）长期维护探索地图与独立缺陷单。
  当用户说“让测试员去玩一遍 OnlyWhen”、“跑一下活体探索 QA”、“用真实微信/邮箱/CLI 探索式测试”、
  或刚改完 UI/交互想找黑盒测试员挑刺时触发。
---

# OnlyWhen 物理机全真活体探索 QA 测试员

本 Skill 只负责**黑盒探索、发现真实问题并交付带证据的缺陷报告**（不自动改代码；修复决策交给当前开发 Agent）。

## 核心机制
- **物理机独立后台实例**：自动启动 `.venv/bin/owhen --home e2e/qa_real_home action-server --port 18915`（加载 `desktop/dist`），结束后自动清理进程，**100% 不碰你日常的 `~/.onlywhen` 与 `18790`**。
- **全真环境 + AI 社交剧场**：
  - 自动只读提取本地 `config/config.toml` + `.env` 的真实邮箱凭据供测试员填入测试（报告和记忆文件自动脱敏为 `[REDACTED]`）；
  - 直接复用物理机已安装的真实 LLM CLI（`opencode` / `codex` / `claude` 等）；
  - 通过 `e2e/im_theater.mjs`（零工具权限大模型）自动演绎 4 幕多人群聊/私聊（高噪水群 / 紧急 `@我` / 私聊动态改期 / 跨邮箱线索），经微信插件标准 `POST /api/events/ingest` 协议灌入隔离实例，绝不触碰私人真实微信；
  - 测试员已通过 `agents.build.permissions` 彻底封禁 `shell`/`bash`/`webfetch`/`external_directory`，物理级黑盒隔离。
- **单一连续旅程 + 批量连招 + 文件记忆**：
  - 同一份 `e2e/qa_real_home` 从 Day-0 贯穿全部 3 个阶段（`stage1` Day-0 与真实邮箱 → `stage2` 真实 LLM CLI 与真实微信联动 → `stage3` 设备共享、深色模式与破坏收尾），专门抓跨业务关联 Bug；
  - 每次 `execute` 批量执行 5~10 个 Playwright 动作并打包采集 DOM/Toast/Console/Network，速度与覆盖率大幅提升；
  - 通过 `e2e/explorer_memory/`（`MEMORY.md` + `map.md` + `findings/*.md`）跨阶段、跨运行持久化记忆。

## 启动与实时进度

1. 按本轮范围选择下方命令。先运行 `.venv/bin/owhen --help` 检查本地入口。若导入失败，用 `uv pip install --python .venv/bin/python -e .` 刷新当前仓库的可编辑安装，再复查。
   启动前检查 `HERDR_ENV=1`。在 Herdr 内自动读取 `herdr` 技能，用 `herdr pane current --current` 核对当前窗格。若继承的窗格 ID 已失效，先核对当前会话的标签页和窗格列表，只使用能够确认的窗格 ID。使用该 ID 在同一标签页右侧分屏，保留当前焦点和仓库工作目录。

   ```bash
   herdr pane split --pane "$caller_pane" --direction right --cwd "$PWD" --no-focus
   ```

2. 从创建结果的 `.result.pane.pane_id` 获取新窗格 ID，命名为「OnlyWhen QA」。通过 `herdr pane run` 在新窗格前台运行所选命令，保留探索脚本的彩色阶段标题、OpenCode `--thinking` 输出、Playwright 动作和受终端支持的 Kitty 截图预览。以下用全场景演示，其他范围只替换 `node` 命令及参数。

   ```bash
   herdr pane rename "$qa_pane" 'OnlyWhen QA'
   herdr pane run "$qa_pane" 'node e2e/explore_qa.mjs; qa_status=$?; printf "\n[onlywhen-qa-exit] %s\n" "$qa_status"'
   ```

   如果测试已启动且有实时日志，右侧窗格跟随该日志并复用本轮结果，优先保留 ANSI 颜色。只启动一个实例。若当前 Herdr 窗格无法核实，或不在 Herdr 中，直接用本地终端运行，并在会话中汇报进度。

3. 用 `herdr pane read "$qa_pane" --source recent-unwrapped --lines 40` 确认窗格已有本轮输出。持续检查阶段结果，直到看到本轮退出标记并读到对应报告。启动或超时时先核对窗格输出和本轮日志，明确失败阶段后再决定是否恢复运行。结束后保留右侧窗格供用户回看。

## 执行命令

### 1. 完整全真旅程探索（推荐：Day-0 → 真实邮箱 → 真实 LLM CLI & 微信 → 深色/破坏收尾）
```bash
node e2e/explore_qa.mjs
```

### 2. 聚焦某次改动重点折腾（同时保留全流程好奇心）
```bash
node e2e/explore_qa.mjs --focus "邮箱验证与微信通道联动"
```

### 3. 单阶段调试 / 保留上次测试 home / 重置长期记忆
```bash
# 只跑第 1 阶段（Day-0 冷启动 + 真实邮箱）
node e2e/explore_qa.mjs --scope stage1

# 在已有 e2e/qa_real_home 基础上继续跑第 2 阶段（真实 LLM CLI + 微信）
node e2e/explore_qa.mjs --scope stage2 --keep-home

# 清空 e2e/explorer_memory/ 从全新记忆开始
node e2e/explore_qa.mjs --fresh-memory
```

## 交付物
- **最新汇总报告**：`e2e/explorer_report.md`
- **长期文件记忆**：`e2e/explorer_memory/`（`MEMORY.md`、`map.md`、`findings/*.md`）
- **历史归档与证据截图**：`e2e/explorer_runs/<timestamp>/screenshots/`

## 调用后的汇报要求
执行完成后，读取 `e2e/explorer_report.md`，向用户简洁汇报：
1. 本次探索执行的阶段、累计 Playwright 操作数、总耗时，以及发现的 P0 / P1 / P2 数量；
2. 按严重级列出最关键的真实缺陷（附截图路径、跨业务影响与复现要点）；
3. 询问用户希望由当前开发 Agent 优先修复哪些条目，**不要擅自修改业务代码**。
