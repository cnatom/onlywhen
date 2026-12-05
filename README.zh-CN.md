<div align="center">

# OnlyWhen

### 你与世界之间的留白。

[![CI](https://github.com/cnatom/onlywhen/actions/workflows/ci.yml/badge.svg)](https://github.com/cnatom/onlywhen/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-111111.svg)](https://www.python.org/downloads/)
[![Zero Core Deps](https://img.shields.io/badge/core%20deps-stdlib%20only-111111.svg)](#架构)
[![License: MIT](https://img.shields.io/badge/license-MIT-111111.svg)](LICENSE)

[**官网**](https://cnatom.github.io/onlywhen/) · [文档](https://cnatom.github.io/onlywhen/docs/) · [插件市场](https://cnatom.github.io/onlywhen/plugins.html) · [English](README.md) · [更新日志](CHANGELOG.md)

</div>

---

数字世界里的一切都在不断涌来——即时消息、邮件、订阅源、日历、代码仓库与 Webhook。
**OnlyWhen** 安静地站在「输入」与「你」之间。

它不重造 Agent，而是直接连接你本机已经装好并登录的 Harness（**Codex**、**OpenCode**、**Hermes**、**Claude Code**）；将所有输入——包括被静默的 95%——通过 **Dream** 机制沉淀为长期记忆；只在真正值得的时刻，通过**各自独立开关的输出面**（**HTML Feed**、**邮件**、**IM**、**日历**、**Webhook**）抵达你。

---

## 一键安装

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/cnatom/onlywhen/main/install.sh | sh
```

```powershell
# Windows PowerShell
irm https://raw.githubusercontent.com/cnatom/onlywhen/main/install.ps1 | iex
```

---

## 核心理念

1. **Listen — 汇聚一切信号**：IM 桥接、邮箱、RSS/Atom、GitHub、日历与 Webhook，每个输入源独立开关。
2. **Judge — 默认归于静默**：当输入发生变动时，通过你已有的 Codex / OpenCode / Hermes / Claude Code 权衡轻重；绝大多数噪音在此止步。
3. **Dream — 安静沉淀记忆**：即便是被静默的消息也从未丢弃，它们在空闲时段通过 Dream 沉淀为长期记忆（`SECRETARY.md`），让下一次判断更懂你的全局。
4. **Surface — 独立开关的输出面**：HTML Feed、邮件、Telegram、微信、Webhook，每个输出都有独立的 `ON / OFF` 开关与紧急度门槛。内置 HTML Feed 零配置开箱即用。
5. **Bridge — 连接你自己的 Harness**：不绑架模型，不重复填 Key，直接复用本机已登录的 Codex、OpenCode、Hermes 或 Claude Code（同时保留 Direct API 兜底）。
6. **Own — 本地与开源**：Python 3.12+ 零外部依赖核心，单文件 SQLite，MIT 开源，数据永远留在你的机器上。

---

## 常用命令（`owhen` / `onlywhen`）

```bash
owhen harness list                      # 自动探测本机 Codex / OpenCode / Hermes / Claude
owhen harness use codex                 # 一键切换到已登录的 Codex（无需再填 API Key）
owhen output list                       # 查看所有输出面及其独立开关状态
owhen output enable html                # 开启 HTML Feed 输出（默认开启）
owhen output disable email              # 独立关闭邮件输出
owhen output test html                  # 向指定输出面发送一条实时测试信号
owhen ui                                # 打开本地控制台（Feed / 开关面板 / Harness / 记忆）
owhen run                               # 执行一次加锁判断周期
owhen dream run                         # 手动触发一次 Dream 记忆沉淀
owhen plugin list | install <pkg>       # 查看或安装第三方插件
```

---

## 开源协议

MIT — 详见 [LICENSE](LICENSE)。
