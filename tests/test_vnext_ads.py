"""Unit tests for ADS vNext selection metadata, fingerprint, staging queue, and transaction rollback."""

from __future__ import annotations

import sys
import types
from pathlib import Path
from types import SimpleNamespace

if "PySide6" not in sys.modules and "PySide2" not in sys.modules:
    qtcore = types.ModuleType("PySide6.QtCore")
    qtcore.QObject = object
    qtcore.QTimer = object
    qtcore.QThread = SimpleNamespace(currentThread=lambda: None)
    qtwidgets = types.ModuleType("PySide6.QtWidgets")
    qtwidgets.QApplication = SimpleNamespace(instance=lambda: None)
    pyside = types.ModuleType("PySide6")
    pyside.QtCore = qtcore
    pyside.QtWidgets = qtwidgets
    sys.modules["PySide6"] = pyside
    sys.modules["PySide6.QtCore"] = qtcore
    sys.modules["PySide6.QtWidgets"] = qtwidgets

from ads_agent_bridge.addon.AdsAgentBridge.context import (
    RemoteStagingQueue,
    _selection_summary,
    compute_cellview_fingerprint,
)
from ads_agent_bridge.addon.AdsAgentBridge.server import _Runtime


class _FakeParam:
    def __init__(self, value: str) -> None:
        self.value = value


class _FakeInstance:
    def __init__(self, name: str, value: str) -> None:
        self.name = name
        self.master_lcv_name = "ads_rflib:R:symbol"
        self.parameters = {"R": _FakeParam(value)}
        self.bbox = SimpleNamespace(
            lower_left=SimpleNamespace(x=1.0, y=2.0),
            upper_right=SimpleNamespace(x=5.0, y=6.0),
        )


class _FakeShape:
    def __init__(self, layer: str, net: str, x2: float) -> None:
        self.layer_id = SimpleNamespace(layer_name=layer)
        self.net = SimpleNamespace(name=net)
        self.bbox = SimpleNamespace(
            lower_left=SimpleNamespace(x=0.0, y=0.0),
            upper_right=SimpleNamespace(x=x2, y=10.0),
        )


class _FakeTransaction:
    def __init__(self, design, label: str) -> None:
        self.design = design
        self.label = label
        self._snapshot = None

    def __enter__(self):
        self._snapshot = {k: v.parameters["R"].value for k, v in self.design.instances.items()}
        return self

    def commit(self) -> None:
        self.design._undo_stack.append(self._snapshot)

    def __exit__(self, exc_type, exc, tb):
        if exc_type is not None and self._snapshot is not None:
            for k, val in self._snapshot.items():
                self.design.instances[k].parameters["R"].value = val
        return False


class _FakeDesign:
    def __init__(self) -> None:
        self.lib_name = "demo_lib"
        self.cell_name = "coupler"
        self.view_name = "layout"
        self.instances = {"R1": _FakeInstance("R1", "50 Ohm")}
        self.shapes = [_FakeShape("M4", "RF_IN", 20.0)]
        self.nets = {"RF_IN": SimpleNamespace(name="RF_IN")}
        self._undo_stack: list[dict[str, str]] = []

    def revert_design(self) -> None:
        snap = self._undo_stack.pop()
        for k, val in snap.items():
            self.instances[k].parameters["R"].value = val


def test_selection_metadata_and_fingerprint_detects_edits() -> None:
    design = _FakeDesign()
    summary = _selection_summary(design.shapes)
    assert summary["count"] == 1
    assert summary["items"][0]["layer"] == "M4"
    assert summary["items"][0]["net"] == "RF_IN"
    assert summary["bbox_uu"] == [0.0, 0.0, 20.0, 10.0]

    fp1 = compute_cellview_fingerprint(design)
    assert fp1.startswith("sha256:")
    design.instances["R1"].parameters["R"].value = "75 Ohm"
    fp2 = compute_cellview_fingerprint(design)
    assert fp1 != fp2


def test_remote_staging_queue_multi_group_flow(tmp_path) -> None:
    q_path = tmp_path / "queue.json"
    q = RemoteStagingQueue(path=q_path)
    g1 = q.upsert_group(
        {
            "workspace": "/tmp/ws",
            "cellview": "demo_lib:coupler:layout",
            "cellview_fingerprint": "sha256:abc",
            "selection": [{"id": "s1", "layer": "M4", "net": "RF_IN"}],
            "note": "加宽 +2um",
        }
    )
    g2 = q.upsert_group(
        {
            "workspace": "/tmp/ws",
            "cellview": "demo_lib:coupler:layout",
            "cellview_fingerprint": "sha256:abc",
            "selection": [{"id": "s2", "layer": "M4", "net": "RF_OUT"}],
            "note": "间距不变",
        }
    )
    assert g1["group"]["label"] == "#1"
    assert g2["group"]["label"] == "#2"
    dispatched = q.dispatch(global_note="保持 50 Ohm 匹配")
    assert dispatched["state"] == "dispatched"
    assert len(dispatched["groups"]) == 2
    # Reload from same shared path verifies persistence & revision
    q_reloaded = RemoteStagingQueue(path=q_path)
    assert q_reloaded.count() == 2
    assert q_reloaded.snapshot()["revision"] >= 3


def test_vnext_live_run_inspect_skips_transaction_and_rollback() -> None:
    design = _FakeDesign()
    rt = _Runtime("de", "vnext_inspect")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path="/tmp/fake_wrk"),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )
    res = rt._vnext_live_run(
        {
            "mode": "inspect",
            "code": "def run(api, context):\n    return {'mode': context['mode'], 'cvs': sorted(context['designs'].keys())}\n",
            "summary": "Inspect layout read-only",
            "patch_id": "p_inspect_1",
        }
    )
    assert res["state"] == "passed"
    assert res["rollback_mode"] == "none"
    assert res["rollback_ready"] is False
    assert res["program_result"] == {"mode": "inspect", "cvs": ["demo_lib:coupler:layout"]}
    assert design._undo_stack == []


def test_vnext_live_run_and_transaction_undo_rollback() -> None:
    design = _FakeDesign()
    rt = _Runtime("de", "vnext_test")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path="/tmp/fake_wrk"),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )

    pre_fp = compute_cellview_fingerprint(design)
    res = rt._vnext_live_run(
        {
            "code": (
                "def run(api, context):\n"
                "    d = context['design']\n"
                "    d.instances['R1'].parameters['R'].value = '75 Ohm'\n"
                "    return {'r': d.instances['R1'].parameters['R'].value}\n"
            ),
            "validate_code": (
                "def validate(api, context):\n"
                "    ok = context['design'].instances['R1'].parameters['R'].value == '75 Ohm'\n"
                "    return {'status': 'passed' if ok else 'failed'}\n"
            ),
            "summary": "Tune R1 to 75 Ohm",
            "patch_id": "p_undo_1",
        }
    )
    assert res["state"] == "passed"
    assert res["rollback_mode"] == "revert_unsaved"
    assert res["rollback_ready"] is True
    assert design.instances["R1"].parameters["R"].value == "75 Ohm"

    rb = rt._vnext_live_rollback({"patch_id": "p_undo_1"})
    assert rb["rolled_back"] is True
    assert rb["fingerprint_restored"] is True
    assert rb["after_fingerprint"] == pre_fp
    assert design.instances["R1"].parameters["R"].value == "50 Ohm"


def test_vnext_live_run_prefers_revert_unsaved_even_when_design_exposes_undo() -> None:
    from ads_agent_bridge.addon.AdsAgentBridge.server import _error

    design = _FakeDesign()
    design.undo = design.revert_design  # type: ignore[attr-defined]
    rt = _Runtime("de", "vnext_tx_undo")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path="/tmp/fake_wrk"),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )
    res = rt._vnext_live_run(
        {
            "code": (
                "def run(api, context):\n"
                "    d = context['design']\n"
                "    d.instances['R1'].parameters['R'].value = '68 Ohm'\n"
                "    return {'r': '68 Ohm'}\n"
            ),
            "summary": "Tune R1 to 68 Ohm",
            "patch_id": "p_tx_undo",
        }
    )
    assert res["rollback_mode"] == "revert_unsaved"
    assert res["rollback_ready"] is True
    rb = rt._vnext_live_rollback({"patch_id": "p_tx_undo"})
    assert rb["rolled_back"] is True
    assert rb["rollback_mode"] == "revert_unsaved"
    assert rb["fingerprint_restored"] is True
    assert design.instances["R1"].parameters["R"].value == "50 Ohm"
    assert "StopIteration" in _error(StopIteration())["error"]


def test_select_vnext_slot_prefers_staged_window_then_matching_workspace() -> None:
    from ads_agent_bridge.runtime_adapter import _AdsAdapterBase

    adapter = _AdsAdapterBase()
    probed = [
        {
            "slot": "win_old",
            "reachable": True,
            "workspace": "/ws/lna_wrk",
            "cellview": "lib:lna:layout",
            "staged_count": 0,
            "staged_updated_at": "",
            "started_at": "2026-11-28T01:00:00Z",
        },
        {
            "slot": "win_staged",
            "reachable": True,
            "workspace": "/ws/pa_wrk",
            "cellview": "lib:pa:schematic",
            "staged_count": 2,
            "staged_updated_at": "2026-11-28T02:00:00Z",
            "started_at": "2026-11-28T01:30:00Z",
        },
    ]
    assert adapter._select_vnext_slot(None, "de", probed=probed) == "win_staged"
    assert (
        adapter._select_vnext_slot(None, "de", workspace="/ws/lna_wrk", probed=probed) == "win_old"
    )
    assert adapter._select_vnext_slot("explicit_slot", "de", probed=probed) == "explicit_slot"


def test_select_instance_respects_hpeesof_dir_on_fresh_zero_config_host(
    tmp_path, monkeypatch
) -> None:
    from ads_agent_bridge.config import select_instance

    # Fresh machine: empty ADS_AGENT_HOME with NO config.json at all
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "fresh_home"))
    ads2025 = tmp_path / "ADS2025_Update2"
    (ads2025 / "bin").mkdir(parents=True)
    (ads2025 / "bin" / "ads").write_text("", encoding="utf-8")
    ads2027 = tmp_path / "ADS2027"
    (ads2027 / "bin").mkdir(parents=True)
    (ads2027 / "bin" / "ads").write_text("", encoding="utf-8")

    monkeypatch.setenv("HPEESOF_DIR", str(ads2025))
    inst1 = select_instance()
    assert inst1.year == 2025
    assert inst1.product_version == "ADS 2025 Update 2"

    # Switching HPEESOF_DIR switches the active instance deterministically
    monkeypatch.setenv("HPEESOF_DIR", str(ads2027))
    inst2 = select_instance()
    assert inst2.year == 2027
    assert inst2.product_version == "ADS 2027"


def test_vnext_live_run_dirty_state_rollback_scope_and_validation_safety(monkeypatch) -> None:
    import pytest

    from ads_agent_bridge.addon.AdsAgentBridge.server import ExecutionError

    design = _FakeDesign()
    read_only_handle = _FakeDesign()
    read_only_handle._is_read_only_sentinel = True  # type: ignore[attr-defined]
    rt = _Runtime("de", "vnext_dirty_test")

    modified_flag = {"dirty": 0}
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path="/tmp/fake_wrk"),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )
    rt.namespace["ael"] = SimpleNamespace(
        call=SimpleNamespace(
            de_get_design_context_from_name=lambda cv: {"cv": cv},
            db_design_is_modified=lambda dc: modified_flag["dirty"],
        )
    )
    monkeypatch.setattr(
        rt,
        "_vnext_open_designs_map",
        lambda cvs=None: {"demo_lib:coupler:layout": read_only_handle},
    )

    # 1. Clean before patch -> patch_only, no warning, preserves writable GUI design
    res_clean = rt._vnext_live_run(
        {
            "cellview": "demo_lib:coupler:layout",
            "code": (
                "def run(api, context):\n"
                "    d = context['design']\n"
                "    assert not getattr(d, '_is_read_only_sentinel', False)\n"
                "    assert context['designs']['demo_lib:coupler:layout'] is d\n"
                "    d.instances['R1'].parameters['R'].value = '60 Ohm'\n"
                "    return {'r': '60 Ohm'}\n"
            ),
            "summary": "Clean tune R1 to 60 Ohm",
            "patch_id": "p_clean_1",
        }
    )
    assert res_clean["pre_modified"] is False
    assert res_clean["rollback_scope"] == "patch_only"
    assert "rollback_warning" not in res_clean
    assert design.instances["R1"].parameters["R"].value == "60 Ohm"

    # 2. Already modified before patch -> to_last_disk_save + warning
    modified_flag["dirty"] = 1
    res_dirty = rt._vnext_live_run(
        {
            "cellview": "demo_lib:coupler:layout",
            "code": (
                "def run(api, context):\n"
                "    context['design'].instances['R1'].parameters['R'].value = '80 Ohm'\n"
                "    return {'r': '80 Ohm'}\n"
            ),
            "summary": "Dirty tune R1 to 80 Ohm",
            "patch_id": "p_dirty_2",
        }
    )
    assert res_dirty["pre_modified"] is True
    assert res_dirty["rollback_scope"] == "to_last_disk_save"
    assert "unsaved edits" in res_dirty["rollback_warning"]
    assert design.instances["R1"].parameters["R"].value == "80 Ohm"

    # 3. Validation failure while pre_modified=True must NOT call revert_design()
    with pytest.raises(ExecutionError) as exc_info:
        rt._vnext_live_run(
            {
                "cellview": "demo_lib:coupler:layout",
                "code": (
                    "def run(api, context):\n"
                    "    context['design'].instances['R1'].parameters['R'].value = '90 Ohm'\n"
                    "    return {'r': '90 Ohm'}\n"
                ),
                "validate_code": "def validate(api, context):\n    return {'status': 'failed'}\n",
                "summary": "Validation fail on dirty design",
                "patch_id": "p_dirty_fail_3",
            }
        )
    assert exc_info.value.evidence["auto_reverted"] is False
    assert exc_info.value.evidence["cleanup_skipped_reason"] == "design_had_prior_unsaved_edits"
    assert design.instances["R1"].parameters["R"].value == "90 Ohm"


def test_vnext_branch_design_save_reuse_and_delete_branch_rollback(monkeypatch) -> None:
    source_design = _FakeDesign()
    source_saved = {"count": 0}
    source_design.save_design = lambda: source_saved.__setitem__("count", source_saved["count"] + 1)  # type: ignore[attr-defined]

    created_cells: dict[str, _FakeDesign] = {}
    deleted_cells: list[str] = []
    window_closed = {"count": 0}

    class _FakeLibrary:
        def cell_exists(self, name: str) -> bool:
            return name in created_cells

        def delete_cell(self, name: str) -> None:
            if window_closed["count"] == 0 and getattr(created_cells[name], "_in_window", False):
                raise RuntimeError("The cell has open cellviews.")
            deleted_cells.append(name)
            created_cells.pop(name, None)

    fake_lib = _FakeLibrary()
    source_design.library = fake_lib  # type: ignore[attr-defined]

    def _create_layout(cv: str) -> _FakeDesign:
        cell = cv.split(":")[1]
        d = _FakeDesign()
        d.cell_name = cell
        d.library = fake_lib  # type: ignore[attr-defined]
        d._saved = 0  # type: ignore[attr-defined]
        d._closed = 0  # type: ignore[attr-defined]
        d._in_window = False  # type: ignore[attr-defined]
        d.save_design = lambda: setattr(d, "_saved", d._saved + 1)  # type: ignore[attr-defined]
        d.close_design = lambda: setattr(d, "_closed", d._closed + 1)  # type: ignore[attr-defined]
        created_cells[cell] = d
        return d

    def _copy_design(src, dst) -> None:
        dst.instances["R1"].parameters["R"].value = src.instances["R1"].parameters["R"].value

    rt = _Runtime("de", "vnext_branch_test")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(
            path="/tmp/fake_wrk",
            open_library=lambda lib: fake_lib,
        ),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    fake_win = SimpleNamespace(
        qwidget=SimpleNamespace(
            close=lambda: window_closed.__setitem__("count", window_closed["count"] + 1)
        )
    )
    rt.namespace["de_app"] = SimpleNamespace(
        WindowType=SimpleNamespace(LAYOUT_WINDOW=1, SCHEMATIC_WINDOW=2, SYMBOL_WINDOW=3),
        find_windows_by_type=lambda wt: (
            [fake_win]
            if wt == 1 and "coupler_br" in created_cells and created_cells["coupler_br"]._in_window
            else []
        ),
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: (
            created_cells["coupler_br"] if win is fake_win else source_design
        ),
    )
    import sys

    fake_db_uu = types.ModuleType("keysight.ads.de.db_uu")
    fake_db_uu.Transaction = _FakeTransaction
    fake_db_uu.create_layout = _create_layout
    fake_db_uu.create_schematic = _create_layout
    fake_db_uu.copy_design = _copy_design
    fake_db_uu.DesignMode = SimpleNamespace(READ_ONLY=0, APPEND=1, WRITE=2)
    fake_db_uu.open_design = lambda cv, mode: (
        created_cells[cv.split(":")[1]] if mode != fake_db_uu.DesignMode.WRITE else _FakeDesign()
    )
    fake_de_pkg = types.ModuleType("keysight.ads.de")
    fake_de_pkg.db_uu = fake_db_uu
    fake_ads_pkg = types.ModuleType("keysight.ads")
    fake_ads_pkg.de = fake_de_pkg
    fake_keysight_pkg = types.ModuleType("keysight")
    fake_keysight_pkg.ads = fake_ads_pkg
    monkeypatch.setitem(sys.modules, "keysight", fake_keysight_pkg)
    monkeypatch.setitem(sys.modules, "keysight.ads", fake_ads_pkg)
    monkeypatch.setitem(sys.modules, "keysight.ads.de", fake_de_pkg)
    monkeypatch.setitem(sys.modules, "keysight.ads.de.db_uu", fake_db_uu)
    monkeypatch.setattr(rt, "_vnext_open_designs_map", lambda cvs=None: {})

    # 1. Create branch coupler_br -> saves branch only, leaves source untouched, closes non-windowed handle
    r1 = rt._vnext_live_run(
        {
            "branch_name": "coupler_br",
            "code": "def run(api, context):\n    context['design'].instances['R1'].parameters['R'].value = '35 Ohm'\n    return {'r': '35 Ohm'}\n",
            "summary": "Create branch coupler_br",
            "patch_id": "p_br_1",
        }
    )
    assert r1["rollback_mode"] == "delete_branch"
    assert r1["rollback_scope"] == "atomic_branch"
    assert source_saved["count"] == 0
    assert source_design.instances["R1"].parameters["R"].value == "50 Ohm"
    assert created_cells["coupler_br"]._saved == 1
    assert created_cells["coupler_br"]._closed == 1

    # 2. Follow-up on same existing branch reuses it (does NOT overwrite or lose R1=35 Ohm)
    r2 = rt._vnext_live_run(
        {
            "branch_name": "coupler_br",
            "code": "def run(api, context):\n    return {'seen': context['design'].instances['R1'].parameters['R'].value}\n",
            "summary": "Reuse branch coupler_br",
            "patch_id": "p_br_2",
        }
    )
    assert r2["program_result"]["seen"] == "35 Ohm"

    # 3. Rollback while branch is open in a GUI window closes window first, then deletes cell
    created_cells["coupler_br"]._in_window = True
    monkeypatch.setattr(
        rt,
        "_resolve_live_design",
        lambda *a, **kw: (_ for _ in ()).throw(
            AssertionError("must not activate branch window during delete_branch")
        ),
    )
    rb = rt._vnext_live_rollback({"patch_id": "p_br_2"})
    assert rb["rolled_back"] is True
    assert rb["rollback_mode"] == "delete_branch"
    assert window_closed["count"] == 1
    assert deleted_cells == ["coupler_br"]


def test_ads_copy_solve_resource_keys_budget_and_progress(tmp_path: Path, monkeypatch) -> None:
    import os

    from eda_bridge_runtime import RequestEnvelope

    from ads_agent_bridge.native_program import _parse_ads_progress
    from ads_agent_bridge.runtime_adapter import _AdsAdapterBase, build_runtime

    ws = tmp_path / "demo_wrk"
    ws.mkdir()
    (ws / "workspace.ads").write_text("", encoding="utf-8")

    req_solve = RequestEnvelope(
        purpose="ADS copy_solve isolation",
        target={"eda": "keysight-ads", "slot": "ads_live_slot"},
        operation="vnext.run",
        payload={
            "mode": "copy_solve",
            "workspace": str(ws),
            "patch_id": "patch_ads_1",
            "wait_seconds": 15,
            "max_runtime_seconds": 2400,
            "stall_timeout_seconds": 600,
        },
        idempotency_key="ads-cs-1",
    )
    keys = _AdsAdapterBase.resource_keys(req_solve)
    assert len(keys) == 1
    assert ":copy_solve:" in keys[0]
    assert keys[0].endswith(":patch_ads_1")
    assert f"keysight-ads:path:{os.path.normcase(str(ws.resolve()))}" not in keys
    assert "keysight-ads:session:ads_live_slot" not in keys

    captured_plans: list[dict] = []
    monkeypatch.setattr(
        "ads_agent_bridge.runtime_adapter.select_instance",
        lambda _i=None: SimpleNamespace(
            instance_id="ads2027", product_version="ADS 2027", year=2027
        ),
    )
    monkeypatch.setattr("ads_agent_bridge.design_plan.workspace_fingerprint", lambda _p: "b" * 64)
    monkeypatch.setattr(
        "ads_agent_bridge.runtime_adapter.execute_native_program",
        lambda plan, **_kw: (
            captured_plans.append(plan)
            or {"program_result": {"ok": True}, "validation_result": {"status": "passed"}}
        ),
    )

    rt = build_runtime(tmp_path / "ledger.sqlite3")
    req_budget = RequestEnvelope(
        purpose="ADS budget check",
        target={"eda": "keysight-ads"},
        operation="vnext.run",
        payload={
            "mode": "copy_solve",
            "workspace": str(ws),
            "patch_id": "patch_ads_budget",
            "code": "def run(api, context):\n    return {'ok': True}\n",
            "summary": "ADS copy_solve budget",
            "wait_seconds": 10,
            "max_runtime_seconds": 2400,
            "stall_timeout_seconds": 600,
        },
        idempotency_key="ads-cs-2",
    )
    resp = rt.execute(req_budget)
    assert resp.status == "passed"
    assert len(captured_plans) == 1
    assert captured_plans[0]["limits"]["timeout_seconds"] == 2400
    assert captured_plans[0]["limits"]["stall_timeout_seconds"] == 600
    assert captured_plans[0]["scope"]["artifacts"] == ["summary.json"]
    assert len(captured_plans[0]["scope"]["write_paths"]) == 2
    assert captured_plans[0]["scope"]["write_paths"][1].endswith("_patch_ads_budget_artifacts")

    p_sp = _parse_ads_progress("Running hpeesofsim SP1 75.0%\n", "", "run")
    assert p_sp["phase"] == "simulating"
    assert "SP1" in p_sp["detail"]
    assert "75.0%" in p_sp["detail"]


def test_ads_helpers_progress_path_rewrite_and_dataset_summary(tmp_path: Path, monkeypatch) -> None:
    import json

    from ads_agent_bridge.helpers import AdsCopySolveHelpers, summarize_dataset_blocks
    from ads_agent_bridge.native_program import _rewrite_stage_paths, _tail_ads_solver_progress

    # 1. emit_progress + log tailing
    prog_file = tmp_path / "progress.json"
    helpers = AdsCopySolveHelpers(
        SimpleNamespace(), {"workspace": str(tmp_path)}, progress_file=prog_file
    )
    helpers.emit_progress("simulating", "Running hpeesofsim on demo_lib:cell:schematic")
    assert json.loads(prog_file.read_text(encoding="utf-8"))["phase"] == "simulating"

    sim_log = tmp_path / "stage" / "data" / "sim.log"
    sim_log.parent.mkdir(parents=True)
    sim_log.write_text("Running hpeesofsim HB1 82.0%\n", encoding="utf-8")
    merged = _tail_ads_solver_progress(tmp_path / "stage", prog_file, "run")
    assert merged is not None
    assert "HB1" in merged["detail"]
    assert "82.0%" in merged["detail"]

    # 2. _rewrite_stage_paths
    rewritten = _rewrite_stage_paths(
        {"ds": str(tmp_path / ".ads-native-stage-1" / "ws" / "data" / "a.ds")},
        [(str(tmp_path / ".ads-native-stage-1" / "ws"), str(tmp_path / "ws_patch_1"))],
    )
    assert rewritten["ds"] == str(tmp_path / "ws_patch_1" / "data" / "a.ds")

    # 3. summarize_dataset_blocks converts complex S-params & reset_index() freq column
    class _FakeRow:
        def __init__(self, d):
            self._d = d

        def __getitem__(self, k):
            return self._d[k]

    class _FakeIloc:
        def __init__(self, rows):
            self._rows = rows

        def __getitem__(self, idx):
            return self._rows[idx]

    class _FakeFrame:
        def __init__(self) -> None:
            self.columns = ["freq", "S[1,1]", "S[2,1]"]
            self._rows = [
                {"freq": 2.4e9, "S[1,1]": complex(0.1, -0.1), "S[2,1]": complex(0.8, 0.0)}
            ]
            self.iloc = _FakeIloc(self._rows)

        def reset_index(self):
            return self

        def __len__(self):
            return len(self._rows)

    class _FakeBlock:
        def to_dataframe(self):
            return _FakeFrame()

    class _FakeDataset:
        varblock_names = ["SP1.SP"]

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def __getitem__(self, name):
            return _FakeBlock()

    fake_ds_mod = types.ModuleType("keysight.ads.dataset")
    fake_ds_mod.open = lambda _p: _FakeDataset()  # type: ignore[attr-defined]
    fake_ads_mod = sys.modules.get("keysight.ads") or types.ModuleType("keysight.ads")
    fake_ads_mod.dataset = fake_ds_mod  # type: ignore[attr-defined]
    fake_keysight = sys.modules.get("keysight") or types.ModuleType("keysight")
    fake_keysight.ads = fake_ads_mod  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "keysight", fake_keysight)
    monkeypatch.setitem(sys.modules, "keysight.ads", fake_ads_mod)
    monkeypatch.setitem(sys.modules, "keysight.ads.dataset", fake_ds_mod)

    ds_summary = summarize_dataset_blocks(tmp_path / "out.ds")
    assert ds_summary["varblocks"] == ["SP1.SP"]
    row0 = ds_summary["blocks"]["SP1.SP"]["preview"][0]
    assert row0["freq"] == 2.4e9
    assert row0["S[2,1]"]["real"] == 0.8
    assert row0["S[2,1]"]["mag_db"] < 0


def test_sdk_docs_indexes_ads_helpers_and_context_manifest_scan(tmp_path: Path) -> None:
    from ads_agent_bridge import sdk_docs
    from ads_agent_bridge.runtime_adapter import _AdsAdapterBase

    # 1. sdk_docs includes helpers.py (verified via describe_symbols + module root inspection)
    dummy_inst = SimpleNamespace(install_root=str(tmp_path), product_version="2027")
    res_docs = sdk_docs.describe(dummy_inst, "run_schematic_sim", limit=5)
    assert res_docs["status"] in {"ready", "partial"}
    assert any(r["name"] == "run_schematic_sim" for r in res_docs["results"])

    # 2. _scan_ads_workspace_manifest lists local lib cellviews, decodes OA %Upper names, excludes PDKs
    ws = tmp_path / "Sample_wrk"
    lib = ws / "sample_lib"
    (lib / "%Amp" / "schematic").mkdir(parents=True)
    (lib / "%Amp" / "schematic" / "schematic.oa").write_text("", encoding="utf-8")
    (lib / "%Amp" / "layout").mkdir(parents=True)
    (lib / "%Amp" / "layout" / "layout.oa").write_text("", encoding="utf-8")
    ext_pdk = tmp_path / "ext_pdk_lib"
    (ext_pdk / "nmos" / "symbol").mkdir(parents=True)
    (ext_pdk / "nmos" / "symbol" / "symbol.oa").write_text("", encoding="utf-8")
    (ws / "lib.defs").write_text(
        f"DEFINE sample_lib ./sample_lib\nDEFINE ext_pdk_lib {ext_pdk}\n",
        encoding="utf-8",
    )

    manifest = _AdsAdapterBase._scan_ads_workspace_manifest(
        str(ws), open_cellviews=["sample_lib:Amp:schematic"], limit=40
    )
    assert manifest["libraries"] == ["sample_lib"]
    assert manifest["cellviews"] == ["sample_lib:Amp:layout", "sample_lib:Amp:schematic"]
    assert manifest["open_cellviews"] == ["sample_lib:Amp:schematic"]
    assert manifest["truncated"] is False

    # _attach_vnext_manifest leaves data untouched when include_manifest=False
    adapter = _AdsAdapterBase()
    base_data = {"active_session": {"workspace": str(ws), "cellview": "sample_lib:Amp:schematic"}}
    unchanged = adapter._attach_vnext_manifest(base_data, include_manifest=False)
    assert "design_manifest" not in unchanged["active_session"]
    with_manifest = adapter._attach_vnext_manifest(base_data, include_manifest=True)
    assert with_manifest["active_session"]["design_manifest"]["cellviews"] == manifest["cellviews"]


def test_ads_remote_staging_queue_immutable_refs_and_copy_intent(tmp_path) -> None:
    import sys
    from pathlib import Path

    addon_dir = (
        Path(__file__).resolve().parents[1]
        / "src"
        / "ads_agent_bridge"
        / "addon"
        / "AdsAgentBridge"
    )
    sys.path.insert(0, str(addon_dir))
    import context as ads_ctx  # type: ignore[import-not-found]
    import context_ui as ads_ui  # type: ignore[import-not-found]

    q = ads_ctx.RemoteStagingQueue(eda="ads", path=tmp_path / "queue.json")
    r1 = q.upsert_group(
        {
            "workspace": "/tmp/ws",
            "cellview": "my_lib:Amp:layout",
            "selection": [{"id": "C1"}, {"id": "L1"}],
            "note": "Check matching",
            "copy_intent": "single",
        }
    )
    assert r1["group"]["ref_id"] == "S1"
    assert r1["batch"]["copy_intent"] == "single"
    assert r1["batch"]["copy_seq"] == 1

    mgr = ads_ui.ContextUi.__new__(ads_ui.ContextUi)
    assert (
        mgr._format_batch_clipboard(r1["batch"], intent="single")
        == "[@eda:S1 Amp:layout/C1,L1] Check matching"
    )

    r2 = q.upsert_group(
        {
            "workspace": "/tmp/ws",
            "cellview": "my_lib:Amp:schematic",
            "selection": [{"id": "R1"}],
            "note": "",
            "copy_intent": "none",
        }
    )
    assert r2["group"]["ref_id"] == "S2"
    assert r2["batch"]["copy_seq"] == 1

    disp = q.dispatch(copy_intent="batch")
    assert disp["copy_intent"] == "batch"
    assert disp["copy_seq"] == 2
    batch_clip = mgr._format_batch_clipboard(disp, intent="batch")
    assert "[@eda:S1 Amp:layout/C1,L1] Check matching" in batch_clip
    assert "[@eda:S2 Amp:schematic/R1]" in batch_clip
    assert "eda.context(refs=" in batch_clip

    cleared = q.clear()
    assert cleared["groups"] == []
    assert cleared["ref_seq"] == 2
