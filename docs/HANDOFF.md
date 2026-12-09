# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- 当前基线为 `main`，包含 C1–C4 架构债清零、核心模块拆分、实时伴聊闲聊误入待办修复，以及本轮对标 T3 Code 的引擎稳定性重构（P0+P1）。
- `scripts/build_desktop.sh` 已完成 `owhen-engine` sidecar 与 `OnlyWhen.app` 联编。
- 验证全绿：Python **81/81**、Ruff **0 错误**、TypeScript/Vite 构建通过。

## 2. 本轮结果

- **C1–C4 与核心文件拆分**：多账号邮箱真正接入 `MailWatcher`/`EmailOutput`；`RelayBridgeManager` 支持运行时热重载；删除 `action_server.py`、`e2e/agentic_qa.mjs` 与根目录 `.pyc` 幽灵目录；拆分 `channels.py`、`cli.py`、`engines.ts`、`settings.ts`。
- **实时伴聊闲聊不污染待办**：`feed.py` `_emit_pet(record_signal=is_urg)` 仅紧急消息落库待处理信号，普通吐槽仅保留在宠物对话与桌面气泡。
- **引擎稳定性重构（P0+P1，对标 T3 Code）**：
  - 新增 `src/tomcat/harness/shell_env.py`：`action-server` 启动与全量重扫时通过「Login Shell 哨兵 → macOS `launchctl` → 常见 CLI 目录」还原进程 `PATH`（含 `ONLYWHEN_SANDBOX_MODE=1` 守卫）。
  - 全部 5 个 CLI 引擎统一走 `resolve_cli_binary()` + 文件指纹版本缓存（`probe_version_cached`）。
  - 新增 `src/tomcat/harness/status_manager.py`：内存 + 磁盘原子持久化快照（`harness_status_cache.json`），常规读取与切换 0 子进程；按引擎局部刷新；`active` 有效性守卫（未安装/损坏自动回退到可用引擎）+ 推理档位校验 + 原子 `harness_selection`（兼容旧 key）。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| Windows OpenCode 实机修复 | `open` | 需 Windows 端恢复在线后，从新版 Mac 桌面包执行修复并验证实际启动。 |
| 上轮 23 项修复逐条复验 | `fixed-awaiting-qa` | 确定性 E2E 已全绿，剩余活体探索条目待逐条证据核销。 |
| 真实 Cloudflare 中继与跨设备连接码 | `deferred` | 热重载已就绪，待部署真实外网中继并完成跨机实测。 |

## 4. 环境事项

- 日常实例为 `18790` 和 `~/.onlywhen`；活体 QA 默认端口 `18915` 与 `e2e/qa_real_home`。
- 本地无 Docker 跑双用户 E2E 时需同时设置 `ONLYWHEN_SANDBOX_MODE=1` 与 `ONLYWHEN_WEB_DIST="$PWD/desktop/dist"`，并对 `fresh` 隔离 `HOME` 与 `PATH`。

## 5. 下一步

1. 重启 `OnlyWhen.app` 验收重启后 Codex / OpenCode / Claude Code 全部自动可见且切模型秒响应。
2. 审阅并提交工作区改动；Windows 在线后完成 OpenCode 实机验收与 Cloudflare 中继跨机实测。
