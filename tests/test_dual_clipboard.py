"""Tests for dual-format clipboard (text/plain + Codex-mention HTML) in ADS Copy for AI."""

from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace

ADDON_DIR = Path(__file__).parents[1] / "src" / "ads_agent_bridge" / "addon" / "AdsAgentBridge"


def _load_addon_module(name: str):
    spec = importlib.util.spec_from_file_location(name, ADDON_DIR / f"{name.split('.')[-1]}.py")
    assert spec is not None and spec.loader is not None
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def test_build_copy_html_covers_mcp_resource_eda_escaping_and_opt_out(monkeypatch) -> None:
    ctx = _load_addon_module("ads_dual_clip.context")
    monkeypatch.delenv("EDA_COPY_HTML", raising=False)
    monkeypatch.delenv("EDA_MCP_SERVER_NAME", raising=False)

    mcp_link = (
        "[ADS · 功放匹配 · R1,C2]" "(mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)"
    )
    html = ctx.build_copy_html(mcp_link)
    assert html is not None
    assert 'resource-mention-resource-uri="eda://c/7f3a9c"' in html
    assert 'resource-mention-server="eda-bridge-runtime"' in html
    assert 'resource-mention-title="ADS · 功放匹配 · R1,C2"' in html
    assert f">{mcp_link}</span>" in html

    short_html = ctx.build_copy_html('[ADS · A<B>&"C" · R1](eda://c/abcdef)')
    assert short_html is not None
    assert 'resource-mention-title="ADS · A&lt;B&gt;&amp;&quot;C&quot; · R1"' in short_html

    assert ctx.build_copy_html("@eda-bridge-runtime:eda://c/7f3a9c") is None

    monkeypatch.setenv("EDA_COPY_HTML", "0")
    assert ctx.build_copy_html(mcp_link) is None


def test_context_ui_copy_uses_qmimedata_when_available(monkeypatch) -> None:
    class FakeMimeData:
        def __init__(self) -> None:
            self.text_val = ""
            self.html_val = ""

        def setText(self, val: str) -> None:
            self.text_val = val

        def setHtml(self, val: str) -> None:
            self.html_val = val

    class FakeClipboard:
        def __init__(self) -> None:
            self.text_val = ""
            self.mime: FakeMimeData | None = None

        def setText(self, val: str) -> None:
            self.text_val = val

        def setMimeData(self, mime: FakeMimeData) -> None:
            self.mime = mime

    clip = FakeClipboard()
    fake_app = SimpleNamespace(clipboard=lambda: clip)
    fake_qtwidgets = SimpleNamespace(QApplication=SimpleNamespace(instance=lambda: fake_app))
    fake_qtcore = SimpleNamespace(QMimeData=FakeMimeData)

    fake_pkg = types.ModuleType("PySide6")
    fake_pkg.QtWidgets = fake_qtwidgets  # type: ignore[attr-defined]
    fake_pkg.QtCore = fake_qtcore  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "PySide6", fake_pkg)
    monkeypatch.delenv("EDA_COPY_HTML", raising=False)
    monkeypatch.delenv("EDA_COPY_LINK_FORMAT", raising=False)

    pkg = types.ModuleType("ads_dual_pkg")
    pkg.__path__ = [str(ADDON_DIR)]  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "ads_dual_pkg", pkg)
    _load_addon_module("ads_dual_pkg.context")
    ui_mod = _load_addon_module("ads_dual_pkg.context_ui")

    ui = ui_mod.ContextUi("de", SimpleNamespace(set_ui_status=lambda _s: None))
    ui._copy(
        {
            "id": "7f3a9c",
            "label": "ADS · LNA_Stage1 · R1,C2",
            "markdown": "[ADS · LNA_Stage1 · R1,C2](eda://c/7f3a9c)",
        }
    )
    assert clip.mime is not None
    assert clip.mime.text_val == (
        "[ADS · LNA_Stage1 · R1,C2]" "(mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)"
    )
    assert 'resource-mention-resource-uri="eda://c/7f3a9c"' in clip.mime.html_val
    assert f">{clip.mime.text_val}</span>" in clip.mime.html_val
