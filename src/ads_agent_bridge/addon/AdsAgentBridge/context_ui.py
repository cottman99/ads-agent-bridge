"""Single-action DE and DDS menu adapters for ``Copy for AI`` context capture."""

from __future__ import annotations

import contextlib
import os
import urllib.parse
from typing import Any

try:
    from .context import build_copy_html, format_copy_link
except ImportError:

    def build_copy_html(copy_text: str, *, server_name: str | None = None) -> str | None:
        del copy_text, server_name
        return None

    def format_copy_link(
        context_id: str,
        label: str,
        *,
        fmt: str | None = None,
        server_name: str | None = None,
    ) -> str:
        cid = str(context_id or "").strip().lower()
        clean_label = (
            str(label or "ADS").replace("]", ")").replace("\r", " ").replace("\n", " ").strip()
        )
        eff_fmt = (fmt or os.environ.get("EDA_COPY_LINK_FORMAT") or "mcp-resource").strip().lower()
        eff_server = (
            server_name or os.environ.get("EDA_MCP_SERVER_NAME") or "eda-bridge-runtime"
        ).strip() or "eda-bridge-runtime"
        uri = f"eda://c/{cid}"
        if eff_fmt == "eda":
            return f"[{clean_label}]({uri})"
        if eff_fmt == "at":
            return f"@{eff_server}:{uri}"
        return (
            f"[{clean_label}](mcp-resource://"
            f"{urllib.parse.quote(eff_server, safe='')}/{urllib.parse.quote(uri, safe='')})"
        )


try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    try:
        from PySide2 import QtCore, QtWidgets
    except ImportError:
        try:
            from qtpy import QtCore, QtWidgets
        except ImportError:
            QtCore = None
            from qtpy import QtWidgets


MENU_NAME = "ADS Agent"
ACTION_NAME = "Copy for AI"
DE_POPUP_CALLBACK = "AdsAgentBridge.Context.DesignPopup"
DE_MAIN_POPUP_CALLBACK = "AdsAgentBridge.Context.WorkspacePopup"
QT_MENU_OBJECT_NAME = "AdsAgentBridge.Context.Menu"
QT_ACTION_OBJECT_NAME = "AdsAgentBridge.Context.CopyForAI"

_LEGACY_ACTION_NAMES = (
    ACTION_NAME,
    "Copy ADS Context",
    "Annotate Selection (EDA Agent)",
    "Annotate Selection (vNext)",
    "Show EDA Agent Panel",
)


def _safe_call(value: Any, name: str, *args: Any) -> Any:
    method = getattr(value, name, None)
    if not callable(method):
        return None
    return method(*args)


class ContextUi:
    """Own callback registrations and the single ``Copy for AI`` menu action for one ADS profile."""

    def __init__(self, profile: str, registry: Any) -> None:
        self.profile = profile
        self.registry = registry
        self._de_app: Any = None
        self._de_module: Any = None
        self._de_app_module: Any = None
        self._dds_module: Any = None
        self._dds_app: Any = None
        self._dds_callbacks: list[tuple[str, Any, Any]] = []
        self._de_menus: list[Any] = []
        self._last_error: str | None = None
        self._surfaces: dict[str, str] = {}

    def setup(self, addon: Any = None) -> None:
        del addon
        try:
            if self.profile == "de":
                self._setup_de()
            elif self.profile == "dds":
                self._setup_dds()
            else:
                raise ValueError(f"unsupported ADS UI profile: {self.profile}")
        except Exception:
            self.stop()
            raise
        self._publish_status("ready")

    def stop(self) -> None:
        if self.profile == "de":
            self._stop_de()
        elif self.profile == "dds":
            self._stop_dds()
        self._publish_status("stopped")

    def status(self) -> dict[str, Any]:
        return {
            "state": "error" if self._last_error else "ready",
            "profile": self.profile,
            "last_error": self._last_error,
            "de_popup_registered": self._de_app is not None if self.profile == "de" else False,
            "dds_callback_count": len(self._dds_callbacks),
            "surfaces": dict(self._surfaces),
        }

    def _publish_status(self, state: str) -> None:
        status = self.status()
        status["state"] = state if not self._last_error else "error"
        self.registry.set_ui_status(status)

    def _guard(self, callback: Any) -> Any:
        def wrapped(*args: Any, **kwargs: Any) -> Any:
            try:
                return callback(*args, **kwargs)
            except Exception as exc:
                self._last_error = str(exc)
                self._publish_status("error")
                print(f"ADS Agent Bridge context action failed: {exc}")
                return None

        return wrapped

    def _copy_to_clipboard(self, text: str, *, html: str | None = None) -> bool:
        application = QtWidgets.QApplication.instance()
        if application is None:
            return False
        clipboard = application.clipboard()
        if clipboard is None:
            return False
        if (
            html
            and QtCore is not None
            and hasattr(QtCore, "QMimeData")
            and hasattr(clipboard, "setMimeData")
        ):
            mime = QtCore.QMimeData()
            mime.setText(text)
            mime.setHtml(html)
            clipboard.setMimeData(mime)
            return True
        clipboard.setText(text)
        return True

    def _copy(self, context_ref: dict[str, Any]) -> dict[str, Any]:
        cid = str(context_ref.get("id") or "")
        label = str(context_ref.get("label") or "")
        copy_text = format_copy_link(cid, label) if cid and label else str(context_ref["markdown"])
        copy_html = build_copy_html(copy_text)
        self._copy_to_clipboard(copy_text, html=copy_html)
        print(f"ADS Agent context copied: {copy_text}")
        return context_ref

    # -- Design Environment -------------------------------------------------

    def _setup_de(self) -> None:
        from keysight.ads import de
        from keysight.ads.de import app as de_app

        self._de_module = de
        self._de_app_module = de_app
        self._de_app = de_app.Application()
        self._remove_de_callbacks()
        self._de_app.add_popup_callback(self._guard(self._de_popup), DE_POPUP_CALLBACK)
        self._de_app.add_main_popup_callback(
            self._guard(self._de_main_popup), DE_MAIN_POPUP_CALLBACK
        )
        experimental = getattr(self._de_app_module, "experimental", None)
        self._surfaces = {
            "design-window": "available",
            "workspace-tree": (
                "available"
                if callable(getattr(experimental, "selected_workspace_items", None))
                else "unavailable"
            ),
        }

    def _remove_de_callbacks(self) -> None:
        if self._de_app is None:
            return
        for method_name, callback_name in (
            ("remove_popup_callback", DE_POPUP_CALLBACK),
            ("remove_main_popup_callback", DE_MAIN_POPUP_CALLBACK),
        ):
            with contextlib.suppress(Exception):
                _safe_call(self._de_app, method_name, callback_name)

    def _stop_de(self) -> None:
        self._remove_de_callbacks()
        self._de_menus = []
        self._de_app = None

    def _design_from_window(self, window: Any) -> Any:
        design = self._de_app_module.get_design_in_uu_from_window(window)
        if design is None:
            raise RuntimeError("the selected ADS window has no editable design")
        return design

    def _capture_de_window(self, window: Any) -> dict[str, Any]:
        return self._copy(self.registry.capture_design(self._design_from_window(window), window))

    def _de_action(self, action: Any, window: Any) -> dict[str, Any]:
        del action
        return self._capture_de_window(window)

    def _supported_de_window(self, window_or_definition: Any) -> bool:
        window_type = getattr(window_or_definition, "window_type", None)
        window_types = self._de_app_module.WindowType
        supported = {
            value
            for value in (
                getattr(window_types, "SCHEMATIC_WINDOW", None),
                getattr(window_types, "LAYOUT_WINDOW", None),
                getattr(window_types, "SYMBOL_WINDOW", None),
            )
            if value is not None
        }
        return window_type in supported

    def _replace_native_action(self, menu: Any) -> None:
        for name in _LEGACY_ACTION_NAMES:
            existing = _safe_call(menu, "find_action", name)
            if existing is not None:
                _safe_call(menu, "remove_action", existing)
        action = self._de_app_module.Action(ACTION_NAME, self._guard(self._de_action), None)
        menu.add_action(action)

    def generate_de_menu(self, addon: Any, win_def: Any) -> None:
        del addon
        if not self._supported_de_window(win_def):
            return
        menubar = getattr(win_def, "menubar", None)
        tools_menu = _safe_call(menubar, "find_menu", "Tools") if menubar is not None else None
        if tools_menu is None:
            return
        context_menu = _safe_call(tools_menu, "find_menu", MENU_NAME)
        if context_menu is None:
            context_menu = self._de_app_module.Menu(MENU_NAME)
            tools_menu.add_menu(context_menu)
        self._replace_native_action(context_menu)
        if context_menu not in self._de_menus:
            self._de_menus.append(context_menu)

    def _de_popup(self, popup_menu: Any, window: Any) -> None:
        if not self._supported_de_window(window):
            return
        self._replace_native_action(popup_menu)

    def _workspace_path(self) -> str:
        try:
            if self._de_module.workspace_is_open():
                return str(self._de_module.active_workspace().path)
        except Exception:
            pass
        return ""

    def _de_main_popup(self, popup_menu: Any, widget: Any) -> None:
        del widget
        experimental = getattr(self._de_app_module, "experimental", None)
        selected = (
            _safe_call(experimental, "selected_workspace_items")
            if experimental is not None
            else None
        )
        try:
            captured = tuple(selected or ())
        except Exception:
            captured = ()
        if not captured:
            return
        self._remove_qt_action(popup_menu)
        action = popup_menu.addAction(ACTION_NAME)
        _safe_call(action, "setObjectName", QT_ACTION_OBJECT_NAME)
        workspace_path = self._workspace_path()
        action.triggered.connect(
            self._guard(
                lambda *_ignored, items=captured, workspace=workspace_path: self._copy(
                    self.registry.capture_workspace_items(items, workspace)
                )
            )
        )

    # -- Data Display -------------------------------------------------------

    def _setup_dds(self) -> None:
        from keysight.ads import dds
        from keysight.ads.dds import app as dds_app

        self._dds_module = dds
        self._dds_app = dds_app
        self._register_dds_callback("window", self._guard(self._dds_window_callback))
        self._register_dds_callback("popup", self._guard(self._dds_popup_callback))
        self._surfaces = {"dds-window": "available"}

    def _register_dds_callback(self, kind: str, callback: Any) -> None:
        register = getattr(self._dds_app, f"register_{kind}_callback")
        token = register(callback)
        self._dds_callbacks.append((kind, token, callback))

    def _stop_dds(self) -> None:
        for kind, token, callback in reversed(self._dds_callbacks):
            unregister = getattr(self._dds_app, f"unregister_{kind}_callback", None)
            if not callable(unregister):
                continue
            try:
                unregister(token if token is not None else callback)
            except Exception:
                with contextlib.suppress(Exception):
                    unregister(callback)
        self._dds_callbacks = []

    def _dds_window_callback(self, dds_file: Any, window: Any, change: Any) -> None:
        opened = getattr(self._dds_app.WindowChange, "OPENED", None)
        if change is opened or change == opened:
            self._add_dds_window_menu(dds_file, window)

    def _remove_qt_action(self, menu: Any) -> None:
        for action in list(menu.actions()):
            try:
                if (
                    action.objectName() == QT_ACTION_OBJECT_NAME
                    or action.text() in _LEGACY_ACTION_NAMES
                ):
                    menu.removeAction(action)
            except Exception:
                pass

    def _add_dds_window_menu(self, dds_file: Any, window: Any) -> None:
        main_window = self._dds_app.get_pyside_main_window(window)
        if main_window is None:
            return
        menubar = main_window.menuBar()
        context_menu = menubar.addMenu(MENU_NAME)
        context_menu.setObjectName(QT_MENU_OBJECT_NAME)
        action = context_menu.addAction(ACTION_NAME)
        _safe_call(action, "setObjectName", QT_ACTION_OBJECT_NAME)
        action.triggered.connect(
            self._guard(lambda *_ignored, file=dds_file, win=window: self._capture_dds(file, win))
        )

    def _capture_dds(self, dds_file: Any, window: Any) -> dict[str, Any]:
        return self._copy(self.registry.capture_dds(dds_file, window))

    def _dds_popup_callback(self, menu: Any, dds_file: Any, window: Any, position: Any) -> None:
        del position
        if dds_file is None or window is None:
            return
        self._remove_qt_action(menu)
        action = menu.addAction(ACTION_NAME)
        _safe_call(action, "setObjectName", QT_ACTION_OBJECT_NAME)
        action.triggered.connect(
            self._guard(lambda *_ignored, file=dds_file, win=window: self._capture_dds(file, win))
        )
