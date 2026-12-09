"""Regression tests verifying every Copy-for-AI audit root cause (P0-1 through P1-10)."""

from __future__ import annotations

import importlib
import importlib.util
import os
import sys
import types
from pathlib import Path
from types import SimpleNamespace

import pytest

from ads_agent_bridge import addon_installer, bridge_client
from ads_agent_bridge.paths import data_dir

ADDON_DIR = Path(__file__).parents[1] / "src" / "ads_agent_bridge" / "addon" / "AdsAgentBridge"


# ---------------------------------------------------------------------------
# Minimal fake Qt & ADS SDK helpers matching real ADS 2025 U2 / 2026 U2 shapes
# ---------------------------------------------------------------------------


class _Signal:
    def __init__(self) -> None:
        self.callback = None

    def connect(self, callback) -> None:
        self.callback = callback

    def emit(self):
        assert self.callback is not None
        return self.callback()


class _Action:
    def __init__(self, text: str, callback=None, ui_callback=None) -> None:
        del ui_callback
        self._text = text
        self._menu = None
        self._object_name = ""
        self.shortcut = ""
        self.qt_shortcut = ""
        self.triggered = _Signal()
        if callback is not None:
            self.callback = callback

    def text(self) -> str:
        return self._text

    def menu(self):
        return self._menu

    def setObjectName(self, value: str) -> None:
        self._object_name = value

    def objectName(self) -> str:
        return self._object_name

    def setShortcut(self, value: str) -> None:
        self.qt_shortcut = value


class _Menu:
    def __init__(self, title: str = "") -> None:
        self._title = title
        self._object_name = ""
        self._actions: list[_Action] = []
        self._menu_action: _Action | None = None

    def title(self) -> str:
        return self._title

    def setObjectName(self, value: str) -> None:
        self._object_name = value

    def objectName(self) -> str:
        return self._object_name

    def actions(self) -> list[_Action]:
        return list(self._actions)

    def addAction(self, text: str) -> _Action:
        action = _Action(text)
        self._actions.append(action)
        return action

    def addMenu(self, title: str) -> _Menu:
        menu = _Menu(title)
        action = _Action(title)
        action._menu = menu
        menu._menu_action = action
        self._actions.append(action)
        return menu

    def menuAction(self) -> _Action | None:
        return self._menu_action

    def removeAction(self, action: _Action) -> None:
        if action in self._actions:
            self._actions.remove(action)

    # DE native Menu API compatibility
    def add_action(self, action: _Action) -> None:
        self._actions.append(action)

    def remove_action(self, action: _Action) -> None:
        self.removeAction(action)

    def find_action(self, text: str) -> _Action | None:
        return next((a for a in self._actions if a.text() == text), None)

    def find_menu(self, title: str) -> _Menu | None:
        for a in self._actions:
            if a.menu() is not None and a.text() == title:
                return a.menu()
        return None

    def add_menu(self, menu: _Menu) -> None:
        action = _Action(menu.title())
        action._menu = menu
        menu._menu_action = action
        self._actions.append(action)

    def remove_menu(self, menu: _Menu) -> None:
        for a in list(self._actions):
            if a.menu() is menu:
                self._actions.remove(a)


class _QMainWindow:
    def __init__(self, title: str = "") -> None:
        self._title = title
        self._menubar = _Menu()

    def windowTitle(self) -> str:
        return self._title

    def menuBar(self) -> _Menu:
        return self._menubar


class _FakeQtWidget:
    def __init__(
        self,
        class_name: str,
        *,
        object_name: str = "",
        parent: _FakeQtWidget | None = None,
        bases: tuple[str, ...] = (),
    ) -> None:
        self._class_name = class_name
        self._object_name = object_name
        self._parent = parent
        self._bases = (class_name, *bases)

    def metaObject(self):
        return SimpleNamespace(className=lambda: self._class_name)

    def objectName(self) -> str:
        return self._object_name

    def parentWidget(self):
        return self._parent

    def parent(self):
        return self._parent

    def inherits(self, name: str) -> bool:
        return name in self._bases


class _FakeLCVName:
    """Matches real ``keysight.ads.de.LCVName`` whose ``__repr__`` wraps ``design_name``."""

    def __init__(self, lib: str, cell: str, view: str) -> None:
        self.library_name = lib
        self.cell_name = cell
        self.view_name = view
        self.design_name = f"{lib}:{cell}:{view}"

    def __repr__(self) -> str:
        return f'<LCVName "{self.design_name}">'


class _FakeLayerId:
    """Matches real ``keysight.ads.de.db.LayerId`` (numeric ``layer`` and ``purpose``)."""

    def __init__(self, layer: int, purpose: int = 0) -> None:
        self.layer = layer
        self.purpose = purpose

    def __repr__(self) -> str:
        return f"<LayerId {self.layer}:{self.purpose}>"


class _FakeBoxF:
    def __init__(self, x1: float, y1: float, x2: float, y2: float) -> None:
        self.lower_left = SimpleNamespace(x=x1, y=y1)
        self.upper_right = SimpleNamespace(x=x2, y=y2)


class _FakeDdsRect:
    """Matches real ``keysight.ads.dds.Rect`` (``top <= bottom``, ``left <= right``)."""

    def __init__(self, *, left: int, top: int, right: int, bottom: int) -> None:
        self.left = left
        self.top = top
        self.right = right
        self.bottom = bottom


def _install_fake_keysight(monkeypatch, *, de=None, de_app=None, dds=None, dds_app=None) -> None:
    keysight = types.ModuleType("keysight")
    ads = types.ModuleType("keysight.ads")
    keysight.ads = ads
    monkeypatch.setitem(sys.modules, "keysight", keysight)
    monkeypatch.setitem(sys.modules, "keysight.ads", ads)
    if de is not None:
        ads.de = de
        monkeypatch.setitem(sys.modules, "keysight.ads.de", de)
        if de_app is not None:
            de.app = de_app
            monkeypatch.setitem(sys.modules, "keysight.ads.de.app", de_app)
    if dds is not None:
        ads.dds = dds
        monkeypatch.setitem(sys.modules, "keysight.ads.dds", dds)
        if dds_app is not None:
            dds.app = dds_app
            monkeypatch.setitem(sys.modules, "keysight.ads.dds.app", dds_app)


def _load_ui_and_context(
    monkeypatch,
    *,
    top_level_windows=None,
    clipboard=None,
    include_qtcore=True,
    active_window_fn=None,
):
    class _FakeMimeData:
        def __init__(self) -> None:
            self.text_val = ""
            self.html_val = ""

        def setText(self, val: str) -> None:
            self.text_val = val

        def setHtml(self, val: str) -> None:
            self.html_val = val

    class _FakeClipboard:
        def __init__(self) -> None:
            self.text_val = ""
            self.mime = None

        def setText(self, val: str) -> None:
            self.text_val = val

        def setMimeData(self, mime) -> None:
            self.mime = mime
            self.text_val = mime.text_val

        def text(self) -> str:
            return self.text_val

    clip = clipboard if clipboard is not None else _FakeClipboard()
    windows_ref = top_level_windows if top_level_windows is not None else []
    app_inst = SimpleNamespace(
        clipboard=lambda: clip,
        topLevelWidgets=lambda: list(windows_ref),
        activeWindow=(active_window_fn if active_window_fn is not None else (lambda: None)),
    )
    qtwidgets = SimpleNamespace(
        QApplication=SimpleNamespace(instance=lambda: app_inst),
        QMainWindow=_QMainWindow,
    )
    pyside = types.ModuleType("PySide6")
    pyside.QtWidgets = qtwidgets
    if include_qtcore:
        pyside.QtCore = SimpleNamespace(QMimeData=_FakeMimeData)
    monkeypatch.setitem(sys.modules, "PySide6", pyside)

    pkg_name = f"ads_audit_pkg_{os.getpid()}_{id(monkeypatch)}"
    pkg = types.ModuleType(pkg_name)
    pkg.__path__ = [str(ADDON_DIR)]
    monkeypatch.setitem(sys.modules, pkg_name, pkg)

    ctx_spec = importlib.util.spec_from_file_location(
        f"{pkg_name}.context", ADDON_DIR / "context.py"
    )
    assert ctx_spec and ctx_spec.loader
    ctx_mod = importlib.util.module_from_spec(ctx_spec)
    monkeypatch.setitem(sys.modules, f"{pkg_name}.context", ctx_mod)
    ctx_spec.loader.exec_module(ctx_mod)

    ui_spec = importlib.util.spec_from_file_location(
        f"{pkg_name}.context_ui", ADDON_DIR / "context_ui.py"
    )
    assert ui_spec and ui_spec.loader
    ui_mod = importlib.util.module_from_spec(ui_spec)
    monkeypatch.setitem(sys.modules, f"{pkg_name}.context_ui", ui_mod)
    ui_spec.loader.exec_module(ui_mod)
    return ctx_mod, ui_mod, clip


# ---------------------------------------------------------------------------
# P0-1: ADS 2025 Update 2 DE startup & DDS menu compatibility
# ---------------------------------------------------------------------------


def test_p0_1_ads2025_u2_de_startup_and_design_capture_without_2026_apis(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("ADS_AGENT_HOST_TAG", raising=False)
    ctx_mod, ui_mod, clip = _load_ui_and_context(monkeypatch)

    popups: dict[str, object] = {}
    win_callbacks: list[object] = []
    unregistered: list[object] = []

    class _Ads2025App:
        def add_popup_callback(self, cb, name: str) -> None:
            popups[name] = cb

        def remove_popup_callback(self, name: str) -> None:
            popups.pop(name, None)

        # Intentionally NO add_main_popup_callback / remove_main_popup_callback!

    de = types.ModuleType("keysight.ads.de")
    de.workspace_is_open = lambda: True
    de.active_workspace = lambda: SimpleNamespace(path=str(tmp_path))

    de_app = types.ModuleType("keysight.ads.de.app")
    de_app.Application = _Ads2025App
    de_app.WindowType = SimpleNamespace(SCHEMATIC_WINDOW=1, LAYOUT_WINDOW=2, SYMBOL_WINDOW=3)
    de_app.Action = _Action
    de_app.Menu = _Menu
    de_app.DesignWindowChange = SimpleNamespace(
        OPENED="OPENED", CLOSED="CLOSED", SAVED_AS="SAVED_AS", PUSHED="PUSHED", POPPED="POPPED"
    )
    de_app.register_design_window_callback = lambda cb: win_callbacks.append(cb) or "dw-tok"
    de_app.unregister_design_window_callback = lambda tok: unregistered.append(tok)
    # Intentionally NO get_design_in_uu_from_window and NO experimental.selected_workspace_items!
    _install_fake_keysight(monkeypatch, de=de, de_app=de_app)

    registry = ctx_mod.ContextRegistry("de", slot="ads2025", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("de", registry)
    ui.setup()

    assert ui.status()["state"] == "ready"
    assert ui.status()["surfaces"] == {
        "design-window": "available",
        "workspace-tree": "unavailable",
    }
    assert ui_mod.DE_POPUP_CALLBACK in popups
    assert len(win_callbacks) == 1

    win = SimpleNamespace(window_type=de_app.WindowType.SCHEMATIC_WINDOW)
    top_design = SimpleNamespace(
        lib_name="demo", cell_name="TopCell", view_name="schematic", selected_objects=[]
    )
    sub_design = SimpleNamespace(
        lib_name="demo", cell_name="SubBlock", view_name="schematic", selected_objects=[]
    )

    # Simulate window opened -> Copy for AI captures top_design on ADS 2025 U2
    win_callbacks[0](top_design, win, de_app.DesignWindowChange.OPENED)
    popup = _Menu()
    popups[ui_mod.DE_POPUP_CALLBACK](popup, win)
    action = popup.find_action("Copy for AI")
    assert action is not None
    action.callback(action, win)
    assert registry.list()[0]["design_or_cellview"] == "demo:TopCell:schematic"
    assert clip.text_val

    # Simulate pushed-in hierarchy -> Copy for AI captures pushed sub-design
    win_callbacks[0](sub_design, win, de_app.DesignWindowChange.PUSHED)
    action.callback(action, win)
    assert registry.list()[0]["design_or_cellview"] == "demo:SubBlock:schematic"

    # Simulate closed window -> entry forgotten; stop unregisters callback
    win_callbacks[0](sub_design, win, de_app.DesignWindowChange.CLOSED)
    assert registry.resolve_window_design(win) is None
    ui.stop()
    assert unregistered == ["dw-tok"]


def test_p0_1_ads2025_u2_dds_falls_back_to_get_pyside2_main_window(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx_mod, ui_mod, _clip = _load_ui_and_context(monkeypatch)
    mw = _QMainWindow("legacy.dds")
    registered: dict[str, object] = {}

    dds = types.ModuleType("keysight.ads.dds")
    dds_app = types.ModuleType("keysight.ads.dds.app")
    dds_app.register_window_callback = lambda cb: registered.setdefault("window", cb)
    dds_app.register_popup_callback = lambda cb: registered.setdefault("popup", cb)
    dds_app.unregister_window_callback = lambda _t: None
    dds_app.unregister_popup_callback = lambda _t: None
    dds_app.WindowChange = SimpleNamespace(OPENED="opened", CLOSED="closed")
    # ADS 2025 U2 exposes ONLY get_pyside2_main_window (not get_pyside_main_window)
    dds_app.get_pyside2_main_window = lambda _win: mw
    _install_fake_keysight(monkeypatch, dds=dds, dds_app=dds_app)

    registry = ctx_mod.ContextRegistry("dds", slot="ads2025", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("dds", registry)
    ui.setup()

    dds_file = SimpleNamespace(name="legacy.dds", data_path="", selected_objects=[])
    win = SimpleNamespace(current_page=SimpleNamespace(name="page 1", selected_objects=[]))
    registered["window"](dds_file, win, dds_app.WindowChange.OPENED)

    menu_action = mw.menuBar().find_action(ui_mod.MENU_NAME)
    assert menu_action is not None
    assert menu_action.menu().objectName() == ui_mod.QT_MENU_OBJECT_NAME
    ui.stop()
    assert mw.menuBar().find_action(ui_mod.MENU_NAME) is None


# ---------------------------------------------------------------------------
# P0-2: DDS multi-page selection bleed
# ---------------------------------------------------------------------------


def test_p0_2_dds_multipage_selection_prefers_current_page_and_does_not_bleed(
    tmp_path: Path,
) -> None:
    from ads_agent_bridge.addon.AdsAgentBridge.context import ContextRegistry

    plot_p1 = SimpleNamespace(name="PlotPage1", title="S11")
    plot_p2 = SimpleNamespace(name="PlotPage2", title="S21")
    dds_file = SimpleNamespace(
        name=str(tmp_path / "amp.dds"),
        data_path="",
        selected_objects=[plot_p1, plot_p2],
    )
    reg = ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)

    # Page 2 has only plot_p2 selected -> plot_p1 from page 1 must NOT bleed in
    win_p2 = SimpleNamespace(current_page=SimpleNamespace(name="Page2", selected_objects=[plot_p2]))
    ref_p2 = reg.capture_dds(dds_file, win_p2)
    assert [item["name"] for item in ref_p2["selection"]] == ["PlotPage2"]

    # Page 3 has EMPTY selection -> must stay empty (not fall back to dds_file.selected_objects!)
    win_p3 = SimpleNamespace(current_page=SimpleNamespace(name="Page3", selected_objects=[]))
    ref_p3 = reg.capture_dds(dds_file, win_p3)
    assert ref_p3["selection"] == []

    # When window is None -> falls back to dds_file.selected_objects
    ref_no_win = reg.capture_dds(dds_file, None)
    assert [item["name"] for item in ref_no_win["selection"]] == ["PlotPage1", "PlotPage2"]


# ---------------------------------------------------------------------------
# P0-3: DDS multi-window / duplicate-title / pre-existing windows & teardown
# ---------------------------------------------------------------------------


def test_p0_3_dds_duplicate_title_preexisting_windows_and_clean_teardown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mw1 = _QMainWindow("report.dds")
    mw2 = _QMainWindow("report.dds")
    top_level: list[_QMainWindow] = [mw1]
    ctx_mod, ui_mod, _clip = _load_ui_and_context(monkeypatch, top_level_windows=top_level)

    win1 = SimpleNamespace(
        title="report.dds", current_page=SimpleNamespace(name="Page1", selected_objects=[])
    )
    win2 = SimpleNamespace(
        title="report.dds", current_page=SimpleNamespace(name="Page2", selected_objects=[])
    )
    dds_file = SimpleNamespace(
        name=str(tmp_path / "report.dds"),
        data_path="",
        windows=[win1],
        selected_objects=[],
    )

    registered: dict[str, object] = {}
    dds = types.ModuleType("keysight.ads.dds")
    dds.get_dds_files = lambda: [dds_file]
    dds_app = types.ModuleType("keysight.ads.dds.app")
    dds_app.register_window_callback = lambda cb: registered.setdefault("window", cb)
    dds_app.register_popup_callback = lambda cb: registered.setdefault("popup", cb)
    dds_app.unregister_window_callback = lambda _t: None
    dds_app.unregister_popup_callback = lambda _t: None
    dds_app.WindowChange = SimpleNamespace(OPENED="opened", CLOSED="closed")
    # Simulate Keysight's real bug: get_pyside_main_window ALWAYS returns mw1 on duplicate title!
    dds_app.get_pyside_main_window = lambda _w: mw1
    _install_fake_keysight(monkeypatch, dds=dds, dds_app=dds_app)

    registry = ctx_mod.ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("dds", registry)
    ui.setup()

    # Pre-existing window mw1 got menu during _setup_dds()!
    mw1_menus = [
        a
        for a in mw1.menuBar().actions()
        if a.menu() and a.menu().objectName() == ui_mod.QT_MENU_OBJECT_NAME
    ]
    assert len(mw1_menus) == 1

    # Second window opens with SAME title "report.dds"
    top_level.append(mw2)
    dds_file.windows.append(win2)
    registered["window"](dds_file, win2, dds_app.WindowChange.OPENED)

    mw1_menus = [
        a
        for a in mw1.menuBar().actions()
        if a.menu() and a.menu().objectName() == ui_mod.QT_MENU_OBJECT_NAME
    ]
    mw2_menus = [
        a
        for a in mw2.menuBar().actions()
        if a.menu() and a.menu().objectName() == ui_mod.QT_MENU_OBJECT_NAME
    ]
    assert len(mw1_menus) == 1
    assert len(mw2_menus) == 1

    # Triggering mw1 captures Page1, triggering mw2 captures Page2 (no misbinding!)
    mw1_menus[0].menu().find_action("Copy for AI").triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page1")
    mw2_menus[0].menu().find_action("Copy for AI").triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page2")

    # Duplicate OPENED event for same window does NOT duplicate menu
    registered["window"](dds_file, win2, dds_app.WindowChange.OPENED)
    assert (
        len(
            [
                a
                for a in mw2.menuBar().actions()
                if a.menu() and a.menu().objectName() == ui_mod.QT_MENU_OBJECT_NAME
            ]
        )
        == 1
    )

    # Clean teardown removes menus from both windows
    ui.stop()
    assert mw1.menuBar().actions() == []
    assert mw2.menuBar().actions() == []


def test_p0_3_de_stop_removes_tools_ads_agent_menu(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx_mod, ui_mod, _clip = _load_ui_and_context(monkeypatch)
    de = types.ModuleType("keysight.ads.de")
    de_app = types.ModuleType("keysight.ads.de.app")
    de_app.Application = lambda: SimpleNamespace(
        add_popup_callback=lambda *_a: None,
        remove_popup_callback=lambda *_a: None,
    )
    de_app.WindowType = SimpleNamespace(SCHEMATIC_WINDOW=1, LAYOUT_WINDOW=2, SYMBOL_WINDOW=3)
    de_app.Action = _Action
    de_app.Menu = _Menu
    _install_fake_keysight(monkeypatch, de=de, de_app=de_app)

    registry = ctx_mod.ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("de", registry)
    ui.setup()

    menubar = _Menu()
    tools = _Menu("Tools")
    menubar.add_menu(tools)
    win_def = SimpleNamespace(window_type=de_app.WindowType.SCHEMATIC_WINDOW, menubar=menubar)
    ui.generate_de_menu(None, win_def)
    assert tools.find_menu(ui_mod.MENU_NAME) is not None

    ui.stop()
    assert tools.find_menu(ui_mod.MENU_NAME) is None


# ---------------------------------------------------------------------------
# P0-4: DE Main Window popup widget filtering
# ---------------------------------------------------------------------------


def test_p0_4_de_main_popup_only_injects_on_workspace_tree_widgets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ctx_mod, ui_mod, _clip = _load_ui_and_context(monkeypatch)
    main_popups: dict[str, object] = {}

    de = types.ModuleType("keysight.ads.de")
    de.workspace_is_open = lambda: True
    de.active_workspace = lambda: SimpleNamespace(path=str(tmp_path))

    item = SimpleNamespace(
        full_path_name=str(tmp_path / "data" / "out.ds"),
        name="out.ds",
        item_type=SimpleNamespace(name="DS"),
        is_workspace=False,
        is_folder=False,
        is_library=False,
        is_cell=False,
        is_view=False,
        lib_name="",
        cell_name="",
        view_name="",
    )
    de_app = types.ModuleType("keysight.ads.de.app")
    de_app.Application = lambda: SimpleNamespace(
        add_popup_callback=lambda *_a: None,
        remove_popup_callback=lambda *_a: None,
        add_main_popup_callback=lambda cb, name: main_popups.__setitem__(name, cb),
        remove_main_popup_callback=lambda name: main_popups.pop(name, None),
    )
    de_app.WindowType = SimpleNamespace(SCHEMATIC_WINDOW=1, LAYOUT_WINDOW=2, SYMBOL_WINDOW=3)
    de_app.Action = _Action
    de_app.Menu = _Menu
    de_app.experimental = SimpleNamespace(selected_workspace_items=lambda: [item])
    _install_fake_keysight(monkeypatch, de=de, de_app=de_app)

    registry = ctx_mod.ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("de", registry)
    ui.setup()
    cb = main_popups[ui_mod.DE_MAIN_POPUP_CALLBACK]

    # Unrelated main-window widgets MUST NOT get "Copy for AI"
    toolbar = _FakeQtWidget("QToolBar", object_name="mainToolBar")
    tabbar = _FakeQtWidget("QTabBar", object_name="workspaceTabs")
    dock = _FakeQtWidget("QDockWidget", object_name="statusDock")
    header = _FakeQtWidget("QHeaderView", object_name="treeHeader")
    console = _FakeQtWidget("QPlainTextEdit", object_name="messageLog")
    console_vp = _FakeQtWidget("QWidget", object_name="qt_scrollarea_viewport", parent=console)
    log_dock = _FakeQtWidget("QDockWidget", object_name="MessageLogDock")
    log_tree = _FakeQtWidget(
        "QTreeView", object_name="logTree", parent=log_dock, bases=("QAbstractItemView",)
    )

    for bad_widget in (toolbar, tabbar, dock, header, console, console_vp, log_tree):
        m = _Menu()
        cb(m, bad_widget)
        assert m.actions() == [], (
            f"unexpected Copy for AI injected on {bad_widget._class_name}/{bad_widget._object_name}"
        )

    # Folder / Library View tree AND its viewport MUST get "Copy for AI"
    folder_tree = _FakeQtWidget(
        "FolderTreeView", object_name="folderViewTree", bases=("QTreeView", "QAbstractItemView")
    )
    folder_vp = _FakeQtWidget("QWidget", object_name="qt_scrollarea_viewport", parent=folder_tree)
    for good_widget in (folder_tree, folder_vp):
        m = _Menu()
        cb(m, good_widget)
        assert [a.text() for a in m.actions()] == ["Copy for AI"]


# ---------------------------------------------------------------------------
# P0-5: DDS file path resolution & server.py window forwarding / _dds_state
# ---------------------------------------------------------------------------


def test_p0_5_dds_path_never_fabricates_and_resolves_real_paths(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ads_agent_bridge.addon.AdsAgentBridge.context import ContextRegistry, _dds_path

    # 1. External unrelated data_path MUST NOT fabricate "D:/report.dds"
    ext_file = SimpleNamespace(
        name="report.dds", data_path="D:/external_datasets", selected_objects=[]
    )
    assert _dds_path(ext_file) == ""
    reg = ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)
    win = SimpleNamespace(current_page=SimpleNamespace(name="Main", selected_objects=[]))
    ref_ext = reg.capture_dds(ext_file, win)
    assert ref_ext["workspace_or_project"] == ""
    assert ref_ext["label"] == "DDS · report.dds#Main"

    # 2. Default relative data_path "./data" MUST NOT produce "." workspace_or_project
    rel_file = SimpleNamespace(name="report", data_path="./data", selected_objects=[])
    assert _dds_path(rel_file) == ""
    ref_rel = reg.capture_dds(rel_file, win)
    assert ref_rel["workspace_or_project"] == ""
    assert ref_rel["label"] == "DDS · report.dds#Main"

    # 3. Unsaved DDS files MUST NOT fabricate ".dds" or bogus paths
    for unsaved_name in ("", "Untitled 1", "untitled.dds"):
        unsaved = SimpleNamespace(
            name=unsaved_name, data_path=str(tmp_path / "data"), selected_objects=[]
        )
        assert _dds_path(unsaved) == ""
        ref_u = reg.capture_dds(unsaved, win)
        assert ref_u["workspace_or_project"] == ""

    # 4. Real .dds file on disk resolved cleanly from workspace/data sibling
    wrk = tmp_path / "demo_wrk"
    (wrk / "data").mkdir(parents=True)
    real_dds = wrk / "report.dds"
    real_dds.write_text("DDS_CONTENT", encoding="utf-8")
    real_file = SimpleNamespace(name="report.dds", data_path=str(wrk / "data"), selected_objects=[])
    assert Path(_dds_path(real_file)) == real_dds
    ref_real = reg.capture_dds(real_file, win)
    assert Path(ref_real["workspace_or_project"]) == wrk
    assert f"size:{len('DDS_CONTENT')}" in ref_real["revision"]["value"]

    # 5. Absolute dds_file.name wins even with unrelated data_path
    abs_file = SimpleNamespace(name=str(real_dds), data_path="D:/unrelated", selected_objects=[])
    assert Path(_dds_path(abs_file)) == real_dds


def test_p0_5_server_capture_dds_passes_window_and_dds_state_uses_dds_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_addon_session_commands import load_server

    server = load_server(monkeypatch)
    wrk = tmp_path / "demo_wrk"
    (wrk / "data").mkdir(parents=True)
    real_dds = wrk / "amp.dds"
    real_dds.write_text("DDS", encoding="utf-8")

    p1_obj = SimpleNamespace(name="Plot1")
    p2_obj = SimpleNamespace(name="Plot2")
    win = SimpleNamespace(current_page=SimpleNamespace(name="SParams", selected_objects=[p2_obj]))
    dds_file = SimpleNamespace(
        name="amp.dds",
        data_path=str(wrk / "data"),
        windows=[win],
        selected_objects=[p1_obj, p2_obj],
    )

    rt = server._Runtime.__new__(server._Runtime)
    rt.profile = "dds"
    rt.slot = "unit"
    rt.namespace = {"dds": SimpleNamespace(get_dds_files=lambda: [dds_file])}
    rt.contexts = server.ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)

    state = rt._dds_state("full")
    assert state["open_files"][0]["path"] == str(real_dds)

    captured = rt._dispatch("context_capture_dds_file", {"path": str(real_dds)})
    assert captured["design_or_cellview"].endswith("#SParams")
    assert [i["name"] for i in captured["selection"]] == ["Plot2"]
    assert server._same_path("", str(real_dds)) is False


# ---------------------------------------------------------------------------
# P0-6: Non-package import enables Codex HTML + execution_kernel + clean qtpy fallback
# ---------------------------------------------------------------------------


def test_p0_6_non_package_import_enables_codex_html_and_handles_missing_qtcore(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class _Mime:
        def __init__(self) -> None:
            self.t = ""
            self.h = ""

        def setText(self, v: str) -> None:
            self.t = v

        def setHtml(self, v: str) -> None:
            self.h = v

    class _Clip:
        def __init__(self) -> None:
            self.mime = None

        def setMimeData(self, m) -> None:
            self.mime = m

    clip = _Clip()
    pyside = types.ModuleType("PySide6")
    pyside.QtWidgets = SimpleNamespace(
        QApplication=SimpleNamespace(instance=lambda: SimpleNamespace(clipboard=lambda: clip))
    )
    pyside.QtCore = SimpleNamespace(QMimeData=_Mime)
    monkeypatch.setitem(sys.modules, "PySide6", pyside)
    monkeypatch.delenv("EDA_COPY_HTML", raising=False)
    monkeypatch.delenv("EDA_COPY_LINK_FORMAT", raising=False)
    monkeypatch.syspath_prepend(str(ADDON_DIR))
    monkeypatch.delitem(sys.modules, "context", raising=False)
    monkeypatch.delitem(sys.modules, "context_ui", raising=False)

    # Import as top-level non-package module (exactly how ADS addon entrypoint loads it!)
    ui_mod = importlib.import_module("context_ui")
    html = ui_mod.build_copy_html(
        "[ADS · Amp · R1](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F7f3a9c)"
    )
    assert html is not None
    assert 'resource-mention-resource-uri="eda://c/7f3a9c"' in html

    ui = ui_mod.ContextUi("de", SimpleNamespace(set_ui_status=lambda _s: None))
    ui._copy(
        {"id": "7f3a9c", "label": "ADS · Amp · R1", "markdown": "[ADS · Amp · R1](eda://c/7f3a9c)"}
    )
    assert clip.mime is not None
    assert 'resource-mention-resource-uri="eda://c/7f3a9c"' in clip.mime.h

    # Now verify Qt fallback does NOT crash when PySide6 lacks QtCore and qtpy is absent
    pyside_no_core = types.ModuleType("PySide6")
    pyside_no_core.QtWidgets = SimpleNamespace(QApplication=SimpleNamespace(instance=lambda: None))
    monkeypatch.setitem(sys.modules, "PySide6", pyside_no_core)
    monkeypatch.setitem(sys.modules, "PySide2", None)
    monkeypatch.setitem(sys.modules, "qtpy", None)
    spec = importlib.util.spec_from_file_location(
        "context_ui_no_qtcore_test", ADDON_DIR / "context_ui.py"
    )
    assert spec and spec.loader
    mod_no_core = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod_no_core)
    assert mod_no_core.QtWidgets is pyside_no_core.QtWidgets
    assert mod_no_core.QtCore is None


def test_p0_6_server_non_package_import_falls_back_to_vendored_execution_kernel(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "state"))
    addon_installer.install_addon(tmp_path / "config", ("de",))
    installed_dir = data_dir() / "addons" / addon_installer.ADDON_NAME

    pyside = types.ModuleType("PySide6")
    pyside.QtCore = SimpleNamespace(QObject=object, QTimer=object)
    pyside.QtWidgets = SimpleNamespace(QApplication=SimpleNamespace(instance=lambda: None))
    monkeypatch.setitem(sys.modules, "PySide6", pyside)
    # Block eda_bridge_runtime to simulate real ADS embedded Python!
    monkeypatch.setitem(sys.modules, "eda_bridge_runtime", None)
    monkeypatch.setitem(sys.modules, "eda_bridge_runtime.admission", None)
    monkeypatch.setitem(sys.modules, "eda_bridge_runtime.errors", None)
    monkeypatch.setitem(sys.modules, "eda_bridge_runtime.python_execution", None)
    monkeypatch.syspath_prepend(str(installed_dir))
    for name in ("server", "context", "contracts", "execution_kernel"):
        monkeypatch.delitem(sys.modules, name, raising=False)

    srv_mod = importlib.import_module("server")
    assert callable(srv_mod.assert_admission)
    assert callable(srv_mod.execute_python)


# ---------------------------------------------------------------------------
# P1-7: Real ADS SDK object serialization & editor detection
# ---------------------------------------------------------------------------


def test_p1_7_real_ads_sdk_object_serialization_and_editor_detection(tmp_path: Path) -> None:
    from ads_agent_bridge.addon.AdsAgentBridge.context import (
        ContextRegistry,
        _editor_from_design,
        _selection_summary,
    )

    class _FakeLppDb:
        def find_item_by_layer_id(self, lid: _FakeLayerId):
            if lid.layer == 1 and lid.purpose == 0:
                return SimpleNamespace(
                    layer_purpose="cond:drawing", layer_name="cond", purpose_name="drawing"
                )
            if lid.layer == 2 and lid.purpose == 5:
                return SimpleNamespace(layer_purpose="", layer_name="cond2", purpose_name="pin")
            return None

    class Instance:
        def __init__(self) -> None:
            self.name = "R1"
            self.master_lcv_name = _FakeLCVName("ads_rflib", "R", "symbol")
            self.bbox = _FakeBoxF(0.0, 0.0, 10.0, 5.0)

    class Polygon:
        def __init__(self) -> None:
            self.layer = 1  # raw int like real ADS Shape.layer!
            self.purpose = 0
            self.layer_id = _FakeLayerId(1, 0)
            self.net = SimpleNamespace(name="RF_IN")
            self.bbox = _FakeBoxF(1.0, 2.0, 11.0, 12.0)

    class Pin:
        def __init__(self) -> None:
            self.name = ""
            self.term_name = "P1"
            self.snap_layer_id = _FakeLayerId(2, 5)
            self.net = SimpleNamespace(name="RF_IN")

        def get_pinfig_bbox(self):
            return _FakeBoxF(0.0, 1.0, 2.0, 3.0)

    class AttrDisplay:
        def __init__(self) -> None:
            self.text_string = "VDD_3V3"
            self.layer_id = _FakeLayerId(1, 0)
            self.bbox = _FakeBoxF(5.0, 5.0, 8.0, 6.0)

    class InstPin:
        def __init__(self) -> None:
            self.inst_pin_id = "R1.1"
            self.instance = Instance()
            self.net = SimpleNamespace(name="NET_A")
            self.bbox = _FakeBoxF(0.0, 0.0, 1.0, 1.0)

        def get_snap_layer_id(self):
            return _FakeLayerId(1, 0)

    class Interconnect:
        """Real CompositeObject exposes geometry/layer via ``master_object``."""

        def __init__(self) -> None:
            self.name = "IC1"
            self.master_object = Polygon()

    design = SimpleNamespace(
        lib_name="rf_lib",
        cell_name="match",
        view_name="em_model",  # custom view name with is_layout=True!
        is_layout=True,
        is_schematic=False,
        is_symbol=False,
        library=SimpleNamespace(lpp_db=_FakeLppDb(), is_read_only=True),
        selected_objects=[Instance(), Polygon(), Pin(), AttrDisplay(), InstPin(), Interconnect()],
        instances={"R1": Instance()},
        shapes=[Polygon()],
        nets={},
    )

    assert _editor_from_design(design, "em_model") == "layout"

    reg = ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    ref = reg.capture_design(design)
    assert ref["editor"] == "layout"
    assert ref["is_read_only"] is True

    by_kind = {item["kind"]: item for item in ref["selection"]}
    assert by_kind["instance"]["component"] == "ads_rflib:R:symbol"
    assert "<LCVName" not in by_kind["instance"]["component"]
    assert by_kind["polygon"]["layer"] == "cond:drawing"
    assert by_kind["pin"]["name"] == "P1"
    assert by_kind["pin"]["term"] == "P1"
    assert by_kind["pin"]["layer"] == "cond2:pin"
    assert by_kind["pin"]["bbox_uu"] == [0.0, 1.0, 2.0, 3.0]
    assert by_kind["attrdisplay"]["name"] == "VDD_3V3"
    assert by_kind["instpin"]["name"] == "R1.1"
    assert by_kind["instpin"]["instance"] == "R1"
    assert by_kind["instpin"]["component"] == "ads_rflib:R:symbol"
    assert by_kind["instpin"]["layer"] == "cond:drawing"
    assert by_kind["interconnect"]["layer"] == "cond:drawing"
    assert by_kind["interconnect"]["bbox_uu"] == [1.0, 2.0, 11.0, 12.0]

    # DDS Rect (top < bottom), DDS Text.string, and DDS BaseObject.uid
    class Text:
        def __init__(self) -> None:
            self.name = ""
            self.string = "Gain = 15 dB"
            self.uid = 7
            self.bbox = _FakeDdsRect(left=50, top=100, right=250, bottom=180)

    class RectPlot:
        def __init__(self) -> None:
            self.name = ""
            self.title = ""
            self.uid = 42
            self.bbox = _FakeDdsRect(left=100, top=200, right=600, bottom=500)

    dds_summary = _selection_summary([Text(), RectPlot()])
    assert dds_summary["items"][0]["name"] == "Gain = 15 dB"
    assert dds_summary["items"][0]["bbox_uu"] == [50.0, 100.0, 250.0, 180.0]
    assert dds_summary["items"][1]["name"] == "rectplot_42"
    assert dds_summary["items"][1]["uid"] == 42
    assert dds_summary["bbox_uu"] == [50.0, 100.0, 600.0, 500.0]


# ---------------------------------------------------------------------------
# P1-8: Lazy streaming iterators & bounded fingerprint closing blind spots
# ---------------------------------------------------------------------------


def test_p1_8_lazy_iterators_and_bounded_fingerprint_detects_bbox_pin_text_edits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from ads_agent_bridge.addon.AdsAgentBridge.context import (
        FP_MAX_TOTAL_PARAMS,
        ContextRegistry,
        compute_cellview_fingerprint,
    )

    param_reads = {"count": 0}

    class _CountingParam:
        def __init__(self, val: str) -> None:
            self._val = val

        @property
        def value(self) -> str:
            param_reads["count"] += 1
            return self._val

    class _HeavyInst:
        def __init__(self, idx: int) -> None:
            self.name = f"R{idx}"
            self.master_lcv_name = _FakeLCVName("ads_rflib", "R", "symbol")
            self.parameters = {f"P{j}": _CountingParam(str(j)) for j in range(40)}
            self.bbox = _FakeBoxF(0.0, 0.0, 1.0, 1.0)

    class _StreamingDesign:
        def __init__(self) -> None:
            self._impl = object()
            self.lib_name = "demo"
            self.cell_name = "big"
            self.view_name = "layout"
            self.bbox = _FakeBoxF(0.0, 0.0, 100.0, 100.0)
            self._sel = [SimpleNamespace(name=f"S{i}") for i in range(500)]
            self._insts = [_HeavyInst(i) for i in range(400)]
            self._shapes = [SimpleNamespace(text_string="REV1", bbox=_FakeBoxF(0, 0, 1, 1))]
            self._nets = [SimpleNamespace(name="RF_IN")]
            self._pins = [
                SimpleNamespace(
                    name="P1", term_name="RF_IN", get_pinfig_bbox=lambda: _FakeBoxF(0, 0, 1, 1)
                )
            ]

        @property
        def selected_objects(self):
            raise AssertionError("eager design.selected_objects must not be called")

        @property
        def instances(self):
            raise AssertionError("eager design.instances must not be called")

        @property
        def nets(self):
            raise AssertionError("eager design.nets must not be called")

        @property
        def shapes(self):
            return iter(self._shapes)

        def get_net_iter(self):
            return iter(self._nets)

        def get_pin_iter(self):
            return iter(self._pins)

    fake_db_uu = types.ModuleType("keysight.ads.de.db_uu")
    fake_db_uu.SelectedObjectIter = lambda d: iter(d._sel)
    fake_db_uu.InstanceIter = lambda d: iter(d._insts)
    fake_db_uu.NetIter = lambda d: iter(d._nets)
    fake_de = types.ModuleType("keysight.ads.de")
    fake_de.db_uu = fake_db_uu
    fake_de.workspace_is_open = lambda: False
    _install_fake_keysight(monkeypatch, de=fake_de)
    monkeypatch.setitem(sys.modules, "keysight.ads.de.db_uu", fake_db_uu)

    design = _StreamingDesign()
    reg = ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    ref = reg.capture_design(design)
    assert len(ref["selection"]) == 50
    assert param_reads["count"] <= FP_MAX_TOTAL_PARAMS

    fp0 = compute_cellview_fingerprint(design)
    # 1. Design bbox change detected
    design.bbox = _FakeBoxF(0.0, 0.0, 200.0, 100.0)
    fp_bbox = compute_cellview_fingerprint(design)
    assert fp_bbox != fp0
    # 2. Text shape string edit detected
    design._shapes[0].text_string = "REV2"
    fp_text = compute_cellview_fingerprint(design)
    assert fp_text != fp_bbox
    # 3. Pin rename detected
    design._pins[0].term_name = "RF_OUT"
    fp_pin = compute_cellview_fingerprint(design)
    assert fp_pin != fp_text


# ---------------------------------------------------------------------------
# P1-9: Clipboard failure honesty, retry, and CF_HTML formatting
# ---------------------------------------------------------------------------


def test_p1_9_clipboard_failure_reports_error_and_does_not_claim_copied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    class _FailingClipboard:
        def setText(self, _text: str) -> None:
            raise RuntimeError("clipboard locked")

        def setMimeData(self, _mime) -> None:
            raise RuntimeError("clipboard locked")

    ctx_mod, ui_mod, _clip = _load_ui_and_context(monkeypatch, clipboard=_FailingClipboard())
    monkeypatch.setattr(ui_mod, "_copy_to_win32_clipboard", lambda *_a, **_kw: False)

    reg = ctx_mod.ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("de", reg)
    ref = {"id": "7f3a9c", "label": "ADS · Amp", "markdown": "[ADS · Amp](eda://c/7f3a9c)"}
    ui._copy(ref)

    out = capsys.readouterr().out
    assert "ADS Agent context copied" not in out
    assert "clipboard copy failed" in out
    assert ui.status()["state"] == "error"
    assert ui.status()["last_error"] == "clipboard copy failed"

    # Now Win32 fallback succeeds -> recovers cleanly and clears _last_error (P1-10)
    monkeypatch.setattr(ui_mod, "_copy_to_win32_clipboard", lambda *_a, **_kw: True)
    ui._copy(ref)
    out2 = capsys.readouterr().out
    assert "ADS Agent context copied:" in out2
    assert ui.status()["state"] == "ready"
    assert ui.status()["last_error"] is None

    # Validate CF_HTML byte offsets
    cf = ui_mod._build_win32_cf_html("<span>hello</span>")
    decoded = cf.rstrip(b"\x00").decode("utf-8")
    assert "Version:0.9" in decoded
    assert "<!--StartFragment--><span>hello</span><!--EndFragment-->" in decoded


# ---------------------------------------------------------------------------
# P1-10: Hardening — _last_error clear, opt-in shortcut, MAIN_WINDOW fallback,
#        socket timeout, PID-keyed sessions, atomic installer, sys.path.append
# ---------------------------------------------------------------------------


def test_p1_10_hardening_shortcut_main_window_fallback_socket_timeout_and_hygiene(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_addon_session_commands import load_server

    # 1. Opt-in shortcut (default empty, applied when ADS_AGENT_COPY_SHORTCUT set)
    ctx_mod, ui_mod, _clip = _load_ui_and_context(monkeypatch)
    de = types.ModuleType("keysight.ads.de")
    de_app = types.ModuleType("keysight.ads.de.app")
    de_app.Application = lambda: SimpleNamespace(
        add_popup_callback=lambda *_a: None, remove_popup_callback=lambda *_a: None
    )
    de_app.WindowType = SimpleNamespace(
        MAIN_WINDOW=0, SCHEMATIC_WINDOW=1, LAYOUT_WINDOW=2, SYMBOL_WINDOW=3
    )
    de_app.Action = _Action
    de_app.Menu = _Menu
    _install_fake_keysight(monkeypatch, de=de, de_app=de_app)

    reg = ctx_mod.ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("de", reg)
    ui.setup()

    menubar = _Menu()
    tools = _Menu("Tools")
    menubar.add_menu(tools)
    win_def = SimpleNamespace(window_type=de_app.WindowType.SCHEMATIC_WINDOW, menubar=menubar)

    monkeypatch.delenv("ADS_AGENT_COPY_SHORTCUT", raising=False)
    ui.generate_de_menu(None, win_def)
    assert tools.find_menu(ui_mod.MENU_NAME).find_action("Copy for AI").shortcut == ""

    monkeypatch.setenv("ADS_AGENT_COPY_SHORTCUT", "Ctrl+Shift+Y")
    ui.generate_de_menu(None, win_def)
    assert tools.find_menu(ui_mod.MENU_NAME).find_action("Copy for AI").shortcut == "Ctrl+Shift+Y"

    # 2. _guard clears _last_error when a later action succeeds
    bad = ui._guard(lambda: (_ for _ in ()).throw(RuntimeError("transient")))
    good = ui._guard(lambda: "ok")
    assert bad() is None
    assert ui.status()["state"] == "error"
    assert good() == "ok"
    assert ui.status()["state"] == "ready"
    assert ui.status()["last_error"] is None

    # 3. server.py MAIN_WINDOW active-window fallback & PID-keyed session path & socket timeout
    server = load_server(monkeypatch)
    session_file = server._session_path("demo", "de")
    assert session_file.name == f"session-demo-de-{os.getpid()}.json"

    design = SimpleNamespace(
        lib_name="lib", cell_name="Amp", view_name="schematic", selected_objects=[]
    )
    main_win = SimpleNamespace(window_type=de_app.WindowType.MAIN_WINDOW)
    sch_win = SimpleNamespace(window_type=de_app.WindowType.SCHEMATIC_WINDOW, is_valid=lambda: True)

    rt = server._Runtime.__new__(server._Runtime)
    rt.profile = "de"
    rt.slot = "unit"
    rt.contexts = server.ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    rt.namespace = {
        "de_app": SimpleNamespace(
            WindowType=de_app.WindowType,
            current_window=lambda: main_win,
            get_design_in_uu_from_window=lambda w: design if w is sch_win else None,
            find_windows_by_type=lambda wt: (
                [sch_win] if wt == de_app.WindowType.SCHEMATIC_WINDOW else []
            ),
        )
    }
    captured = rt._context_capture_active_design()
    assert captured["design_or_cellview"] == "lib:Amp:schematic"

    # Verify _handle calls conn.settimeout(5.0)
    timeouts: list[float] = []

    class _FakeConn:
        def __init__(self) -> None:
            self.sent = b""

        def __enter__(self):
            return self

        def __exit__(self, *_a):
            return False

        def settimeout(self, val: float) -> None:
            timeouts.append(val)

        def recv(self, _n: int) -> bytes:
            return b""

        def sendall(self, data: bytes) -> None:
            self.sent += data

    srv = server.BridgeServer("de")
    srv._handle(_FakeConn())
    assert timeouts == [5.0]

    # 4. bridge_client.select_session supports PID disambiguation
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "client_home"))
    rt_dir = tmp_path / "client_home" / "runtime"
    rt_dir.mkdir(parents=True)
    my_pid = os.getpid()
    (rt_dir / f"session-dup-de-{my_pid}.json").write_text(
        f'{{"slot": "dup", "profile": "de", "host": "127.0.0.1", "port": 8875, "token": "t1", "pid": {my_pid}}}',
        encoding="utf-8",
    )
    assert bridge_client.select_session("dup", "de", pid=my_pid)["token"] == "t1"

    # 5. addon_installer clears stale .pyc for updated modules too & entrypoints use sys.path.append
    monkeypatch.setenv("ADS_AGENT_HOME", str(tmp_path / "install_home"))
    addon_dir = data_dir() / "addons" / addon_installer.ADDON_NAME
    pycache = addon_dir / "__pycache__"
    pycache.mkdir(parents=True)
    stale_pyc = pycache / "context.cpython-312.pyc"
    stale_pyc.write_bytes(b"stale")
    addon_installer.install_addon(tmp_path / "cfg", ("de", "dds"))
    assert not stale_pyc.exists()

    for entry in ("de_entrypoint.py", "dds_entrypoint.py"):
        text = (ADDON_DIR / entry).read_text(encoding="utf-8")
        assert "sys.path.append(str(_MODULE_DIR))" in text
        assert "sys.path.insert(0" not in text


# ---------------------------------------------------------------------------
# Codex joint review regressions:
#   1. Pre-existing duplicate-title DDS windows must never cross-wire menus
#   2. Server _select_dds_window() must check exact widget identity in Pass 1
#      across ALL windows before falling back to title matching in Pass 2
# ---------------------------------------------------------------------------


def test_codex_review_1_preexisting_duplicate_title_dds_uses_direct_qwidget_first(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mw1 = _QMainWindow("report.dds")
    mw2 = _QMainWindow("report.dds")
    # Reversed topLevelWidgets order relative to dds_file.windows!
    top_level = [mw2, mw1]
    ctx_mod, ui_mod, _clip = _load_ui_and_context(monkeypatch, top_level_windows=top_level)

    win1 = SimpleNamespace(
        title="report.dds",
        qwidget=mw1,
        current_page=SimpleNamespace(name="Page1", selected_objects=[]),
    )
    win2 = SimpleNamespace(
        title="report.dds",
        qwidget=mw2,
        current_page=SimpleNamespace(name="Page2", selected_objects=[]),
    )
    dds_file = SimpleNamespace(
        name=str(tmp_path / "report.dds"),
        data_path="",
        windows=[win1, win2],
        selected_objects=[],
    )

    dds = types.ModuleType("keysight.ads.dds")
    dds.get_dds_files = lambda: [dds_file]
    dds_app = types.ModuleType("keysight.ads.dds.app")
    dds_app.register_window_callback = lambda cb: cb
    dds_app.register_popup_callback = lambda cb: cb
    dds_app.unregister_window_callback = lambda _t: None
    dds_app.unregister_popup_callback = lambda _t: None
    dds_app.WindowChange = SimpleNamespace(OPENED="opened", CLOSED="closed")
    # Broken SDK helper always returns mw2 for both windows
    dds_app.get_pyside_main_window = lambda _w: mw2
    _install_fake_keysight(monkeypatch, dds=dds, dds_app=dds_app)

    registry = ctx_mod.ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("dds", registry)
    ui.setup()

    mw1_action = mw1.menuBar().find_action(ui_mod.MENU_NAME).menu().find_action("Copy for AI")
    mw2_action = mw2.menuBar().find_action(ui_mod.MENU_NAME).menu().find_action("Copy for AI")

    mw1_action.triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page1")
    mw2_action.triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page2")

    ui.stop()
    assert mw1.menuBar().actions() == []
    assert mw2.menuBar().actions() == []


def test_codex_review_1_preexisting_duplicate_title_dds_ambiguous_resolves_at_click_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    mw1 = _QMainWindow("report.dds")
    mw2 = _QMainWindow("report.dds")
    # Reversed topLevelWidgets order relative to dds_file.windows!
    top_level = [mw2, mw1]
    active_state: dict[str, object] = {"qt": None, "dds": None}
    ctx_mod, ui_mod, _clip = _load_ui_and_context(
        monkeypatch,
        top_level_windows=top_level,
        active_window_fn=lambda: active_state["qt"],
    )

    # Simulate Keysight ADS 2026's real Window.qwidget returning the SAME mw2 for both windows!
    win1 = SimpleNamespace(
        title="report.dds",
        qwidget=mw2,
        current_page=SimpleNamespace(name="Page1", selected_objects=[]),
    )
    win2 = SimpleNamespace(
        title="report.dds",
        qwidget=mw2,
        current_page=SimpleNamespace(name="Page2", selected_objects=[]),
    )
    dds_file = SimpleNamespace(
        name=str(tmp_path / "report.dds"),
        data_path="",
        windows=[win1, win2],
        selected_objects=[],
    )

    registered: dict[str, object] = {}
    dds = types.ModuleType("keysight.ads.dds")
    dds.get_dds_files = lambda: [dds_file]
    dds_app = types.ModuleType("keysight.ads.dds.app")
    dds_app.register_window_callback = lambda cb: registered.setdefault("window", cb)
    dds_app.register_popup_callback = lambda cb: registered.setdefault("popup", cb)
    dds_app.unregister_window_callback = lambda _t: None
    dds_app.unregister_popup_callback = lambda _t: None
    dds_app.WindowChange = SimpleNamespace(OPENED="opened", CLOSED="closed")
    dds_app.get_pyside_main_window = lambda _w: mw2
    dds_app.current_window = lambda: active_state["dds"]
    _install_fake_keysight(monkeypatch, dds=dds, dds_app=dds_app)

    registry = ctx_mod.ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)
    ui = ui_mod.ContextUi("dds", registry)
    ui.setup()

    mw1_action = mw1.menuBar().find_action(ui_mod.MENU_NAME).menu().find_action("Copy for AI")
    mw2_action = mw2.menuBar().find_action(ui_mod.MENU_NAME).menu().find_action("Copy for AI")
    assert mw1_action is not None
    assert mw2_action is not None

    # 1. Without any disambiguating signal, clicking must NOT silently capture the wrong window.
    mw1_action.triggered.emit()
    assert registry.list() == []
    assert ui.status()["state"] == "error"
    assert "multiple DDS windows share this title" in str(ui.status()["last_error"])

    # 2. When active window identity is live at click time, each menubar resolves its own window.
    active_state["qt"] = mw1
    active_state["dds"] = win1
    mw1_action.triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page1")
    assert ui.status()["state"] == "ready"

    active_state["qt"] = mw2
    active_state["dds"] = win2
    mw2_action.triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page2")

    # 3. Clicking inactive mw1 while mw2 is active does NOT cross-capture win2.
    mw1_action.triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page1")

    # 4. Closing win1 leaves only win2; mw2 resolves win2 cleanly even without activeWindow.
    active_state["qt"] = None
    active_state["dds"] = None
    top_level.remove(mw1)
    dds_file.windows.remove(win1)
    registered["window"](dds_file, win1, dds_app.WindowChange.CLOSED)
    mw2_action.triggered.emit()
    assert registry.list()[0]["design_or_cellview"].endswith("#Page2")

    ui.stop()
    assert mw1.menuBar().actions() == []
    assert mw2.menuBar().actions() == []


def test_codex_review_2_server_select_dds_window_checks_identity_pass_before_title_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.test_addon_session_commands import load_server

    server = load_server(monkeypatch)
    wrk = tmp_path / "demo_wrk"
    (wrk / "data").mkdir(parents=True)
    real_dds = wrk / "report.dds"
    real_dds.write_text("DDS", encoding="utf-8")

    mw1 = _QMainWindow("report.dds")
    mw2 = _QMainWindow("report.dds")
    active_ref: dict[str, object] = {"win": mw2}
    fake_app = SimpleNamespace(activeWindow=lambda: active_ref["win"])
    monkeypatch.setattr(
        server.QtWidgets,
        "QApplication",
        SimpleNamespace(instance=lambda: fake_app),
    )

    p1_obj = SimpleNamespace(name="PlotPage1")
    p2_obj = SimpleNamespace(name="PlotPage2")
    win1 = SimpleNamespace(
        title="report.dds",
        qwidget=mw1,
        current_page=SimpleNamespace(name="Page1", selected_objects=[p1_obj]),
    )
    win2 = SimpleNamespace(
        title="report.dds",
        qwidget=mw2,
        current_page=SimpleNamespace(name="Page2", selected_objects=[p2_obj]),
    )
    dds_file = SimpleNamespace(
        name="report.dds",
        data_path=str(wrk / "data"),
        windows=[win1, win2],
        selected_objects=[p1_obj, p2_obj],
    )

    rt = server._Runtime.__new__(server._Runtime)
    rt.profile = "dds"
    rt.slot = "unit"
    rt.namespace = {"dds": SimpleNamespace(get_dds_files=lambda: [dds_file])}
    rt.contexts = server.ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)

    # Pass 1 exact widget identity MUST beat Window 1's duplicate title!
    assert rt._select_dds_window(dds_file) is win2
    captured = rt._dispatch("context_capture_dds_file", {"path": str(real_dds)})
    assert captured["design_or_cellview"].endswith("#Page2")
    assert [item["name"] for item in captured["selection"]] == ["PlotPage2"]

    # Raising qwidget property on win1 (like real ADS 2026) must NOT block Pass 1 match on win2.
    class _BrokenQWidgetWin:
        title = "report.dds"
        current_page = SimpleNamespace(name="Page1", selected_objects=[p1_obj])

        @property
        def qwidget(self):
            raise ValueError("The window does not have an associated QMainWindow.")

    dds_file_raising = SimpleNamespace(
        name="report.dds",
        data_path=str(wrk / "data"),
        windows=[_BrokenQWidgetWin(), win2],
        selected_objects=[],
    )
    assert rt._select_dds_window(dds_file_raising) is win2

    # Pass 2 title fallback works when Pass 1 finds no exact widget-identity match.
    win_other = SimpleNamespace(title="other.dds")
    win_titled = SimpleNamespace(title="report.dds")
    dds_file_title_only = SimpleNamespace(windows=[win_other, win_titled])
    assert rt._select_dds_window(dds_file_title_only) is win_titled
