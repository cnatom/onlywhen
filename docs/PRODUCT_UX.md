# OnlyWhen — Product, UX & Copywriting Standard

> **Put complexity on the system and AI; leave certainty and restraint to the user. Users make intent decisions, never technical configurations.**

## 1. Progressive Disclosure & Minimalist UX
Follow Apple / ChatGPT / Codex macOS restraint: simplify user decisions and eliminate redundant entry points.

- **Hide Technical Plumbing**: Never make users learn or choose between `内网 / 外网 / 局域网 / 同一 Wi-Fi / 加密中继 / 端口 / 后端 / 大脑`. Never put an input box in the UI that even the author would not know how to type manually (e.g. a raw relay URL input).
- **Pre-Check Readiness, Never Ship Half-Working Controls**: Auto-detect prerequisites first. If sharing/configuration is not ready, hide the toggle and do not generate a half-working link code—show only the single next setup action. Once ready, show one unified `连接码`.
- **Zero Fill-in-the-Blank Forms by Default**: Default views show status lists, switches, and primary actions—never dump 3+ text inputs, multi-tab ops forms, or verbose grey hint boxes upfront.
- **Progressive Disclosure**: Reveal inputs only when the user explicitly clicks an action (e.g. `+ 连接新设备`) or toggles a capability (e.g. `允许其他设备连接这台电脑`). Keep advanced/optional parameters collapsed behind a secondary disclosure (`▸ 高级 / 可选`).
- **One Smart Input Instead of Multiple Tabs**: Merge overlapping input flows into one smart input that auto-detects format (e.g. `onlywhen://...` link code vs `http(s)://...` direct URL) instead of forcing users to pick among technical tabs.
- **No Redundant Entry Points**: Never duplicate the same action on one screen (e.g. no separate `切回本机` button when the topbar host selector and device list already switch hosts).
- **Complex Setup → 1-Sentence AI Skill; Daily UI → Minimal**: One-time complex integrations (WeChat decoding, cloud relay, Linux server) run via AI assistant + CLI `SKILL.md`, keeping everyday UI plain.
- **Zero Fake / Placeholder UI**: Never ship non-existent plugins, hardcoded demo model lists, or unnecessary test buttons (e.g. "测试气泡", "模拟消息", "测试生成"). Keep only genuinely needed diagnostics such as email IMAP/SMTP connection tests.

## 2. Native Desktop Craft
- Transparent windows shrink to fit content.
- Dragging preserves dialog visibility and never jumps.
- Hover works without focus.
- Right-click opens native OS context menus for the floating pet; suppress default WebView `Reload / Inspect Element` context menus on non-text areas while preserving native copy/paste in editable or selected text.

## 3. UI Copywriting Standard (Apple / Codex macOS Tone)
Write concise, restrained, plain Chinese. Every label should read like a native macOS app, never like an AI-generated marketing dashboard or internal developer tool.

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
