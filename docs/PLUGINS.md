# 插件开发指南（Plugins）

Tom Cat 将所有个人化业务采集与确定性卡片渲染抽离为 `CollectorPlugin` 协议（见 `src/tomcat/plugins/base.py`）：

```python
class CollectorPlugin(Protocol):
    name: str
    deterministic_kinds: frozenset[str]

    def is_enabled(self, plugin_cfg: dict[str, Any]) -> bool: ...
    def collect(self, store: Store, now: dt.datetime, plugin_cfg: dict[str, Any]) -> int: ...
    def render(self, events: list[dict[str, Any]]) -> tuple[str, str] | None: ...
```

## 新增一个插件的步骤

1. 在 `src/tomcat/plugins/` 下新建模块并实现 `CollectorPlugin`：
   - **确定性卡片插件**（如 GitHub 热榜、刷课告警）：将事件 `kind` 放进 `deterministic_kinds`，在 `render()` 返回 `(subject, html_fragment)`，分发器会跳过模型直接发信。
   - **判断层过滤插件**（如微信巡检、考证提醒）：令 `deterministic_kinds = frozenset()` 且 `render()` 返回 `None`，事件会自动路由到 `Judge` 做决策与动作编排。
2. 在 `src/tomcat/plugins/__init__.py` 的 `BUILTIN_PLUGINS` 中注册，或在构造 `Orchestrator(cfg, plugins=[...])` 时传入。
3. 在 `config/config.toml` 中增加 `[plugins.<name>]` 并设置 `enabled = true`。
