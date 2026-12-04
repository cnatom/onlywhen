# 架构设计（Architecture）

## 1. 分层与单向依赖

```text
cli.py
  └── runtime/ (Orchestrator, Dispatcher)
        ├── agent/      (Judge, DreamCycle, ConversationEngine, ModelRunner)
        ├── scheduling/ (TimerService, ReminderService, CalendarProvider)
        ├── mail/       (render, ActionTokenService, action_server, MailTransport, watch, reply, guard)
        ├── channels/   (Notifier: Telegram, Weixin)
        └── plugins/    (CollectorPlugin: github_trending, wangda, cert, wechat)
              └── core/ (Store, models, ProcessLock, StalePidLock)
                    └── config.py
```

所有模块均通过显式构造函数接收 `Config`、`Store` 及对应接缝适配器，不存在全局可变单例与循环导入。

## 2. 核心接缝（Seams）

| 接缝 | 协议 | 生产适配器 | 测试适配器 |
| --- | --- | --- | --- |
| 模型调用 | `ModelRunner` | `OpenAICompatibleRunner` / `HermesRunner` | `FakeRunner` |
| 邮件发送 | `MailTransport` | `SMTPTransport` | `MemoryMailTransport` |
| 日历读写 | `CalendarProvider` | `CalDAVCalendarProvider`（支持独立 venv 隔离） | `MemoryCalendarProvider` |
| 次级镜像 | `Notifier` | `TelegramNotifier` / `WeixinNotifier` | 自定义假实现 |
| 个人采集 | `CollectorPlugin` | `GitHubTrendingPlugin` / `WangdaPlugin` / `CertPlugin` / `WeChatPlugin` | 临时测试插件 |

## 3. `run_once()` 运行链路

1. 获取 `ProcessLock`，防止并发重叠执行。
2. `guard_tick()` 检查邮件哨兵心跳与 Action 服务端口健康度。
3. `collect_due_gates()` 刷新日历快照，按每条事件的 `lead_min` 入队 `upcoming` 提醒，并检查工作日午休、晚间小结、闭环检查槽位。
4. `timers.collect()` 将到期计时器原子性地写入 `events` 与 `timer_runs`（单次幂等）。
5. 遍历已启用的 `plugins`，执行各自的 `.collect()`。
6. `dispatcher.dispatch_all()` 拉取待发 `reports`：
   - 若命中插件的 `deterministic_kinds`，直接走确定性 HTML 渲染；
   - 否则进入 `judge.decide()`（3 轮只读工具循环 → JSON 信封归一化 → 白名单动作执行 → `must_speak` 强约束兜底）。
   - 解析 `<!--ACTIONS: [...] -->` 生成一次性哈希按钮 Token，清洗 HTML 并发送邮件，最后尽力镜像到次级通道。
7. `converse.drain_replies()` 处理用户回复邮件的多轮对话。
8. 若本轮空闲（0 投递、0 回信），调用 `dream.maybe_spawn()` 在独立进程中整理 `SECRETARY.md`。
