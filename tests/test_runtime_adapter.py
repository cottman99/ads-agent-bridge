"""Protocol v2 tests for ``ads_agent_bridge.runtime_adapter`` and all 13 canonical operations."""

from __future__ import annotations

import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from eda_bridge_runtime.protocol import (
    ALL_BRIDGE_OPS,
    FAST_OPS_LIST,
    HANDSHAKE_PROTOCOL,
    REQUEST_PROTOCOL,
    RESPONSE_PROTOCOL,
    RequestEnvelope,
)

from ads_agent_bridge import __version__, runtime_adapter
from ads_agent_bridge.addon.AdsAgentBridge.context import ContextRegistry
from ads_agent_bridge.models import AdsInstance


def _make_instance(tmp_path: Path) -> AdsInstance:
    docs = tmp_path / "ads" / "doc"
    docs.mkdir(parents=True, exist_ok=True)
    return AdsInstance(
        instance_id="ads-2027-test",
        install_root=str(tmp_path / "ads"),
        product_version="ADS 2027",
        year=2027,
        update=None,
        platform="test",
        support_tier="stable",
        python_executable="/opt/ads/python",
        docs_roots={"python": [str(docs)]},
        capabilities={"local_docs": True},
    )


def test_stdio_handshake_v2_and_bridge_info_flat_response(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "home"))
    inst = _make_instance(tmp_path)
    monkeypatch.setattr(runtime_adapter, "configured_instances", lambda: [inst])
    monkeypatch.setattr(runtime_adapter, "list_sessions", lambda _p=None: [])

    req = RequestEnvelope(operation="bridge.info", target={}, payload={})
    source = io.StringIO(
        json.dumps({"protocol": HANDSHAKE_PROTOCOL, "version": 2})
        + "\n"
        + json.dumps(req.to_dict())
        + "\n"
    )
    destination = io.StringIO()
    runtime_adapter.serve(tmp_path / "ledger.sqlite3", source, destination)
    frames = [json.loads(line) for line in destination.getvalue().splitlines()]

    assert frames[0] == {
        "protocol": HANDSHAKE_PROTOCOL,
        "version": 2,
        "bridge": "ads",
        "bridge_version": __version__,
        "fast_ops": list(FAST_OPS_LIST),
    }

    resp = frames[1]
    assert resp["protocol"] == RESPONSE_PROTOCOL
    assert resp["request_id"] == req.request_id
    assert resp["ok"] is True
    assert resp["status"] == "completed"
    assert resp["error"] is None
    assert "bridge" in resp["data"]
    assert resp["data"]["bridge"] == "ads"
    assert resp["data"]["bridge_version"] == __version__
    assert resp["data"]["eda"] == "ads"
    assert resp["data"]["eda_versions"] == ["ADS 2027"]
    assert set(resp["data"]["capabilities"]) == set(ALL_BRIDGE_OPS)
    assert isinstance(resp["data"]["prompt_hint"], str) and resp["data"]["prompt_hint"]
    # Flat data contract: never double-wrapped in data["bridge"] dict!
    assert not isinstance(resp["data"]["bridge"], dict)


def test_docs_operations_return_flat_v2_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    inst = _make_instance(tmp_path)
    monkeypatch.setattr(runtime_adapter, "select_instance", lambda _i=None: inst)
    monkeypatch.setattr(
        runtime_adapter,
        "docs_status",
        lambda _inst: {"status": "ready", "source_file_count": 42, "enrichment_status": "ready"},
    )
    monkeypatch.setattr(
        runtime_adapter,
        "query_docs",
        lambda _inst, q, limit, domains=None: {
            "results": [
                {
                    "source_ref": "ads-doc:v1:ads-2027-test:python:abc",
                    "title": "add_rectangle",
                    "domain": "python",
                    "relative_path": "de/add_rectangle.html",
                    "snippet": "design.add_rectangle(...)",
                    "source_kind": "api_reference",
                }
            ]
        },
    )
    monkeypatch.setattr(
        runtime_adapter,
        "get_document",
        lambda _inst, ref, focus=None, max_chars=4000: {
            "source_ref": ref,
            "title": "add_rectangle",
            "domain": "python",
            "excerpt": "Full reference text",
        },
    )

    rt = runtime_adapter.build_runtime(tmp_path / "ledger.sqlite3")

    st = rt.execute(RequestEnvelope(operation="docs.status", target={}, payload={}))
    assert st.ok is True
    assert st.data["ready"] is True
    assert st.data["doc_count"] == 42
    assert st.data["eda_version"] == "ADS 2027"
    assert st.data["building"] is False

    qr = rt.execute(
        RequestEnvelope(operation="docs.query", target={}, payload={"query": "add_rectangle"})
    )
    assert qr.ok is True
    assert qr.data["hits"][0]["path"] == "ads-doc:v1:ads-2027-test:python:abc"

    gt = rt.execute(
        RequestEnvelope(
            operation="docs.get",
            target={},
            payload={"path": "ads-doc:v1:ads-2027-test:python:abc"},
        )
    )
    assert gt.ok is True
    assert gt.data["content"] == "Full reference text"
    assert gt.data["truncated"] is False

    sym = rt.execute(
        RequestEnvelope(operation="docs.symbol", target={}, payload={"query": "inspect_citi"})
    )
    assert sym.ok is True
    assert any(item["name"] == "inspect_citi" for item in sym.data["symbols"])


def test_eda_inspect_live_patch_and_rollback_return_flat_v2_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, dict, str | None, str]] = []

    def fake_bridge_request(command, args, slot, profile, timeout=15):
        del timeout
        calls.append((command, args, slot, profile))
        if command == "session_info":
            return {
                "ok": True,
                "result": {
                    "workspace": "/work/rf_demo_wrk",
                    "cellview": "rf_demo_lib:LNA_Stage1:schematic",
                    "open_cellviews": ["rf_demo_lib:LNA_Stage1:schematic"],
                },
            }
        if command == "eda.inspect":
            return {
                "ok": True,
                "stdout": "hello\n",
                "stderr": "",
                "result": {"result": {"ok": True}, "workspace": "/work/rf_demo_wrk"},
            }
        if command == "eda.live_patch":
            return {
                "ok": True,
                "stdout": "patched\n",
                "stderr": "",
                "result": {
                    "patch_id": args["patch_id"],
                    "rollback_mode": "revert_unsaved",
                    "rollback_scope": "patch_only",
                    "result": {"r": "75 Ohm"},
                },
            }
        if command == "eda.rollback":
            return {
                "ok": True,
                "result": {
                    "patch_id": args["patch_id"],
                    "rolled_back": True,
                    "rollback_mode": "revert_unsaved",
                    "detail": "Reverted unsaved design changes.",
                },
            }
        raise AssertionError(f"unexpected command: {command}")

    monkeypatch.setattr(runtime_adapter, "bridge_request", fake_bridge_request)
    monkeypatch.setattr(
        runtime_adapter,
        "list_sessions",
        lambda _p=None: [{"slot": "main", "profile": "de", "pid": 1001, "port": 51001}],
    )

    rt = runtime_adapter.build_runtime(tmp_path / "ledger.sqlite3")
    target = {
        "workspace_or_project": "/work/rf_demo_wrk",
        "design_or_cellview": "rf_demo_lib:LNA_Stage1:schematic",
        "session": {"pid": 1001, "port": 51001},
    }

    insp = rt.execute(
        RequestEnvelope(
            operation="eda.inspect",
            target=target,
            payload={"code": "result = {'ok': True}", "timeout_seconds": 30},
        )
    )
    assert insp.ok is True
    assert insp.data["stdout"] == "hello\n"
    assert insp.data["result"] == {"ok": True}

    patch = rt.execute(
        RequestEnvelope(
            operation="eda.live_patch",
            target=target,
            payload={"code": "result = {'r': '75 Ohm'}", "patch_id": "p_1"},
            idempotency_key="idem_patch_1",
        )
    )
    assert patch.ok is True
    assert patch.data["patch_id"] == "p_1"
    assert patch.data["rollback_mode"] == "revert_unsaved"
    assert patch.data["rollback_scope"] == "patch_only"
    assert patch.data["result"] == {"r": "75 Ohm"}

    rb = rt.execute(
        RequestEnvelope(
            operation="eda.rollback",
            target=target,
            payload={"patch_id": "p_1"},
            idempotency_key="idem_rb_1",
        )
    )
    assert rb.ok is True
    assert rb.data["patch_id"] == "p_1"
    assert rb.data["rolled_back"] is True
    assert rb.data["rollback_mode"] == "revert_unsaved"


def test_copy_solve_detaches_with_accepted_and_job_status_cancel_work(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ws = tmp_path / "demo_wrk"
    ws.mkdir()
    (ws / "workspace.ads").write_text("", encoding="utf-8")

    spawned: list[tuple[list[str], str]] = []
    service = runtime_adapter.AdsDurableService(
        tmp_path / "jobs.sqlite3",
        tmp_path / "ledger.sqlite3",
        runtime_factory=runtime_adapter.build_runtime,
        worker_command=lambda _req, job_id: ["python", "-m", "ads_agent_bridge", job_id],
    )
    monkeypatch.setattr(
        service,
        "spawn",
        lambda cmd, *, job_id, log_path, store: spawned.append((list(cmd), job_id)) or 99999,
    )

    submit = service.handle(
        RequestEnvelope(
            operation="eda.copy_solve",
            target={"workspace_or_project": str(ws)},
            payload={"code": "def run(api, ctx):\n    return {'ok': True}\n"},
            idempotency_key="idem_cs_detach_1",
        )
    )
    assert submit.ok is True
    assert submit.status == "accepted"
    assert submit.job_id is not None
    assert submit.data["job_id"] == submit.job_id
    assert submit.data["patch_id"].startswith("patch_")
    assert "isolated_runs" in submit.data["stage_dir"]
    assert submit.data["in_place"] is False
    assert len(spawned) == 1

    st = service.handle(
        RequestEnvelope(operation="job.status", target={}, payload={"job_id": submit.job_id})
    )
    assert st.ok is True
    assert st.data["job_id"] == submit.job_id
    assert st.data["status"] == "accepted"

    cancel = service.handle(
        RequestEnvelope(operation="job.cancel", target={}, payload={"job_id": submit.job_id})
    )
    assert cancel.ok is True
    assert cancel.data["cancelled"] is True
    assert cancel.data["job_id"] == submit.job_id


def test_unsupported_legacy_operations_are_rejected(tmp_path: Path) -> None:
    rt = runtime_adapter.build_runtime(tmp_path / "ledger.sqlite3")
    for legacy_op in (
        "design.apply",
        "circuit.simulate",
        "dds.create",
        "experience.list",
        "native.execute",
    ):
        resp = rt.execute(
            RequestEnvelope(
                operation=legacy_op,
                target={"eda": "ads"},
                payload={"mutating": False},
            )
        )
        assert resp.ok is False
        assert resp.status == "failed"
        assert "Unsupported ADS operation" in (resp.error or {}).get("message", "")


def test_context_get_matches_golden_v2_envelope_shape(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADS_AGENT_DATA_DIR", str(tmp_path))
    reg = ContextRegistry("de", slot="main", port=51001)
    ref = reg.capture_design(
        SimpleNamespace(
            lib_name="rf_demo_lib",
            cell_name="LNA_Stage1",
            view_name="schematic",
            selected_objects=[],
        )
    )

    raw_request = {
        "protocol": REQUEST_PROTOCOL,
        "request_id": "req_ctx_1",
        "operation": "context.get",
        "target": {},
        "payload": {"ids": [ref["id"]]},
        "timeout_seconds": 15,
        "idempotency_key": None,
        "created_at": "2026-12-05T08:02:00Z",
    }
    source = io.StringIO(
        json.dumps({"protocol": HANDSHAKE_PROTOCOL, "version": 2})
        + "\n"
        + json.dumps(raw_request)
        + "\n"
    )
    destination = io.StringIO()
    runtime_adapter.serve(tmp_path / "ledger.sqlite3", source, destination)
    frames = [json.loads(line) for line in destination.getvalue().splitlines()]
    resp = frames[1]
    assert resp["protocol"] == RESPONSE_PROTOCOL
    assert resp["request_id"] == "req_ctx_1"
    assert resp["ok"] is True
    assert resp["status"] == "completed"
    assert resp["job_id"] is None
    assert resp["error"] is None
    assert resp["data"]["contexts"][ref["id"]] == ref
    assert resp["data"]["missing"] == []
