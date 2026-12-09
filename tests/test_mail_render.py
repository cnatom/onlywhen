"""Tests for HTML sanitization, Markdown fallback, and chat plain-text conversion."""

from __future__ import annotations

from onlywhen.mail.render import email_html, html_to_text, plain_for_chat, sanitize_html, split_subject


def test_sanitize_strips_scripts_and_rewrites_wide_fixed_width() -> None:
    dirty = (
        '<div style="width:640px;padding:24px" onclick="alert(1)">'
        '<script>evil()</script><a href="javascript:void(0)">x</a><p>Hello</p></div>'
    )
    clean = sanitize_html(dirty)
    assert "<script" not in clean
    assert "onclick" not in clean
    assert "javascript:" not in clean
    assert "max-width:640px;width:100%" in clean
    assert "<p>Hello</p>" in clean


def test_markdown_fallback_and_plain_conversion() -> None:
    doc = email_html("## 标题\n\n- **重点**项\n- 普通项")
    assert "<!DOCTYPE html>" in doc
    assert "<strong>重点</strong>" in doc
    plain = html_to_text(doc)
    assert "标题" in plain
    assert "重点项" in plain

    chat = plain_for_chat("## 标题\n- **加粗** `code`")
    assert "标题" in chat
    assert "· 加粗 code" in chat


def test_split_subject() -> None:
    subj, body = split_subject("主题：今日提醒\n\n<p>正文</p>")
    assert subj == "今日提醒"
    assert body == "<p>正文</p>"
