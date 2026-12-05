"""Harness Connector package: bridges OnlyWhen to Codex, OpenCode, Hermes, Claude Code, and Direct API."""

from tomcat.harness.base import HarnessAdapter, HarnessError, HarnessInfo
from tomcat.harness.claude import ClaudeCodeHarness
from tomcat.harness.codex import CodexHarness
from tomcat.harness.direct import DirectAPIHarness
from tomcat.harness.hermes import HermesHarness
from tomcat.harness.opencode import OpenCodeHarness
from tomcat.harness.registry import (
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
