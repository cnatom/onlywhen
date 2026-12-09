"""Built-in Email & LLM provider presets for the 3-input browser Setup Wizard."""

from __future__ import annotations

import platform
import shutil
import time
from pathlib import Path
from typing import Any

from onlywhen.config import Config, load_config
from onlywhen.core.store import Store
from onlywhen.onboarding import _write_env_file, render_config_toml

MAIL_PRESETS: dict[str, dict[str, Any]] = {
    "icloud": {
        "label": "iCloud Mail",
        "smtp_host": "smtp.mail.me.com",
        "smtp_port": 587,
        "smtp_ssl": False,
        "imap_host": "imap.mail.me.com",
        "imap_port": 993,
        "hint_zh": "前往 appleid.apple.com → 登录和安全 → App 专用密码，生成一个专用密码填入下方。",
        "hint_en": "Generate an App-Specific Password at appleid.apple.com → Sign-In and Security.",
    },
    "qq": {
        "label": "QQ 邮箱",
        "smtp_host": "smtp.qq.com",
        "smtp_port": 465,
        "smtp_ssl": True,
        "imap_host": "imap.qq.com",
        "imap_port": 993,
        "hint_zh": "打开 QQ 邮箱网页版 → 设置 → 账户 → 开启 POP3/IMAP 服务，生成 16 位授权码。",
        "hint_en": "Enable IMAP/SMTP in QQ Mail Settings → Account to get your 16-char auth code.",
    },
    "163": {
        "label": "网易 163 邮箱",
        "smtp_host": "smtp.163.com",
        "smtp_port": 465,
        "smtp_ssl": True,
        "imap_host": "imap.163.com",
        "imap_port": 993,
        "hint_zh": "打开 163 邮箱 → 设置 → POP3/SMTP/IMAP → 开启服务并获取授权密码。",
        "hint_en": "Enable IMAP/SMTP in 163 Mail Settings to generate an authorization password.",
    },
    "gmail": {
        "label": "Gmail",
        "smtp_host": "smtp.gmail.com",
        "smtp_port": 587,
        "smtp_ssl": False,
        "imap_host": "imap.gmail.com",
        "imap_port": 993,
        "hint_zh": "开启 Google 两步验证后，在「应用专用密码」中生成 16 位密码。",
        "hint_en": "Enable 2-Step Verification and create a 16-char App Password in Google Account Security.",
    },
    "outlook": {
        "label": "Outlook / Office 365",
        "smtp_host": "smtp.office365.com",
        "smtp_port": 587,
        "smtp_ssl": False,
        "imap_host": "outlook.office365.com",
        "imap_port": 993,
        "hint_zh": "在 Microsoft 账户安全设置中生成应用密码。",
        "hint_en": "Create an App Password in Microsoft Account Security settings.",
    },
    "custom": {
        "label": "Custom / 自定义 SMTP",
        "smtp_host": "",
        "smtp_port": 465,
        "smtp_ssl": True,
        "imap_host": "",
        "imap_port": 993,
        "hint_zh": "手动填写你的企业或自建邮箱 SMTP/IMAP 地址。",
        "hint_en": "Enter your custom or corporate SMTP/IMAP server details.",
    },
}

MODEL_PRESETS: dict[str, dict[str, Any]] = {
    "deepseek": {
        "label": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-chat",
        "needs_key": True,
    },
    "openai": {
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "needs_key": True,
    },
    "openrouter": {
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "deepseek/deepseek-chat",
        "needs_key": True,
    },
    "siliconflow": {
        "label": "硅基流动 (SiliconFlow)",
        "base_url": "https://api.siliconflow.cn/v1",
        "model": "deepseek-ai/DeepSeek-V3",
        "needs_key": True,
    },
    "ollama": {
        "label": "Ollama (Local / 本地免费)",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:7b",
        "needs_key": False,
    },
    "custom": {
        "label": "Custom OpenAI-Compatible",
        "base_url": "",
        "model": "",
        "needs_key": True,
    },
}


def apply_web_setup(home: Path, body: dict[str, Any]) -> Config:
    """Save 3-input browser wizard form into ``config/config.toml`` + ``.env``."""
    home = home.expanduser().resolve()
    cfg_path = home / "config" / "config.toml"
    env_path = home / ".env"

    if cfg_path.is_file():
        backup = cfg_path.with_name(f"config.toml.bak.{int(time.time())}")
        shutil.copy2(cfg_path, backup)

    mail_key = str(body.get("mail_preset") or "icloud")
    mp = MAIL_PRESETS.get(mail_key, MAIL_PRESETS["custom"])
    model_key = str(body.get("model_preset") or "deepseek")
    lp = MODEL_PRESETS.get(model_key, MODEL_PRESETS["custom"])

    email_addr = str(body.get("email") or "").strip()
    smtp_host = str(body.get("smtp_host") or mp["smtp_host"]).strip()
    smtp_port = int(body.get("smtp_port") or mp["smtp_port"] or 465)
    smtp_ssl = bool(body["smtp_ssl"]) if "smtp_ssl" in body else bool(mp["smtp_ssl"])
    imap_host = str(body.get("imap_host") or mp["imap_host"]).strip() if body.get("enable_imap") else ""
    imap_port = int(body.get("imap_port") or mp["imap_port"] or 993)

    base_url = str(body.get("base_url") or lp["base_url"]).strip()
    model_name = str(body.get("model_name") or lp["model"]).strip() or "gpt-4o-mini"

    answers: dict[str, Any] = {
        "user_name": str(body.get("user_name") or "User").strip(),
        "bot_name": str(body.get("bot_name") or "OnlyWhen").strip(),
        "city": str(body.get("city") or "").strip(),
        "host_name": platform.node() or "local",
        "harness_provider": str(body.get("harness_provider") or "auto").strip(),
        "base_url": base_url,
        "model_name": model_name,
        "email_to": email_addr,
        "bot_from": email_addr,
        "smtp_host": smtp_host,
        "smtp_port": smtp_port,
        "smtp_ssl": smtp_ssl,
        "smtp_user": email_addr,
        "imap_host": imap_host,
        "imap_port": imap_port,
        "imap_user": email_addr if imap_host else "",
        "cal_enabled": bool(body.get("enable_caldav", False)) and mail_key == "icloud",
        "cal_name": str(body.get("cal_name") or "个人"),
        "cal_user": email_addr,
        "update_check": True,
        "update_auto_apply": bool(body.get("auto_update", False)),
        "plugin_github": bool(body.get("enable_github_trending", False)),
    }

    api_key = str(body.get("api_key") or "").strip()
    if not api_key and model_key == "ollama":
        api_key = "ollama"
    mail_pass = str(body.get("mail_password") or "").strip()

    secrets_map: dict[str, str] = {}
    if api_key:
        secrets_map["TOMCAT_API_KEY"] = api_key
    if mail_pass:
        secrets_map["TOMCAT_SMTP_PASSWORD"] = mail_pass
        secrets_map["TOMCAT_IMAP_PASSWORD"] = mail_pass
        secrets_map["TOMCAT_REPLY_IMAP_PASSWORD"] = mail_pass
        if answers["cal_enabled"]:
            secrets_map["TOMCAT_CALDAV_PASSWORD"] = mail_pass

    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(render_config_toml(answers), encoding="utf-8")
    _write_env_file(env_path, secrets_map)

    cfg = load_config(cfg_path, home=home)
    cfg.paths.memory_dir.mkdir(parents=True, exist_ok=True)
    cfg.paths.log_dir.mkdir(parents=True, exist_ok=True)
    Store(cfg.paths.db_path)
    return cfg
