---
name: onlywhen-wechat-connect
description: 使用固定 3 步确定性 CLI 流程将本机微信账号接入 OnlyWhen 微信插件；增量监听由插件进程内自带，零残留、零外部守护进程。
---

# OnlyWhen 微信插件接入剧本（确定性 CLI）

唯一目标：把当前设备的微信只读数据源交给 OnlyWhen 微信插件内置监听器。**所有与该目标无关的产出都视为多余。**

## 绝对禁止（Hard Rules）

1. **严禁自建任何后台监听脚本、桥接程序、LaunchAgent、cron 或常驻进程**：微信增量解码与监听已内置在 OnlyWhen 微信插件进程内，注册即自动启动，卸载即自动停止。
2. **严禁在 `~/.onlywhen/plugins/wechat/` 之外创建项目目录、脚本或 README**：提取 key 期间若产生临时文件，导入后立即删除。
3. **严禁修改用户全局 PATH 或 `~/.local/bin` 软链，严禁修改其他 AI 工具的记忆文件**。
4. **严禁直接打开或查询 `onlywhen.sqlite3`，严禁猜端口或手拼 `curl`**：所有查询、导入、注册、验收必须调用 `owhen plugin wechat ...`。
5. **严禁使用窗口截图、OCR 或系统辅助功能读取聊天窗口**。

---

## 前置：确定性定位 `OWHEN`（不改全局环境）

先在当前 shell 解析 `OWHEN` 变量，**不要创建任何软链**：

```bash
OWHEN="$(command -v owhen || true)"
[ -z "$OWHEN" ] && [ -x "/Applications/OnlyWhen.app/Contents/MacOS/owhen-engine" ] && OWHEN="/Applications/OnlyWhen.app/Contents/MacOS/owhen-engine"
[ -z "$OWHEN" ] && OWHEN="$(pgrep -af 'owhen-engine' | awk '{print $2; exit}')"
[ -n "$OWHEN" ] || { echo "ERROR: 未找到运行中的 OnlyWhen CLI，请先启动 OnlyWhen.app"; exit 1; }
```

---

## 步骤 1：运行确定性环境诊断

```bash
"$OWHEN" plugin wechat doctor
```

> 若提示 `插件「wechat」尚未安装`，先执行 `"$OWHEN" plugin install wechat` 后重试。

诊断会返回：
- `account_dirs`：本机微信 4.x 账号目录列表（含 `db_dir` 与 `wxid`）
- `plugin_keys`：仅扫描 `~/.onlywhen/plugins/wechat/keys/`（**唯一 key 事实来源**）
- `next_step`：`ready_to_register` 或 `need_key_extraction`

---

## 步骤 2：仅当缺 key 时一次性提取并导入

- **若 `next_step == "ready_to_register"`**：直接跳过本步，进入步骤 3。
- **若 `next_step == "need_key_extraction"`**：
  1. 优先使用持续维护的开源工具 **`weflow-cli`**（`npm` 包 `weflow-cli`，支持微信 4.x / 4.2.x 的 `salt -> key` 扫描；**不要再尝试已停更的 `chatlog`**）**仅提取一次性解密 key JSON**。
     - 若需下载临时工具或提升权限（如 macOS 扫描内存需要 `sudo`），先简短说明；**严禁在无 TTY 的子进程里试跑 `sudo`**，直接把单条终端命令交给用户在独立终端执行并重定向输出到 `$TMPDIR`。
  2. 立即通过固定 CLI 校验并导入到插件目录（`--db-dir` 会当场试解密验证，禁止自己手写 Python 试解密脚本）：

```bash
"$OWHEN" plugin wechat import-key \
  --account <personal|work> \
  --from "<提取到的key.json路径>" \
  --db-dir "<步骤1返回的account_dirs[0].db_dir>"
```

  3. 确认返回 `"ok": true` 后，**立即删除临时提取文件/目录**，进入步骤 3。

---

## 步骤 3：注册账号并验收（完成后立刻结束）

1. **注册账号并自动拉起插件内置监听**（不指定 `--key-file` 时自动使用 `~/.onlywhen/plugins/wechat/keys/<id>.json`）：

```bash
"$OWHEN" plugin wechat register \
  --id <personal|work> \
  --label "<个人号|工作号>" \
  --db-dir "<步骤1返回的account_dirs[0].db_dir>"
```

2. **确定性验收**（零假消息、无需查数据库）：

```bash
"$OWHEN" plugin wechat verify --account <personal|work>
```

确认返回 `"ok": true`（且 `watcher_running: true`、`source_probe.ok: true`）后**立刻停止**，只用一句话告知用户：
「微信账号已接入并在 OnlyWhen 桌面端『通道 → 微信』中自动显示，无需手动刷新。」
