"""Engine catalog, CC Switch-style API presets, T3 Code-style CLI model picker, and 1-click CLI install."""

from __future__ import annotations

import shutil
import subprocess
import sys
import time
from typing import Any

from tomcat.config import ModelConfig
from tomcat.harness.direct import DirectAPIHarness

VISION_HINTS = (
    "vl",
    "vision",
    "gpt-4o",
    "gpt-4.1",
    "gpt-5",
    "o4-mini",
    "claude-3",
    "claude-4",
    "claude-sonnet",
    "claude-opus",
    "claude-haiku",
    "gemini",
    "pixtral",
    "llava",
    "glm-4v",
    "qwen3.5",
)


def infer_model_vision(model_name: str) -> bool:
    low = (model_name or "").strip().lower()
    if not low:
        return False
    return any(h in low for h in VISION_HINTS)


def describe_model_type(model_name: str, supports_vision: bool | None = None) -> tuple[bool, str, str]:
    vis = infer_model_vision(model_name) if supports_vision is None else bool(supports_vision)
    low = (model_name or "").lower()
    is_reason = any(k in low for k in ("reasoner", "o3", "o4", "opus", "r1", "thinking"))
    if vis and is_reason:
        return True, "多模态 · 深度推理", "支持文字与图片直接输入，擅长复杂分析与长链路判断"
    if vis:
        return True, "多模态（支持看图）", "支持文字与图片直接发送给模型，适合日常对话与识图"
    if is_reason:
        return False, "纯文本 · 深度推理", "仅支持文字输入，不支持看图；适合复杂逻辑推演"
    return False, "纯文本 · 极速", "仅支持文字输入，不支持直接发图；延迟低，适合高频文字伴聊"


CLI_ENGINE_META: dict[str, dict[str, Any]] = {
    "codex": {
        "kind": "cli",
        "tagline": "OpenAI 官方终端编码与判断引擎",
        "install_cmd": ["npm", "install", "-g", "@openai/codex"],
        "install_hint": "npm install -g @openai/codex",
        "models": [
            {"id": "gpt-5.4", "type": "多模态（支持看图）", "vision": True, "desc": "均衡旗舰，支持图片与复杂任务"},
            {"id": "gpt-5.3-codex", "type": "多模态 · 代码专精", "vision": True, "desc": "代码与工具执行优化"},
            {"id": "o3", "type": "多模态 · 深度推理", "vision": True, "desc": "高难度推理分析"},
        ],
    },
    "claude": {
        "kind": "cli",
        "tagline": "Anthropic Claude Code 引擎",
        "install_cmd": ["npm", "install", "-g", "@anthropic-ai/claude-code"],
        "install_hint": "npm install -g @anthropic-ai/claude-code",
        "models": [
            {"id": "claude-sonnet-4-6", "type": "多模态（支持看图）", "vision": True, "desc": "速度与质量兼备的默认主力"},
            {"id": "claude-opus-4-6", "type": "多模态 · 深度推理", "vision": True, "desc": "最强深度判断与复杂任务"},
            {"id": "claude-haiku-4-5", "type": "多模态 · 极速", "vision": True, "desc": "超低延迟，适合实时伴聊"},
        ],
    },
    "opencode": {
        "kind": "cli",
        "tagline": "开源多模型终端引擎（支持自定义路由）",
        "install_cmd": ["npm", "install", "-g", "opencode-ai"],
        "install_hint": "npm install -g opencode-ai",
        "models": [
            {"id": "deepseek-v4.1-flash", "type": "纯文本 · 极速", "vision": False, "desc": "极速低成本文字响应（不支持看图）"},
            {"id": "qwen3.5-plus", "type": "多模态（支持看图）", "vision": True, "desc": "中文理解强，支持图片输入"},
            {"id": "gpt-4o-mini", "type": "多模态 · 极速", "vision": True, "desc": "轻量多模态，支持看图"},
        ],
    },
    "hermes": {
        "kind": "cli",
        "tagline": "Hermes Agent 本地引擎",
        "install_cmd": [sys.executable, "-m", "pip", "install", "hermes-agent"],
        "install_hint": "pip install hermes-agent",
        "models": [
            {"id": "default", "type": "随 Hermes 配置", "vision": False, "desc": "复用本机 Hermes 默认模型配置"},
        ],
    },
    "direct-api": {
        "kind": "api",
        "tagline": "直连 OpenAI 兼容 HTTP 接口（快车道首选）",
        "install_cmd": [],
        "install_hint": "",
        "models": [
            {"id": "deepseek-v4.1-flash", "type": "纯文本 · 极速", "vision": False, "desc": "1 秒级极速文字响应（不支持看图）"},
            {"id": "qwen-vl-max", "type": "多模态（支持看图）", "vision": True, "desc": "阿里云百炼视觉旗舰，支持直接发图"},
            {"id": "gpt-4o-mini", "type": "多模态 · 极速", "vision": True, "desc": "轻量快速且支持图片理解"},
            {"id": "gemini-2.5-flash", "type": "多模态 · 极速", "vision": True, "desc": "高性价比多模态快模型"},
        ],
    },
}

API_ENGINE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "bailian",
        "label": "阿里云百炼 (DashScope)",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-vl-max",
        "supports_vision": True,
        "tagline": "通义千问系列，qwen-vl-max 原生支持看图",
        "models": ["qwen-vl-max", "qwen3.5-plus", "qwen-plus", "qwen-turbo"],
    },
    {
        "id": "deepseek",
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "supports_vision": False,
        "tagline": "高性价比纯文本模型（不支持直接发图）",
        "models": ["deepseek-chat", "deepseek-reasoner"],
    },
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o-mini",
        "supports_vision": True,
        "tagline": "GPT-4o / GPT-4.1 系列，原生支持图文多模态",
        "models": ["gpt-4o-mini", "gpt-4.1", "o4-mini"],
    },
    {
        "id": "gemini",
        "label": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-flash",
        "supports_vision": True,
        "tagline": "极速多模态，支持图片与长上下文",
        "models": ["gemini-2.5-flash", "gemini-2.5-pro"],
    },
    {
        "id": "ollama",
        "label": "Ollama 本地模型",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5vl:7b",
        "supports_vision": True,
        "tagline": "完全离线本地运行，可选 qwen2.5vl 支持看图",
        "models": ["qwen2.5vl:7b", "qwen2.5:7b", "llama3.2-vision"],
    },
    {
        "id": "custom",
        "label": "自定义 OpenAI 兼容接口",
        "base_url": "",
        "default_model": "",
        "supports_vision": False,
        "tagline": "任意中转站、vLLM、OneAPI 或私有部署模型",
        "models": [],
    },
]


def install_cli_engine(engine_name: str) -> tuple[int, dict[str, Any]]:
    meta = CLI_ENGINE_META.get(engine_name)
    if not meta or not meta.get("install_cmd"):
        return 400, {"ok": False, "error": f"引擎 {engine_name} 不需要命令行安装"}
    cmd = list(meta["install_cmd"])
    if cmd[0] == "npm" and not shutil.which("npm"):
        return 400, {"ok": False, "error": "本机未检测到 npm，请先安装 Node.js 后再一键安装"}
    try:
        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=180,
        )
    except Exception as exc:
        return 500, {"ok": False, "error": str(exc)}
    out = (proc.stdout or proc.stderr or "").strip()[-400:]
    if proc.returncode != 0:
        return 400, {"ok": False, "error": out or f"退出码 {proc.returncode}"}
    return 200, {"ok": True, "output": out, "message": f"{engine_name} 安装成功"}


def test_direct_engine(base_url: str, api_key: str, model: str) -> tuple[int, dict[str, Any]]:
    if not base_url or not model:
        return 400, {"ok": False, "error": "请先填写 Base URL 和模型名称"}
    cfg = ModelConfig(
        backend="openai",
        base_url=base_url,
        model=model,
        api_key_inline=api_key,
        api_key_env="",
    )
    t0 = time.monotonic()
    try:
        reply = DirectAPIHarness(cfg).run("Reply with OK.", "ping", budget=15)
        ms = int((time.monotonic() - t0) * 1000)
        return 200, {"ok": True, "latency_ms": ms, "reply": reply[:80]}
    except Exception as exc:
        ms = int((time.monotonic() - t0) * 1000)
        return 400, {"ok": False, "latency_ms": ms, "error": str(exc)[:240]}
