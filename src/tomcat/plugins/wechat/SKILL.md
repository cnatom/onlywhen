---
name: onlywhen-wechat-connect
description: 将本机或跨设备的微信账号通过聊天记录解码接入 OnlyWhen 多账号微信通道（支持多微信并行、跨设备汇聚到引擎端统一处理与共享长期记忆）。
---

# OnlyWhen 微信插件接入指南（AI-Native Skill）

本 Skill 用于指导 Coding Agent（Claude Code / Codex / OpenCode / Hermes / Antigravity 等）自动完成当前设备微信账号的聊天记录解码与实时增量接入。

## 硬性约束

1. **严禁使用窗口截图、OCR 或系统辅助功能（Accessibility）读取聊天窗口**。必须直接基于微信聊天记录本身做解码与增量读取。
2. **支持多微信与跨设备汇聚**：允许同一用户在多台设备登录不同微信号（例如 Mac 登录工作号 `work`，Windows 登录个人号 `personal`），各设备独立增量推送，由 OnlyWhen 引擎端统一处理、判断与沉淀共享长期记忆。
3. **不破坏现有账号**：接入新账号时，保留已登记的其他账号，使用独立的 `account` 标识区分。

---

## 步骤 1：自动探测本机 OnlyWhen 环境

先向本机 OnlyWhen 引擎查询当前接入地址与已接入账号列表：

```bash
curl -s http://127.0.0.1:18790/api/plugins/wechat/config
```

返回 JSON 包含：
- `ingest_url`：本机实时事件接入地址（默认 `http://127.0.0.1:18790/api/events/ingest`；如果当前设备已通过跨设备中继配对到远端引擎，直接推送到本机 `ingest_url` 即可，本机引擎会自动通过端到端加密中继转发至远端大脑）。
- `accounts`：当前已接入的微信账号列表（`id`、`label`、`device`、`status`）。

如果本机端口不同，请检查用户 OnlyWhen 配置目录下的 `config.toml` 中的 `action_port`。

---

## 步骤 2：勘察操作系统与聊天记录解码方案

1. **识别当前环境**：检查操作系统（macOS / Windows）、主机名、以及本地微信客户端的数据目录。
2. **检查已有解码/导出工具**：
   - 优先检查本机是否已安装开源微信聊天记录解码/导出工具（如 `WeFlow`、`chatlog` 等）或已存在解密后的 SQLite 聊天记录数据库。
   - 若尚未配置本地解码环境，请向用户说明本机微信版本与可选的开源本地解码工具方案，并在用户确认后完成本地聊天记录解码数据库的配置。
3. **解码与清洗要求**：
   - 将消息正文还原为 UTF-8 明文，避免乱码（Windows 下注意设置 `UTF-8` 编码避免 GBK 异常）。
   - 映射联系人备注/昵称与群聊名称，过滤无意义的系统通知噪音。
   - **准确标注 `is_self`**（`true` 表示用户本人发出的消息，`false` 表示他人发出）：OnlyWhen 依赖 `is_self: true` 自动锁定当前正在对话的活跃聊天窗口，实现零打扰的实时伴聊。

---

## 步骤 3：建立实时增量同步守护进程

为当前设备的微信账号配置后台增量同步（推荐文件变动触发 `WatchPaths` / `FileSystemWatcher`，或 3~5 秒轻量轮询），将每条新消息（包含自己发出和对方发来）以 `POST JSON` 发送到步骤 1 获取的 `ingest_url`：

```json
{
  "source": "wechat",
  "account": "work",
  "account_label": "工作号",
  "device": "mac",
  "chat": "联系人或群聊名称",
  "sender": "发送人昵称或备注",
  "text": "解码后的纯文本消息正文",
  "is_self": true
}
```

### 字段说明

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `source` | 是 | 固定为 `"wechat"` |
| `account` | 是 | 账号唯一标识（英文短名，如 `personal`、`work`、`biz`，避免与已有账号冲突） |
| `account_label` | 推荐 | 桌面端展示名称（如 `个人号`、`工作号`） |
| `device` | 推荐 | 来源设备标识（如 `mac`、`win` 或主机名） |
| `chat` | 是 | 所属会话名称（单聊为对方备注/昵称，群聊为群名） |
| `sender` | 是 | 发送人名称 |
| `text` | 是 | 解码后的纯文本内容 |
| `is_self` | 推荐 | 是否为当前登录微信号本人发出（`true` / `false`） |

### 持久化运行建议
- **macOS**：配置 `LaunchAgent` / `LaunchDaemon`（可结合 `WatchPaths` 监听数据库变动）。
- **Windows**：配置轻量后台常驻进程或高频计划任务（确保隐藏控制台窗口，不打扰用户）。
- 仅推送增量新消息（记录本地游标/时间戳），避免重启时把历史消息重复灌入。

---

## 步骤 4：自检验收

1. 发送一条真实增量消息或验证请求到 `ingest_url`：

```bash
curl -s -X POST http://127.0.0.1:18790/api/events/ingest \
  -H "Content-Type: application/json" \
  -d '{
    "source": "wechat",
    "account": "work",
    "account_label": "工作号",
    "device": "mac",
    "chat": "接入测试",
    "sender": "系统",
    "text": "微信多账号通道自检通过",
    "is_self": false
  }'
```

2. 确认返回 `{"ok": true, ...}`。
3. 再次请求 `GET http://127.0.0.1:18790/api/plugins/wechat/config`，确认新账号已出现在 `accounts` 列表中且 `status` 为 `online`。
4. 向用户汇报接入结果，提示其可在 OnlyWhen 桌面端 **「通道 → 微信」** 中看到新账号亮绿灯在线。
