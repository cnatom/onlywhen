<div align="center">

![OnlyWhen Banner](assets/banner.svg)

[**官方网站**](https://cnatom.github.io/onlywhen/) · [English](README.md) · [简体中文](README.zh-CN.md) · [架构设计](docs/ARCHITECTURE.md) · [插件开发](docs/PLUGINS.md) · [部署指南](docs/DEPLOY.md) · [更新日志](CHANGELOG.md)

</div>

---

## 一条命令安装（自动弹出浏览器 3 步配置页）

无需懂 `git`、`venv` 或查 SMTP/IMAP 端口：下拉选邮箱（**iCloud / QQ / 163 / Gmail / Outlook**）和模型（**DeepSeek / OpenAI / 硅基流动 / 本地 Ollama**），只填 **邮箱 + 授权码 + API Key** 三个空，点测试并一键开启后台常驻：

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/cnatom/onlywhen/main/install.sh | sh
```

```powershell
# Windows PowerShell
irm https://raw.githubusercontent.com/cnatom/onlywhen/main/install.ps1 | iex
```

## 30 秒零配置体验（无需邮箱、无需 API Key）

```bash
git clone https://github.com/cnatom/onlywhen.git && cd onlywhen
uv venv && uv pip install -e .
.venv/bin/owhen demo
```

自动启动离线沙盒与本机 `/ui` 控制台（支持中英切换），内置模拟手机卡片邮件、一键闭环按钮、判断层 `speak`/`silent` 决策日志与秘书记忆编辑，点开即体验。

## 核心亮点

- **Silence-First 判断层 + 降噪基准测试（`owhen bench`）**：3 轮只读工具循环 + JSON 决策信封 + 白名单动作执行 + `must_speak` 强约束兜底；内置 10 题降噪基准测试，一键评测你的模型误报率、漏报率与防注入能力。
- **Dream 空闲记忆整理 + 降噪反馈闭环**：非必说邮件附带「这次不用提醒」按钮，用户反馈由 Dream 提炼为长期偏好写入 `memories/SECRETARY.md`。
- **SQLite 计时器 + 双通道提醒**：所有细粒度定时落在 SQLite（永不建系统计划任务）；「提醒我」写入 CalDAV 日历并由日历门控同步发邮件。
- **本机可视化控制台（`/ui`）**：严格仅限 `127.0.0.1` 访问，实时管理待办闭环、计时器、决策日志与秘书记忆。
- **零重依赖纯 Python 内核**：核心仅依赖 Python 3.12+ 标准库，支持 `owhen setup`、`owhen doctor --verify --send-welcome`、`owhen service install`、`owhen update` 与 Docker 一键部署。
