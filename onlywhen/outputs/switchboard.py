"""Output Switchboard: independent ON/OFF switches and fault-isolated delivery across all outputs."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import Any

from onlywhen.config import Config
from onlywhen.core.store import Store
from onlywhen.mail.transport import DeliveryUnknown
from onlywhen.outputs.base import OutputAdapter, OutputDelivery, OutputMessage, urgency_meets

SWITCH_META_KEY = "output_switches"

# Returns the outputs contributed by currently installed plugins (resolved on every call,
# so installing / uninstalling a plugin takes effect without restarting the server).
PluginOutputProvider = Callable[[], Sequence[OutputAdapter]]


class OutputSwitchboard:
    """Routes every approved ``OutputMessage`` to all independently enabled OutputAdapters."""

    def __init__(
        self,
        config: Config,
        store: Store,
        adapters: Sequence[OutputAdapter],
        *,
        plugin_outputs: PluginOutputProvider | None = None,
        logger: logging.Logger | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self._core: dict[str, OutputAdapter] = {a.name: a for a in adapters}
        self._plugin_outputs = plugin_outputs
        self.logger = logger

    @property
    def adapters(self) -> dict[str, OutputAdapter]:
        """Core outputs followed by outputs of installed plugins (core names win on collision)."""
        merged = dict(self._core)
        if self._plugin_outputs is not None:
            for adapter in self._plugin_outputs():
                merged.setdefault(adapter.name, adapter)
        return merged

    def _runtime_overrides(self) -> dict[str, bool]:
        raw = self.store.get(SWITCH_META_KEY)
        if isinstance(raw, dict):
            return {str(k): bool(v) for k, v in raw.items()}
        return {}

    def is_enabled(self, name: str) -> bool:
        """Resolve effective switch state: runtime UI/CLI override > config.toml > adapter default."""
        overrides = self._runtime_overrides()
        if name in overrides:
            return overrides[name]
        cfg_entry = self.config.outputs.get(name)
        if cfg_entry is not None and cfg_entry.enabled is not None:
            return bool(cfg_entry.enabled)
        adapter = self.adapters.get(name)
        if adapter is None:
            return False
        return bool(adapter.default_enabled)

    def set_enabled(self, name: str, enabled: bool) -> dict[str, Any]:
        """Persist an immediate ON/OFF toggle for a single output without restarting."""
        if name not in self.adapters:
            raise KeyError(f"Unknown output: {name}")
        overrides = self._runtime_overrides()
        overrides[name] = bool(enabled)
        self.store.put(SWITCH_META_KEY, overrides)
        return self.describe_one(name)

    def describe_one(self, name: str) -> dict[str, Any]:
        return self._describe(self.adapters[name])

    def _describe(self, adapter: OutputAdapter) -> dict[str, Any]:
        name = adapter.name
        cfg_entry = self.config.outputs.get(name)
        min_urg = cfg_entry.min_urgency if cfg_entry else adapter.min_urgency
        return {
            "name": adapter.name,
            "label": adapter.label,
            "enabled": self.is_enabled(name),
            "configured": adapter.is_configured(),
            "min_urgency": min_urg,
            "plugin": str(getattr(adapter, "plugin", "") or ""),
        }

    def list_outputs(self) -> list[dict[str, Any]]:
        return [self._describe(a) for a in self.adapters.values()]

    def send_test(self, name: str, *, now_ts: float) -> str:
        """Send a live test signal to one output, bypassing switches and urgency thresholds.

        Raises ``KeyError`` for an unknown output and ``RuntimeError`` when it is not configured.
        """
        adapter = self.adapters.get(name)
        if adapter is None:
            raise KeyError(f"unknown output: {name}")
        if not adapter.is_configured():
            raise RuntimeError(f"output {name!r} is not configured")
        text = "This is a live test signal from OnlyWhen."
        msg = OutputMessage(
            report_id=f"test-{int(now_ts)}",
            subject="OnlyWhen Test Signal",
            body_markdown=text,
            html_body="<p>This is a live test signal from <strong>OnlyWhen</strong>.</p>",
            text_body=text,
            urgency="urgent",
            timestamp=now_ts,
        )
        return adapter.send(msg)

    def dispatch(
        self,
        msg: OutputMessage,
        *,
        already_sent: set[str] | None = None,
    ) -> list[OutputDelivery]:
        """Deliver ``msg`` to every enabled & configured output independently."""
        sent_set = already_sent or set()
        results: list[OutputDelivery] = []
        for name, adapter in self.adapters.items():
            if name in sent_set:
                results.append(OutputDelivery(output_name=name, delivered=True, skipped_reason="already_sent"))
                continue
            if not self.is_enabled(name):
                results.append(OutputDelivery(output_name=name, delivered=False, skipped_reason="disabled"))
                continue
            if not adapter.is_configured():
                results.append(OutputDelivery(output_name=name, delivered=False, skipped_reason="not_configured"))
                continue
            cfg_entry = self.config.outputs.get(name)
            min_urg = cfg_entry.min_urgency if cfg_entry else adapter.min_urgency
            if not urgency_meets(msg.urgency, min_urg):
                results.append(OutputDelivery(output_name=name, delivered=False, skipped_reason="below_urgency"))
                continue
            try:
                receipt = adapter.send(msg)
                results.append(OutputDelivery(output_name=name, delivered=True, receipt=str(receipt)))
            except DeliveryUnknown as exc:
                if self.logger:
                    self.logger.error("output_delivery_unknown output=%s report=%s err=%s", name, msg.report_id, exc)
                results.append(OutputDelivery(output_name=name, delivered=False, error=str(exc), ambiguous=True))
            except Exception as exc:
                if self.logger:
                    self.logger.warning("output_send_failed output=%s report=%s err=%s", name, msg.report_id, exc)
                results.append(OutputDelivery(output_name=name, delivered=False, error=str(exc)))
        return results
