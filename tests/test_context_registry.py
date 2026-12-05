from __future__ import annotations

import importlib.util
from pathlib import Path
from types import SimpleNamespace

import pytest

CONTEXT_PATH = (
    Path(__file__).parents[1]
    / "src"
    / "ads_agent_bridge"
    / "addon"
    / "AdsAgentBridge"
    / "context.py"
)
SPEC = importlib.util.spec_from_file_location("ads_agent_context_test", CONTEXT_PATH)
context = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(context)


class Design:
    lib_name = "demo_lib"
    cell_name = "amplifier"
    view_name = "schematic"

    def __init__(self):
        self.selected_objects = [SimpleNamespace(name="R1")]


class WorkspaceItem:
    def __init__(self, *, path="", kind="file", item_type=""):
        self.full_path_name = path
        self.name = Path(path).name if path else kind
        self.item_type = SimpleNamespace(name=item_type) if item_type else ""
        for name in ("workspace", "folder", "library", "cell", "view"):
            setattr(self, "is_" + name, name == kind)
        self.lib_name = "demo_lib" if kind in ("library", "cell", "view") else ""
        self.cell_name = "amp" if kind in ("cell", "view") else ""
        self.view_name = "schematic" if kind == "view" else ""


def test_design_capture_mints_persisted_context_ref_and_fingerprints(tmp_path: Path):
    registry = context.ContextRegistry(
        "de", slot="candidate", port=8875, contexts_directory=tmp_path
    )
    design = Design()

    first = registry.capture_design(design)
    design.selected_objects = [SimpleNamespace(name="R2"), SimpleNamespace(name="C1")]
    second = registry.capture_design(design)

    assert first["id"] != second["id"]
    assert second["schema"] == "eda.context-ref/v1"
    assert second["design_or_cellview"] == "demo_lib:amplifier:schematic"
    assert second["label"] == "ADS · amplifier · R2,C1"
    assert second["markdown"] == f"[ADS · amplifier · R2,C1](eda://c/{second['id']})"
    assert len(second["selection"]) == 2
    assert second["revision"]["kind"] == "cellview_fingerprint"
    assert second["revision"]["value"].startswith("sha256:")
    assert "token" not in str(second).lower()
    assert registry.get(second["markdown"])["id"] == second["id"]
    assert registry.get(second["uri"])["id"] == second["id"]


def test_workspace_tree_preserves_multi_select_items(tmp_path: Path):
    registry = context.ContextRegistry("de", slot="candidate", contexts_directory=tmp_path)
    items = [
        WorkspaceItem(path="C:/wrk/demo_wrk/networks", kind="folder"),
        WorkspaceItem(path="C:/wrk/demo_wrk/data/out.ds", item_type="DS"),
    ]

    captured = registry.capture_workspace_items(items, workspace_path="C:/wrk/demo_wrk")

    assert captured["scope"] == "selection"
    assert captured["editor"] == "workspace"
    assert captured["workspace_or_project"] == "C:/wrk/demo_wrk"
    assert len(captured["selection"]) == 2
    assert [i["kind"] for i in captured["selection"]] == ["folder", "dataset-ref"]
    assert captured["markdown"] == f"[ADS · demo_wrk · networks,out.ds](eda://c/{captured['id']})"


def test_summary_returns_only_latest_context_and_registry_bounds(tmp_path: Path):
    registry = context.ContextRegistry("de", slot="candidate", limit=4, contexts_directory=tmp_path)
    registry.capture_design(
        SimpleNamespace(
            lib_name="lib",
            cell_name="first",
            view_name="schematic",
            selected_objects=[],
        )
    )
    latest = registry.capture_design(
        SimpleNamespace(lib_name="lib", cell_name="second", view_name="layout", selected_objects=[])
    )

    summary = registry.summary()

    assert summary["count"] == 2
    assert summary["max_contexts"] == 4
    assert summary["latest"]["id"] == latest["id"]
    assert summary["latest"]["design_or_cellview"] == "lib:second:layout"
    assert summary["latest"]["editor"] == "layout"


def test_dds_empty_selection_and_page_formatting(tmp_path: Path):
    registry = context.ContextRegistry("dds", slot="candidate", contexts_directory=tmp_path)
    dds_file = SimpleNamespace(
        data_path="C:/wrk/demo_wrk/data/", name="report", selected_objects=[]
    )
    window = SimpleNamespace(current_page=SimpleNamespace(name="Main"))

    captured = registry.capture_dds(dds_file, window)

    assert captured["scope"] == "dds"
    assert captured["editor"] == "dds"
    assert captured["selection"] == []
    assert captured["markdown"] == f"[DDS · report.dds#Main](eda://c/{captured['id']})"


def test_invalid_context_id_raises_value_error(tmp_path: Path):
    registry = context.ContextRegistry("de", slot="slot-a", contexts_directory=tmp_path)
    with pytest.raises(ValueError, match="invalid context reference"):
        registry.get("not-a-valid-id!")


def test_selection_serialization_is_bounded(tmp_path: Path):
    registry = context.ContextRegistry("de", contexts_directory=tmp_path)
    design = Design()
    design.selected_objects = [SimpleNamespace(name=f"item-{index}") for index in range(80)]

    captured = registry.capture_design(design)

    assert len(captured["selection"]) == context.MAX_SELECTION_ITEMS
    assert "+78" in captured["label"]


def test_generic_selection_iterator_reads_only_one_item_past_the_bound(tmp_path: Path):
    registry = context.ContextRegistry("de", contexts_directory=tmp_path)
    design = Design()
    observed = []

    def selected_objects():
        for index in range(1000):
            observed.append(index)
            yield SimpleNamespace(name=f"item-{index}")

    design.selected_objects = selected_objects()
    captured = registry.capture_design(design)

    assert len(observed) == context.MAX_SELECTION_ITEMS + 1
    assert len(captured["selection"]) == context.MAX_SELECTION_ITEMS
