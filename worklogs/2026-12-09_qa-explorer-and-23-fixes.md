# 活体探索 QA Skill 建设、AI 社交剧场与 23 项缺陷修复

## 状态

- **已完成并上线**：代码已提交并推送至 `origin/main`（`a80e944`），本地 `OnlyWhen.app` 与 `owhen-engine` sidecar 已通过 `scripts/build_desktop.sh` 重建并重启（`18790 /health` 返回 `{"ok": true}`）。
- **待复验**：本轮修复的 23 项缺陷当前处于 `fixed-awaiting-qa` 状态，待下一轮活体探索（启用新接入的 `e2e/im_theater.mjs` 与 `SHELL_BLOCKED` 权限锁）回归核销。

## 根因

1. **QA 能力缺口**：原有 `e2e/agentic_qa.mjs` 仅离线审阅静态截图，无法自主交互探索深层状态、跨业务联动与真实物理机环境（真实邮箱、真实 LLM CLI）；且单次超长会话易上下文涣散。
2. **首轮全真探索暴露的 23 项真实缺陷**（9 P1 + 14 P2）：
   - 多实例端口硬编码 `18790`（微信 `ingest_url` 与 `link.lan_url` 未从运行实例端口推导）；
   - 邮箱验证失败时被 5 秒后台轮询清掉表单且返回原始 `SMTPAuthenticationError`；提醒邮箱无格式校验与去重；删除主收件箱因 `config.toml` 重新合成而幽灵复活；
   - 直连不可达远程设备未探活即假成功，顶栏永久「启动中」且删除后 `selected_host_id` 未回退；
   - 桌面气泡未注入应用真实通道状态导致编造宿主工具配置（如 `himalaya v2`）；OpenCode 默认命中地域封锁模型且抛出原始英文 `HarnessError`；
   - 微信实时反应未写入信号流 `decisions`；深色模式次级文字对比度不足（3.28~3.81:1）且 Toast 为亮色胶囊；Toast 淡出后常驻 DOM；破坏性操作缺二次确认；设置/引擎文案残留技术黑话与旧描述。

## 改动

1. **活体探索 QA 体系**
   - 新增 `.agents/skills/onlywhen-qa-explorer/SKILL.md` 与 `e2e/explore_qa.mjs`：在物理机启动独立隔离 `owhen action-server`（端口 `18915`、`--home e2e/qa_real_home`），以单一连续用户旅程分 3 阶段执行，通过 `e2e/explorer_memory/`（`MEMORY.md` + `map.md` + `findings/*.md`）跨阶段持久化记忆；默认无时限、支持 `--thinking`、亮色终端高对比配色、Kitty Graphics 原生高清图、以及实测生效的 `agents.build.permissions`（`shell`/`bash`/`webfetch`/`external_directory` 全 `deny`）。
   - 新增 `e2e/im_theater.mjs`：零工具权限大模型演绎 4 幕多人群聊/私聊剧本（高噪水群、紧急 `@我`、私聊改期闭环、跨邮箱线索），经微信插件标准 `POST /api/events/ingest` 协议灌入隔离实例并产出 `THEATER_LOG.md`，完全不触碰私人真实微信。
2. **后端修复（`src/tomcat/`）**
   - `server/app.py`、`server/context.py`、`server/services/hosts_channels.py`、`server/routes/channels.py`：引入 `effective_port()` / `effective_host()`，动态派生 `ingest_url` 与 `link.lan_url`；新增邮箱格式校验、提醒邮箱去重、人话错误映射与删除主账号墓碑。
   - `server/routes/hosts.py`：直连地址 3 秒 `/health` 探活拦截不可达设备。
   - `server/services/pet_context.py`、`server/routes/pet.py`、`harness/discovery.py`：向气泡注入真实通道配置防编造；错误文案人话化；OpenCode 模型排序优先 `opencode-go/*` 与 `opencode/*`。
   - `server/routes/feed.py`：实时反应 `_emit_pet` 同步写入 `decisions`。
   - `harness/installer.py`、`server/services/harnesses.py`：清洗引擎技术黑话与构建哈希。
3. **前端与插件 UI 修复（`desktop/src/`、`src/tomcat/plugins/wechat/ui/index.html`）**
   - `styles.css`、`core/api.ts`：深色 `--muted` 提亮至 `#a1a1aa`、`--accent` 至 `#60a5fa`；深色 Toast 改为 `#27272a` 胶囊；淡出与切页后清空文本并 `hidden=true`。
   - `main.ts`、`views/email_channel.ts`：邮箱新增表单打开时跳过后台轮询重绘；验证失败保表单并展示人话报错；全量收件箱/提醒邮箱删除加确认。
   - `views/settings.ts`：修正「常规与外观」副标题；连接新设备默认只展示连接码并将管线项收入高级折叠；「重新检测」真实调 `/api/channels/config` 报结果；移除设备加确认、loading 与立即回退本机；远端失败显示「离线」而非永久「启动中」；气泡显隐开关给出明确提示。
   - `views/engines.ts`、`views/marketplace.ts`、`wechat/ui/index.html`：超过 10 个模型显示实时搜索框；微信总开关补「接收微信消息」标签；卸载插件统一加二次确认。
   - `tests/test_server_router.py`、`e2e/test_e2e.mjs`：新增 5 项回归断言并同步 E2E `dialog` 自动确认。

## 验证

- **全真 3 阶段探索**：在 `wT:p45` 完整跑通 Stage 1 → Stage 2 → Stage 3，产出 23 份独立缺陷单与 19 张截图，完整报告已通过 SMTP 成功发送至 `cnatom@icloud.com`；测试后 `18915` 已清理，`18790` 健康无影响。
- **权限沙箱实测**：临时目录验证 `agents.build.permissions` 封禁 `shell` 返回 `SHELL_BLOCKED`。
- **修复后回归**：
  - `.venv/bin/pytest`：**70 passed**
  - `.venv/bin/ruff check src tests`：**All checks passed**
  - `cd desktop && npx tsc --noEmit && npm run build`：**0 errors，213ms**
  - `bash scripts/build_desktop.sh`：构建 `owhen-engine`（9.1 MB）与 `OnlyWhen.app`（42.19 MiB）成功；重启后 `127.0.0.1:18790/health` 返回 `{"ok": true}`。

## 如何继续

1. 运行 `node e2e/explore_qa.mjs --fresh-memory` 执行新一轮全真回归（将自动触发 `e2e/im_theater.mjs` 4 幕社交剧场与 `SHELL_BLOCKED` 严格沙箱），核销 `docs/HANDOFF.md` 中 23 条 `fixed-awaiting-qa` 缺陷。
2. 启动 Colima 后运行 `bash e2e/run_e2e.sh` 复核 6 条确定性 E2E 硬门禁。
3. 复验完成后刷新 `docs/HANDOFF.md`，将已确认条目移出活跃队列。
