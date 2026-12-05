# Changelog

## v0.3.0 — Multi-Harness Connector & Independent Output Switchboard (2026-12-05)

- **Harness Connector Layer (`src/tomcat/harness/`)**: Connects directly to existing local installations of **Codex CLI**, **OpenCode**, **Hermes Agent**, and **Claude Code** (with **Direct API** fallback) via native headless JSONL protocols in read-only judgment mode. Supports `owhen harness list` and `owhen harness use <provider>`, plus separate `judge` and `dream` harness overrides.
- **Independent Output Switchboard (`src/tomcat/outputs/`)**: Decouples all human-facing outputs (`html`, `email`, `weixin`, `telegram`, `webhook`) into equal first-class adapters with independent ON/OFF switches (`owhen output list|enable|disable|test` and `/ui`).
- **Zero-Config HTML Feed**: Built-in `/feed` and `.state/feed.html` output surface enabled by default so OnlyWhen works immediately without email credentials.
- **Slimmed Public Plugin Catalog**: Exposes `email` (`INPUT` `OUTPUT` · `OFFICIAL`) and `wechat` (`INPUT` `OUTPUT` · `3RD-PARTY`) cleanly while keeping private local plugins out of the public catalog.
- **Obsidian Monograph Website & Console**: Redesigned `site/` and local `/ui` console in obsidian (`#0b0a09`), warm ivory (`#efece4`), and restrained cinnabar (`#c83e2b`), featuring an interactive live routing stage.

## v0.2.0 — Global Rebrand to OnlyWhen (2026-12-05)

- Renamed CLI and repository to **OnlyWhen** (`owhen` / `onlywhen`, preserving `tomcat` compatibility).
- Added cross-platform service installer (`owhen service install`), zero-config sandbox (`owhen demo`), and windowless Windows execution (`pythonw.exe` + `CREATE_NO_WINDOW`).

## v0.1.0 — Initial Release (2026-12-04)

- Core SQLite store, Judgment Layer, Dream Cycle, IMAP/SMTP transport, signed one-click action server, and CalDAV reminders.
