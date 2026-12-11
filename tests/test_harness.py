"""Tests for the Harness Connector layer (Codex, OpenCode, Hermes, Claude Code, Direct API)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from unittest import mock

from onlywhen.config import Config, HarnessConfig, load_config
from onlywhen.harness import installer
from onlywhen.harness.claude import ClaudeCodeHarness, _extract_claude_text
from onlywhen.harness.codex import CodexHarness, _extract_codex_text
from onlywhen.harness.hermes import HermesHarness, _extract_hermes_text
from onlywhen.harness.opencode import OpenCodeHarness, _extract_opencode_text
from onlywhen.harness.registry import (
    BUILT_IN_HARNESSES,
    build_harness,
    detect_harnesses,
    normalize_harness_name,
    resolve_harness,
    summarize_harnesses,
)


def test_jsonl_extractors_parse_native_harness_streams() -> None:
    codex_out = "\n".join(
        [
            json.dumps({"type": "thread.started", "thread_id": "t1"}),
            json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "[SILENT]"}}),
        ]
    )
    assert _extract_codex_text(codex_out) == "[SILENT]"

    opencode_out = "\n".join(
        [
            json.dumps({"type": "step_start"}),
            json.dumps({"type": "text", "part": {"type": "text", "text": "SUBJECT: Alert\n\n"}}),
            json.dumps({"type": "text", "part": {"type": "text", "text": "Important change."}}),
        ]
    )
    assert _extract_opencode_text(opencode_out) == "SUBJECT: Alert\n\nImportant change."

    hermes_out = "\n".join(
        [
            json.dumps({"type": "system", "subtype": "init", "model": "hermes-4"}),
            json.dumps({"type": "text", "text": "Hello "}),
            json.dumps({"type": "result", "final_response": "Hello world"}),
        ]
    )
    assert _extract_hermes_text(hermes_out) == "Hello world"

    claude_out = "\n".join(
        [
            json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": "Draft"}]}}),
            json.dumps({"type": "result", "result": "Final verdict"}),
        ]
    )
    assert _extract_claude_text(claude_out) == "Final verdict"


def test_normalize_and_resolve_harness(tmp_path: Path) -> None:
    assert normalize_harness_name("openai") == "direct-api"
    assert normalize_harness_name("claude-code") == "claude"
    assert normalize_harness_name("codex") == "codex"

    # Default config without explicit [harness] provider resolves to direct-api
    cfg_default = Config.for_testing(tmp_path)
    assert resolve_harness(cfg_default).name == "direct-api"

    # Explicit [harness] provider = "hermes" resolves to hermes
    cfg_hermes = Config.for_testing(tmp_path, harness=HarnessConfig(provider="hermes"))
    assert resolve_harness(cfg_hermes).name == "hermes"

    # Role-specific overrides: judge uses codex, dream uses claude
    cfg_split = Config.for_testing(
        tmp_path,
        harness=HarnessConfig(provider="codex", dream_provider="claude"),
    )
    assert resolve_harness(cfg_split, role="judge").name == "codex"
    assert resolve_harness(cfg_split, role="dream").name == "claude"

    # Runtime override takes precedence
    assert resolve_harness(cfg_split, role="judge", override_provider="opencode").name == "opencode"


def test_detect_and_summarize_all_harnesses(tmp_path: Path) -> None:
    cfg = Config.for_testing(tmp_path)
    infos = detect_harnesses(cfg)
    assert [i.name for i in infos] == list(BUILT_IN_HARNESSES)
    summary = summarize_harnesses(cfg)
    assert summary["active"] == "direct-api"
    assert len(summary["harnesses"]) == len(BUILT_IN_HARNESSES)


def test_codex_harness_invokes_readonly_json_subprocess() -> None:
    fake_proc = mock.Mock(
        returncode=0,
        stdout=json.dumps({"type": "item.completed", "item": {"type": "agent_message", "text": "[SILENT]"}}) + "\n",
        stderr="",
    )
    with mock.patch("shutil.which", return_value="/usr/local/bin/codex"), mock.patch(
        "subprocess.run", return_value=fake_proc
    ) as run_mock:
        h = CodexHarness(model="gpt-5-codex")
        out = h.run("System rules", "Event payload", budget=30)
        assert out == "[SILENT]"
        called_cmd = run_mock.call_args[0][0]
        assert called_cmd[:5] == ["/usr/local/bin/codex", "exec", "--json", "--sandbox", "read-only"]
        assert "-m" in called_cmd and "gpt-5-codex" in called_cmd
        assert run_mock.call_args.kwargs["input"].startswith("<system_instructions>")


def test_opencode_and_claude_and_hermes_harnesses_invoke_headless() -> None:
    fake_oc = mock.Mock(
        returncode=0,
        stdout=json.dumps({"type": "text", "part": {"type": "text", "text": "OK-OC"}}) + "\n",
        stderr="",
    )
    with mock.patch("shutil.which", return_value="/usr/local/bin/opencode"), mock.patch(
        "subprocess.run", return_value=fake_oc
    ) as run_mock:
        oc = OpenCodeHarness(server_url="http://127.0.0.1:4096")
        assert oc.run("sys", "usr") == "OK-OC"
        assert "--attach" in run_mock.call_args[0][0]

    fake_cl = mock.Mock(
        returncode=0,
        stdout=json.dumps({"type": "result", "result": "OK-CL"}) + "\n",
        stderr="",
    )
    with mock.patch("shutil.which", return_value="/usr/local/bin/claude"), mock.patch(
        "subprocess.run", return_value=fake_cl
    ):
        assert ClaudeCodeHarness().run("sys", "usr") == "OK-CL"

    fake_hm = mock.Mock(
        returncode=0,
        stdout=json.dumps({"type": "result", "final_response": "OK-HM"}) + "\n",
        stderr="",
    )
    with mock.patch("shutil.which", return_value="/usr/local/bin/hermes"), mock.patch(
        "subprocess.run", return_value=fake_hm
    ):
        assert HermesHarness().run("sys", "usr") == "OK-HM"


def test_config_loads_harness_and_outputs_sections(tmp_path: Path) -> None:
    (tmp_path / "config.toml").write_text(
        """
[harness]
provider = "codex"
dream_provider = "claude"
sandbox = "read-only"

[outputs.html]
enabled = true
min_urgency = "all"

[outputs.email]
enabled = false

[outputs.webhook]
enabled = true
url = "https://example.com/hook"
min_urgency = "urgent"
""",
        encoding="utf-8",
    )
    cfg = load_config(home=tmp_path)
    assert cfg.harness.provider == "codex"
    assert cfg.harness.dream_provider == "claude"
    assert cfg.outputs["html"].enabled is True
    assert cfg.outputs["email"].enabled is False
    assert cfg.outputs["webhook"].url == "https://example.com/hook"
    assert cfg.outputs["webhook"].min_urgency == "urgent"
    assert build_harness("codex", cfg).name == "codex"


def test_opencode_repair_reports_failure_until_cli_can_start(monkeypatch) -> None:
    monkeypatch.delenv("ONLYWHEN_SANDBOX_MODE", raising=False)
    monkeypatch.setattr(installer, "_UPGRADE_JOBS", {})
    monkeypatch.setattr(installer, "_install_via_managed_npm", lambda *args, **kwargs: (0, "up to date"))
    binary = r"C:\nodejs\opencode.cmd"
    probes = iter([(binary, ""), (binary, ""), (binary, ""), (binary, "1.2.3")])
    monkeypatch.setattr(installer, "find_best_cli_binary", lambda _name: next(probes))

    for expected_status in ("error", "done"):
        code, started = installer.upgrade_cli_engine("opencode")
        assert code == 200 and started["status"] == "running"
        deadline = time.monotonic() + 2
        result = installer.get_engine_upgrade_status("opencode")
        while result["status"] == "running" and time.monotonic() < deadline:
            time.sleep(0.01)
            result = installer.get_engine_upgrade_status("opencode")
        assert result["status"] == expected_status
        if expected_status == "error":
            assert result["version"] == ""
            assert "仍无法在此设备上启动" in result["message"]
        else:
            assert result["version"] == "1.2.3"
            assert result["binary_path"] == binary


def test_opencode_detect_unauthenticated_is_still_ready(monkeypatch, tmp_path) -> None:
    from onlywhen.doctor import _probe_model
    from onlywhen.harness.auth import discover_engine_account
    from onlywhen.harness.base import HarnessInfo
    from onlywhen.harness.status_manager import HarnessStatusManager

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    monkeypatch.setattr("pathlib.Path.home", lambda: fake_home)
    for var in ("XDG_DATA_HOME", "LOCALAPPDATA", "APPDATA", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setattr("onlywhen.harness.versions.resolve_cli_binary", lambda _b, _n: ("/usr/local/bin/opencode", "1.19.6"))

    # Empty auth.json and provider-less opencode.json must NOT count as authenticated
    (fake_home / ".local" / "share" / "opencode").mkdir(parents=True)
    (fake_home / ".local" / "share" / "opencode" / "auth.json").write_text("{}", encoding="utf-8")
    (fake_home / ".config" / "opencode").mkdir(parents=True)
    (fake_home / ".config" / "opencode" / "opencode.json").write_text('{"theme": "dark"}', encoding="utf-8")

    info = OpenCodeHarness().detect()
    assert info.installed is True
    assert info.authenticated is False
    assert info.works_without_auth is True
    assert info.ready is True
    assert discover_engine_account("opencode") == {"account_label": "", "account_plan": ""}

    # Auto harness resolution still picks OpenCode when it is ready via free models
    cfg = Config.for_testing(tmp_path, harness=HarnessConfig(provider="auto"))
    monkeypatch.setattr("onlywhen.harness.registry.detect_harnesses", lambda _c: [info])
    assert resolve_harness(cfg, role="judge").name == "opencode"

    # doctor _probe_model runs (does not skip) when OpenCode is ready without user auth
    oc = OpenCodeHarness()
    monkeypatch.setattr(oc, "run", lambda _sys, _usr, budget=30: "OK")
    probe = _probe_model(cfg, oc)
    assert probe["ok"] is True
    assert probe.get("skipped") is not True

    # status_manager reports state="ready" with authenticated=False and works_without_auth=True
    entry = HarnessStatusManager._assemble_entry(
        name="opencode",
        meta={"label": "OpenCode", "tagline": "", "package": "opencode-ai"},
        base_info=info.to_dict(),
        installed=True,
        is_auth=info.authenticated,
        cur_ver_raw=info.version,
        disc={"models": [], "default_model": "", "default_reasoning": "", "health_error": ""},
        upd_info={"current_version": "1.19.6", "latest_version": "", "update_available": False},
        acct_info={"account_label": "", "account_plan": ""},
        model_map={},
        reason_map={},
        sidebar_map={},
        upg_job={"status": "idle", "message": ""},
        auth_sess={"status": "idle"},
        infer_model_vision=lambda _m: False,
    )
    assert entry["state"] == "ready"
    assert entry["authenticated"] is False
    assert entry["works_without_auth"] is True

    # Unauthenticated non-free harness (e.g. codex) still requires auth
    codex_unauth = HarnessInfo(name="codex", label="Codex", installed=True, authenticated=False)
    assert codex_unauth.ready is False


def test_opencode_detect_recognizes_local_credentials(monkeypatch, tmp_path) -> None:
    from onlywhen.harness.auth import discover_engine_account

    fake_home = tmp_path / "home"
    fake_home.mkdir()
    local_appdata = tmp_path / "LocalAppData"
    monkeypatch.setattr("pathlib.Path.home", lambda: fake_home)
    for var in ("XDG_DATA_HOME", "APPDATA", "OPENAI_API_KEY", "ANTHROPIC_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("LOCALAPPDATA", str(local_appdata))
    monkeypatch.setattr("onlywhen.harness.versions.resolve_cli_binary", lambda _b, _n: (r"C:\nodejs\opencode.cmd", "1.19.6"))

    # Windows LOCALAPPDATA\opencode\auth.json
    (local_appdata / "opencode").mkdir(parents=True)
    (local_appdata / "opencode" / "auth.json").write_text('{"openai": {"type": "api", "key": "sk-test"}}', encoding="utf-8")
    info = OpenCodeHarness().detect()
    assert info.authenticated is True
    assert discover_engine_account("opencode") == {"account_label": "openai", "account_plan": "已登录"}

    # Remove auth.json -> env var key counts as authenticated
    (local_appdata / "opencode" / "auth.json").unlink()
    monkeypatch.setenv("OPENAI_API_KEY", "sk-env")
    assert OpenCodeHarness().detect().authenticated is True
    assert discover_engine_account("opencode") == {"account_label": "环境变量 API Key", "account_plan": ""}

    # Remove env var, write opencode.json with provider
    monkeypatch.delenv("OPENAI_API_KEY")
    (fake_home / ".config" / "opencode").mkdir(parents=True)
    (fake_home / ".config" / "opencode" / "opencode.json").write_text(
        '{"provider": {"anthropic": {"options": {"apiKey": "sk-ant"}}}}',
        encoding="utf-8",
    )
    assert OpenCodeHarness().detect().authenticated is True
    assert discover_engine_account("opencode") == {"account_label": "anthropic", "account_plan": "已配置"}
