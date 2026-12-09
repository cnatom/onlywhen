"""Typed configuration loader (TOML + environment variables).

No credentials or personal identifiers belong in source code.  All runtime
paths, persona details, mail/calendar accounts, LLM backend settings and plugin
toggles are loaded from a TOML file (default: ``$TOMCAT_CONFIG`` or
``<home>/config/config.toml``) with secret overrides via environment variables.
"""

from __future__ import annotations

import datetime as dt
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


def parse_tz(offset_hours: float = 8.0) -> dt.timezone:
    return dt.timezone(dt.timedelta(hours=offset_hours))


DEFAULT_ONLYWHEN_HOME = Path.home() / ".onlywhen"


def resolve_home(home: str | Path | None = None) -> Path:
    """Resolve the unified OnlyWhen home directory (T3 Code convention).

    Priority: explicit ``--home`` > ``ONLYWHEN_HOME`` > ``TOMCAT_HOME`` > ``~/.onlywhen``.
    """
    raw = home or os.environ.get("ONLYWHEN_HOME") or os.environ.get("TOMCAT_HOME")
    if raw:
        return Path(raw).expanduser().resolve()
    return (Path.home() / ".onlywhen").resolve()


@dataclass(frozen=True)
class PathsConfig:
    home: Path
    userdata_dir: Path
    plugins_dir: Path
    runtime_file: Path
    state_dir: Path
    db_path: Path
    memory_dir: Path
    log_dir: Path
    log_file: Path

    @classmethod
    def from_home(cls, home: Path, overrides: dict[str, Any] | None = None) -> PathsConfig:
        ov = overrides or {}
        userdata_dir = Path(ov.get("userdata_dir") or (home / "userdata")).expanduser()
        plugins_dir = Path(ov.get("plugins_dir") or (home / "plugins")).expanduser()
        runtime_file = Path(ov.get("runtime_file") or (home / "runtime.json")).expanduser()
        state_dir = Path(ov.get("state_dir") or (home / ".state")).expanduser()
        if ov.get("db_path"):
            db_path = Path(ov["db_path"]).expanduser()
        else:
            modern_db = userdata_dir / "onlywhen.sqlite3"
            legacy_db = state_dir / "onlywhen.sqlite3"
            db_path = legacy_db if (not modern_db.exists() and legacy_db.is_file()) else modern_db
        memory_dir = Path(ov.get("memory_dir") or (home / "memories")).expanduser()
        log_dir = Path(ov.get("log_dir") or (home / "logs")).expanduser()
        log_file = Path(ov.get("log_file") or (log_dir / "onlywhen.log")).expanduser()
        return cls(
            home=home,
            userdata_dir=userdata_dir,
            plugins_dir=plugins_dir,
            runtime_file=runtime_file,
            state_dir=state_dir,
            db_path=db_path,
            memory_dir=memory_dir,
            log_dir=log_dir,
            log_file=log_file,
        )


@dataclass(frozen=True)
class PersonaConfig:
    user_name: str = "用户"
    bot_name: str = "汤姆猫"
    city: str = ""
    host_name: str = "本机"
    tz_offset_hours: float = 8.0
    lang: str = "zh"  # "zh" | "en"

    @property
    def tz(self) -> dt.timezone:
        return parse_tz(self.tz_offset_hours)


@dataclass(frozen=True)
class ModelConfig:
    backend: str = "openai"  # legacy: "openai" | "hermes" (prefer [harness] section)
    model: str = "gpt-4o-mini"
    base_url: str = "https://api.openai.com/v1"
    api_key_env: str = "TOMCAT_API_KEY"
    budget_sec: int = 60
    converse_cmd: list[str] = field(default_factory=list)

    @property
    def api_key(self) -> str:
        return (
            os.environ.get(self.api_key_env, "")
            or os.environ.get("ONLYWHEN_API_KEY", "")
            or os.environ.get("TOMCAT_API_KEY", "")
            or os.environ.get("OPENAI_API_KEY", "")
        )


@dataclass(frozen=True)
class HarnessConfig:
    """Connector settings for external agent harnesses (Codex, OpenCode, Hermes, Claude Code, Direct API)."""

    provider: str = ""  # "" (legacy fallback) | "auto" | "codex" | "opencode" | "hermes" | "claude" | "direct-api"
    judge_provider: str = ""
    dream_provider: str = ""
    model: str = ""
    sandbox: str = "read-only"
    codex_bin: str = "codex"
    opencode_bin: str = "opencode"
    opencode_server_url: str = ""
    hermes_bin: str = "hermes"
    claude_bin: str = "claude"
    gemini_bin: str = "gemini"


@dataclass(frozen=True)
class OutputToggleConfig:
    """Independent configuration & switch for a single Output adapter."""

    enabled: bool | None = None  # None = auto-infer from credentials (backward-compatible)
    min_urgency: str = "normal"  # "all" | "normal" | "urgent"
    url: str = ""
    headers: dict[str, str] = field(default_factory=dict)
    max_items: int = 200


@dataclass(frozen=True)
class MailConfig:
    account: str = "work"
    email_to: str = ""
    bot_from: str = ""
    smtp_host: str = ""
    smtp_port: int = 465
    smtp_ssl: bool = True
    smtp_user: str = ""
    smtp_password_env: str = "TOMCAT_SMTP_PASSWORD"
    imap_host: str = ""
    imap_port: int = 993
    imap_user: str = ""
    imap_password_env: str = "TOMCAT_IMAP_PASSWORD"
    reply_imap_host: str = ""
    reply_imap_port: int = 993
    reply_imap_user: str = ""
    reply_imap_password_env: str = "TOMCAT_REPLY_IMAP_PASSWORD"
    actions_base_url: str = "http://127.0.0.1:18790"
    action_host: str = "127.0.0.1"
    action_port: int = 18790
    action_secret_env: str = "TOMCAT_ACTION_SECRET"
    attach_dir: str = ""
    save_body: bool = True
    dedupe_message_id: bool = True
    attach_min_free_gb: int = 5
    sent_followups_enabled: bool = False
    sent_folder: str = "Sent Messages"
    sent_sender: str = ""

    @property
    def smtp_password(self) -> str:
        return os.environ.get(self.smtp_password_env, "")

    @property
    def imap_password(self) -> str:
        return os.environ.get(self.imap_password_env, "")

    @property
    def reply_imap_password(self) -> str:
        return os.environ.get(self.reply_imap_password_env, "") or self.smtp_password

    @property
    def action_secret(self) -> str:
        return os.environ.get(self.action_secret_env, "")


@dataclass(frozen=True)
class CalendarConfig:
    enabled: bool = False
    name: str = "个人"
    caldav_url: str = "https://caldav.icloud.com/"
    username: str = ""
    password_env: str = "TOMCAT_CALDAV_PASSWORD"
    caldav_python: str = ""
    poll_sec: int = 1800
    reminder_lead_min: int = 15

    @property
    def password(self) -> str:
        return os.environ.get(self.password_env, "")


@dataclass(frozen=True)
class ScheduleConfig:
    nightly_time: str = "21:30"
    nap_time: str = "13:30"
    cert_time: str = "19:30"
    loop_slots: tuple[str, ...] = ("09:30", "16:30")


@dataclass(frozen=True)
class DreamConfig:
    enabled: bool = True
    min_hours: float = 6.0
    min_interactions: int = 12
    min_reports: int = 3
    idle_sec: int = 300
    max_memory_lines: int = 120
    max_memory_chars: int = 7000
    model_budget: int = 120


@dataclass(frozen=True)
class ChannelsConfig:
    telegram_bot_token_env: str = "TOMCAT_TELEGRAM_TOKEN"
    telegram_chat: int = 0
    telegram_thread: int = 0
    telegram_proxy: str = ""
    weixin_chat: str = ""
    weixin_sender_cmd: list[str] = field(default_factory=list)

    @property
    def telegram_token(self) -> str:
        return os.environ.get(self.telegram_bot_token_env, "")


@dataclass(frozen=True)
class UpdateConfig:
    check_enabled: bool = True
    check_interval_hours: float = 24.0
    auto_apply: bool = False
    remote: str = "origin"
    branch: str = "main"


@dataclass(frozen=True)
class Config:
    paths: PathsConfig
    persona: PersonaConfig = field(default_factory=PersonaConfig)
    model: ModelConfig = field(default_factory=ModelConfig)
    harness: HarnessConfig = field(default_factory=HarnessConfig)
    mail: MailConfig = field(default_factory=MailConfig)
    calendar: CalendarConfig = field(default_factory=CalendarConfig)
    schedule: ScheduleConfig = field(default_factory=ScheduleConfig)
    dream: DreamConfig = field(default_factory=DreamConfig)
    channels: ChannelsConfig = field(default_factory=ChannelsConfig)
    outputs: dict[str, OutputToggleConfig] = field(default_factory=dict)
    update: UpdateConfig = field(default_factory=UpdateConfig)
    plugins: dict[str, dict[str, Any]] = field(default_factory=dict)

    @property
    def tz(self) -> dt.timezone:
        return self.persona.tz

    @property
    def secretary_memory_path(self) -> Path:
        return self.paths.memory_dir / "SECRETARY.md"

    @classmethod
    def for_testing(cls, tmp_dir: Path, **overrides: Any) -> Config:
        paths = PathsConfig.from_home(tmp_dir)
        return cls(paths=paths, **overrides)


def _load_dotenv(path: Path) -> None:
    """Load simple KEY=VALUE lines into os.environ without overwriting existing vars."""
    if not path.is_file():
        return
    for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key = key.strip()
        val = val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = val


def _filter_fields(dc_cls: type, data: dict[str, Any]) -> dict[str, Any]:
    allowed = set(dc_cls.__dataclass_fields__.keys())
    return {k: v for k, v in data.items() if k in allowed}


def load_config(config_path: str | Path | None = None, *, home: str | Path | None = None) -> Config:
    """Load Config from a TOML file (optional) and environment variables."""
    resolved_home = resolve_home(home)

    _load_dotenv(resolved_home / ".env")

    env_cfg = os.environ.get("ONLYWHEN_CONFIG") or os.environ.get("TOMCAT_CONFIG")
    if config_path:
        cfg_file = Path(config_path).expanduser()
    elif env_cfg:
        cfg_file = Path(env_cfg).expanduser()
    else:
        modern_cfg = resolved_home / "config.toml"
        legacy_cfg = resolved_home / "config" / "config.toml"
        cfg_file = legacy_cfg if (not modern_cfg.is_file() and legacy_cfg.is_file()) else modern_cfg

    raw: dict[str, Any] = {}
    if cfg_file.is_file():
        with cfg_file.open("rb") as fh:
            raw = tomllib.load(fh)

    paths = PathsConfig.from_home(resolved_home, raw.get("paths"))
    persona = PersonaConfig(**_filter_fields(PersonaConfig, raw.get("persona", {})))
    model = ModelConfig(**_filter_fields(ModelConfig, raw.get("model", {})))
    harness = HarnessConfig(**_filter_fields(HarnessConfig, raw.get("harness", {})))
    mail = MailConfig(**_filter_fields(MailConfig, raw.get("mail", {})))
    calendar = CalendarConfig(**_filter_fields(CalendarConfig, raw.get("calendar", {})))

    sched_raw = dict(raw.get("schedule", {}))
    if "loop_slots" in sched_raw:
        sched_raw["loop_slots"] = tuple(sched_raw["loop_slots"])
    schedule = ScheduleConfig(**_filter_fields(ScheduleConfig, sched_raw))

    dream = DreamConfig(**_filter_fields(DreamConfig, raw.get("dream", {})))
    channels = ChannelsConfig(**_filter_fields(ChannelsConfig, raw.get("channels", {})))
    outputs: dict[str, OutputToggleConfig] = {}
    for out_name, out_val in raw.get("outputs", {}).items():
        if isinstance(out_val, dict):
            outputs[out_name] = OutputToggleConfig(**_filter_fields(OutputToggleConfig, out_val))
    update = UpdateConfig(**_filter_fields(UpdateConfig, raw.get("update", {})))
    plugins = {k: dict(v) for k, v in raw.get("plugins", {}).items() if isinstance(v, dict)}

    return Config(
        paths=paths,
        persona=persona,
        model=model,
        harness=harness,
        mail=mail,
        calendar=calendar,
        schedule=schedule,
        dream=dream,
        channels=channels,
        outputs=outputs,
        update=update,
        plugins=plugins,
    )
