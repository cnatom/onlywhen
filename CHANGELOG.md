# Changelog

All notable changes to **OnlyWhen** are documented in this file.

## [0.2.0] - 2026-12-05

### Added
- **Rebranded to OnlyWhen** (`cnatom/onlywhen`, CLI `owhen` & `onlywhen`, retaining `tomcat` as a backward-compatible alias).
- **One-line installers** (`install.sh` for macOS/Linux, `install.ps1` for Windows) that install `uv`, clone, build the venv, and launch the browser Setup Wizard.
- **3-input browser Setup Wizard** (`/ui#setup` / `owhen setup`) with built-in Email (iCloud, QQ, 163, Gmail, Outlook) and LLM (DeepSeek, OpenAI, OpenRouter, SiliconFlow, Ollama) presets.
- **30-second zero-config sandbox** (`owhen demo`) with simulated mobile HTML email cards, live clickable action buttons, and a `speak` + `silent` decision log.
- **Silence-First Judgment Benchmark** (`owhen bench`) evaluating noise rejection, signal recall, and prompt-injection defense across 10 curated scenarios.
- **Localhost-only `/ui` Console** (EN/ZH toggle) for open loops, timers, decision logs, and `SECRETARY.md` editing with automatic backups.
- **Noise feedback → Dream learning loop** (`Too Noisy` button on optional alerts fed into Dream memory consolidation).
- **Universal zero-dependency plugins**: `rss_digest` (RSS 2.0 + Atom) and `github_inbox` (GitHub Notifications), plus third-party entry-point plugin discovery.
- **Cross-platform OS service installer** (`owhen service install|status|uninstall`) and Docker (`Dockerfile` + `docker-compose.yml`).
- **Windows windowless execution**: `pythonw.exe` + `CREATE_NO_WINDOW` across all background tasks and subprocesses.

## [0.1.0] - 2026-12-04

### Added
- Initial modular architecture: Judgment Layer, SQLite Timers, CalDAV Dual-Channel Reminders, Dream Cycle, HTML Email Sanitizer & Single-Use Action Buttons, IMAP Inbox/Reply Watchers, and GitHub Self-Updater.
