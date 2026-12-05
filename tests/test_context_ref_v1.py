"""Anti-regression tests for persisted ``eda.context-ref/v1`` capture & fast file reads."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from eda_bridge_runtime.protocol import RequestEnvelope

from ads_agent_bridge import runtime_adapter
from ads_agent_bridge.addon.AdsAgentBridge.context import (
    BARE_URI_RE,
    CONTEXT_REF_SCHEMA,
    MARKDOWN_LINK_RE,
    RING_KEEP,
    RING_PRUNE_THRESHOLD,
    ContextRegistry,
    get_context_refs,
    list_context_refs,
    persist_context_ref,
)


class _FakeParam:
    def __init__(self, value: str) -> None:
        self.value = value


class _FakeInstance:
    def __init__(self, name: str, component: str, value: str) -> None:
        self.name = name
        self.master_lcv_name = component
        self.parameters = {"R": _FakeParam(value)}
        self.bbox = SimpleNamespace(
            lower_left=SimpleNamespace(x=0.0, y=0.0),
            upper_right=SimpleNamespace(x=10.0, y=5.0),
        )


class _FakeDesign:
    def __init__(self, selected: list[object]) -> None:
        self.lib_name = "rf_demo_lib"
        self.cell_name = "LNA_Stage1"
        self.view_name = "schematic"
        self.selected_objects = selected
        self.instances = {
            "R1": _FakeInstance("R1", "ads_rflib:R:symbol", "50 Ohm"),
            "C2": _FakeInstance("C2", "ads_rflib:C:symbol", "1 pF"),
        }
        self.shapes = []
        self.nets = {"RF_IN": SimpleNamespace(name="RF_IN")}


def test_context_ref_v1_capture_persists_canonical_schema_and_markdown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADS_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("HPEESOF_DIR", "/opt/keysight/ADS2026_Update2")
    monkeypatch.delenv("ADS_AGENT_HOST_TAG", raising=False)

    r1 = _FakeInstance("R1", "ads_rflib:R:symbol", "50 Ohm")
    c2 = _FakeInstance("C2", "ads_rflib:C:symbol", "1 pF")
    design = _FakeDesign([r1, c2])

    registry = ContextRegistry("de", slot="main", port=8875)
    ref = registry.capture_design(design)

    assert ref["schema"] == CONTEXT_REF_SCHEMA
    assert re.fullmatch(r"[a-f0-9]{6}", ref["id"])
    assert ref["uri"] == f"eda://c/{ref['id']}"
    assert ref["label"] == "ADS · LNA_Stage1 · R1,C2"
    assert ref["markdown"] == f"[ADS · LNA_Stage1 · R1,C2](eda://c/{ref['id']})"
    assert MARKDOWN_LINK_RE.fullmatch(ref["markdown"])
    assert BARE_URI_RE.fullmatch(ref["uri"])
    assert ref["eda"] == "ads"
    assert ref["eda_version"] == "2026.2"
    assert ref["hostname"]
    assert ref["captured_at"].endswith("Z")
    assert ref["scope"] == "selection"
    assert ref["design_or_cellview"] == "rf_demo_lib:LNA_Stage1:schematic"
    assert ref["editor"] == "schematic"
    assert ref["session"]["port"] == 8875
    assert ref["session"]["pid"] == os.getpid()
    assert ref["session"]["session_id"].startswith("ads-")
    assert [item["name"] for item in ref["selection"]] == ["R1", "C2"]
    assert ref["selection"][0]["kind"] == "instance"
    assert ref["selection"][0]["component"] == "ads_rflib:R:symbol"
    assert ref["branch_items"] == []
    assert ref["bbox_uu"] == [0.0, 0.0, 10.0, 5.0]
    assert ref["revision"]["kind"] == "cellview_fingerprint"
    assert ref["revision"]["value"].startswith("sha256:")
    assert isinstance(ref["revision"]["stat_mtime_ns"], int)

    persisted = tmp_path / "contexts" / f"{ref['id']}.json"
    assert persisted.is_file()
    assert json.loads(persisted.read_text(encoding="utf-8")) == ref


def test_context_ref_v1_markdown_formats_empty_many_remote_and_dds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADS_AGENT_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("ADS_AGENT_HOST_TAG", raising=False)

    reg = ContextRegistry("de", slot="main")
    no_sel = reg.capture_design(_FakeDesign([]))
    assert no_sel["scope"] == "design"
    assert no_sel["markdown"] == f"[ADS · LNA_Stage1](eda://c/{no_sel['id']})"

    many = [SimpleNamespace(name=f"R{i}") for i in range(1, 6)]
    many_ref = reg.capture_design(_FakeDesign(many))
    assert many_ref["markdown"] == f"[ADS · LNA_Stage1 · R1,R2 +3](eda://c/{many_ref['id']})"

    monkeypatch.setenv("ADS_AGENT_HOST_TAG", "lab-gpu")
    remote_ref = reg.capture_design(_FakeDesign([SimpleNamespace(name="R1")]))
    assert remote_ref["markdown"] == f"[ADS@lab-gpu · LNA_Stage1 · R1](eda://c/{remote_ref['id']})"

    monkeypatch.delenv("ADS_AGENT_HOST_TAG", raising=False)
    dds_reg = ContextRegistry("dds", slot="main")
    dds_file = SimpleNamespace(
        data_path="/work/demo_wrk/data/report.dds", name="report", selected_objects=[]
    )
    dds_win = SimpleNamespace(current_page=SimpleNamespace(name="Main"))
    dds_ref = dds_reg.capture_dds(dds_file, dds_win)
    assert dds_ref["scope"] == "dds"
    assert dds_ref["editor"] == "dds"
    assert dds_ref["markdown"] == f"[DDS · report.dds#Main](eda://c/{dds_ref['id']})"


def test_context_ref_ring_retention_prunes_above_220_to_latest_200(tmp_path: Path) -> None:
    ctx_dir = tmp_path / "contexts"
    ctx_dir.mkdir()
    # Write exactly RING_PRUNE_THRESHOLD (220) entries: no prune yet.
    for idx in range(RING_PRUNE_THRESHOLD):
        ref_id = f"{idx:06x}"
        record = {
            "schema": CONTEXT_REF_SCHEMA,
            "id": ref_id,
            "uri": f"eda://c/{ref_id}",
            "label": f"ADS · Cell{idx}",
            "markdown": f"[ADS · Cell{idx}](eda://c/{ref_id})",
            "eda": "ads",
            "eda_version": "2027",
            "hostname": "test-host",
            "captured_at": f"2026-12-05T08:00:{idx % 60:02d}Z",
            "scope": "design",
            "workspace_or_project": "/work/demo",
            "design_or_cellview": f"lib:Cell{idx}:schematic",
            "editor": "schematic",
            "session": {"pid": 1, "port": 8875, "display": None, "session_id": "ads-1"},
            "selection": [],
            "branch_items": [],
            "bbox_uu": None,
            "revision": {"kind": "stat_revision", "value": "mtime:1:size:0", "stat_mtime_ns": 1},
        }
        path = persist_context_ref(record, directory=ctx_dir)
        # Ensure deterministic strictly increasing mtime so oldest files prune first.
        os.utime(
            path,
            ns=(
                1_700_000_000_000_000_000 + idx * 1_000_000,
                1_700_000_000_000_000_000 + idx * 1_000_000,
            ),
        )

    assert len(list(ctx_dir.glob("*.json"))) == RING_PRUNE_THRESHOLD

    # Writing the 221st file crosses >220 and triggers lazy prune back to latest 200.
    final_id = "ffffff"
    persist_context_ref(
        {
            "schema": CONTEXT_REF_SCHEMA,
            "id": final_id,
            "uri": f"eda://c/{final_id}",
            "label": "ADS · Latest",
            "markdown": f"[ADS · Latest](eda://c/{final_id})",
            "eda": "ads",
            "eda_version": "2027",
            "hostname": "test-host",
            "captured_at": "2026-12-05T09:00:00Z",
            "scope": "design",
            "workspace_or_project": "/work/demo",
            "design_or_cellview": "lib:Latest:schematic",
            "editor": "schematic",
            "session": {"pid": 1, "port": 8875, "display": None, "session_id": "ads-1"},
            "selection": [],
            "branch_items": [],
            "bbox_uu": None,
            "revision": {"kind": "stat_revision", "value": "mtime:2:size:0", "stat_mtime_ns": 2},
        },
        directory=ctx_dir,
    )

    remaining = list(ctx_dir.glob("*.json"))
    assert len(remaining) == RING_KEEP
    assert (ctx_dir / f"{final_id}.json").is_file()
    assert not (ctx_dir / "000000.json").exists()


def test_context_list_and_get_read_files_directly_without_touching_live_ads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path))
    monkeypatch.delenv("ADS_AGENT_DATA_DIR", raising=False)
    monkeypatch.setattr(
        runtime_adapter,
        "bridge_request",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            AssertionError("context.list/context.get must never contact live ADS")
        ),
    )

    reg = ContextRegistry("de", slot="main", port=8875)
    ref = reg.capture_design(_FakeDesign([_FakeInstance("R1", "ads_rflib:R:symbol", "50 Ohm")]))

    rt = runtime_adapter.build_runtime(tmp_path / "ledger.sqlite3")
    list_resp = rt.execute(
        RequestEnvelope(operation="context.list", target={}, payload={"limit": 10})
    )
    assert list_resp.ok is True
    assert list_resp.status == "completed"
    assert list_resp.data["latest_id"] == ref["id"]
    assert list_resp.data["contexts"][0]["markdown"] == ref["markdown"]

    get_resp = rt.execute(
        RequestEnvelope(
            operation="context.get",
            target={},
            payload={"ids": [ref["markdown"], "deadbe"]},
        )
    )
    assert get_resp.ok is True
    assert get_resp.data["contexts"][ref["id"]] == ref
    assert get_resp.data["missing"] == ["deadbe"]

    # Direct store helpers match Protocol v2 adapter responses.
    assert list_context_refs(limit=5)["latest_id"] == ref["id"]
    assert get_context_refs([ref["uri"]])["contexts"][ref["id"]]["id"] == ref["id"]
