import json
import os
from pathlib import Path

import pytest

from ads_agent_bridge import bridge_client
from ads_agent_bridge.bridge_client import list_sessions, select_session


def test_session_listing_redacts_transport_token(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path))
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "session-test-de.json").write_text(
        json.dumps(
            {
                "slot": "test",
                "profile": "de",
                "host": "127.0.0.1",
                "port": 8875,
                "token": "do-not-print-me",
                "pid": os.getpid(),
            }
        ),
        encoding="utf-8",
    )

    public = list_sessions("de")[0]

    assert public["has_token"] is True
    assert "token" not in public
    assert select_session("TEST", "de")["token"] == "do-not-print-me"


def test_slot_selection_uses_server_normalization(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path))
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "session-windows_live_test-de.json").write_text(
        json.dumps(
            {
                "slot": "windows_live_test",
                "profile": "de",
                "host": "127.0.0.1",
                "port": 8875,
                "token": "secret",
                "pid": os.getpid(),
            }
        ),
        encoding="utf-8",
    )

    assert select_session("Windows-Live-Test", "de")["slot"] == "windows_live_test"


def test_stale_sessions_are_hidden(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path))
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "session-stale-de.json").write_text(
        json.dumps(
            {
                "slot": "stale",
                "profile": "de",
                "host": "127.0.0.1",
                "port": 8875,
                "token": "secret",
                "pid": 2_147_483_647,
            }
        ),
        encoding="utf-8",
    )

    assert list_sessions("de") == []


def test_empty_session_listing_is_read_only(tmp_path: Path, monkeypatch) -> None:
    state = tmp_path / "missing-state"
    monkeypatch.setenv("ADS_AGENT_HOME", str(state))

    assert list_sessions() == []
    assert not state.exists()


def test_request_forwards_pid_for_same_slot_pid_qualified_sessions(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path))
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    for pid, port, token in ((1001, 51001, "tok-1001"), (2002, 51002, "tok-2002")):
        (runtime / f"session-dup-de-{pid}.json").write_text(
            json.dumps(
                {
                    "slot": "dup",
                    "profile": "de",
                    "host": "127.0.0.1",
                    "port": port,
                    "token": token,
                    "pid": pid,
                }
            ),
            encoding="utf-8",
        )

    monkeypatch.setattr(bridge_client, "pid_running", lambda pid: pid in {1001, 2002})
    contacted: list[tuple[int, int, str]] = []

    def fake_request_session(session, command, args, timeout):
        del args, timeout
        contacted.append((session["pid"], session["port"], command))
        return {"ok": True, "result": {"pid": session["pid"], "port": session["port"]}}

    monkeypatch.setattr(bridge_client, "_request_session", fake_request_session)

    with pytest.raises(ValueError, match="Multiple bridge sessions found"):
        bridge_client.request("ping", {}, "dup", "de")

    r1 = bridge_client.request("ping", {}, "dup", "de", pid=1001)
    r2 = bridge_client.request("ping", {}, "dup", "de", pid=2002)

    assert r1["result"] == {"pid": 1001, "port": 51001}
    assert r2["result"] == {"pid": 2002, "port": 51002}
    assert contacted == [(1001, 51001, "ping"), (2002, 51002, "ping")]
