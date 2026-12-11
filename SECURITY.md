# Security Policy

## Threat Model & Architectural Defenses

OnlyWhen processes untrusted external content (emails, chat messages, RSS feeds). Security is enforced by architecture, not prompts alone:

1. **Tool-free LLM calls**: The Judgment Layer never grants shell, filesystem, or network tools to the LLM. It may only invoke 3 local read-only SQLite queries (`search_history`, `recent_outbound`, `timer_list`).
2. **Validated post-output action whitelist**: Write actions (`loop_*`, `timer_*`, `reminder_create`) are parsed from a strict JSON envelope and validated by code *after* model generation.
3. **No OS scheduled tasks from agent actions**: Agent-created timers live solely as SQLite rows (`timers` table), preventing prompt-injected emails from registering OS commands.
4. **Single-use hashed email action tokens**: Email button URLs contain 256-bit random tokens; only SHA-256 hashes are persisted in SQLite, with 30-minute TTL and atomic single-use consumption.
5. **Localhost-only `/ui` Console**: The web dashboard (`/ui` and `/api/*`) rejects non-loopback clients and any request carrying reverse-proxy forwarding headers (`X-Forwarded-For`, `CF-Connecting-IP`, `X-Real-IP`, `Forwarded`) with `403 Forbidden`.
6. **Externalized secrets**: Credentials live in `.env` (gitignored, `0600` on POSIX), never in `config.toml` or source files.

## Reporting a Vulnerability

Please open a private GitHub Security Advisory on `cnatom/onlywhen` rather than a public issue.
