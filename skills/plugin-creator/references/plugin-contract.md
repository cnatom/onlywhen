# OnlyWhen Plugin Contract Reference

## 1. `plugin.json` Schema

| Field | Required | Publish (`--strict`) | Description |
| :--- | :---: | :---: | :--- |
| `schema_version` | Yes | Yes | Integer `1` |
| `id` | Yes | Yes | Lowercase hyphen-case (`^[a-z0-9][a-z0-9-]{0,63}$`) |
| `name` | Yes | Yes | Short human-readable Chinese/English title (2–6 chars) |
| `version` | Yes | Yes | SemVer (`0.1.0`) |
| `min_onlywhen_version` | No | Recommended | Minimum compatible OnlyWhen version |
| `description` | Yes | Yes | One plain sentence, no marketing buzzwords |
| `author` | No | Yes | GitHub handle or org |
| `homepage` | No | Recommended | GitHub repository URL |
| `capabilities` | No | Yes | Array of `"input"` / `"output"` |
| `permissions` | No | Yes | Minimal declared permissions (e.g. `events.ingest`, `storage.plugin`, `network.outbound`) |
| `entry` | Yes | Yes | Python entry point `"plugin.py:Plugin"` |
| `ui` | No | No | Relative path to static HTML panel `"ui/index.html"` |
| `skill` | No | No | Relative path to setup Skill `"SKILL.md"` |

## 2. Python `Plugin` Interface

```python
class Plugin:
    name: str                        # Must match plugin.json id
    label: str                       # Display title
    subtitle: str                    # One-line description
    tier: str = "COMMUNITY"
    directions: tuple[str, ...] = ("INPUT",)
    config_mode: str = "prompt"      # "form" | "prompt" | "custom"
    deterministic_kinds: frozenset[str] = frozenset()

    def is_enabled(self, plugin_cfg: dict) -> bool: ...
    def collect(self, store, now, plugin_cfg: dict) -> int: ...
    def render(self, events: list[dict]) -> tuple[str, str] | None: ...
    def on_uninstall(self, store) -> None: ...  # Required: clean up all plugin-owned state

    # Optional hooks
    def get_ui_dir(self) -> Path: ...
    def get_skill_path(self) -> Path: ...
    def handle_api(self, action: str, method: str, body: dict, ctx: dict) -> tuple[int, dict]: ...
    def on_event_ingest(self, payload: dict, *, store, now: float) -> bool: ...
    def judge_prompt_hint(self, persona) -> str: ...
    def get_channel_summary(self, store, plugin_cfg, *, ingest_url: str, host_label: str) -> dict: ...
    def register_cli(self, subparsers) -> None: ...
```

## 3. UI & UX Requirements (`ui/index.html`)
- Respect `data-theme="dark" | "light"` via URL query `?theme=` and `window.addEventListener("message", ...)` (`type: "onlywhen:theme"`).
- Suppress default WebView context menu on non-text elements; keep copy/paste in inputs.
- Never show 3+ fill-in-the-blank forms by default; use progressive disclosure or a single-click AI Skill copy flow.
- Every write button/switch must disable itself and show explicit loading text (e.g. `保存中…` / `移除中…`) while awaiting the API response.
- **Never use `window.confirm()`, `window.alert()`, or `window.prompt()`** (macOS Tauri WKWebView silently blocks them in iframes). Use inline two-step confirmation on destructive buttons instead.
- Provide a clean uninstall trigger (`POST /api/plugins/marketplace/uninstall` with `{ id }`) and notify host via `window.parent.postMessage({ type: "onlywhen:toast", message, refresh: true }, "*")`.
- For AI-onboarding panels (`config_mode: "prompt"`), auto-poll while unconfigured or the setup drawer is open, and refresh immediately on `window.focus` / `visibilitychange` so newly registered accounts appear without manual reload.

## 4. Runtime Lifecycle, Fail-Closed & Setup `SKILL.md` Rules
- **In-Process Watchers Only**: Background polling or incremental listeners must live inside the plugin process (start on register/startup, exit immediately when uninstalled or disabled). Never ask external AI assistants to build standalone scripts, LaunchAgents, or cron jobs.
- **SSOT Under `<home>/plugins/<id>/`**: Store plugin credentials/keys with `0600` permissions strictly inside `<home>/plugins/<id>/`. `doctor` must treat this directory as the single source of truth (never scan unrelated legacy folders). `on_uninstall(store)` must stop background threads, delete plugin runtime/key directories, and clear all plugin metadata keys.
- **Fail-Closed Allowlist (No Tombstones)**: `on_event_ingest` must reject events whenever the plugin is uninstalled, the channel switch is off, or the account is missing/disabled in the allowlist (fail closed on exceptions). Delete accounts via hard delete instead of `deleted_*` tombstones so external pushers cannot resurrect removed accounts.
- **Deterministic Setup `SKILL.md`**:
  - Include an inline CLI binary resolver (`owhen` → `/Applications/OnlyWhen.app/Contents/MacOS/owhen-engine` → running process) and forbid modifying global `PATH`, `~/.local/bin`, or other tools' memory files.
  - Consolidate all onboarding actions into deterministic CLI subcommands (`doctor` → `import-*` → `register` → `verify`) and forbid direct `onlywhen.sqlite3` queries or hand-crafted `curl` calls.
  - Explicitly call out deprecated/broken third-party tools, forbid running `sudo` inside non-TTY subshells (give the user a single terminal command redirecting to `$TMPDIR`), and delete temporary files immediately after import.

## 5. Marketplace Quality Gates (`cnatom/onlywhen-plugins`)
1. Local pre-check: `owhen plugin validate <dir> --strict`
2. CI sandbox gate: verify `sha256`, run `install -> doctor -> uninstall` cleanly, static scan for secret leaks / forbidden core imports.
3. AI semantic security & UX audit: verify actual code behavior matches declared `permissions` and UI matches OnlyWhen standards.
4. Maintainer approval + `revoked` kill-switch support.
