# OnlyWhen 移交状态（HANDOFF）

本文件采用覆盖式维护，最多 120 行。历史细节见 `worklogs/` 与 Git 历史。

## 1. 当前基线（2026-12-09）

- 当前基线为 `main`，包含：
  - 官方自建 Go E2EE WebSocket 盲中继：`https://onlywhen-relay.atengmu.top`（`ssh google` + Caddy 自动 HTTPS）
  - 唯一短链一键安装入口：`https://onlywhen.atengmu.top/install.ps1`（Windows）与 `https://onlywhen.atengmu.top/install.sh`（macOS / Linux）
  - 精简两路引导的 `+ 连接新设备` UI（已安装直接复制连接码 / 全新电脑一键安装并吐出连接码），不再藏在高级选项里。
  - 本地 VMware Fusion Pro 低配 Windows 11 ARM64 测试机 `Win11-OnlyWhen` 已就绪并打好 `day0` 快照。

## 2. 本轮结果

- **唯一短链与高颜值零依赖安装器**：
  - 通过 `flarectl` 绑定 `onlywhen.atengmu.top -> 34.3.97.249`（仅 DNS），由 `ssh google` 上的 Caddy 提供静态 HTTPS 托管。
  - 新增 `scripts/install.ps1` 与 `scripts/install.sh`（零依赖 ANSI 勾选矩阵 + 动态 Spinner / 下载进度条 + 静默日志落盘 `~/.onlywhen/install.log` + 自动安装桌面端或 `uv` 回落 + 后台常驻 + 免 UAC 开机自启 + 自动生成并复制 `onlywhen://link?...` 连接码）。
- **桌面端引导重构**：
  - `desktop/src/views/settings_hosts.ts` 在 `+ 连接新设备` 第一层直接展示「已安装 OnlyWhen 复制连接码」与「全新电脑一键命令（Windows / macOS·Linux 切换 + 一键复制）」，高级选项仅保留设备备注名与访问密钥；同步精简 `skills/remote-core/SKILL.md`。

## 3. 活跃队列

| 项 | 状态 | 说明 |
| --- | --- | --- |
| 在 `Win11-OnlyWhen` 全新虚拟机实测 `install.ps1` | `open` | 直接在虚拟机 PowerShell 跑 `irm https://onlywhen.atengmu.top/install.ps1 | iex`，实测全链路连接 Mac。 |
| GitHub Actions 桌面端自动发版 | `open` | 补充 `.github/workflows/release.yml` 自动打包 Windows `.exe` / macOS `.dmg` 到 GitHub Releases，让安装器自动升级为桌面端直装。 |
| 纯净 macOS 虚拟机（`tart`） | `open` | 待 Windows 远端机验收后，用 `tart` 搭纯净 macOS 测双端全新体验。 |
| 仅支持网页登录授权的邮箱 | `deferred` | 本次收件箱走密码或授权码的加密 IMAP。OAuth2、POP 和 Exchange 需要各自的账户接入流程。 |

## 4. 环境事项

- 中继服务：`https://onlywhen-relay.atengmu.top`；一键安装短链：`https://onlywhen.atengmu.top/install.ps1` & `/install.sh`（均由 `ssh google` Caddy 托管，DNS 在 Cloudflare）。
- 本地 Windows 测试机：`~/Virtual Machines.localized/Win11-OnlyWhen.vmwarevm`（已打 `day0` 快照，账号 `atom` / `onlywhen`）。

## 5. 下一步

1. 在 `Win11-OnlyWhen` 虚拟机 PowerShell 里直接运行 `irm https://onlywhen.atengmu.top/install.ps1 | iex`，验收一键安装、开机自启与 Mac 端跨机连接体验。
