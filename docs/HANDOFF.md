# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- 当前基线为 `main`，包含远程 OpenCode 修复及本轮四项 QA 复核修复。
- 本地日常实例 `18790` 已由最新联编的 `desktop/src-tauri/target/debug/bundle/macos/OnlyWhen.app` 接管。实测原生退出释放端口，重开后由新实例启动新引擎。
- Python 72 项、TypeScript、Ruff 和双用户 Playwright 31/31 通过。打包回归覆盖运行中的引擎文件被替换后访问升级路由，以及桌面退出后引擎停止。

## 2. 本轮结果

- QA Skill 增加 Herdr 自动右分屏。前台显示彩色阶段、模型输出、浏览器动作及受支持的截图预览。
- 确认的四项缺陷已修复并复验。直连后设备名单和选中状态从本机读取，业务写入发往所选设备。微信剧场在新 sidecar 中接收 16 条，紧急点名产生 1 条实时信号。邮件预览跨轮询保持展开，深色主按钮文字对比度为 6.98:1。
- 修复记录见 `worklogs/2026-12-09_qa-four-regressions.md`，本机复验产物见 `e2e/explorer_runs/fix-gIXQgr12/`。原探索证据见 `e2e/explorer_runs/live-B9gcEfkP/review.md`。
- Mac 上的引擎在启动时解包 Python 模块，后续导入使用该进程的解包目录。桌面退出时关闭持有的管道，使服务和打包父进程一起退出。远程修复安装后会检查命令能否启动，再发布完成状态。见 `worklogs/2026-12-09_remote-opencode-repair.md`。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| Windows OpenCode 实机修复 | `open` | 日常 Mac 实例已切换到新版引擎。通过真实配对查询升级状态和发起修复均返回 504，Windows 端安装尚未确认。 |
| 上轮 23 项修复逐条复验 | `fixed-awaiting-qa` | 本轮复验了关键路径，三个探索阶段均达到 420 秒上限，剩余条目待逐条核销。 |
| 真实 Cloudflare 中继与跨设备连接码 | `deferred` | 本轮完成同机两实例直连。真实中继仍待部署和实测。 |
| 多账号邮箱监听、运行时中继热重载 | `deferred` | 见 `docs/CODE_INVENTORY.md` 的 C1/C2。 |

## 4. 环境事项

- 日常实例为 `18790` 和 `~/.onlywhen`。活体 QA 默认端口 `18915`，默认目录 `e2e/qa_real_home`。本轮使用单独运行目录保留旧数据。
- 本机旧的 `.venv/bin/owhen` 指向过期入口，已用 `uv pip install --offline --python .venv/bin/python -e .` 修复。
- OpenCode v2.4.3 的工具限制使用 `agents.build.permissions` 数组，shell 动作名为 `shell`。探索脚本从市场安装接口确认微信就绪后再开始投递剧场。
- `explore_qa.mjs` 的高清截图使用 Kitty Graphics Protocol。本轮 Herdr 未启用 Kitty 渲染，右栏以 ANSI 显示缩略图。
- 双用户确定性测试直接运行 `e2e/test_e2e.mjs`，使用当前源码、独立数据目录与 veteran 种子。此前的 Docker 实例继续保留。

## 5. 下一步

1. Windows 设备恢复响应后，从新版 Mac 桌面包执行 OpenCode 修复并验证实际启动。
2. 完成上轮剩余复验项，用逐条证据核销。真实中继的完整连接流程仍需单独验收。
