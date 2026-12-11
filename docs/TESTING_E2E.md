# OnlyWhen — E2E & Agentic QA Standard

Every feature change, UI redesign, or bug fix touching UI, APIs, channels, or plugins **must** keep the E2E suite in sync.

## 1. Co-Evolution Rule
- Whenever adding, removing, or renaming a UI control, tab, channel, or API, update `e2e/test_e2e.mjs` in the same commit.

## 2. Six Strict E2E Hard Gates
1. **Code-Level `data-e2e` Contract & Layout Geometry Gate**: Every interactive control must declare `data-e2e="<domain>.<action>"` and be 100% covered in E2E (uncovered controls fail the suite). Every view must pass `auditLayoutGeometry()` (no wrapped short tags/buttons like `已/安/装`, no horizontal overflow).
2. **State Persistence & Backend Effect Loop (Anti-Fake-Toggle)**: Every toggle/edit/delete/uninstall must verify real backend effect (e.g. paused WeChat account ignores `ingest` events) AND survive a full `page.reload()` without snapping back.
3. **Zero Silent Errors (Main + Iframes)**: Fail immediately on any uncaught `pageerror`, `console.error`, or unexpected HTTP `>= 400` response outside fault-injection windows.
4. **Slow-Network First Paint, 504 Rollback & Double-Click Safety**: Views must render cached data or explicit loading state immediately (never blank for 3s); 504 errors must roll back UI state and re-enable controls.
5. **Multi-Persona + Cross-Device Coverage**: Cover Day-0 `fresh` (`18899`), `veteran` (`18900`), and remote-host state mirroring.
6. **Dynamic Interaction Probe**: Under simulated `POST /api/*` latency, assert no `DEAD_BUTTON`, no `MISSING_LOADING_STATE`, and no `STUCK_DISABLED`.

## 3. Agentic Exploratory QA
- After major UI/workflow iterations, invoke `.agents/skills/onlywhen-qa-explorer/SKILL.md` (`node e2e/explore_qa.mjs`, powered by multimodal `opencode-go/deepseek-v4.1-flash` + Playwright MCP + AI Social Theater) for live end-to-end exploration and visual audit against `docs/PRODUCT_UX.md`.
