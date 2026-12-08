# OnlyWhen — Agent Guidelines & Product Copywriting Standard

## 1. Product & Architecture Principles
- **Stateless Frontend, Single Source of Truth**: Desktop/Web/Mobile clients are presentation layers; remote hosts are persisted in `saved_hosts` with `selected_host_id` and switched via the topbar host selector (never overwrite existing saved devices when sharing the local machine).
- **Zero Fake / Placeholder UI**: Never ship non-existent plugins, hardcoded demo model lists, or unnecessary test buttons (e.g. "测试气泡", "模拟消息", "测试生成"). Only keep genuinely needed diagnostics such as email IMAP/SMTP connection tests.
- **Strict Plugin Isolation**: Plugin-specific UI and state live inside the plugin's own UI/API and `SKILL.md`, never leaked into core shell tabs.
- **Complex Setup → 1-Sentence AI Skill**: Complex one-time integrations (WeChat record decoding, self-hosted E2EE relay, Linux server deployment) are encapsulated in online `SKILL.md` files invoked by a single copyable sentence.

## 2. UI Copywriting Standard (Apple / Codex macOS Tone)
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
