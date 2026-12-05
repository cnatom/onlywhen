"""Output Switchboard package: independent-toggle human-facing output surfaces."""

from tomcat.outputs.base import OutputAdapter, OutputDelivery, OutputMessage, urgency_meets
from tomcat.outputs.channels_out import NotifierOutput
from tomcat.outputs.email_out import EmailOutput
from tomcat.outputs.html_feed import HtmlFeedOutput, render_feed_html
from tomcat.outputs.switchboard import OutputSwitchboard
from tomcat.outputs.webhook import WebhookOutput

__all__ = [
    "EmailOutput",
    "HtmlFeedOutput",
    "NotifierOutput",
    "OutputAdapter",
    "OutputDelivery",
    "OutputMessage",
    "OutputSwitchboard",
    "WebhookOutput",
    "render_feed_html",
    "urgency_meets",
]
