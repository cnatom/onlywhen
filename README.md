# Tom Cat（汤姆猫）

一个工程化的个人主动式 AI 助手：内核通用、个人业务插件化、配置与凭据完全外置，仅依赖 Python 3.12+ 标准库即可运行核心链路。

## 核心能力

- **交互式初次引导（`tomcat init` + `doctor --verify --send-welcome`）**：1 分钟完成配置，实网验证模型/SMTP/IMAP/CalDAV，立刻发送带「点我验证按钮」的欢迎卡片邮件。
- **一键常驻服务（`tomcat service install`）**：自动识别 Windows / macOS / Linux，一键注册后台心跳与哨兵服务，无需手改系统脚本。
- **本地可视化控制台（`/ui`）**：复用 `action-server` 提供严格仅限本机（`127.0.0.1`）访问的 4 栏看板——待办闭环、计时器、判断层决策日志与 `SECRETARY.md` 在线编辑（带自动备份）。
- **降噪偏好学习闭环**：非必说主动邮件自动附带「这次不用提醒」按钮，用户反馈写入决策记录并由 Dream 提炼为长期偏好。
- **随 GitHub 自动更新（`tomcat update`）**：一键检查并安全快进拉取上游更新（`--ff-only`）+ 自动重装包，也可配置每日定时检查或自动跟进。
- **判断层（Judgment Layer）**：区分「确定性渲染」与「非确定性主动消息」。支持最多 3 轮只读工具调用（`search_history` / `recent_outbound` / `timer_list`）、JSON 决策信封校验、白名单动作执行、`must_speak` 强约束兜底与全量决策审计日志。
- **SQLite 计时器**：单 OS 定时任务驱动，所有细粒度定时（`once` / `daily` / `weekdays` / `weekly` / `every`）落在 SQLite，幂等触发、不创建系统计划任务。
- **双通道提醒**：写入日历 `提醒：…` 事件（带 `VALARM` 与 `X-TOMCAT-LEAD`）作为单一事实源，自动清快照并由日历门控在提前量时刻同步发邮件。
- **Dream 记忆整理**：在空闲间隙自动整理 `memories/SECRETARY.md`，带 PID 锁与历史备份，严禁修改或关闭闭环。
- **交互式邮件体验**：手机友好卡片 HTML、一次性哈希 Token 一键按钮、本地 Action 回调服务、回复邮件即多轮对话、多通道镜像（Telegram / 微信）。

## 快速开始（3 步跑起来）

```bash
# 1. 克隆并安装（推荐使用 uv）
git clone https://github.com/cnatom/tomcat.git
cd tomcat
uv venv && uv pip install -e .
# 如需 iCloud CalDAV 双通道提醒：
# uv pip install -e ".[caldav]"

# 2. 启动交互式初次配置引导（自动生成 config/config.toml、.env 并初始化数据库）
.venv/bin/tomcat init

# 3. 实网通路自检 + 发送首封欢迎握手卡片邮件 + 一键注册后台常驻服务
.venv/bin/tomcat doctor --verify --send-welcome
.venv/bin/tomcat service install
```

> Windows PowerShell 用户将 `.venv/bin/tomcat` 替换为 `.venv\Scripts\tomcat.exe`。

## 常用命令

```bash
tomcat init                                           # 交互式初次配置引导
tomcat doctor --verify --send-welcome                 # 实网自检并发送首封握手验证邮件
tomcat service install                                # 一键注册 Windows / macOS / Linux 后台服务
tomcat service status                                 # 查看后台服务状态
tomcat run                                            # 单次完整心跳（供定时任务每 5 分钟调用）
tomcat watch                                          # 启动收件箱 + 回信双哨兵（支持 --once）
tomcat action-server                                  # 启动邮件按钮回调与本机 /ui 控制台
tomcat update --check                                 # 检查 GitHub 上游是否有新版本
tomcat update                                         # 安全拉取最新代码并自动重装
tomcat timer list                                     # 查看计时器
tomcat timer add --at "2026-12-05 10:00" --intent "跟进结果"
tomcat remind add --at "2026-12-05 18:00" --title "带证件" --lead 15
tomcat dream status                                   # 查看 Dream 就绪状态
tomcat dream run --force                              # 手动触发记忆整理
tomcat judge-preview events.json                      # 离线干跑判断层（不发信不写动作）
```

## 文档

- 常驻与定时部署指南（Windows / macOS / Linux）：[docs/DEPLOY.md](docs/DEPLOY.md)
- 架构设计与模块接缝：[docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)
- 插件开发指南：[docs/PLUGINS.md](docs/PLUGINS.md)
