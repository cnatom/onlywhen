"""Output Switchboard package: independent-toggle human-facing output surfaces."""

from onlywhen.outputs.base import OutputAdapter, OutputDelivery, OutputMessage, urgency_meets
from onlywhen.outputs.channels_out import NotifierOutput
from onlywhen.outputs.email_out import EmailOutput
from onlywhen.outputs.html_feed import HtmlFeedOutput, render_feed_html
from onlywhen.outputs.pet_out import PetEventBroker, PetOutput, discover_codex_pets, get_pet_broker
from onlywhen.outputs.switchboard import OutputSwitchboard
from onlywhen.outputs.webhook import WebhookOutput

__all__ = [
    "EmailOutput",
    "HtmlFeedOutput",
    "NotifierOutput",
    "OutputAdapter",
    "OutputDelivery",
    "OutputMessage",
    "OutputSwitchboard",
    "PetEventBroker",
    "PetOutput",
    "WebhookOutput",
    "discover_codex_pets",
    "get_pet_broker",
    "render_feed_html",
    "urgency_meets",
]
