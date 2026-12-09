# OnlyWhen — Agent Guidelines & Product Standard

## 0. Product Philosophy (North Star)
> **Put complexity on the system and AI; leave certainty and restraint to the user. Users make intent decisions, never technical configurations.**

1. **Hide Technical Plumbing**: Never make users learn `内网 / 外网 / 局域网 / 中继 / 端口 / 后端 / 大脑`. Never put an input box in the UI that even the author wouldn't know how to type manually.
2. **Pre-Check Readiness, Never Ship Half-Working Controls**: Auto-detect prerequisites first. If not ready (e.g. sharing not configured), hide the toggle and do not generate a link code—only show the next setup action so users never hit dead ends on another device.
3. **Progressive Disclosure & Zero Redundancy**: Default views show status and primary actions (0 fill-in-the-blank forms). Merge overlapping inputs into one smart input; never duplicate the same action on one screen.
4. **Physical Intuition & Native Desktop Craft**: Transparent windows must shrink to fit content; dragging must preserve dialog visibility and never jump; hover works without focus; right-click opens native OS submenus; suppress WebView `Reload / Inspect Element`.
5. **Complex Setup → 1-Sentence AI Skill; Daily UI → Apple / Codex Restraint**: One-time complex integrations (WeChat decoding, cloud relay, Linux server) run via AI assistant + CLI `SKILL.md`, keeping the everyday UI minimal and plain.

## 1. Architecture Rules
- **Unified Data Directory (T3 Code Convention)**: CLI (`owhen`) and Desktop App (`OnlyWhen.app`) **always** share the same unified home directory: `--home <dir>` > `ONLYWHEN_HOME` > `~/.onlywhen` (never default to `cwd` or split into macOS `Application Support`). Persist user data in `<home>/userdata/onlywhen.sqlite3`, user-installed plugins in `<home>/plugins/<id>/`, and live server discovery metadata in `<home>/runtime.json`.
- **Stateless Frontend, Single Source of Truth**: Desktop/Web/Mobile clients are presentation layers; remote hosts are persisted in `saved_hosts` with `selected_host_id` and switched via the topbar host selector (never overwrite existing saved devices when sharing the local machine).
- **Synchronous Remote RPC & Explicit Loading States (No Fake Optimistic Writes)**: Never fake-succeed or locally double-write configuration mutations (add/delete/save) when connected to a remote device. Proxy writes synchronously to the selected host via RPC, show explicit loading states (`保存中…` / `删除中…`, disable buttons) while awaiting real confirmation, and surface real errors if the remote host is offline or fails.
- **Zero Fake / Placeholder UI**: Never ship non-existent plugins, hardcoded demo model lists, or unnecessary test buttons (e.g. "测试气泡", "模拟消息", "测试生成"). Only keep genuinely needed diagnostics such as email IMAP/SMTP connection tests.
- **Strict Plugin Isolation & Full Uninstallability**: Optional channel plugins (including `wechat`) **must never be coupled into core code** (`action_server.py`, `judge.py`, `cli.py`, `main.ts` may only speak the generic plugin protocol). Optional plugins default to **uninstalled** on Day-0; once uninstalled, every trace disappears from the sidebar, API, and CLI.
- **Deterministic CLI + Fixed-Step Skill (`owhen plugin <id> <subcmd>`)**: Complex one-time integrations (WeChat record decoding, self-hosted E2EE relay, custom channels) must expose deterministic CLI primitives (`doctor`, `register`, `ingest`, `verify`) so AI assistants operate the app directly without guessing ports or hand-crafting `curl` calls, paired with a fixed-step `SKILL.md`.
- **Standardized Plugin Creation & Curated Marketplace (`cnatom/onlywhen-plugins`)**: All new plugins must be created via `skills/plugin-creator/SKILL.md` (`owhen plugin init` → `validate --strict` → `install` → `uninstall` → `publish-info`). Official marketplace listings live in the independent `cnatom/onlywhen-plugins` repo behind 4 quality gates (local pre-check, CI sandbox + `sha256`, AI security/UX review, maintainer approval + `revoked` kill-switch).
- **Build, Sidecar Consistency & Auto-Restart**: Whenever Python backend or desktop/plugin UI changes, **always** rebuild `OnlyWhen.app` via `scripts/build_desktop.sh` so the bundled `owhen-engine` PyInstaller sidecar is rebuilt in lockstep with the Tauri shell (never ship a new shell with a stale engine binary). Immediately after rebuilding, **always restart `OnlyWhen.app` for the user** (gracefully quit the running app & its `--desktop-owned` sidecar, open the newly built `OnlyWhen.app`, and verify `http://127.0.0.1:18790/health` is up)—never ask the user to manually restart the app.

## 2. Progressive Disclosure & Minimalist UX Standard
Follow ChatGPT / Codex macOS restraint: simplify user decisions and eliminate redundant entry points.
- **Zero Fill-in-the-Blank Forms by Default**: Default settings views should show clear status lists, switches, and primary actions—never dump 3+ text inputs, multi-tab ops forms, or verbose grey hint boxes upfront.
- **Progressive Disclosure**: Only reveal inputs when the user explicitly clicks an action (e.g. `+ 连接新设备`) or toggles a capability (e.g. `允许其他设备连接这台电脑`). Advanced/optional parameters (external relay URL, bearer token, Linux server deployment) stay collapsed behind a secondary disclosure (`▸ 高级 / 可选`).
- **One Smart Input Instead of Multiple Tabs**: Merge overlapping connection/input flows into a single smart input that auto-detects the format (e.g. `onlywhen://...` link code vs `http(s)://...` direct URL) rather than forcing the user to pick between 3 technical tabs.
- **No Redundant Entry Points**: Avoid duplicating the same action on one screen (e.g. do not show a separate `切回本机` button when the topbar host selector and device list already provide switching).
- **Hide Network Plumbing & Pre-Check Readiness**: Never force users to understand or choose between `内网 / 外网 / 局域网 / 同一 Wi-Fi / 加密中继 / 端口`, and never show a raw relay URL input in the UI. Automatically detect whether sharing is configured first: if not configured, show a single AI setup action and do not generate a half-working link code; once configured, show only one unified `连接码`.
- **Native Desktop Craft**: Suppress default WebView `Reload / Inspect Element` context menus on non-text areas; keep native text copy/paste in editable/selected text; use native OS context menus for the floating pet.

## 3. UI Copywriting Standard (Apple / Codex macOS Tone)
Write concise, restrained, plain Chinese. Every label should read like a native macOS app (e.g. Codex Desktop / ChatGPT macOS), never like an AI-generated marketing dashboard or an internal developer tool.

### Banned Terms → Preferred Replacements
| Never use | Use instead |
| :--- | :--- |
| `大脑` / `远端大脑` / `主机` / `从机` | `远程设备` / 具体设备名（如 `Windows 电脑`、`这台电脑`） |
| `运行后端` / `Core`（面向用户界面） | `设备` / `服务器` / `这台电脑` |
| `配对串` | `连接码` / `配对码` |
| `帮我盯着` / `有事发邮件给我` | `收件箱（监听）` / `提醒邮箱（发送）` |
| `伴聊焦点` / `贴身秘书` / `桌宠`（UI 标签） | `当前跟进会话` / `桌面气泡` |
| `已完成 / 回收站` | `已归档` |
| `沉淀` / `赋能` / `高优` / `浮现` / `一键搞定` | 直白动词：`忽略`、`重要消息`、`提醒`、`交给 AI 助手处理` |
| `AI-Native` / `Coding Agent`（用户界面） | `AI 助手` |
| `多模态（支持看图）` / `纯文本 · 极速`（繁琐能力标签） | 不在界面堆砌能力标签；按真实能力静默生效 |

### Style Checklist
- Keep titles to 2–5 Chinese characters; keep descriptions to one plain sentence.
- Do not mix unnecessary English buzzwords into Chinese UI labels.
- Keep copy strictly truthful to what the feature actually does (no outdated references to removed features).

## 4. Mandatory E2E & Agentic QA Co-Evolution
Every feature change, UI redesign, or bug fix **must** keep the E2E suite in sync:
- **Co-evolve `e2e/` with every change**: Whenever adding/removing/renaming a UI control, tab, channel, or API, update `e2e/test_e2e.mjs` in the same commit.
- **6 Strict E2E Hard Gates**:
  1. **Code-Level `data-e2e` Contract & Layout Geometry Gate**: Every interactive control must declare `data-e2e="<domain>.<action>"` and be 100% covered in E2E (uncovered controls fail the suite). Every view must pass `auditLayoutGeometry()` (no wrapped short tags/buttons like `已/安/装`, no horizontal overflow).
  2. **State Persistence & Backend Effect Loop (Anti-Fake-Toggle)**: Every toggle/edit/delete/uninstall must verify real backend effect (e.g. paused WeChat account ignores `ingest` events) AND survive a full `page.reload()` without snapping back.
  3. **Zero Silent Errors (Main + Iframes)**: Fail immediately on any uncaught `pageerror`, `console.error`, or unexpected HTTP `>= 400` response outside fault-injection windows.
  4. **Slow-Network First Paint, 504 Rollback & Double-Click Safety**: Views must render cached data or explicit loading state immediately (never blank for 3s); 504 errors must roll back UI state and re-enable controls.
  5. **Multi-Persona + Cross-Device Coverage**: Cover Day-0 `fresh` (`18899`), `veteran` (`18900`), and remote-host state mirroring.
  6. **Dynamic Interaction Probe**: Under simulated `POST /api/*` latency, assert no `DEAD_BUTTON`, no `MISSING_LOADING_STATE`, and no `STUCK_DISABLED`.
- **Agentic Exploratory QA**: Invoke the project-specific `.agents/skills/onlywhen-qa-explorer/SKILL.md` (`node e2e/explore_qa.mjs`, powered by multimodal `opencode-go/deepseek-v4.1-flash` + Playwright MCP + AI Social Theater) after major UI/workflow iterations for live end-to-end exploration and visual audit against this `AGENTS.md` standard.

## 5. Code Inventory & Cross-Session Handoff
Keep `AGENTS.md` concise; never dump transient task state or full module inventories here.
- **Automatic Commit**: After completing and verifying any task that changes this repository, review the diff and commit the task's changes before replying. Include pre-existing changes when the user asks to commit all work. Push when the user authorizes it, then verify the remote branch contains the commit.
- **Authoritative Code Inventory (`docs/CODE_INVENTORY.md`)**: Before creating any new file, module, directory, or capability, consult `docs/CODE_INVENTORY.md` and search the repo to decide **reuse / extend / create**. One concept must have one authoritative implementation; never keep `_old` / `_v1` / `_legacy` copies alongside live code.
- **Live Handoff Board (`docs/HANDOFF.md`)**: Read `docs/HANDOFF.md` at the start of any non-trivial session. Maintain it via **overwrite** (strictly <= 120 lines) before wrapping up or committing major work—recording current baseline, `open` / `fixed-awaiting-qa` / `deferred` items, environment gotchas, and the next concrete action.
- **Task Worklogs (`worklogs/YYYY-MM-DD_<slug>.md`)**: After major refactors, incident investigations, or QA fix rounds, record a concise 5-section handoff note (`状态 / 根因 / 改动 / 验证 / 如何继续`). `worklogs/` is an audit/handoff record, never a long-term source of truth.
