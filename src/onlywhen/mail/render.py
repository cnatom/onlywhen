"""Email HTML sanitization, Markdown fallback rendering, and chat plain-text conversion."""

from __future__ import annotations

import html
import re

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
SUBJECT_LINE_RE = re.compile(r"^\s*(?:主题|标题|subject)\s*[:：]\s*(.+?)\s*$", re.I)

HTML_BLOCK_RE = re.compile(
    r"<(?:p|div|table|thead|tbody|tr|td|th|h[1-6]|ul|ol|li|section|article|header|footer|"
    r"blockquote|hr|pre|br|strong|span|a)\b",
    re.I,
)
FORBIDDEN_BLOCK_RE = re.compile(
    r"<\s*(script|iframe|object|embed|form|input|button|link|base|noscript|template)\b"
    r"(?:[^>]*)>.*?<\s*/\s*\1\s*>"
    r"|<\s*(script|iframe|object|embed|form|input|button|link|base|noscript|template)\b[^>]*/?>",
    re.I | re.S,
)
EVENT_ATTR_RE = re.compile(r'\s+on[a-z]+\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', re.I)
JS_HREF_RE = re.compile(
    r'\s+(?:href|src)\s*=\s*(?:"\s*javascript:[^"]*"|\'\s*javascript:[^\']*\')', re.I
)
CSS_IMPORT_RE = re.compile(r"@import[^;]+;", re.I)
TAG_RE = re.compile(r"<[^>]+>")

P_CSS = "margin:0 0 12px;font-size:15px;line-height:1.7;color:#1f2937;"
H_CSS = "margin:18px 0 8px;font-size:14px;font-weight:600;color:#111827;"


def strip_ansi(text: str) -> str:
    return ANSI_RE.sub("", text or "")


def split_subject(text: str) -> tuple[str, str]:
    first, _, rest = (text or "").partition("\n")
    match = SUBJECT_LINE_RE.match(first)
    if not match:
        return "", (text or "").strip()
    subject = match.group(1).strip().strip("《》“”\"'")
    return subject[:60], rest.strip()


def looks_like_html(text: str) -> bool:
    return bool(HTML_BLOCK_RE.search(text or ""))


def _inline_md(text: str) -> str:
    escaped = html.escape(text)
    escaped = re.sub(
        r"\[([^\]]+)\]\((https?://[^\s)]+)\)",
        lambda m: f'<a href="{html.escape(m.group(2), quote=True)}" style="color:#0a66c2;">{m.group(1)}</a>',
        escaped,
    )
    escaped = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", escaped)
    escaped = re.sub(r"`([^`\n]+)`", r'<code style="background:#f3f4f6;padding:1px 4px;border-radius:4px;">\1</code>', escaped)
    return escaped


def markdown_to_html(text: str) -> str:
    lines = (text or "").replace("\r\n", "\n").splitlines()
    blocks: list[str] = []
    list_items: list[str] = []

    def flush_list() -> None:
        if list_items:
            items_html = "".join(
                f'<li style="margin:0 0 6px;font-size:15px;line-height:1.7;color:#1f2937;">{it}</li>'
                for it in list_items
            )
            blocks.append(f'<ul style="margin:0 0 12px;padding-left:18px;">{items_html}</ul>')
            list_items.clear()

    for raw in lines:
        s = raw.strip()
        if not s:
            flush_list()
            continue
        if re.match(r"^#{1,6}\s+", s):
            flush_list()
            title = re.sub(r"^#{1,6}\s+", "", s)
            blocks.append(f'<h3 style="{H_CSS}">{_inline_md(title)}</h3>')
        elif re.match(r"^[-*+]\s+", s):
            list_items.append(_inline_md(re.sub(r"^[-*+]\s+", "", s)))
        elif re.match(r"^(-{3,}|\*{3,}|_{3,})$", s):
            flush_list()
            blocks.append('<hr style="border:0;border-top:1px solid #eceef2;margin:16px 0;">')
        else:
            flush_list()
            blocks.append(f'<p style="{P_CSS}">{_inline_md(s)}</p>')
    flush_list()
    if not blocks:
        return ""
    inner = "\n".join(blocks)
    return (
        '<div style="max-width:640px;width:100%;margin:0 auto;background:#ffffff;'
        'border:1px solid #e5e7eb;border-radius:14px;padding:24px;'
        "font-family:-apple-system,'PingFang SC','Microsoft YaHei',sans-serif;\">"
        f"{inner}</div>"
    )


def sanitize_html(fragment: str) -> str:
    """Strip executable/external content while preserving safe email card layout."""
    text = FORBIDDEN_BLOCK_RE.sub("", fragment or "")
    text = EVENT_ATTR_RE.sub("", text)
    text = JS_HREF_RE.sub("", text)
    text = CSS_IMPORT_RE.sub("", text)
    text = re.sub(r"(?is)<style[^>]*>\s*</style>", "", text)

    def _fix_style(match: re.Match[str]) -> str:
        quote, css = match.group(1), match.group(2)
        css = re.sub(
            r"(?<!max-)\bwidth\s*:\s*(\d{3,4})px",
            lambda m: f"max-width:{m.group(1)}px;width:100%" if int(m.group(1)) >= 400 else m.group(0),
            css,
        )
        return f"style={quote}{css}{quote}"

    text = re.sub(r'style=(["\'])(.*?)\1', _fix_style, text, flags=re.S)
    return text.strip()


def html_document(fragment: str) -> str:
    if re.search(r"<html[\s>]", fragment, re.I):
        if not re.search(r"<meta[^>]+charset", fragment, re.I):
            fragment = re.sub(r"(?i)<head([^>]*)>", r'<head\1><meta charset="utf-8">', fragment, count=1)
        return fragment
    return (
        '<!DOCTYPE html>\n<html lang="zh-CN"><head><meta charset="utf-8">\n'
        '<meta name="viewport" content="width=device-width,initial-scale=1">\n'
        '<meta name="color-scheme" content="light">\n'
        "<style>html,body{margin:0;padding:0;background:#f4f5f7;}"
        "*{box-sizing:border-box;}"
        "table{max-width:100%;}img{max-width:100%;height:auto;}"
        "body{word-wrap:break-word;overflow-wrap:break-word;-webkit-text-size-adjust:100%;}</style>"
        "</head>\n"
        '<body style="margin:0;padding:0;background:#f4f5f7;">\n'
        '<div style="padding:20px 12px;">\n'
        + fragment
        + "\n</div></body></html>"
    )


def html_to_text(markup: str) -> str:
    text = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", "", markup or "")
    text = re.sub(r">\s+<", "><", text)
    text = re.sub(r"[ \t]*\n[ \t]*", " ", text)
    text = re.sub(r"(?i)<br\s*/?>", "\n", text)
    text = re.sub(r"(?i)<hr[^>]*>", "\n—\n", text)
    text = re.sub(r"(?i)</(p|div|tr|li|h[1-6]|blockquote|table|section|article|header|footer)>", "\n", text)
    text = re.sub(r"(?i)<t[dh][^>]*>", " · ", text)
    text = re.sub(r"(?i)<(p|div|tr|li|h[1-6]|blockquote|table|section)\b[^>]*>", "\n", text)
    text = TAG_RE.sub("", text)
    text = html.unescape(text).replace("\xa0", " ")
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    lines = [re.sub(r"^(?:·\s*)+|(?:\s*·)+$", "", line).strip() for line in lines]
    out: list[str] = []
    for line in lines:
        if line or (out and out[-1]):
            out.append(line)
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def email_html(text: str) -> str:
    raw = strip_ansi(text).strip()
    fence = re.match(r"^```[a-zA-Z]*\s*\n(.*?)\n?```\s*$", raw, re.S)
    if fence:
        raw = fence.group(1).strip()
    if looks_like_html(raw):
        return html_document(sanitize_html(raw))
    body = markdown_to_html(raw) or f'<p style="{P_CSS}">（无内容）</p>'
    return html_document(sanitize_html(body))


def plain_for_chat(text: str, limit: int = 3500) -> str:
    raw = strip_ansi(text)
    if looks_like_html(raw):
        raw = html_to_text(raw)
    out: list[str] = []
    for line in raw.replace("\r\n", "\n").split("\n"):
        stripped = line.strip()
        if re.match(r"^\|?[\s:|-]*-[\s:|-]*\|?$", stripped) and "|" in stripped:
            continue
        if stripped.startswith("|"):
            cells = [c.strip() for c in stripped.strip("|").split("|") if c.strip()]
            if cells:
                out.append("· " + " / ".join(cells))
            continue
        line = re.sub(r"^\s*#{1,6}\s*", "", line)
        line = re.sub(r"^\s*>\s?", "", line)
        line = re.sub(r"^\s*[-*+]\s+", "· ", line)
        line = re.sub(r"\[([^\]\n]+)\]\((https?://[^\s)]+)\)", r"\1 \2", line)
        line = re.sub(r"\*\*(.+?)\*\*", r"\1", line)
        line = re.sub(r"(?<![*\w])\*(?=\S)([^*\n]+?)\*(?!\*)", r"\1", line)
        line = re.sub(r"`([^`\n]+)`", r"\1", line)
        line = re.sub(r"^\s*(-{3,}|\*{3,}|_{3,})\s*$", "", line)
        out.append(line)
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(out).strip())
    return result[:limit] if limit else result
