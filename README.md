<div align="center">

![OnlyWhen Banner](assets/banner.svg)

[![CI](https://github.com/cnatom/onlywhen/actions/workflows/ci.yml/badge.svg)](https://github.com/cnatom/onlywhen/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Zero Core Deps](https://img.shields.io/badge/core%20deps-stdlib%20only-brightgreen.svg)](#architecture)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)

[**Website**](https://cnatom.github.io/onlywhen/) · [English](README.md) · [简体中文](README.zh-CN.md) · [Architecture](docs/ARCHITECTURE.md) · [Plugins](docs/PLUGINS.md) · [Deploy](docs/DEPLOY.md) · [Changelog](CHANGELOG.md)

</div>

---

## Why OnlyWhen?

Most AI assistants are **reactive chatbots** — you have to open another app and remember to ask.
**OnlyWhen** is a **silence-first, ambient AI secretary** that lives inside the tools you already check every day (**Email + Calendar**), interrupting you *only when it actually matters*:

| | Typical AI Chatbot | **OnlyWhen** |
| --- | --- | --- |
| **Interaction** | Reactive — waits for you to open a chat box | **Silence-First & Proactive** — quiet 95% of the time, speaks only on real signal |
| **Delivery** | Another app & notification stream | **Mobile-friendly HTML cards** right in your existing inbox + calendar popups |
| **Actionability** | Copy-paste text and do it manually | **One-click signed buttons** (`Done`, `Snooze 24h`, `Open Source`, `Too Noisy`) |
| **Memory** | Endless chat history or manual notes | **Dream Cycle** — consolidates `SECRETARY.md` during idle gaps + learns from `Too Noisy` votes |
| **Safety** | Agents with raw shell access on untrusted text | **Tool-isolated Judgment Layer** + **SQLite-only Timers** (never creates OS cron jobs) |
| **Dependencies** | Heavy frameworks & cloud lock-in | **Zero-dependency Python 3.12+ stdlib core**, single SQLite file, self-hosted |

---

## One-Line Install (Opens 3-Input Browser Setup Wizard)

No `git`, `venv`, or manual SMTP port lookup required — pick your email & LLM preset (**iCloud / QQ / 163 / Gmail / Outlook** + **DeepSeek / OpenAI / OpenRouter / Ollama**), enter 3 credentials, click **Test**, and click **Install Background Service**:

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/cnatom/onlywhen/main/install.sh | sh
```

```powershell
# Windows PowerShell
irm https://raw.githubusercontent.com/cnatom/onlywhen/main/install.ps1 | iex
```

---

## Try It in 30 Seconds (Zero Config, Zero API Keys)

```bash
git clone https://github.com/cnatom/onlywhen.git && cd onlywhen
uv venv && uv pip install -e .
.venv/bin/owhen demo
```

`owhen demo` launches an isolated sandbox with simulated emails, timers, open loops, a `speak` + `silent` decision log, and opens the local **`/ui` Console** where you can preview real mobile email cards and click live action buttons immediately.

---

## Silence-First Judgment Benchmark (`owhen bench`)

Test how well your local or cloud LLM (DeepSeek, Qwen, Ollama, GPT-4o, Claude) rejects noise while catching real deadlines and resisting prompt injections:

```bash
owhen bench --dry-run   # instant offline baseline
owhen bench             # run 10-case benchmark against your configured model
```

---

## Architecture

```mermaid
flowchart LR
    subgraph Inputs ["Collectors & Triggers"]
        IMAP["IMAP Inbox & Replies"]
        CAL["CalDAV Calendar"]
        TMR["SQLite Timers"]
        PLG["Plugins (RSS / GitHub / ...)"]
    end

    subgraph Core ["OnlyWhen Core (stdlib + SQLite)"]
        Q["Idempotent Event Queue"]
        J["Judgment Layer\n(3-round read-only tools\n+ JSON Decision Envelope)"]
        ACT["Whitelisted Actions\n(Loops / Timers / Reminders)"]
        DRM["Dream Cycle\n(Idle Memory Consolidation)"]
    end

    subgraph UX ["Ambient Delivery"]
        MAIL["HTML Card Email\n+ One-Click Buttons"]
        UI["Localhost /ui Console\n(Loops / Timers / Decisions / Memory)"]
    end

    IMAP & CAL & TMR & PLG --> Q --> J
    J -->|speak| MAIL
    J -->|silent| UI
    J --> ACT --> Q
    MAIL -->|reply / button / noisy vote| UI
    UI -->|feedback| DRM
```

---

## CLI Cheat Sheet (`owhen` / `onlywhen`)

```bash
owhen demo                              # 30-second zero-config sandbox
owhen setup                             # Browser 3-input setup wizard (/ui#setup)
owhen doctor --verify --send-welcome    # Live connectivity check + welcome card email
owhen service install                   # Register Windows / macOS / Linux background services
owhen run                               # Single locked heartbeat tick
owhen watch                             # Inbox + reply dual sentinel
owhen action-server                     # Local action callback server & /ui console
owhen bench                             # Run 10-case Silence-First LLM benchmark
owhen update                            # Safe --ff-only self-update from GitHub
```

Or run with **Docker**:

```bash
cp config/config.example.toml config/config.toml
docker compose up -d
```

---

## Built-in Plugins & Extensibility

Enable any plugin in `config/config.toml` — or publish your own via Python entry points (`tomcat.plugins`):

- **`rss_digest`**: Zero-dependency RSS 2.0 & Atom feed monitor filtered by the Silence-First Judgment Layer.
- **`github_inbox`**: Polls GitHub Notifications for review requests, mentions, and assigned issues.
- **`github_trending`**: Deterministic daily GitHub Trending card.
- **`cert`** / **`wechat`** / **`wangda`**: Optional personal workflow plugins (all disabled by default).

---

## Contributing & Security

- Read [CONTRIBUTING.md](CONTRIBUTING.md) for dev setup and deep-module design principles.
- Read [SECURITY.md](SECURITY.md) for our prompt-injection threat model and local-only `/ui` guarantees.
- MIT Licensed — see [LICENSE](LICENSE).
