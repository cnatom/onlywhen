# OnlyWhen Launch Kit

Ready-to-publish launch copy for global & Chinese developer communities.

---

## 1. Hacker News (`Show HN`)

**Title**:
`Show HN: OnlyWhen – A silence-first AI secretary that lives in your inbox and calendar`

**First Comment**:
> Hi HN,
>
> I got tired of AI assistants that require opening yet another chat app — or worse, spam notifications all day. So I built **OnlyWhen**: a self-hosted, zero-dependency Python (stdlib + SQLite) secretary that lives inside the two tools I already check every day: **email and calendar**.
>
> Four design choices that made it actually stick for me:
>
> 1. **Silence-First Judgment Layer**: Every 5 minutes, deterministic collectors enqueue candidate events (IMAP mail, CalDAV, RSS, GitHub notifications, SQLite timers). Instead of blindly forwarding them, the Judgment Layer runs up to 3 read-only SQLite lookups (`search_history`, `recent_outbound`, `timer_list`) and outputs a validated JSON decision envelope: `speak`, `silent`, or `act` — logging the exact reason every time.
> 2. **Actionable cards + `Too Noisy` feedback → Dream Cycle**: When it speaks, it sends a clean mobile HTML card with single-use hashed buttons (`Done`, `Snooze 24h`, `Open Source`, and a muted `Too Noisy` button on optional alerts). During idle gaps, a detached **Dream Cycle** consolidates recent interactions and `Too Noisy` votes into `memories/SECRETARY.md` (strictly read-only on open loops).
> 3. **Prompt-injection isolation by architecture**: Untrusted mail/RSS text never gets shell/network tools, and agent-created timers live solely as SQLite rows — never OS cron jobs.
> 4. **Built-in `owhen bench`**: A 10-case Silence-First benchmark so you can measure any local or cloud LLM's noise rejection rate, signal recall, and injection resistance.
>
> Try the whole loop in 30 seconds with zero API keys or email config:
> `git clone https://github.com/cnatom/onlywhen.git && cd onlywhen && uv venv && uv pip install -e . && .venv/bin/owhen demo`
>
> Repo: https://github.com/cnatom/onlywhen
>
> Would love feedback on the silence-first architecture and what plugins you'd want next!

---

## 2. Reddit (`r/selfhosted` & `r/LocalLLaMA`)

**Title**:
`I built OnlyWhen: a self-hosted, zero-dependency AI secretary that lives in your inbox & calendar (stays silent 95% of the time)`

**Highlights**:
- Python 3.12+ stdlib + single SQLite file (or `docker compose up -d`).
- One-line install opens a 3-input browser setup wizard with presets for Gmail/iCloud/Outlook/QQ/163 & DeepSeek/OpenAI/Ollama.
- Localhost-only `/ui` dashboard (EN/ZH) to inspect open loops, timers, every `speak`/`silent` decision, and edit `SECRETARY.md`.
- Includes `owhen bench` to benchmark any local LLM's noise rejection vs. signal recall, and `owhen demo` to try offline with zero credentials.

---

## 3. X / Twitter Thread

1. Most AI assistants fail as secretaries for one reason: they wait for you to open a chat box.
   A real secretary lives in your inbox & calendar, stays quiet 95% of the time, and hands you a 1-click card **only when** something actually matters.
   Open-sourced **OnlyWhen** today (MIT, zero-dep Python + SQLite): https://github.com/cnatom/onlywhen
2. Every alert passes through a **Silence-First Judgment Layer**: 3 read-only history queries → JSON decision (`speak` / `silent` / `act`) → whitelisted actions. Every decision is auditable in the localhost `/ui` console.
3. Click **"Too Noisy"** on any optional email → during idle gaps, the **Dream Cycle** distills your feedback into `SECRETARY.md` so it gets quieter and sharper over time.
4. Try it in 30 seconds with zero API keys (`owhen demo`) or benchmark your local LLM (`owhen bench`).

---

## 4. 中文社区（V2EX / 少数派 / 阮一峰周刊）

**标题**：
`开源了 OnlyWhen：一个住在邮箱和日历里的「静默主动式」AI 秘书，95% 时间闭嘴，只在真正重要时开口`

**正文要点**：
- 为什么不做聊天框：主动式助手最怕太吵和不透明。
- 四大核心设计：Silence-First 判断层（含 `owhen bench` 10 题降噪评测）、Dream 空闲记忆整理 + 邮件底部「这次不用提醒」降噪闭环、纯 Python 标准库 + 单 SQLite 文件（防 Prompt Injection 建系统任务）、1 条命令安装 + 浏览器 3 空预设向导。
- 30 秒零配置离线体验：`owhen demo` 直接打开本机 `/ui` 控制台，点手机卡片按钮实时体验闭环。
- 开源地址：https://github.com/cnatom/onlywhen （MIT）
