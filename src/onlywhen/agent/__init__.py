"""Agent layer: ModelRunner, Judge, DreamCycle, and ConversationEngine."""

from onlywhen.agent.converse import ConversationEngine
from onlywhen.agent.dream import DreamCycle
from onlywhen.agent.judge import Judge, derive_subject, event_digest_for_prompt, must_speak
from onlywhen.agent.runner import (
    FakeRunner,
    HermesRunner,
    ModelError,
    ModelRunner,
    OpenAICompatibleRunner,
    build_runner,
)

__all__ = [
    "ConversationEngine",
    "DreamCycle",
    "FakeRunner",
    "HermesRunner",
    "Judge",
    "ModelError",
    "ModelRunner",
    "OpenAICompatibleRunner",
    "build_runner",
    "derive_subject",
    "event_digest_for_prompt",
    "must_speak",
]
