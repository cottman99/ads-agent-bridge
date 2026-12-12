from __future__ import annotations

import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from ads_agent_bridge.addon.AdsAgentBridge.context import ContextRegistry


def _load_server_runtime():
    if "PySide6" not in sys.modules:
        fake_qt = ModuleType("PySide6")
        fake_core = ModuleType("PySide6.QtCore")
        fake_core.QObject = object
        fake_core.QEvent = type("QEvent", (), {"Type": type("Type", (), {"User": 1000})})
        fake_core.QCoreApplication = type(
            "QCoreApplication", (), {"postEvent": staticmethod(lambda *a, **k: None)}
        )
        fake_widgets = ModuleType("PySide6.QtWidgets")
        fake_qt.QtCore = fake_core
        fake_qt.QtWidgets = fake_widgets
        sys.modules["PySide6"] = fake_qt
        sys.modules["PySide6.QtCore"] = fake_core
        sys.modules["PySide6.QtWidgets"] = fake_widgets
    from ads_agent_bridge.addon.AdsAgentBridge.server import _Runtime

    return _Runtime


class RectPlot:
    def __init__(self) -> None:
        self.name = "Plot1"
        self.title = "S21 / S11 Bandpass Response"
        self.is_deactivated = False
        self.traces = [
            Trace("Trace1", "dB(S(2,1))", markers=[TraceMarker("m1", "5.8 GHz", "-1.2 dB")]),
            Trace("Trace2", "dB(S(1,1))", markers=[]),
        ]


class Trace:
    def __init__(self, name: str, expression: str, *, markers: list | None = None) -> None:
        self.name = name
        self.expression = expression
        self.trace_type = "Linear"
        self.indep_axis = "X Axis"
        self.dep_axis = "Y Axis"
        self.markers = list(markers or [])


class TraceMarker:
    def __init__(self, name: str, indep_value: str, dep_value: str) -> None:
        self.name = name
        self.indep_value = indep_value
        self.dep_value = dep_value
        self.marker_type = "Normal"
        self.mode = "Normal"
        self.index = 42


class LineMarker:
    def __init__(self, name: str, indep_value: str, dep_values: list[str]) -> None:
        self.name = name
        self.indep_value = indep_value
        self.dep_values = dep_values


class Equation:
    def __init__(self, name: str, expression: str, status: str = "Valid") -> None:
        self.name = name
        self.expression = expression
        self.status = status
        self.is_deactivated = False


def test_capture_dds_serializes_dataset_and_rich_plot_trace_marker_equation(
    tmp_path: Path,
) -> None:
    dds_path = tmp_path / "bpf_5p8ghz.dds"
    dds_path.write_text("", encoding="utf-8")

    plot = RectPlot()
    trace = Trace("Trace3", "S(1,1)", markers=[TraceMarker("m2", "5.8 GHz", "0.12 / -45")])
    marker = TraceMarker("m1", "5.8 GHz", "-1.2 dB")
    lmarker = LineMarker("lm1", "5.8 GHz", ["-1.2 dB", "-21.5 dB"])
    eqn = Equation("Eqn1", "bw_3db = max(dB(S(2,1))) - 3")

    page = SimpleNamespace(
        name="S_Params",
        selected_objects=[plot, trace, marker, lmarker, eqn],
    )
    window = SimpleNamespace(current_page=page, name=str(dds_path))
    dds_file = SimpleNamespace(
        name=str(dds_path),
        default_dataset="bpf_5p8ghz",
        data_path=str(tmp_path / "data"),
        dataset_aliases={"ds1": "bpf_5p8ghz"},
        selected_objects=[],
    )

    reg = ContextRegistry("dds", contexts_directory=tmp_path / "ctx")
    rec = reg.capture_dds(dds_file, window=window)

    assert rec["scope"] == "dds"
    assert rec["editor"] == "dds"
    assert rec["dds"]["page"] == "S_Params"
    assert rec["dds"]["default_dataset"] == "bpf_5p8ghz"
    assert rec["dds"]["dataset_aliases"] == {"ds1": "bpf_5p8ghz"}

    by_name = {item["name"]: item for item in rec["selection"]}
    assert by_name["Plot1"]["title"] == "S21 / S11 Bandpass Response"
    assert by_name["Plot1"]["traces"][0]["expression"] == "dB(S(2,1))"
    assert by_name["Plot1"]["traces"][0]["markers"][0]["indep_value"] == "5.8 GHz"
    assert by_name["Trace3"]["expression"] == "S(1,1)"
    assert by_name["Trace3"]["trace_type"] == "Linear"
    assert by_name["Trace3"]["markers"][0]["name"] == "m2"
    assert by_name["m1"]["indep_value"] == "5.8 GHz"
    assert by_name["m1"]["dep_value"] == "-1.2 dB"
    assert by_name["m1"]["index"] == "42"
    assert by_name["lm1"]["dep_values"] == ["-1.2 dB", "-21.5 dB"]
    assert by_name["Eqn1"]["expression"] == "bw_3db = max(dB(S(2,1))) - 3"
    assert by_name["Eqn1"]["status"] == "Valid"


def test_dds_server_eda_inspect_populates_dds_context(tmp_path: Path) -> None:
    dds_path = str(tmp_path / "bpf_5p8ghz.dds")
    plot = RectPlot()
    page = SimpleNamespace(name="S_Params", selected_objects=[plot])
    dds_file = SimpleNamespace(
        name=dds_path,
        default_dataset="bpf_5p8ghz",
        pages=[page],
        selected_objects=[plot],
    )
    dds_mod = SimpleNamespace(get_dds_files=lambda: [dds_file])

    _Runtime = _load_server_runtime()
    srv = _Runtime("dds", "dds")
    srv.namespace = {"dds": dds_mod}
    code = (
        "def run(api, ctx):\n"
        "    return {\n"
        "        'dds_path': ctx['dds_path'],\n"
        "        'page': ctx['page'],\n"
        "        'default_dataset': ctx['default_dataset'],\n"
        "        'selected_count': len(ctx['selected_objects']),\n"
        "        'first_title': ctx['selected_objects'][0].title,\n"
        "    }\n"
    )
    out = srv._eda_live_run(
        {
            "mode": "inspect",
            "code": code,
            "expected_cellview": f"{dds_path}#S_Params",
        }
    )
    assert out["dds_path"] == dds_path
    assert out["page"] == "S_Params"
    assert out["default_dataset"] == "bpf_5p8ghz"
    payload = out["result"].get("result") or out["result"].get("value") or out["result"]
    assert payload["selected_count"] == 1
    assert payload["first_title"] == "S21 / S11 Bandpass Response"


@pytest.mark.parametrize("mode", ["inspect", "live_patch"])
def test_dds_never_substitutes_a_different_file_page_or_selection(tmp_path, mode):
    server = _load_server_runtime()("dds", "dds")
    from ads_agent_bridge.addon.AdsAgentBridge.server import ExecutionError

    def report(folder):
        page = SimpleNamespace(name="Empty", selected_objects=[])
        return SimpleNamespace(
            name=str(tmp_path / folder / "Report.dds"), pages=[page], selected_objects=[RectPlot()]
        )

    a, b = report("a"), report("b")
    server.namespace = {"dds": SimpleNamespace(get_dds_files=lambda: [a, b])}
    args = {
        "mode": mode,
        "code": "def run(api, ctx):\n    return {'n': len(ctx['selected_objects']), 'path': ctx['dds_path']}",
    }
    result = server._eda_live_run(dict(args, cellview=b.name + "#Empty"))
    assert result["result"] == {"n": 0, "path": b.name}
    for target in ("Report.dds#Empty", b.name + "#Gone", str(tmp_path / "Closed.dds")):
        with pytest.raises(ExecutionError, match="missing or ambiguous"):
            server._eda_live_run(dict(args, cellview=target))
    with pytest.raises(ExecutionError, match="selection changed"):
        server._eda_live_run(
            dict(args, cellview=b.name + "#Empty", expected_selection=[{"uid": 123}])
        )
    b.pages[0].selected_objects = [RectPlot()]
    with pytest.raises(ExecutionError, match="selection changed"):
        server._eda_live_run(dict(args, cellview=b.name + "#Empty", expected_selection=[]))
