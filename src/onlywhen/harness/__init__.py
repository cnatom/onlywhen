"""Harness Connector package: bridges OnlyWhen to Codex, OpenCode, Hermes, Claude Code, and Direct API."""

from onlywhen.harness.base import HarnessAdapter, HarnessError, HarnessInfo
from onlywhen.harness.claude import ClaudeCodeHarness
from onlywhen.harness.codex import CodexHarness
from onlywhen.harness.direct import DirectAPIHarness
from onlywhen.harness.hermes import HermesHarness
from onlywhen.harness.opencode import OpenCodeHarness
from onlywhen.harness.registry import (
    BUILT_IN_HARNESSES,
    build_harness,
    detect_harnesses,
    normalize_harness_name,
    resolve_harness,
    summarize_harnesses,
)

__all__ = [
    "BUILT_IN_HARNESSES",
    "ClaudeCodeHarness",
    "CodexHarness",
    "DirectAPIHarness",
    "HarnessAdapter",
    "HarnessError",
    "HarnessInfo",
    "HermesHarness",
    "OpenCodeHarness",
    "build_harness",
    "detect_harnesses",
    "normalize_harness_name",
    "resolve_harness",
    "summarize_harnesses",
]
