from __future__ import annotations

import importlib.util
import sys
import types
from pathlib import Path
from types import SimpleNamespace

ADDON_DIR = Path(__file__).parents[1] / "src" / "ads_agent_bridge" / "addon" / "AdsAgentBridge"


class Signal:
    def __init__(self):
        self.callback = None

    def connect(self, callback):
        self.callback = callback

    def emit(self):
        assert self.callback is not None
        return self.callback()


class Action:
    def __init__(self, text, callback=None, icon=None):
        del icon
        self._text = text
        self._menu = None
        self._object_name = ""
        self.triggered = Signal()
        if callback is not None:
            self.callback = callback

    def text(self):
        return self._text

    def menu(self):
        return self._menu

    def setObjectName(self, value):
        self._object_name = value

    def objectName(self):
        return self._object_name


class Menu:
    def __init__(self, title=""):
        self._title = title
        self._object_name = ""
        self._actions = []

    def title(self):
        return self._title

    def setObjectName(self, value):
        self._object_name = value

    def objectName(self):
        return self._object_name

    def actions(self):
        return list(self._actions)

    def addAction(self, text):
        action = Action(text)
        self._actions.append(action)
        return action

    def addMenu(self, title):
        menu = Menu(title)
        action = Action(title)
        action._menu = menu
        menu._menu_action = action
        self._actions.append(action)
        return menu

    def menuAction(self):
        return self._menu_action

    def removeAction(self, action):
        if action in self._actions:
            self._actions.remove(action)

    # DE native menu compatibility.
    def add_action(self, action):
        self._actions.append(action)

    def remove_action(self, action):
        self.removeAction(action)

    def find_action(self, text):
        return next((action for action in self._actions if action.text() == text), None)

    def find_menu(self, title):
        for action in self._actions:
            if action.menu() is not None and action.text() == title:
                return action.menu()
        return None

    def add_menu(self, menu):
        action = Action(menu.title())
        action._menu = menu
        self._actions.append(action)


class MainWindow:
    def __init__(self):
        self.menubar = Menu()

    def menuBar(self):
        return self.menubar


class Clipboard:
    def __init__(self):
        self.text = ""

    def setText(self, text):
        self.text = text


def _load_modules(monkeypatch):
    clipboard = Clipboard()
    qtwidgets = SimpleNamespace(
        QApplication=SimpleNamespace(instance=lambda: SimpleNamespace(clipboard=lambda: clipboard))
    )
    pyside = types.ModuleType("PySide6")
    pyside.QtWidgets = qtwidgets
    monkeypatch.setitem(sys.modules, "PySide6", pyside)

    context_spec = importlib.util.spec_from_file_location(
        "context_ui_test_context", ADDON_DIR / "context.py"
    )
    context_module = importlib.util.module_from_spec(context_spec)
    assert context_spec.loader is not None
    context_spec.loader.exec_module(context_module)

    ui_spec = importlib.util.spec_from_file_location(
        "context_ui_under_test", ADDON_DIR / "context_ui.py"
    )
    ui_module = importlib.util.module_from_spec(ui_spec)
    assert ui_spec.loader is not None
    ui_spec.loader.exec_module(ui_module)
    return context_module, ui_module, clipboard


def _keysight_modules(monkeypatch, de=None, de_app=None, dds=None, dds_app=None):
    keysight = types.ModuleType("keysight")
    ads = types.ModuleType("keysight.ads")
    keysight.ads = ads
    monkeypatch.setitem(sys.modules, "keysight", keysight)
    monkeypatch.setitem(sys.modules, "keysight.ads", ads)
    if de is not None:
        ads.de = de
        monkeypatch.setitem(sys.modules, "keysight.ads.de", de)
        de.app = de_app
        monkeypatch.setitem(sys.modules, "keysight.ads.de.app", de_app)
    if dds is not None:
        ads.dds = dds
        monkeypatch.setitem(sys.modules, "keysight.ads.dds", dds)
        dds.app = dds_app
        monkeypatch.setitem(sys.modules, "keysight.ads.dds.app", dds_app)


def test_de_exposes_only_copy_for_ai_and_captures_tree_and_design_selection(
    tmp_path: Path, monkeypatch
):
    monkeypatch.delenv("ADS_AGENT_HOST_TAG", raising=False)
    context, context_ui, clipboard = _load_modules(monkeypatch)
    application = SimpleNamespace(
        popup={},
        main_popup={},
        add_popup_callback=lambda callback, name: application.popup.__setitem__(name, callback),
        add_main_popup_callback=lambda callback, name: application.main_popup.__setitem__(
            name, callback
        ),
        remove_popup_callback=lambda name: application.popup.pop(name, None),
        remove_main_popup_callback=lambda name: application.main_popup.pop(name, None),
    )
    selected = [
        SimpleNamespace(
            full_path_name="C:/demo_wrk/data/out.ds",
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
        ),
        SimpleNamespace(
            full_path_name="C:/demo_wrk/demo_lib/amp/schematic",
            name="schematic",
            item_type=SimpleNamespace(name="VIEW"),
            is_workspace=False,
            is_folder=False,
            is_library=False,
            is_cell=False,
            is_view=True,
            lib_name="demo_lib",
            cell_name="amp",
            view_name="schematic",
        ),
    ]
    design = SimpleNamespace(
        lib_name="demo_lib",
        cell_name="LNA_Stage1",
        view_name="schematic",
        selected_objects=[SimpleNamespace(name="R1", master_lcv_name="ads_rflib:R:symbol")],
    )
    de = types.ModuleType("keysight.ads.de")
    de.workspace_is_open = lambda: True
    de.active_workspace = lambda: SimpleNamespace(path="C:/demo_wrk")
    de_app = types.ModuleType("keysight.ads.de.app")
    de_app.Application = lambda: application
    de_app.WindowType = SimpleNamespace(SCHEMATIC_WINDOW=1, LAYOUT_WINDOW=2, SYMBOL_WINDOW=3)
    de_app.Action = Action
    de_app.Menu = Menu
    de_app.experimental = SimpleNamespace(selected_workspace_items=lambda: selected)
    de_app.get_design_in_uu_from_window = lambda window: window.design
    _keysight_modules(monkeypatch, de=de, de_app=de_app)

    registry = context.ContextRegistry("de", slot="unit", contexts_directory=tmp_path)
    ui = context_ui.ContextUi("de", registry)
    ui.setup()

    assert context_ui.ACTION_NAME == "Copy for AI"
    assert context_ui.DE_POPUP_CALLBACK in application.popup
    assert context_ui.DE_MAIN_POPUP_CALLBACK in application.main_popup

    # Workspace tree popup has ONLY ONE action: "Copy for AI"
    tree_popup = Menu()
    application.main_popup[context_ui.DE_MAIN_POPUP_CALLBACK](tree_popup, object())
    assert [a.text() for a in tree_popup.actions()] == ["Copy for AI"]
    tree_popup.find_action("Copy for AI").triggered.emit()
    captured_tree = registry.list()[0]
    assert len(captured_tree["selection"]) == 2
    assert captured_tree["markdown"].startswith("[ADS · demo_wrk · out.ds,amp](eda://c/")
    assert clipboard.text == context.format_copy_link(captured_tree["id"], captured_tree["label"])
    assert clipboard.text.startswith(
        "[ADS · demo_wrk · out.ds,amp](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F"
    )
    assert context.extract_context_id(clipboard.text) == captured_tree["id"]
    assert (
        context.extract_context_id(f"@eda-bridge-runtime:eda://c/{captured_tree['id']}")
        == captured_tree["id"]
    )

    # Design popup has ONLY ONE action: "Copy for AI"
    design_popup = Menu()
    win = SimpleNamespace(window_type=de_app.WindowType.SCHEMATIC_WINDOW, design=design)
    application.popup[context_ui.DE_POPUP_CALLBACK](design_popup, win)
    assert [a.text() for a in design_popup.actions()] == ["Copy for AI"]
    design_action = design_popup.find_action("Copy for AI")
    design_action.callback(design_action, win)
    captured_design = registry.list()[0]
    assert captured_design["markdown"].startswith("[ADS · LNA_Stage1 · R1](eda://c/")
    assert clipboard.text == context.format_copy_link(
        captured_design["id"], captured_design["label"]
    )
    assert clipboard.text.startswith(
        "[ADS · LNA_Stage1 · R1](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F"
    )

    ui.stop()
    assert application.popup == {}
    assert application.main_popup == {}


def test_dds_popup_exposes_only_copy_for_ai_and_unregisters_callbacks(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("ADS_AGENT_HOST_TAG", raising=False)
    context, context_ui, clipboard = _load_modules(monkeypatch)
    registered = {}
    unregistered = []
    dds = types.ModuleType("keysight.ads.dds")
    dds.files = []
    dds_app = types.ModuleType("keysight.ads.dds.app")
    dds_app.register_window_callback = lambda callback: registered.setdefault(
        "window", ("window-token", callback)
    )[0]
    dds_app.register_popup_callback = lambda callback: registered.setdefault(
        "popup", ("popup-token", callback)
    )[0]
    dds_app.unregister_window_callback = lambda token: unregistered.append(("window", token))
    dds_app.unregister_popup_callback = lambda token: unregistered.append(("popup", token))
    dds_app.WindowChange = SimpleNamespace(OPENED="opened")
    _keysight_modules(monkeypatch, dds=dds, dds_app=dds_app)

    registry = context.ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)
    ui = context_ui.ContextUi("dds", registry)
    ui.setup()
    popup = Menu()
    dds_file = SimpleNamespace(
        data_path="C:/demo_wrk/data/report.dds", name="report", selected_objects=[]
    )
    window = SimpleNamespace(current_page=SimpleNamespace(name="Main"))
    registered["popup"][1](popup, dds_file, window, object())
    assert [a.text() for a in popup.actions()] == ["Copy for AI"]
    popup.find_action("Copy for AI").triggered.emit()

    captured = registry.list()[0]
    assert captured["selection"] == []
    assert captured["scope"] == "dds"
    assert captured["markdown"].startswith("[DDS · report.dds#Main](eda://c/")
    assert clipboard.text == context.format_copy_link(captured["id"], captured["label"])
    assert clipboard.text.startswith(
        "[DDS · report.dds#Main](mcp-resource://eda-bridge-runtime/eda%3A%2F%2Fc%2F"
    )
    ui.stop()
    assert ("popup", "popup-token") in unregistered
    assert ("window", "window-token") in unregistered


def test_dds_opened_window_gets_owned_top_level_menu_with_single_copy_for_ai(
    tmp_path: Path, monkeypatch
):
    context, context_ui, _clipboard = _load_modules(monkeypatch)
    registered = {}
    main_window = MainWindow()
    dds = types.ModuleType("keysight.ads.dds")
    dds_app = types.ModuleType("keysight.ads.dds.app")
    dds_app.register_window_callback = lambda callback: (
        registered.setdefault("window", callback) or callback
    )
    dds_app.register_popup_callback = lambda callback: (
        registered.setdefault("popup", callback) or callback
    )
    dds_app.unregister_window_callback = lambda token: None
    dds_app.unregister_popup_callback = lambda token: None
    dds_app.WindowChange = SimpleNamespace(OPENED="opened")
    dds_app.get_pyside_main_window = lambda window: main_window
    _keysight_modules(monkeypatch, dds=dds, dds_app=dds_app)

    registry = context.ContextRegistry("dds", slot="unit", contexts_directory=tmp_path)
    ui = context_ui.ContextUi("dds", registry)
    ui.setup()
    dds_file = SimpleNamespace(
        data_path="C:/demo_wrk/data/report.dds", name="report", selected_objects=[]
    )
    window = SimpleNamespace(current_page=SimpleNamespace(name="Main"))
    registered["window"](dds_file, window, dds_app.WindowChange.OPENED)

    menu_action = main_window.menubar.find_action(context_ui.MENU_NAME)
    assert menu_action is not None
    assert menu_action.menu().objectName() == context_ui.QT_MENU_OBJECT_NAME
    assert [a.text() for a in menu_action.menu().actions()] == ["Copy for AI"]
