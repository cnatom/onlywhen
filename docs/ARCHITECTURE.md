# OnlyWhen Architecture

OnlyWhen sits quietly between your digital inputs and the human-facing surfaces you allow to interrupt you.

## Three-Layer Design

```text
Inputs (Independent Switches)
  ├── email   [INPUT]  (IMAP inbox & reply watcher)
  ├── wechat  [INPUT]  (3rd-party local bridge)
  └── ...     [INPUT]  (third-party entry-point plugins)
         │
         ▼
OnlyWhen Core (Python 3.12+ stdlib + SQLite)
  ├── Idempotent Event Store (all signals persisted, including silent ones)
  ├── Harness Connector Layer
  │     ├── codex       (`codex exec --json --sandbox read-only -`)
  │     ├── opencode    (`opencode run --format json` + optional `--attach`)
  │     ├── hermes      (`hermes chat -q ... --format stream-json` or in-process)
  │     ├── claude      (`claude -p --output-format stream-json --tools ""`)
  │     └── direct-api  (OpenAI-compatible HTTP fallback)
  └── Dream Cycle (idle consolidation into memories/SECRETARY.md)
         │
         ▼
Outputs (Independent ON/OFF Switches)
  ├── html    [BUILT-IN]  (.state/feed.html & /feed — zero config)
  ├── email   [OUTPUT]    (SMTP cards + signed one-click action buttons)
  ├── wechat  [OUTPUT]    (3rd-party sender command)
  └── webhook [OUTPUT]    (Bark / ntfy / Slack / Discord / Shortcuts)
```

## Key Design Contracts

1. **No Custom Agent Loop**: OnlyWhen delegates judgment and Dream synthesis to the agent harness you already have installed and signed into.
2. **Read-Only Judgment Isolation**: Untrusted incoming text is evaluated in read-only / tool-free mode so prompt injection cannot execute shell commands.
3. **Silence Is Remembered**: Events judged `[SILENT]` remain in SQLite and are distilled during the Dream cycle into long-term memory.
4. **Fault-Isolated Output Switchboard**: Every output surface has an independent ON/OFF toggle and `min_urgency` threshold; one failing output never blocks other surfaces.
