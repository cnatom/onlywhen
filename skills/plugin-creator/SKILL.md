---
name: onlywhen-plugin-creator
description: 创建、校验、本地挂载与发布 OnlyWhen 通道插件。当用户想要为 OnlyWhen 开发新插件（如飞书、钉钉、Slack、Telegram、日历等）或将插件发布到官方插件市场时使用。
---

# OnlyWhen Plugin Creator（官方插件创建与发布剧本）

严格遵循以下 **固定 6 步流程**。禁止手工发明目录结构，禁止修改 OnlyWhen Core 代码。

## 红线原则
1. **零 Core 耦合**：插件代码禁止 import `onlywhen.mail.action_server`、`onlywhen.agent.judge`、`onlywhen.cli` 等核心模块。
2. **完整可卸载 & 单一事实来源（SSOT）**：插件凭据与运行态只落盘在 `<home>/plugins/<id>/`，`doctor` 仅探测插件自有目录；`on_uninstall(store)` 必须停止内置监听线程并清空所有状态与文件，确保卸载后侧边栏、API、CLI 与磁盘零残影。
3. **监听内建于插件，AI 只做一次性接入**：所有后台轮询/增量监听必须内建在插件进程内，**严禁在 `SKILL.md` 里让外部 AI 自建守护进程、LaunchAgent、cron 或桥接脚本**。CLI 收口为确定性步骤（`doctor` → `import-*` → `register` → `verify`）。
4. **事件入口 Fail-Closed 白名单**：入队校验必须遵循三层 Fail-Closed（插件已装 → 通道开关开启 → 账号在白名单且启用，异常默认拒收）；删号走硬删除，严禁用 `deleted_*` 黑名单兜底。
5. **遵循极简 UI 规范**：默认视图 0 个填空表单，所有写操作必须有显式 Loading 状态，禁用 `window.confirm/alert/prompt`（macOS WKWebView 静默失效，改用内联二次确认），禁用技术黑话（详见 [references/plugin-contract.md](references/plugin-contract.md)）。

---

## 步骤 1：明确插件边界
与用户确认 3 件事（如已明确则直接进入步骤 2）：
- **插件 ID & 显示名**（如 `feishu` / `飞书`）
- **能力方向**：`input`（只读监听） / `output`（提醒发送） / 双向
- **接入方式**：表单配置（`form`）还是 AI 助手接入（`prompt`，需配套 `SKILL.md`）

## 步骤 2：用脚手架生成标准目录（禁止手建）
```bash
owhen plugin init <plugin-id> --dir . --name "<显示名称>"
```
会生成标准自包含目录：
```text
<plugin-id>/
├── plugin.json     # Manifest（版本、能力、权限、入口）
├── plugin.py       # 插件实现（CLI / API / 事件钩子 / 判断提示词）
├── ui/index.html   # 插件设置页（自动适配亮/暗色主题）
└── SKILL.md        # 可选：面向用户的固定步骤接入剧本
```

## 步骤 3：按契约实现插件
按需阅读 [references/plugin-contract.md](references/plugin-contract.md)，补全：
- `plugin.json`：填写准确的 `description`、`author`、`homepage`、`permissions`、`min_onlywhen_version`
- `plugin.py`：实现 `handle_api`、`on_event_ingest`、`on_uninstall`（必填，卸载时清理本插件自有状态）、`register_cli`（至少提供 `doctor`）以及可选 `judge_prompt_hint`
- `ui/index.html`：遵循渐进式披露、亮/暗色同步、显式 Loading 状态和卸载入口（严禁使用 `window.confirm/alert/prompt`，请使用内联二次确认）
- `SKILL.md`：若需 AI 接入，编写基于 `owhen plugin <id> ...` 的固定步骤剧本

## 步骤 4：本地确定性校验
```bash
owhen plugin validate ./<plugin-id>
```
出现任何错误必须修复至 `"ok": true`。

## 步骤 5：本地挂载与卸载双验收
```bash
# 1. 本地热挂载到 ~/.onlywhen/plugins/<id>
owhen plugin install ./<plugin-id>

# 2. 验证插件 CLI 可执行
owhen plugin <plugin-id> doctor

# 3. 确认桌面端「通道」侧边栏正常显示，再验证卸载无残影
owhen plugin uninstall <plugin-id>
```

## 步骤 6：发布到社区或官方市场（可选）
1. 运行发布级严格校验（检查 SemVer、必填元数据、无硬编码密钥/本机绝对路径）：
   ```bash
   owhen plugin validate ./<plugin-id> --strict
   ```
2. 推送到 GitHub 仓库并打 SemVer tag（如 `v0.1.0`）：
   - **去中心化分享**：用户直接运行 `owhen plugin install github:<owner>/<repo>@v0.1.0` 即可安装。
3. **提交到官方市场（`cnatom/onlywhen-plugins`）**：
   生成带确定性 `sha256` 校验和的标准清单条目：
   ```bash
   owhen plugin publish-info ./<plugin-id> --repo https://github.com/<owner>/<repo> --tag v0.1.0
   ```
   将输出的 JSON 条目通过 Pull Request 提交到 `cnatom/onlywhen-plugins` 仓库的 `marketplace.json`。PR 需通过 CI 沙箱门禁、AI 安全/UX 审校以及维护者终审后上线。
