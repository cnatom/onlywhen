<div align="center">

# OnlyWhen

### The Quiet Between You and the World.

[![CI](https://github.com/cnatom/onlywhen/actions/workflows/ci.yml/badge.svg)](https://github.com/cnatom/onlywhen/actions/workflows/ci.yml)
[![Python 3.12+](https://img.shields.io/badge/python-3.12+-111111.svg)](https://www.python.org/downloads/)
[![Zero Core Deps](https://img.shields.io/badge/core%20deps-stdlib%20only-111111.svg)](#architecture)
[![License: MIT](https://img.shields.io/badge/license-MIT-111111.svg)](LICENSE)

[**Website**](https://cnatom.github.io/onlywhen/) · [Docs](https://cnatom.github.io/onlywhen/docs/) · [Plugins](https://cnatom.github.io/onlywhen/plugins.html) · [简体中文](README.zh-CN.md) · [Changelog](CHANGELOG.md)

</div>

---

Everything in your digital life arrives somewhere — messages, email, feeds, calendars, repository events, webhooks.
**OnlyWhen** sits quietly between what enters and what reaches you.

It connects to the agent harness you already have installed and logged into (**Codex**, **OpenCode**, **Hermes**, or **Claude Code**), remembers everything silently through its **Dream** cycle, and surfaces only what matters through **independently switchable outputs** (**HTML Feed**, **Email**, **IM**, **Calendar**, **Webhook**).

---

## Install

```bash
# macOS / Linux
curl -fsSL https://raw.githubusercontent.com/cnatom/onlywhen/main/install.sh | sh
```

```powershell
# Windows PowerShell
irm https://raw.githubusercontent.com/cnatom/onlywhen/main/install.ps1 | iex
```

Or run the zero-config 30-second sandbox:

```bash
git clone https://github.com/cnatom/onlywhen.git && cd onlywhen
uv venv && uv pip install -e .
.venv/bin/owhen demo
```

---

## Six Principles

1. **Listen — Every Signal**: Watch IM bridges, email, RSS/Atom feeds, GitHub, calendars, and webhooks. Every input has its own switch.
2. **Judge — Silence First**: When something changes, OnlyWhen asks your connected harness whether it warrants interrupting you. Most noise stops here.
3. **Dream — Quiet Memory**: Even signals judged silent are kept locally and consolidated during idle hours into long-term memory (`SECRETARY.md`), so future judgment understands your full context.
4. **Surface — Switchable Outputs**: HTML Feed, Email, Telegram, Weixin, Calendar, Webhook — every output has an independent `ON / OFF` switch and urgency threshold. HTML Feed works out of the box with zero configuration.
5. **Bridge — Your Own Harness**: OnlyWhen does not reinvent an agent harness or lock you into an API key. It connects to your existing `codex`, `opencode`, `hermes`, or `claude` CLI (with Direct API fallback).
6. **Own — Local & Open**: Zero-dependency Python 3.12+ stdlib core, single SQLite file, MIT licensed. Your signals and memory never leave your machine unless you route them.

---

## Architecture

```mermaid
flowchart LR
    subgraph Inputs ["Inputs (Independent Switches)"]
        I1["Email (IMAP)"]
        I2["Feeds & Web (RSS / GitHub)"]
        I3["Calendar & Timers"]
        I4["Third-Party IM / Webhooks"]
    end

    subgraph Core ["OnlyWhen"]
        Q["SQLite Event Store\n(All Signals Persisted)"]
        H["Harness Connector\nCodex · OpenCode · Hermes · Claude · API"]
        D["Dream Cycle\n(Long-Term Memory Consolidation)"]
    end

    subgraph Outputs ["Outputs (Independent Switches)"]
        O1["HTML Feed [ON/OFF]"]
        O2["Email Cards [ON/OFF]"]
        O3["IM (Telegram / Weixin) [ON/OFF]"]
        O4["Webhook (Bark / ntfy / Slack) [ON/OFF]"]
    end

    I1 & I2 & I3 & I4 --> Q --> H
    Q -.->|silent + spoken| D -.-> H
    H -->|speak| O1 & O2 & O3 & O4
```

---

## CLI (`owhen` / `onlywhen`)

```bash
owhen harness list                      # Detect installed Codex, OpenCode, Hermes, Claude, Direct API
owhen harness use codex                 # Connect to your existing Codex login (zero API key copy-paste)
owhen output list                       # Inspect every output surface and its independent ON/OFF switch
owhen output enable html                # Turn HTML Feed ON (default)
owhen output disable email              # Turn Email OFF without touching your config
owhen output test html                  # Send a live test signal to any output
owhen ui                                # Open local console (Feed, Switches, Harness, Memory)
owhen run                               # Execute one locked judgment tick
owhen dream run                         # Run Dream memory consolidation
owhen plugin list | install <pkg>       # Manage built-in and third-party plugins
owhen doctor --verify                   # Check harnesses, storage, and live connectivity
owhen service install                   # Install OS background service (macOS / Windows / Linux)
```

---

## License

MIT — see [LICENSE](LICENSE).
