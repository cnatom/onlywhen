---
name: onlywhen-wechat-connect
description: 使用固定 4 步确定性 CLI 流程将本机微信账号接入 OnlyWhen 微信插件，无需猜测端口或手拼 HTTP 请求。
---

# OnlyWhen 微信插件接入剧本（CLI + Skill）

本 Skill 通过 OnlyWhen 微信插件自带的确定性 CLI（`owhen plugin wechat ...`）完成接入，**禁止猜测端口、手写 `curl` 或直接修改 SQLite**。

## 硬性约束

1. **严禁使用窗口截图、OCR 或系统辅助功能读取聊天窗口**，必须基于本地微信聊天记录解码做增量读取。
2. **所有操作 App 本身的动作必须调用 `owhen plugin wechat ...`**，确保桌面端实时感知并亮绿灯显示。
3. **不破坏已有账号**：多设备或多微信号请使用不同 `--id`（如 `work`、`personal`）。

---

## 步骤 1：运行确定性环境诊断

先执行诊断命令，获取操作系统、微信数据目录、本机已安装解码工具以及运行中的 OnlyWhen 状态：

```bash
owhen plugin wechat doctor
```

> 若提示 `插件「wechat」尚未安装`，先执行 `owhen plugin install wechat` 后重试。

---

## 步骤 2：按诊断结果选择解码方案

根据步骤 1 的 `decoders` 和 `wechat_dirs` 输出走固定分支：
- **分支 A（已检测到 `chatlog` / `weflow` 或已有解密后的 SQLite 数据库）**：直接复用现有解码数据库，进入步骤 3。
- **分支 B（尚未安装解码工具）**：向用户简要说明本机系统与可选开源本地解码工具（如 `chatlog` / `WeFlow`），经用户确认后完成安装与解密，进入步骤 3。

---

## 步骤 3：注册账号并建立增量同步

1. **在 OnlyWhen App 中注册该微信账号**（桌面端「通道 → 微信」会立即自动显示该账号）：

```bash
owhen plugin wechat register --id <work|personal> --label "<工作号|个人号>"
```

2. **建立后台增量监听**（仅推送新消息，记录本地时间戳游标避免重复灌入），每收到一条新消息调用确定性入队命令：

```bash
owhen plugin wechat ingest \
  --account <id> \
  --label "<名称>" \
  --chat "<联系人或群聊名>" \
  --sender "<发送人>" \
  --text "<UTF-8纯文本消息>" \
  [--self]   # 本人发出的消息加上 --self，用于实时模式自动跟进会话
```

---

## 步骤 4：确定性自检验收（零假消息污染）

执行验收命令确认账号已成功注册且桌面端在线：

```bash
owhen plugin wechat verify --account <id>
```

确认返回 `"ok": true` 后，告知用户：「已在 OnlyWhen 桌面端『通道 → 微信』中自动显示该账号，无需手动刷新。」
