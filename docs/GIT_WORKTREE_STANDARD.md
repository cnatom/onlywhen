# Git Worktree 管理规范（OnlyWhen）

本文是 OnlyWhen 单仓并行开发与多 Agent 协作的权威 worktree 生命周期规范。目标是在不互相污染工作树、端口、本地数据与桌面常驻实例的前提下，支持多个 AI Agent 并行开发。

---

## 1. 目标与边界

- **所有代码改动进 worktree**：凡是需要写入仓库代码的开发、修复、重构、测试补充或配置修改任务，AI 必须在首次写入前被动触发创建独立 worktree 与独立分支，无需用户另行下达“创建 worktree”指令。
- **只读不触发**：代码阅读、诊断、状态检查、不修改文件的测试/构建不创建 worktree。
- **单一确定性入口**：AI 统一通过 `scripts/worktree` 改变 worktree 状态；禁止绕过脚本直接执行会改变状态的 `git worktree add/remove/prune`、`git rebase` 或 `git merge`。只读命令（`git status`、`git log`、`git diff`、`git worktree list`）可直接执行。
- **不与宿主原生隔离套娃**：运行 `scripts/worktree status` 判断当前目录角色：
  - 若当前会话已位于**归属明确、与本任务匹配**的 linked worktree（或宿主已通过 subagent `branch/share` 等机制分配独立工作区），直接复用，禁止二次建 worktree。
  - 严禁复用其他任务、其他 Agent 或状态不明的 worktree，也严禁在主工作树（`main`）直接实施写任务。
- **授权边界**：
  - **被动触发**：授权建立隔离 worktree 并在其中完成开发、验证与 **自动 commit**（遵循 `AGENTS.md` 提交规则）。
  - **显式授权**：`merge`（合回 `main`）、`remove`（移除 worktree）与 `push`（推送远端）必须获得用户针对精确 worktree / 分支的明确授权。
  - **严格禁止**：`scripts/worktree` 永远不会自动执行 `commit`、`stash`、`reset`、`fetch`、`pull` 或 `push`。

---

## 2. 目录布局与分支命名

新 worktree 统一放在主仓库**同级目录**，严禁嵌套在主仓库内部（避免 AI 工具向上扫描重复加载 `AGENTS.md`，也避免误提交）：

```text
../onlywhen                 # 主工作树（保持干净，通常停留在 main）
../onlywhen.wt-<slug>       # 任务 worktree（与主仓库同级）
```

分支名只允许以下格式（由 `scripts/worktree new` 强校验）：

```text
feat/<kebab-case-slug>
fix/<kebab-case-slug>
chore/<kebab-case-slug>
docs/<kebab-case-slug>
test/<kebab-case-slug>
refactor/<kebab-case-slug>
```

同一分支不能被两个 worktree 同时 checkout。

---

## 3. 依赖自举与运行时隔离（OnlyWhen 专属约束）

`git worktree add` 不会复制 `.gitignore` 里的本地产物（`.venv`、`desktop/node_modules`、`desktop/src-tauri/target`、`.env`）。多 Agent 并行时必须遵守以下隔离约束：

1. **Python 依赖自举**：`scripts/worktree new` 默认自动在新建 worktree 内执行 `uv sync --frozen`（利用全局硬链接缓存，耗时极短）；无网络或测试场景可传 `--no-bootstrap`。
2. **前端 / Rust 按需初始化**：仅在任务触及 `desktop/` 时按需运行 `npm ci`；需要减少多 worktree 重复编译 Rust 时，可复用共享的 `CARGO_TARGET_DIR`。
3. **数据目录与端口硬隔离**：
   - worktree 内运行后端、CLI 或 E2E 时，**严禁触碰日常 `~/.onlywhen` 与 `18790` 端口**。
   - 必须通过 `--home <临时或隔离目录>`（或 `ONLYWHEN_HOME`）和独立/动态端口运行隔离实例。
4. **桌面端重建与重启时机**：
   - 在 worktree 开发阶段，只做单元测试、前端/Rust 构建检查与隔离实例验证，**不要覆盖并重启本机唯一的 `OnlyWhen.app`**。
   - **仅在合并回 `main` 后**（或用户明确指定以某个 worktree 作为当前本机预览时），执行 `scripts/build_desktop.sh` 重建并重启 `OnlyWhen.app`，再验证 `http://127.0.0.1:18790/health`。
5. **共享热点防冲突**：`pyproject.toml`、`uv.lock`、`src/onlywhen/core/store.py` schema、`desktop/package-lock.json`、`desktop/src-tauri/Cargo.lock` 等共享热点不建议多个并行 worktree 同时大改；若必须同时改，指定一个集成 worktree 统一收口。

---

## 4. 标准生命周期

### 4.1 检查当前状态与健康度

```bash
scripts/worktree status
scripts/worktree list
scripts/worktree doctor
```

- `status`：报告当前目录是 `main worktree` 还是 `linked worktree`、当前分支与脏状态。
- `list`：列出所有 worktree 的路径、分支、HEAD、clean/dirty 与布局合规状态。
- `doctor`：缺失路径或损坏元数据报 `ERROR`（退出码 1）；非标准布局、dirty、detached 或未完成 Git 操作报 `WARN`（退出码 0）。

### 4.2 新建任务 worktree（AI 被动触发）

```bash
scripts/worktree new --branch feat/example-feature
# 或显式指定基线：
scripts/worktree new --branch fix/mail-retry --base main
```

前置校验（任一不满足直接拒绝并报告阻塞，禁止绕过或擅自 stash/reset）：
- 主工作树干净且无进行中的 Git 操作（merge/rebase/cherry-pick/revert/bisect）；
- 分支名符合命名规范且本地尚不存在；
- 基线可解析为提交（未传 `--base` 时默认取主工作树当前分支）；
- 同级目标目录 `../onlywhen.wt-<slug>` 不存在。

创建后 AI 向用户简报：**分支、基线、路径**，随后只在该 worktree 内编辑、验证并自动 commit。

### 4.3 开发、验证与提交

- 所有修改、测试和提交只在任务对应 worktree 内完成。
- 禁止 `git add -A` / `git add .`，必须显式列出本次提交涉及的文件。
- 完成并验证后，复核 `git diff` 并在该 worktree 分支上自动 commit；**不自动 push**。

### 4.4 合并回目标分支（需用户明确授权）

```bash
scripts/worktree merge --worktree ../onlywhen.wt-example-feature --target main
```

固定执行顺序：
1. 校验源 worktree 为已注册的 linked worktree、干净、非 detached、无进行中 Git 操作；校验目标分支已 checkout 且目标工作树干净。
2. 在源 worktree 执行 `git rebase <target>`；若发生冲突，**自动 `git rebase --abort`** 并保留现场退出。
3. 在目标工作树执行 `git merge --ff-only <source_branch>`（不自动 push 目标分支或源分支）。
4. 校验源提交已成为目标提交祖先，随后移除源 worktree，保留本地源分支。
5. 若本次变更涉及 Python 后端或桌面/插件 UI，合并回 `main` 后立即执行 `scripts/build_desktop.sh` 并重启 `OnlyWhen.app` 验证 `http://127.0.0.1:18790/health`。

### 4.5 移除 worktree（需用户明确授权）

```bash
# 移除已合并或无独立提交的干净 worktree（保留本地分支）：
scripts/worktree remove --worktree ../onlywhen.wt-example-feature --merged-into main

# 明确放弃未合并的干净 worktree（必须精确指定分支，可选删除本地分支，绝不碰远端）：
scripts/worktree remove \
  --worktree ../onlywhen.wt-example-feature \
  --discard-unmerged \
  --branch feat/example-feature \
  [--delete-branch]
```

任何脏工作树、detached HEAD、正在进行 Git 操作或主工作树都会被拒绝移除。

---

## 5. 故障处理

- **`new` 因主工作树脏而拒绝**：停止并向用户报告脏文件列表，由用户决定先提交还是清理，严禁自动 `stash` 或 `reset`。
- **`merge` 发生 rebase 冲突**：脚本已自动 abort 并保留 worktree 与分支；按冲突原因在源 worktree 手工解决并验证后再重新 merge。
- **`doctor` 报告 `ERROR`**：先核对缺失目录与 `git worktree list`，确认无未提交改动后再处理，不静默忽略。
