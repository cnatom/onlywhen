"""IM channel output adapters (Telegram, Weixin, etc.) wrapping ``Notifier``."""

from __future__ import annotations

from onlywhen.channels.base import Notifier
from onlywhen.outputs.base import OutputMessage


class NotifierOutput:
    """Adapts any ``Notifier`` (Telegram, Weixin, etc.) into a switchable ``OutputAdapter``."""

    default_enabled = True  # Active only when configured AND switch is ON

    def __init__(
        self,
        notifier: Notifier,
        *,
        label: str | None = None,
        min_urgency: str = "normal",
    ) -> None:
        self.notifier = notifier
        self.name = notifier.name
        self.label = label or notifier.name.capitalize()
        self.min_urgency = min_urgency

    def is_configured(self) -> bool:
        return self.notifier.is_configured()

    def send(self, msg: OutputMessage) -> str:
        return self.notifier.send(msg.subject, msg.text_body)
