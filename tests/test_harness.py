"""Tests for the Harness Connector layer (Codex, OpenCode, Hermes, Claude Code, Direct API)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest import mock

from onlywhen.config import Config, HarnessConfig, ModelConfig, load_config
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


def test_normalize_and_resolve_backward_compatibility(tmp_path: Path) -> None:
    assert normalize_harness_name("openai") == "direct-api"
    assert normalize_harness_name("claude-code") == "claude"
    assert normalize_harness_name("codex") == "codex"

    # Legacy config with only [model] backend = "openai" resolves to direct-api
    cfg_legacy = Config.for_testing(tmp_path, model=ModelConfig(backend="openai"))
    assert resolve_harness(cfg_legacy).name == "direct-api"

    # Legacy config with [model] backend = "hermes" resolves to hermes
    cfg_hermes = Config.for_testing(tmp_path, model=ModelConfig(backend="hermes"))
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
    cfg_dir = tmp_path / "config"
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "config.toml").write_text(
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
