<div align="center">

# 🐱 Tom Cat

**The silence-first AI secretary that lives in your inbox and calendar — stays quiet until it actually matters.**

[![CI](https://github.com/cnatom/tomcat/actions/workflows/ci.yml/badge.svg)](https://github.com/cnatom/tomcat/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Zero Core Deps](https://img.shields.io/badge/core%20deps-stdlib%20only-brightgreen.svg)](#architecture)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](LICENSE)

[English](README.md) · [简体中文](README.zh-CN.md) · [Architecture](docs/ARCHITECTURE.md) · [Plugins](docs/PLUGINS.md) · [Deploy](docs/DEPLOY.md)

</div>

---

## Why Tom Cat?

Most AI assistants are **reactive chatbots** — you have to open another app and remember to ask.
**Tom Cat** is an **ambient, proactive secretary** that lives inside the tools you already check every day (**Email + Calendar**):

| | Typical AI Chatbot | **Tom Cat** |
| --- | --- | --- |
| **Interaction** | Reactive — waits for you to open a chat box | **Proactive & Silence-First** — quiet 95% of the time, speaks only when it matters |
| **Delivery** | Another app & notification stream | **Mobile-friendly HTML cards** right in your existing inbox + calendar popups |
| **Actionability** | Copy-paste text and do it manually | **One-click signed buttons** (`Done`, `Snooze 24h`, `Open Source`, `Too Noisy`) |
| **Memory** | Endless chat history or manual notes | **Dream Cycle** — consolidates `SECRETARY.md` during idle gaps + learns from noise feedback |
| **Safety** | Agents with raw shell access on untrusted text | **Tool-isolated Judgment Layer** + **SQLite-only Timers** (never creates OS cron jobs) |
| **Dependencies** | Heavy frameworks & cloud lock-in | **Zero-dependency Python 3.12+ stdlib core**, single SQLite file, self-hosted |

---

## One-Line Install (Opens 3-Input Browser Setup Wizard)

No `git`, `venv`, or manual SMTP port lookup required — pick your email/LLM provider preset, enter 3 credentials, click **Test**, and click **Install Background Service**:

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/cnatom/tomcat/main/install.sh | sh
```

```powershell
# Windows PowerShell
irm https://raw.githubusercontent.com/cnatom/tomcat/main/install.ps1 | iex
```

### Or Try in 30 Seconds (Zero Config, Zero API Keys)

```bash
git clone https://github.com/cnatom/tomcat.git && cd tomcat
uv venv && uv pip install -e .
.venv/bin/tomcat demo
```

`tomcat demo` launches a self-contained sandbox with simulated emails, timers, open loops, a `speak` + `silent` decision log, and opens the local **`/ui` Console** where you can preview real mobile email cards and click the live action buttons immediately.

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

    subgraph Core ["Tom Cat Core (stdlib + SQLite)"]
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

## Full Setup (3 Minutes)

```bash
# 1. Install (optionally include [caldav] for iCloud/CalDAV dual-channel reminders)
uv venv && uv pip install -e ".[caldav]"

# 2. Interactive first-run onboarding wizard (writes gitignored config/config.toml & .env)
.venv/bin/tomcat init

# 3. Verify live connectivity & send yourself a welcome handshake card email
.venv/bin/tomcat doctor --verify --send-welcome

# 4. Install native background services (Windows Task Scheduler / macOS launchd / Linux systemd)
.venv/bin/tomcat service install
```

Or run with **Docker**:

```bash
cp config/config.example.toml config/config.toml
# Fill in config/config.toml and .env, then:
docker compose up -d
```

---

## Built-in Plugins & Extensibility

Enable any plugin in `config/config.toml` — or publish your own via Python entry points (`tomcat.plugins`):

- **`rss_digest`**: Zero-dependency RSS 2.0 & Atom feed monitor (Hacker News, blogs, newsletters) filtered by the Silence-First Judgment Layer.
- **`github_inbox`**: Polls GitHub Notifications for review requests, mentions, and assigned issues.
- **`github_trending`**: Deterministic daily GitHub Trending card.
- **`cert`** / **`wechat`** / **`wangda`**: Optional personal workflow plugins (all disabled by default).

See [docs/PLUGINS.md](docs/PLUGINS.md) to write a plugin in 30 lines of Python.

---

## Stay Up to Date with GitHub

```bash
tomcat update --check   # inspect upstream commits
tomcat update           # safe --ff-only pull + auto-reinstall
```

---

## Contributing & Security

- Read [CONTRIBUTING.md](CONTRIBUTING.md) for dev setup and deep-module design principles.
- Read [SECURITY.md](SECURITY.md) for our prompt-injection threat model and local-only `/ui` guarantees.
- MIT Licensed — see [LICENSE](LICENSE).
