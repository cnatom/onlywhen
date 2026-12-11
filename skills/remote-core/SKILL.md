---
name: onlywhen-remote-core
description: Install OnlyWhen on a remote Windows, macOS, or Linux machine and generate a zero-config E2EE link code.
---

# OnlyWhen 跨设备安装与连接指南（Agent Skill）

## 一键安装并生成连接码（推荐）

- **Windows（任意终端：CMD / PowerShell / Git Bash / Win+R）**：
  ```powershell
  powershell -c "irm https://onlywhen.atengmu.top/install.ps1 | iex"
  ```
- **macOS / Linux（终端）**：
  ```bash
  curl -fsSL https://onlywhen.atengmu.top/install.sh | bash
  ```

安装脚本会自动完成：
1. 优先安装最新桌面端（如已发布对应平台安装包），否则通过 `uv` 自动配置 Python 3.12 与 OnlyWhen 核心服务；
2. 立即启动本地后台服务（`127.0.0.1:18790`）并注册免管理员权限的开机自启；
3. 自动通过官方端到端加密中继（`https://onlywhen-relay.atengmu.top`）生成 `onlywhen://link?...` 连接码并写入剪贴板。

将输出的 `onlywhen://link?...` 粘贴到另一台设备的 OnlyWhen「设置 → 设备与连接 → + 连接新设备」即可完成连接。

## 高级：使用自建中继

如需替换默认中继，可在安装前设置环境变量 `ONLYWHEN_DEFAULT_RELAY_URL`（自建 Go 中继见仓库 `relay/self-hosted/`，Cloudflare Worker 见 `relay/cloudflare-worker/`）。
