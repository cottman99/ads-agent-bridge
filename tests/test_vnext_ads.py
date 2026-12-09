"""Unit tests for ADS live inspect, transaction/branch live_patch, honest rollback, and copy_solve."""

from __future__ import annotations

import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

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

from eda_bridge_runtime.protocol import RequestEnvelope

from ads_agent_bridge.addon.AdsAgentBridge.context import (
    _selection_summary,
    compute_cellview_fingerprint,
)
from ads_agent_bridge.addon.AdsAgentBridge.server import ExecutionError, _error, _Runtime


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


def test_live_inspect_skips_transaction_and_supports_snippet_or_run_fn() -> None:
    design = _FakeDesign()
    rt = _Runtime("de", "inspect_slot")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path="/tmp/fake_wrk"),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )
    res_fn = rt._eda_live_run(
        {
            "mode": "inspect",
            "code": "def run(api, context):\n    return {'mode': context['mode'], 'cvs': sorted(context['designs'].keys())}\n",
        }
    )
    assert res_fn["result"] == {"mode": "inspect", "cvs": ["demo_lib:coupler:layout"]}
    assert design._undo_stack == []

    res_snippet = rt._eda_live_run({"mode": "inspect", "code": "result = {'ok': True}"})
    assert res_snippet["result"] == {"ok": True}


def test_live_patch_wraps_transaction_and_retires_rollback() -> None:
    design = _FakeDesign()
    rt = _Runtime("de", "patch_slot")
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
    res = rt._eda_live_run(
        {
            "mode": "live_patch",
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
            "patch_id": "p_undo_1",
        }
    )
    assert res["rollback_mode"] == "manual_undo"
    assert res["rollback_scope"] == "manual_undo"
    assert design.instances["R1"].parameters["R"].value == "75 Ohm"

    assert len(design._undo_stack) == 1
    with pytest.raises(
        ExecutionError, match="In-place programmatic rollback has been retired"
    ) as exc:
        rt._eda_live_rollback({"patch_id": "p_undo_1"})
    assert exc.value.code == "unsupported_operation"
    assert compute_cellview_fingerprint(design) != pre_fp
    assert "StopIteration" in _error(StopIteration())["error"]


def test_live_patch_dirty_design_reports_honest_manual_undo_and_protects_unsaved_edits(
    monkeypatch,
) -> None:
    design = _FakeDesign()
    read_only_handle = _FakeDesign()
    read_only_handle._is_read_only_sentinel = True  # type: ignore[attr-defined]
    rt = _Runtime("de", "dirty_slot")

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
        "_open_designs_map",
        lambda cvs=None: {"demo_lib:coupler:layout": read_only_handle},
    )

    # 1. Clean designs also use native Ctrl+Z.
    res_clean = rt._eda_live_run(
        {
            "mode": "live_patch",
            "cellview": "demo_lib:coupler:layout",
            "code": (
                "def run(api, context):\n"
                "    d = context['design']\n"
                "    assert not getattr(d, '_is_read_only_sentinel', False)\n"
                "    assert context['designs']['demo_lib:coupler:layout'] is d\n"
                "    d.instances['R1'].parameters['R'].value = '60 Ohm'\n"
                "    return {'r': '60 Ohm'}\n"
            ),
            "patch_id": "p_clean_1",
        }
    )
    assert res_clean["pre_modified"] is False
    assert res_clean["rollback_mode"] == "manual_undo"
    assert res_clean["rollback_scope"] == "manual_undo"
    assert "Ctrl+Z" in res_clean["rollback_warning"]

    # 2. Prior unsaved edits remain protected.
    modified_flag["dirty"] = 1
    res_dirty = rt._eda_live_run(
        {
            "mode": "live_patch",
            "cellview": "demo_lib:coupler:layout",
            "code": (
                "def run(api, context):\n"
                "    context['design'].instances['R1'].parameters['R'].value = '80 Ohm'\n"
                "    return {'r': '80 Ohm'}\n"
            ),
            "patch_id": "p_dirty_2",
        }
    )
    assert res_dirty["pre_modified"] is True
    assert res_dirty["rollback_mode"] == "manual_undo"
    assert res_dirty["rollback_scope"] == "manual_undo"
    assert "Ctrl+Z" in res_dirty["rollback_warning"]

    with pytest.raises(ExecutionError, match="retired"):
        rt._eda_live_rollback({"patch_id": "p_dirty_2"})
    assert design.instances["R1"].parameters["R"].value == "80 Ohm"

    # 3. Validation failure while pre_modified=True must NOT call revert_design()
    with pytest.raises(ExecutionError) as exc_info:
        rt._eda_live_run(
            {
                "mode": "live_patch",
                "cellview": "demo_lib:coupler:layout",
                "code": (
                    "def run(api, context):\n"
                    "    context['design'].instances['R1'].parameters['R'].value = '90 Ohm'\n"
                    "    return {'r': '90 Ohm'}\n"
                ),
                "validate_code": "def validate(api, context):\n    return {'status': 'failed'}\n",
                "patch_id": "p_dirty_fail_3",
            }
        )
    assert exc_info.value.evidence["partial_mutation_possible"] is True
    assert design.instances["R1"].parameters["R"].value == "90 Ohm"


def test_branch_design_save_conflict_and_validation_preserves_branch(monkeypatch) -> None:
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

    rt = _Runtime("de", "branch_slot")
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
    monkeypatch.setattr(rt, "_open_designs_map", lambda cvs=None: {})

    r1 = rt._eda_live_run(
        {
            "mode": "live_patch",
            "branch_name": "coupler_br",
            "code": "def run(api, context):\n    context['design'].instances['R1'].parameters['R'].value = '35 Ohm'\n    return {'r': '35 Ohm'}\n",
            "patch_id": "p_br_1",
        }
    )
    assert r1["rollback_mode"] == "manual_undo"
    assert r1["rollback_scope"] == "manual_undo"
    assert r1["branch_name"] == "coupler_br"
    assert source_saved["count"] == 0
    assert source_design.instances["R1"].parameters["R"].value == "50 Ohm"
    assert created_cells["coupler_br"]._saved == 1
    assert created_cells["coupler_br"]._closed == 1

    with pytest.raises(ExecutionError) as exc:
        rt._eda_live_run(
            {"branch_name": "coupler_br", "code": "raise AssertionError('must not run')"}
        )
    assert exc.value.code == "branch_conflict"
    assert created_cells["coupler_br"]._saved == 1
    with pytest.raises(ExecutionError) as exc:
        rt._eda_live_run(
            {
                "branch_name": "failed_branch",
                "code": "result = True",
                "validate_code": "return False",
                "save_policy": "auto_save",
            }
        )
    assert exc.value.evidence["partial_mutation_possible"] is True
    assert created_cells["failed_branch"]._saved == 0
    assert created_cells["failed_branch"]._closed == 0
    assert deleted_cells == []


def test_select_live_slot_prefers_session_pid_port_then_workspace() -> None:
    from ads_agent_bridge.runtime_adapter import AdsAdapter

    adapter = AdsAdapter()
    probed = [
        {
            "slot": "win_old",
            "reachable": True,
            "pid": 1001,
            "port": 8875,
            "workspace": "/ws/lna_wrk",
            "cellview": "lib:lna:layout",
            "started_at": "2026-11-28T01:00:00Z",
        },
        {
            "slot": "win_new",
            "reachable": True,
            "pid": 2002,
            "port": 8876,
            "workspace": "/ws/pa_wrk",
            "cellview": "lib:pa:schematic",
            "started_at": "2026-11-28T02:00:00Z",
        },
    ]
    assert (
        adapter._select_live_slot({"session": {"pid": 1001}}, {}, "de", probed=probed) == "win_old"
    )
    assert (
        adapter._select_live_slot({"session": {"port": 8876}}, {}, "de", probed=probed) == "win_new"
    )
    assert (
        adapter._select_live_slot({"workspace_or_project": "/ws/lna_wrk"}, {}, "de", probed=probed)
        == "win_old"
    )
    assert (
        adapter._select_live_slot({"slot": "explicit_slot"}, {}, "de", probed=probed)
        == "explicit_slot"
    )


def test_select_instance_respects_hpeesof_dir_on_fresh_zero_config_host(
    tmp_path, monkeypatch
) -> None:
    from ads_agent_bridge.config import select_instance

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

    monkeypatch.setenv("HPEESOF_DIR", str(ads2027))
    inst2 = select_instance()
    assert inst2.year == 2027
    assert inst2.product_version == "ADS 2027"


def test_ads_copy_solve_resource_keys_budget_and_progress(tmp_path: Path, monkeypatch) -> None:
    from ads_agent_bridge.native_program import _parse_ads_progress
    from ads_agent_bridge.runtime_adapter import AdsAdapter, build_runtime

    ws = tmp_path / "demo_wrk"
    ws.mkdir()
    (ws / "workspace.ads").write_text("", encoding="utf-8")

    req_solve = RequestEnvelope(
        target={"eda": "ads", "slot": "ads_live_slot", "workspace_or_project": str(ws)},
        operation="eda.copy_solve",
        payload={
            "patch_id": "patch_ads_1",
            "max_runtime_seconds": 2400,
            "stall_timeout_seconds": 600,
        },
        idempotency_key="ads-cs-1",
    )
    keys = AdsAdapter.resource_keys(req_solve)
    assert len(keys) == 1
    assert ":copy_solve:" in keys[0]
    assert keys[0].endswith(":patch_ads_1")
    assert f"ads:workspace:{os.path.normcase(str(ws.resolve()))}" not in keys
    assert "ads:session:ads_live_slot" not in keys

    captured_plans: list[dict] = []
    monkeypatch.setattr(
        "ads_agent_bridge.runtime_adapter.select_instance",
        lambda _i=None: SimpleNamespace(
            instance_id="ads2027", product_version="ADS 2027", year=2027
        ),
    )
    monkeypatch.setattr(
        "ads_agent_bridge.runtime_adapter.execute_native_program",
        lambda plan, **_kw: (
            captured_plans.append(plan)
            or {"program_result": {"ok": True}, "validation_result": {"status": "passed"}}
        ),
    )

    rt = build_runtime(tmp_path / "ledger.sqlite3")
    req_budget = RequestEnvelope(
        target={"eda": "ads", "workspace_or_project": str(ws)},
        operation="eda.copy_solve",
        payload={
            "patch_id": "patch_ads_budget",
            "code": "def run(api, context):\n    return {'ok': True}\n",
            "max_runtime_seconds": 2400,
            "stall_timeout_seconds": 600,
        },
        idempotency_key="ads-cs-2",
    )
    resp = rt.execute(req_budget)
    assert resp.ok is True
    assert resp.status == "completed"
    assert len(captured_plans) == 1
    assert captured_plans[0]["limits"]["timeout_seconds"] == 2400
    assert captured_plans[0]["limits"]["stall_timeout_seconds"] == 600
    assert captured_plans[0]["scope"]["artifacts"] == ["summary.json"]
    assert len(captured_plans[0]["scope"]["write_paths"]) == 2
    assert "isolated_runs" in captured_plans[0]["scope"]["write_paths"][0]
    assert captured_plans[0]["scope"]["write_paths"][1].endswith("artifacts")
    assert captured_plans[0]["transaction"]["promotion"] == "direct"
    assert captured_plans[0]["validation"]["program"] is None

    p_sp = _parse_ads_progress("Running hpeesofsim SP1 75.0%\n", "", "run")
    assert p_sp["phase"] == "simulating"
    assert "SP1" in p_sp["detail"]
    assert "75.0%" in p_sp["detail"]


def test_ads_helpers_progress_path_rewrite_and_dataset_summary(tmp_path: Path, monkeypatch) -> None:
    import json

    from ads_agent_bridge.helpers import AdsCopySolveHelpers, summarize_dataset_blocks
    from ads_agent_bridge.native_program import _rewrite_stage_paths, _tail_ads_solver_progress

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

    rewritten = _rewrite_stage_paths(
        {"ds": str(tmp_path / ".ads-native-stage-1" / "ws" / "data" / "a.ds")},
        [(str(tmp_path / ".ads-native-stage-1" / "ws"), str(tmp_path / "ws_patch_1"))],
    )
    assert rewritten["ds"] == str(tmp_path / "ws_patch_1" / "data" / "a.ds")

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
    from ads_agent_bridge.runtime_adapter import AdsAdapter

    dummy_inst = SimpleNamespace(install_root=str(tmp_path), product_version="2027")
    res_docs = sdk_docs.describe(dummy_inst, "run_schematic_sim", limit=5)
    assert res_docs["status"] in {"ready", "partial"}
    assert any(r["name"] == "run_schematic_sim" for r in res_docs["results"])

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

    manifest = AdsAdapter._scan_ads_workspace_manifest(
        str(ws), open_cellviews=["sample_lib:Amp:schematic"], limit=40
    )
    assert manifest["libraries"] == ["sample_lib"]
    assert manifest["cellviews"] == ["sample_lib:Amp:layout", "sample_lib:Amp:schematic"]
    assert manifest["open_cellviews"] == ["sample_lib:Amp:schematic"]
    assert manifest["truncated"] is False


def test_read_only_server_dispatch_allows_empty_admission_ticket() -> None:
    design = _FakeDesign()
    rt = _Runtime("de", "ro_empty_adm")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path="/tmp/fake_wrk"),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )
    empty_admission = {"store": "/tmp/ledger.sqlite3", "leases": []}
    info = rt._dispatch("session_info", {"admission": empty_admission})
    assert info["workspace"].endswith("fake_wrk")

    insp = rt._dispatch(
        "eda.inspect",
        {
            "code": "result = {'r': context['design'].instances['R1'].parameters['R'].value}",
            "admission": empty_admission,
        },
    )
    assert insp["result"] == {"r": "50 Ohm"}


def test_live_patch_accepts_normal_validate_dict_without_status_passed() -> None:
    design = _FakeDesign()
    rt = _Runtime("de", "flex_val")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path="/tmp/fake_wrk"),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )
    res = rt._eda_live_run(
        {
            "mode": "live_patch",
            "code": (
                "def run(api, context):\n"
                "    context['design'].instances['R1'].parameters['R'].value = '68 Ohm'\n"
                "    return {'r': '68 Ohm'}\n"
            ),
            "validate_code": (
                "def validate(api, context):\n"
                "    return {'checked': True, 'r': context['design'].instances['R1'].parameters['R'].value}\n"
            ),
            "patch_id": "p_flex_val",
        }
    )
    assert res["result"] == {"r": "68 Ohm"}
    assert res["validation_result"] == {"checked": True, "r": "68 Ohm"}
    assert design.instances["R1"].parameters["R"].value == "68 Ohm"


def test_ads_background_in_place_skips_copy_and_double_launch(tmp_path: Path, monkeypatch) -> None:
    import shutil

    from ads_agent_bridge import native_program
    from ads_agent_bridge.runtime_adapter import build_runtime

    ws = tmp_path / "live_wrk"
    ws.mkdir()
    (ws / "workspace.ads").write_text("", encoding="utf-8")
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "agent_home"))
    monkeypatch.setattr(
        "ads_agent_bridge.runtime_adapter.select_instance",
        lambda _i=None: SimpleNamespace(
            instance_id="ads2027", product_version="ADS 2027", year=2027
        ),
    )
    monkeypatch.setattr(
        native_program,
        "select_instance",
        lambda _i=None: SimpleNamespace(
            instance_id="ads2027",
            product_version="ADS 2027",
            year=2027,
            python_executable=sys.executable,
            install_root=str(tmp_path),
        ),
    )
    monkeypatch.setattr(
        shutil,
        "copytree",
        lambda *_a, **_kw: (_ for _ in ()).throw(AssertionError("copytree must not run in-place")),
    )
    monkeypatch.setattr(
        native_program,
        "workspace_fingerprint",
        lambda *_a, **_kw: (_ for _ in ()).throw(
            AssertionError("workspace_fingerprint must not run when source_fingerprints is empty")
        ),
    )
    worker_calls: list[dict] = []

    def _fake_run_program(*, context, **_kw):
        worker_calls.append(dict(context))
        art_dir = Path(context["artifact_root"])
        art_dir.mkdir(parents=True, exist_ok=True)
        return {"s21_db": 12.3}

    monkeypatch.setattr(native_program, "_run_program", _fake_run_program)

    rt = build_runtime(tmp_path / "ledger.sqlite3")
    req = RequestEnvelope(
        target={"eda": "ads", "workspace_or_project": str(ws)},
        operation="eda.copy_solve",
        payload={
            "patch_id": "patch_bg_inplace",
            "isolate_copy": False,
            "code": "def run(api, context):\n    return {'s21_db': 12.3}\n",
        },
        idempotency_key="ads-bg-inplace-1",
    )
    resp = rt.execute(req)
    assert resp.ok is True
    assert resp.data["in_place"] is True
    assert resp.data["workspace"] == str(ws.resolve())
    assert len(worker_calls) == 1
    assert worker_calls[0]["workspace"] == str(ws.resolve())
    assert not any(p.name.startswith("live_wrk_patch_") for p in tmp_path.iterdir())


@pytest.fixture
def save_runtime(tmp_path):
    design = _FakeDesign()
    design.library = SimpleNamespace(path=tmp_path)
    target = tmp_path / design.cell_name / design.view_name / "layout.oa"
    target.parent.mkdir(parents=True)
    target.write_text("before")
    state = {"dirty": False, "saves": 0, "runs": 0}

    def save():
        state["saves"] += 1
        target.write_text("after")
        os.utime(target, ns=(1_000_000_000, 1_000_000_000))
        state["dirty"] = False

    design.save_design = save
    design.state = state
    rt = _Runtime("de", "save_slot")
    rt.namespace["de"] = SimpleNamespace(
        workspace_is_open=lambda: True,
        active_workspace=lambda: SimpleNamespace(path=str(tmp_path)),
        db=SimpleNamespace(Transaction=_FakeTransaction),
    )
    rt.namespace["de_app"] = SimpleNamespace(
        current_window=lambda: object(),
        get_design_in_uu_from_window=lambda win: design,
    )
    rt.namespace["ael"] = SimpleNamespace(
        call=SimpleNamespace(
            de_get_design_context_from_name=lambda cv: cv,
            db_design_is_modified=lambda dc: state["dirty"],
        )
    )
    return rt, design, state


_MUTATE = """
d = context['design']
d.state['runs'] += 1
d.state['dirty'] = True
d.instances['R1'].parameters['R'].value = '99 Ohm'
result = True
"""


@pytest.mark.parametrize("policy", ["user_approval", "agent_decided", "auto_save"])
def test_live_save_policy_and_independent_observations(save_runtime, policy):
    rt, design, state = save_runtime
    result = rt._eda_live_run(
        {
            "code": _MUTATE,
            "save_policy": policy,
            "validate_code": "assert context['design'].state['saves'] == 0\nreturn {'ok': True}",
        }
    )
    saved = policy == "auto_save"
    assert state["runs"] == 1
    assert state["saves"] == int(saved)
    assert result["save_policy"] == policy
    assert result["save_result"] == ("saved" if saved else "not_saved")
    assert result["source_disk_state"] == ("changed" if saved else "unchanged")
    assert result["target_dirty"] is (not saved)
    assert result["pre_modified"] is False
    assert len(design._undo_stack) == 1


def test_save_failure_does_not_repeat_code(save_runtime):
    rt, design, state = save_runtime

    def fail():
        state["saves"] += 1
        raise OSError("disk full")

    design.save_design = fail
    result = rt._eda_live_run({"code": _MUTATE, "save_policy": "auto_save"})
    assert result["save_result"] == "failed"
    assert result["save_warning"] == "disk full"
    assert result["source_disk_state"] == "unchanged"
    assert result["target_dirty"] is True
    assert state["runs"] == state["saves"] == 1


@pytest.mark.parametrize(
    "validation", ["return {'ok': False}", "raise ValueError('bad validation')"]
)
def test_validation_failure_preserves_clean_design_mutation(save_runtime, validation):
    rt, design, state = save_runtime
    with pytest.raises(ExecutionError) as exc:
        rt._eda_live_run({"code": _MUTATE, "save_policy": "auto_save", "validate_code": validation})
    assert exc.value.evidence["partial_mutation_possible"] is True
    assert exc.value.evidence["save_result"] == "not_saved"
    assert exc.value.evidence["target_dirty"] is True
    assert exc.value.evidence["source_disk_state"] == "unchanged"
    assert design.instances["R1"].parameters["R"].value == "99 Ohm"
    assert state["saves"] == 0


def test_unknown_observations_and_dds_auto_save(save_runtime):
    rt, design, state = save_runtime
    del rt.namespace["ael"]
    del design.library
    result = rt._eda_live_run({"code": "result = True"})
    assert result["source_disk_state"] == "unknown"
    assert result["target_dirty"] is None
    rt.profile = "dds"
    result = rt._eda_live_run({"code": "result = True", "save_policy": "auto_save"})
    assert result["save_result"] == "not_saved"
    assert "DDS" in result["save_warning"]
    assert state["saves"] == 0
