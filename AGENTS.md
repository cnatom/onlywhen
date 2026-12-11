# OnlyWhen — Agent Engineering & Architecture Guidelines

> **Lifecycle Stage: `Pre-launch`**
> - **Business code**: Always zero backward-compatibility shims or old-field fallbacks (both pre-launch and post-launch).
> - **Storage boundary (`store.py` / `config.py`)**: While `Pre-launch`, update SQLite schema and local config in place without migration shims. When flipped to `Post-launch`, isolate data upgrades to one-time explicit migrations at the storage entry (`SCHEMA_VERSION`)—never leak compatibility branches into business logic.

---

## 1. Software Engineering Hard Rules

### Zero Legacy Residue & Anti-Bloat
- **One Authoritative Implementation**: Before creating any file, helper, or abstraction, check `docs/CODE_INVENTORY.md` and search the repo (`reuse / extend / create`). Never introduce a second implementation of an existing concept.
- **Replace = Delete, Never Append**: When changing rules, flows, fields, or UI for an existing feature, replace the old logic in place. Never leave parallel `if new ... else old` branches, compatibility wrappers, or fallback paths unless multi-version coexistence is explicitly requested.
- **Full-Slice Cleanup**: When replacing a feature, trace all references and delete every orphaned branch, helper, state field, type, route, CSS rule, config key, and obsolete test in the same change. Never leave commented-out code or `_old` / `_v1` / `_legacy` / `_compat` copies—Git holds history.
- **Delete Confirmed Dead Code**: When touching a module and encountering unused code, verify zero static and dynamic references repo-wide (routes, CLI, plugins, templates, tests), then delete it directly and note the removal in your summary.
- **Zero-Deletion Red Flag**: Before committing a modification to an existing business flow, inspect `git diff --stat`. If the diff is nearly all `+` with almost no `-`, stop and verify whether superseded logic was left behind.
- **Shrink Before Growing**: Before adding logic to an already bloated business file, remove dead branches and consolidate duplicate rules first instead of appending to the end.
- **Write for Readers Without Diff Context**: Never leave conversation or migration comments (e.g. "keep old behavior", "migrated from X"). Comments explain *why* a non-obvious constraint exists, never *what* the code does or *what* changed.

### Code Craft & Anti-Slop
- **Deep Modules & Restraint**: Hide real complexity behind a small, clear interface. Never add single-use wrappers, pass-through layers, or speculative abstractions/flags for hypothetical future needs (one implementation = no abstraction layer).
- **Validate Once at the Boundary**: Validate untrusted inputs (HTTP, CLI, config, plugin payloads) once at the entry boundary and pass typed structures inward. Never scatter defensive `isinstance` / `typeof` / null-fallback checks through internal logic.
- **Fail Loudly, Never Swallow Errors**: Propagate or surface real errors explicitly. Never use bare `except: pass`, silent fallbacks, or fake defaults to mask broken state.
- **Surgical Scope & Locality**: Touch only files required by the task; do not drive-by reformat or refactor unrelated modules. Prefer extending existing modules over spawning tiny one-function files; keep pure business logic separate from IO/side effects so it remains directly testable.
- **Clear Naming & Explicit Types**: Use full, domain-accurate names (no cryptic abbreviations) and explicit types at module boundaries (avoid untyped `dict` / `any` bags).
- **Verify Before Done**: Reproduce bugs with a failing check before fixing when practical; never claim a fix works or dismiss failures as "pre-existing" without running real verification.

---

## 2. Core Architecture Invariants
- **Unified Data Directory & Zero-Residue Uninstall (Single-Root Containment)**: CLI (`owhen`) and Desktop App (`OnlyWhen.app`) always share `--home <dir>` > `ONLYWHEN_HOME` > `~/.onlywhen` (never `cwd` or macOS `Application Support`). Persist data in `<home>/userdata/onlywhen.sqlite3`, plugins in `<home>/plugins/<id>/`, self-hosted runtimes/harnesses in `<home>/tools/`, and live server metadata in `<home>/runtime.json`. Any external OS footprint outside `<home>` (autostart, desktop app, CLI shim/PATH, process) MUST be registered in `src/onlywhen/lifecycle.py` so `owhen uninstall` always cleans it with zero residue.
- **Stateless Frontend, Single Source of Truth**: Desktop/Web/Mobile clients are presentation layers; remote hosts live in `saved_hosts` with `selected_host_id` switched via the topbar selector (never overwrite saved devices when sharing the local machine).
- **Synchronous Remote RPC & Explicit Loading States**: Never fake-succeed or locally double-write configuration mutations when connected to a remote host. Proxy writes synchronously via RPC, show explicit loading states (`保存中…` / `删除中…`, disable buttons), and surface real errors.
- **Strict Plugin Isolation & Full Uninstallability**: Optional channel plugins (including `wechat`) must never couple into core code (`onlywhen.server.app`, `routes/`, `judge.py`, `cli.py`, `main.ts` speak only the generic plugin protocol). Optional plugins default to uninstalled on Day-0; uninstalling removes every trace from sidebar, API, and CLI.
- **Deterministic CLI + Fixed-Step Skill (`owhen plugin <id> <subcmd>`)**: Complex one-time integrations expose deterministic CLI primitives (`doctor`, `register`, `ingest`, `verify`) paired with a fixed-step `SKILL.md`. New plugins follow `skills/plugin-creator/SKILL.md` (`init` → `validate --strict` → `install` → `uninstall` → `publish-info`) and publish to `cnatom/onlywhen-plugins`.
- **Build, Sidecar Consistency & Auto-Restart**: After Python backend or desktop/plugin UI changes land on `main` (or when the user explicitly designates a specific worktree for live preview), always rebuild `OnlyWhen.app` via `scripts/build_desktop.sh` so the `owhen-engine` sidecar stays in lockstep with the Tauri shell, then restart `OnlyWhen.app` (gracefully quit the running app and its `--desktop-owned` sidecar, open the new bundle, and verify `http://127.0.0.1:18790/health`)—never ask the user to restart manually. Inside parallel feature worktrees, run isolated tests/checks with a separate `--home` and non-`18790` port without overwriting the running `OnlyWhen.app`.

---

## 3. Documentation Pointers & Workflow
Read only the referenced document when its trigger applies:

- **UI, UX, desktop window behavior, or user-facing Chinese copy** → Read `docs/PRODUCT_UX.md` first (North Star, progressive disclosure, native desktop craft, banned terms table).
- **Adding, removing, or changing any UI control, API, channel, plugin, or E2E test** → Read `docs/TESTING_E2E.md` first (E2E co-evolution, 6 hard gates, exploratory QA).
- **Creating any new file, module, directory, or capability** → Read `docs/CODE_INVENTORY.md` first (`reuse / extend / create` check, update inventory when structure changes).
- **Starting or wrapping up any non-trivial session** → Read and overwrite-maintain `docs/HANDOFF.md` (strictly <= 120 lines); record major refactors/QA rounds in `worklogs/YYYY-MM-DD_<slug>.md` (`状态 / 根因 / 改动 / 验证 / 如何继续`).
- **Parallel Development & Git Worktrees** → Read `docs/GIT_WORKTREE_STANDARD.md` first. Every code-writing task MUST run inside a sibling linked worktree (`../onlywhen.wt-<slug>`) created via `scripts/worktree new --branch <type>/<kebab-slug>` (passive trigger before first edit; reuse if already in the task's linked worktree or host-isolated workspace). Never bypass `scripts/worktree` for state-changing worktree/rebase/merge ops. Inside a worktree, auto-commit after verification; `scripts/worktree merge`, `scripts/worktree remove`, and `git push` require explicit user authorization.
- **Automatic Commit**: After completing and verifying any repo change (in the task's worktree), review `git diff` and commit the task's changes before replying. Push only when the user authorizes it, then verify the remote branch contains the commit.
