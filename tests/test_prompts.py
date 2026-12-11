"""Tests for centralized YAML + Jinja2 prompt loading and rendering."""

from __future__ import annotations

import pytest
from jinja2 import UndefinedError

from onlywhen.agent.prompts import (
    DREAM_PROMPT,
    HTML_MAIL_RULES,
    JUDGE_FALLBACK_INSTRUCTION,
    JUDGE_RULES,
    PET_CHAT,
    PET_COMPANION,
    PROMPTS_YAML_PATH,
    build_digest_prompt,
    build_email_converse_system,
    build_email_converse_user,
    build_nap_prompt,
    build_proactive_prompt,
    load_prompts,
    render_cli_wrapper,
    render_companion_user_prompt,
    render_pet_context,
    render_template,
)
from onlywhen.config import PersonaConfig
from onlywhen.harness.base import combine_prompt


def test_prompts_yaml_loads_all_sections() -> None:
    assert PROMPTS_YAML_PATH.is_file()
    data = load_prompts()
    expected = {
        "pet_chat",
        "pet_companion",
        "cli_wrapper",
        "proactive",
        "judge",
        "dream",
        "digest",
        "nap",
        "email_converse",
        "html_mail",
    }
    assert expected.issubset(data.keys())


def test_pet_chat_and_companion_configs() -> None:
    assert PET_CHAT.budget_sec == 60
    assert PET_CHAT.max_reply_chars == 500
    assert PET_CHAT.memory_max_chars == 2200
    assert PET_CHAT.history_limit == 12
    assert "[MEMO:" in PET_CHAT.system_prompt
    assert "[CLOSE_LOOP:" in PET_CHAT.system_prompt

    assert PET_COMPANION.budget_sec == 20
    assert PET_COMPANION.max_reply_chars == 120
    assert PET_COMPANION.recent_window_limit == 6
    assert "伴聊桌宠" in PET_COMPANION.system_prompt


def test_render_pet_context_minimal_and_full() -> None:
    minimal = render_pet_context()
    assert "【长期记忆】\n（暂无）" in minimal
    assert "【当前待处理事项】\n（无）" in minimal
    assert "【本轮真实运行环境" not in minimal
    assert "【最近宠物对话" not in minimal
    assert "\n\n\n" not in minimal

    full = render_pet_context(
        runtime_info="引擎：Codex CLI，模型：gpt-5",
        memory_text="- 喜欢简洁",
        channels_text="- 邮箱收件箱：未配置",
        open_loops_text="- [loop:1] 回复张三",
        resolved_text="- 已完成/取消待办：约饭",
        chat_history_text="用户：你好",
    )
    assert "【本轮真实运行环境" in full
    assert "引擎：Codex CLI，模型：gpt-5" in full
    assert "【长期记忆】\n- 喜欢简洁" in full
    assert "【OnlyWhen 当前真实通道配置" in full
    assert "【当前待处理事项（仅这些仍未完成）】\n- [loop:1] 回复张三" in full
    assert "【用户已取消 / 已完成 / 已忽略的事项" in full
    assert "【最近宠物对话" in full
    assert "\n\n\n" not in full


def test_companion_user_and_cli_wrapper() -> None:
    usr = render_companion_user_prompt(context="CTX", bubble_title="研发群", dialog="张三：上线了吗")
    assert usr == "CTX\n\n【当前聊天窗口（研发群）最近对话】\n张三：上线了吗"

    wrapped = render_cli_wrapper("SYS", "USR")
    assert wrapped == combine_prompt("SYS", "USR")
    assert "<system_instructions>\nSYS\n</system_instructions>" in wrapped
    assert "<input>\nUSR\n</input>" in wrapped
    assert "Do not run shell commands or modify files." in wrapped


def test_persona_and_static_prompts() -> None:
    zh_p = PersonaConfig(user_name="小明", bot_name="汤姆猫", city="上海", host_name="MacBook", lang="zh")
    en_p = PersonaConfig(user_name="Alex", bot_name="OnlyWhen", city="NYC", host_name="Mac", lang="en")

    assert "用户在上海，" in build_proactive_prompt(zh_p)
    assert "The user is based in NYC." in build_proactive_prompt(en_p)
    assert "小明" in build_digest_prompt(zh_p)
    assert "小明" in build_nap_prompt(zh_p)
    assert HTML_MAIL_RULES in build_email_converse_system(zh_p)
    assert "主题：周报" in build_email_converse_user(subject="周报", original="旧内容", user_msg="收到")
    assert "判断层协议" in JUDGE_RULES
    assert "主题：" in JUDGE_FALLBACK_INSTRUCTION
    assert "秘书记忆" in DREAM_PROMPT


def test_strict_undefined_raises_on_missing_variable() -> None:
    with pytest.raises(UndefinedError):
        render_template("digest", "system_template")
