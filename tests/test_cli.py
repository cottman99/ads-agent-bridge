from pathlib import Path

import pytest
from test_discovery import make_ads_root

from ads_agent_bridge.cli import build_parser, run
from ads_agent_bridge.config import load_config


def test_instances_scan_saves_single_discovery_as_default(tmp_path: Path, monkeypatch) -> None:
    root = make_ads_root(tmp_path / "install", "ADS2026_Update2")
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "state"))
    args = build_parser().parse_args(["instances", "scan", "--ads-root", str(root)])

    payload, code = run(args)

    assert code == 0
    assert payload["saved"] is True
    assert payload["default_instance_id"] == payload["instances"][0]["instance_id"]
    assert load_config()["default_instance_id"] == payload["default_instance_id"]


def test_instances_scan_no_save_is_read_only(tmp_path: Path, monkeypatch) -> None:
    root = make_ads_root(tmp_path / "install", "ADS2025")
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "state"))
    args = build_parser().parse_args(["instances", "scan", "--no-save", "--ads-root", str(root)])

    payload, code = run(args)

    assert code == 0
    assert payload["saved"] is False
    assert load_config()["instances"] == []


def test_retained_cli_commands_parse_cleanly() -> None:
    parser = build_parser()

    skill = parser.parse_args(["skill", "install", "bridge", "--target", "codex"])
    all_skills = parser.parse_args(["skill", "status"])
    docs = parser.parse_args(["docs", "build", "--ads", "ads-2025-test", "--background"])
    docs_query = parser.parse_args(["docs", "query", "add_rectangle", "--domain", "python"])
    docs_get = parser.parse_args(
        ["docs", "get", "ads-doc:v1:test:python:abc", "--focus", "add_rectangle"]
    )
    addon = parser.parse_args(["addon", "status"])
    profiles = parser.parse_args(["profiles"])
    runtime_serve = parser.parse_args(["runtime", "serve"])

    assert skill.skill_command == "install"
    assert skill.selection == "bridge"
    assert all_skills.selection == "all"
    assert docs.docs_command == "build"
    assert docs_query.domain == ["python"]
    assert docs_get.docs_command == "get"
    assert docs_get.focus == "add_rectangle"
    assert addon.addon_command == "status"
    assert profiles.command == "profiles"
    assert runtime_serve.runtime_command == "serve"


@pytest.mark.parametrize(
    "legacy_argv",
    [
        ["bridge", "context-list"],
        ["examples", "list"],
        ["host-ui", "snapshot", "--slot", "test"],
        ["launch", "--workspace", "/tmp/w"],
        ["quickstart"],
    ],
)
def test_legacy_cli_commands_are_pruned(legacy_argv: list[str]) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(legacy_argv)


def test_setup_returns_nonzero_when_public_skill_install_needs_attention(
    monkeypatch,
) -> None:
    args = build_parser().parse_args(["setup", "--non-interactive"])
    monkeypatch.setattr(
        "ads_agent_bridge.cli.setup",
        lambda **_kwargs: {
            "status": "attention_required",
            "skills": {"status": "conflict"},
        },
    )

    payload, code = run(args)

    assert payload["status"] == "attention_required"
    assert code == 2


def test_profiles_command_reports_de_and_dds_status(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "state"))
    args = build_parser().parse_args(["profiles", "--config-dir", str(tmp_path / "cfg")])

    payload, code = run(args)

    assert code == 0
    assert payload["profiles"] == ("de", "dds")
    assert isinstance(payload["sessions"], list)
    assert payload["addon"]["addon"] == "AdsAgentBridge"
