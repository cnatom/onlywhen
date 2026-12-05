<div align="center">

# 🐱 Tom Cat（汤姆猫）

**住在你邮箱和日历里的静默主动式 AI 秘书：95% 的时间保持安静，5% 真正重要时给你一张卡片 + 一键闭环。**

[English](README.md) · [简体中文](README.zh-CN.md) · [架构设计](docs/ARCHITECTURE.md) · [插件开发](docs/PLUGINS.md) · [部署指南](docs/DEPLOY.md)

</div>

---

## 一条命令安装（自动弹出浏览器 3 步配置页）

无需懂 `git`、`venv` 或查 SMTP/IMAP 端口：下拉选邮箱（iCloud / QQ / 163 / Gmail / Outlook）和模型（DeepSeek / OpenAI / 硅基流动 / Ollama），只填 **邮箱 + 授权码 + API Key** 三个空，点测试并一键开启后台常驻：

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/cnatom/tomcat/main/install.sh | sh
```

```powershell
# Windows PowerShell
irm https://raw.githubusercontent.com/cnatom/tomcat/main/install.ps1 | iex
```

## 30 秒零配置体验（无需邮箱、无需 API Key）

```bash
git clone https://github.com/cnatom/tomcat.git && cd tomcat
uv venv && uv pip install -e .
.venv/bin/tomcat demo
```

自动启动离线沙盒与本地 `/ui` 控制台，内置模拟手机卡片邮件、一键闭环按钮、判断层 `speak`/`silent` 决策日志与秘书记忆编辑，点开即体验。

## 核心亮点

- **Silence-First 判断层**：3 轮只读工具循环 + JSON 决策信封 + 白名单动作执行 + `must_speak` 强约束兜底；每一次开口或静默都留有可审计理由。
- **Dream 空闲记忆整理 + 降噪反馈闭环**：非必说邮件附带「这次不用提醒」按钮，用户反馈由 Dream 提炼为长期偏好写入 `memories/SECRETARY.md`。
- **SQLite 计时器 + 双通道提醒**：所有细粒度定时落在 SQLite（永不建系统计划任务，防 Prompt Injection）；「提醒我」写入 CalDAV 日历并由日历门控同步发邮件。
- **本机可视化控制台（`/ui`）**：严格仅限 `127.0.0.1` 访问，支持中英切换，实时管理待办闭环、计时器、决策日志与秘书记忆。
- **零重依赖纯 Python 内核**：核心仅依赖 Python 3.12+ 标准库，支持 `tomcat init` 引导、`tomcat doctor --verify --send-welcome` 实网握手、`tomcat service install` 全平台挂常驻、`tomcat update` 随 GitHub 更新，以及 Docker 一键部署。

## 正式接入（3 分钟）

```bash
uv venv && uv pip install -e ".[caldav]"
.venv/bin/tomcat init                           # 交互式配置向导
.venv/bin/tomcat doctor --verify --send-welcome # 实网自检 + 发送首封欢迎验证卡片
.venv/bin/tomcat service install                # 一键注册 Windows / macOS / Linux 后台服务
```

或使用 Docker：`docker compose up -d`。
