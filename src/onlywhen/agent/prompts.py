"""Centralized YAML + Jinja2 prompt loader and renderer for OnlyWhen.

All LLM prompt templates and prompt-level runtime parameters live in
``src/onlywhen/agent/prompts.yaml`` (Single Source of Truth).
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import yaml
from jinja2 import Environment, StrictUndefined

from onlywhen.config import PersonaConfig

PROMPTS_YAML_PATH = Path(__file__).resolve().with_name("prompts.yaml")

_JINJA_ENV = Environment(
    undefined=StrictUndefined,
    autoescape=False,
    trim_blocks=True,
    lstrip_blocks=True,
    keep_trailing_newline=False,
)


@dataclass(frozen=True)
class PetChatPromptConfig:
    budget_sec: int
    max_reply_chars: int
    memory_max_chars: int
    history_limit: int
    open_loops_limit: int
    resolved_limit: int
    system_prompt: str


@dataclass(frozen=True)
class PetCompanionPromptConfig:
    budget_sec: int
    max_reply_chars: int
    recent_window_limit: int
    system_prompt: str


@lru_cache(maxsize=1)
def load_prompts() -> dict[str, Any]:
    """Load and validate the bundled ``prompts.yaml`` once."""
    if not PROMPTS_YAML_PATH.is_file():
        raise FileNotFoundError(f"Bundled prompts.yaml not found: {PROMPTS_YAML_PATH}")
    raw = yaml.safe_load(PROMPTS_YAML_PATH.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError(f"prompts.yaml must be a YAML mapping: {PROMPTS_YAML_PATH}")
    return raw


def _section(name: str) -> dict[str, Any]:
    sec = load_prompts().get(name)
    if not isinstance(sec, dict):
        raise KeyError(f"Missing prompt section {name!r} in {PROMPTS_YAML_PATH}")
    return sec


def _template(section: str, key: str) -> str:
    val = _section(section).get(key)
    if not isinstance(val, str):
        raise KeyError(f"Missing string prompt template {section}.{key} in {PROMPTS_YAML_PATH}")
    return val


def render_template(section: str, key: str, **variables: Any) -> str:
    """Render a Jinja2 template from ``prompts.yaml`` with strict variable checking."""
    tmpl = _JINJA_ENV.from_string(_template(section, key))
    return tmpl.render(**variables).strip()


HTML_MAIL_RULES: str = _template("html_mail", "rules").strip()
JUDGE_RULES: str = _template("judge", "rules").strip()
JUDGE_FALLBACK_INSTRUCTION: str = _template("judge", "fallback_instruction").strip()
DREAM_PROMPT: str = _template("dream", "system_template").strip()

_pet_chat_sec = _section("pet_chat")
PET_CHAT = PetChatPromptConfig(
    budget_sec=int(_pet_chat_sec["budget_sec"]),
    max_reply_chars=int(_pet_chat_sec["max_reply_chars"]),
    memory_max_chars=int(_pet_chat_sec["memory_max_chars"]),
    history_limit=int(_pet_chat_sec["history_limit"]),
    open_loops_limit=int(_pet_chat_sec["open_loops_limit"]),
    resolved_limit=int(_pet_chat_sec["resolved_limit"]),
    system_prompt=_template("pet_chat", "system_template").strip(),
)

_pet_comp_sec = _section("pet_companion")
PET_COMPANION = PetCompanionPromptConfig(
    budget_sec=int(_pet_comp_sec["budget_sec"]),
    max_reply_chars=int(_pet_comp_sec["max_reply_chars"]),
    recent_window_limit=int(_pet_comp_sec["recent_window_limit"]),
    system_prompt=_template("pet_companion", "system_template").strip(),
)


def render_pet_context(
    *,
    runtime_info: str = "",
    memory_text: str = "",
    channels_text: str = "",
    open_loops_text: str = "",
    resolved_text: str = "",
    chat_history_text: str = "",
) -> str:
    return render_template(
        "pet_chat",
        "context_template",
        runtime_info=runtime_info,
        memory_text=memory_text,
        channels_text=channels_text,
        open_loops_text=open_loops_text,
        resolved_text=resolved_text,
        chat_history_text=chat_history_text,
    )


def render_companion_user_prompt(*, context: str, bubble_title: str, dialog: str) -> str:
    return render_template(
        "pet_companion",
        "user_template",
        context=context,
        bubble_title=bubble_title,
        dialog=dialog,
    )


def render_cli_wrapper(system_prompt: str, user_text: str) -> str:
    return render_template(
        "cli_wrapper",
        "template",
        system_prompt=system_prompt.strip(),
        user_text=user_text.strip(),
    )


def build_proactive_prompt(p: PersonaConfig) -> str:
    key = "en_system_template" if (p.lang or "zh").lower().startswith("en") else "zh_system_template"
    return render_template(
        "proactive",
        key,
        user_name=p.user_name,
        bot_name=p.bot_name,
        host_name=p.host_name,
        city=p.city,
    )


def build_digest_prompt(p: PersonaConfig) -> str:
    return render_template("digest", "system_template", user_name=p.user_name)


def build_nap_prompt(p: PersonaConfig) -> str:
    return render_template("nap", "system_template", user_name=p.user_name)


def build_email_converse_system(p: PersonaConfig) -> str:
    return render_template(
        "email_converse",
        "system_template",
        user_name=p.user_name,
        bot_name=p.bot_name,
        html_mail_rules=HTML_MAIL_RULES,
    )


def build_email_converse_user(*, subject: str, original: str, user_msg: str) -> str:
    return render_template(
        "email_converse",
        "user_template",
        subject=subject,
        original=original,
        user_msg=user_msg,
    )
