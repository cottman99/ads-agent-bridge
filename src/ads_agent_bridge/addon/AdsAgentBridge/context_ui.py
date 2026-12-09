"""Single-action DE and DDS menu adapters for ``Copy for AI`` context capture."""

from __future__ import annotations

import contextlib
import ctypes
import os
import time
import urllib.parse
from typing import Any

try:
    from .context import build_copy_html, format_copy_link
except ImportError:
    try:
        from context import build_copy_html, format_copy_link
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
            eff_fmt = (
                (fmt or os.environ.get("EDA_COPY_LINK_FORMAT") or "mcp-resource").strip().lower()
            )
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


QtCore: Any = None
QtWidgets: Any = None
for _qt_mod_name in ("PySide6", "PySide2", "qtpy"):
    try:
        _qt_pkg = __import__(_qt_mod_name, fromlist=["QtWidgets", "QtCore"])
        _qt_widgets = getattr(_qt_pkg, "QtWidgets", None)
        if _qt_widgets is not None:
            QtWidgets = _qt_widgets
            QtCore = getattr(_qt_pkg, "QtCore", None)
            break
    except ImportError:
        continue
if QtWidgets is None:
    raise ImportError("PySide6, PySide2, or qtpy QtWidgets is required")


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


_NON_TREE_QT_CLASSES = frozenset(
    {
        "QToolBar",
        "QTabBar",
        "QMenuBar",
        "QStatusBar",
        "QDockWidget",
        "QHeaderView",
        "QTextEdit",
        "QPlainTextEdit",
        "QLineEdit",
        "QComboBox",
        "QAbstractButton",
        "QPushButton",
        "QToolButton",
        "QMainWindow",
    }
)
_NON_WORKSPACE_PANEL_TOKENS = (
    "log",
    "console",
    "message",
    "output",
    "command",
    "terminal",
    "history",
    "toolbar",
    "statusbar",
)
_WORKSPACE_VIEW_TOKENS = (
    "treeview",
    "treewidget",
    "folderview",
    "libraryview",
    "workspaceview",
    "workspace",
    "itemview",
)


def _safe_call(value: Any, name: str, *args: Any) -> Any:
    method = getattr(value, name, None)
    if not callable(method):
        return None
    return method(*args)


def _configured_shortcut() -> str:
    return os.environ.get("ADS_AGENT_COPY_SHORTCUT", "").strip()


def _qt_class_name(widget: Any) -> str:
    meta = _safe_call(widget, "metaObject")
    if meta is not None:
        cls_name = _safe_call(meta, "className")
        if isinstance(cls_name, str) and cls_name:
            return cls_name
    return type(widget).__name__


def _qt_object_name(widget: Any) -> str:
    name = _safe_call(widget, "objectName")
    return name if isinstance(name, str) else ""


def _qt_parent(widget: Any) -> Any:
    parent = _safe_call(widget, "parentWidget")
    if parent is None:
        parent = _safe_call(widget, "parent")
    return parent


def _qt_inherits(widget: Any, class_name: str) -> bool:
    inherits = getattr(widget, "inherits", None)
    if callable(inherits):
        with contextlib.suppress(Exception):
            if bool(inherits(class_name)):
                return True
    return _qt_class_name(widget) == class_name


def _is_workspace_tree_widget(widget: Any) -> bool:
    """Return True if ``widget`` is a DE Folder/Library View tree widget (or non-Qt test mock)."""
    if widget is None:
        return True
    is_qt_like = any(
        callable(getattr(widget, attr, None))
        for attr in ("inherits", "metaObject", "objectName", "parentWidget", "parent")
    )
    if not is_qt_like:
        return True

    for forbidden_cls in _NON_TREE_QT_CLASSES:
        if _qt_inherits(widget, forbidden_cls):
            return False

    target = widget
    cls_name = _qt_class_name(target)
    obj_name = _qt_object_name(target)
    if obj_name == "qt_scrollarea_viewport" or cls_name == "QWidget":
        parent = _qt_parent(target)
        if parent is not None:
            target = parent
            for forbidden_cls in _NON_TREE_QT_CLASSES:
                if _qt_inherits(target, forbidden_cls):
                    return False

    cur = target
    for _ in range(6):
        if cur is None:
            break
        c_cls = _qt_class_name(cur).lower()
        c_obj = _qt_object_name(cur).lower()
        combined = f"{c_cls} {c_obj}"
        if any(tok in combined for tok in _NON_WORKSPACE_PANEL_TOKENS) and not any(
            ok in combined for ok in ("folderview", "libraryview", "workspace")
        ):
            return False
        cur = _qt_parent(cur)

    if any(
        _qt_inherits(target, allowed)
        for allowed in ("QTreeView", "QTreeWidget", "QAbstractItemView")
    ):
        return True
    target_sig = f"{_qt_class_name(target)} {_qt_object_name(target)}".lower()
    return any(tok in target_sig for tok in _WORKSPACE_VIEW_TOKENS)


def _build_win32_cf_html(fragment: str) -> bytes:
    """Format an HTML fragment with the Windows ``HTML Format`` (CF_HTML) header."""
    prefix = "<html><body><!--StartFragment-->"
    suffix = "<!--EndFragment--></body></html>"
    body = f"{prefix}{fragment}{suffix}".encode()
    header_template = (
        "Version:0.9\r\n"
        "StartHTML:{start_html:010d}\r\n"
        "EndHTML:{end_html:010d}\r\n"
        "StartFragment:{start_frag:010d}\r\n"
        "EndFragment:{end_frag:010d}\r\n"
    )
    dummy = header_template.format(start_html=0, end_html=0, start_frag=0, end_frag=0).encode()
    start_html = len(dummy)
    start_frag = start_html + len(prefix.encode())
    end_frag = start_frag + len(fragment.encode())
    end_html = start_html + len(body)
    header = header_template.format(
        start_html=start_html,
        end_html=end_html,
        start_frag=start_frag,
        end_frag=end_frag,
    ).encode()
    return header + body + b"\x00"


def _copy_to_win32_clipboard(text: str, *, html: str | None = None) -> bool:
    """Best-effort Win32 clipboard writer with transient lock retry (Windows only)."""
    if os.name != "nt" or os.environ.get("ADS_AGENT_DISABLE_WIN32_CLIPBOARD", "").strip() in {
        "1",
        "true",
        "yes",
    }:
        return False
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
    except Exception:
        return False

    gmem_moveable = 0x0002
    cf_unicodetext = 13

    user32.OpenClipboard.argtypes = [ctypes.c_void_p]
    user32.OpenClipboard.restype = ctypes.c_int
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = ctypes.c_int
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = ctypes.c_int
    user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.RegisterClipboardFormatW.argtypes = [ctypes.c_wchar_p]
    user32.RegisterClipboardFormatW.restype = ctypes.c_uint

    kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = ctypes.c_int
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    def _set_bytes(fmt: int, data: bytes) -> bool:
        handle = kernel32.GlobalAlloc(gmem_moveable, len(data))
        if not handle:
            return False
        ptr = kernel32.GlobalLock(handle)
        if not ptr:
            kernel32.GlobalFree(handle)
            return False
        try:
            ctypes.memmove(ptr, data, len(data))
        finally:
            kernel32.GlobalUnlock(handle)
        if not user32.SetClipboardData(fmt, handle):
            kernel32.GlobalFree(handle)
            return False
        return True

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.02)
    if not opened:
        return False
    try:
        if not user32.EmptyClipboard():
            return False
        utf16_bytes = (text + "\x00").encode("utf-16-le")
        if not _set_bytes(cf_unicodetext, utf16_bytes):
            return False
        if html:
            cf_html = user32.RegisterClipboardFormatW("HTML Format")
            if cf_html:
                with contextlib.suppress(Exception):
                    _set_bytes(cf_html, _build_win32_cf_html(html))
        return True
    except Exception:
        return False
    finally:
        with contextlib.suppress(Exception):
            user32.CloseClipboard()


class ContextUi:
    """Own callback registrations and the single ``Copy for AI`` menu action for one ADS profile."""

    def __init__(self, profile: str, registry: Any) -> None:
        self.profile = profile
        self.registry = registry
        self._de_app: Any = None
        self._de_module: Any = None
        self._de_app_module: Any = None
        self._de_design_callbacks: list[tuple[str, Any]] = []
        self._de_window_designs: list[tuple[Any, Any]] = []
        self._dds_module: Any = None
        self._dds_app: Any = None
        self._dds_callbacks: list[tuple[str, Any, Any]] = []
        self._dds_menus: list[tuple[Any, Any, Any, Any]] = []
        self._dds_bound_window_ids: set[int] = set()
        self._dds_ambiguous_window_ids: set[int] = set()
        self._de_menus: list[tuple[Any, Any]] = []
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
            had_error = self._last_error is not None
            self._last_error = None
            try:
                result = callback(*args, **kwargs)
            except Exception as exc:
                self._last_error = str(exc)
                self._publish_status("error")
                print(f"ADS Agent Bridge context action failed: {exc}")
                return None
            if had_error and self._last_error is None:
                self._publish_status("ready")
            return result

        return wrapped

    def _copy_to_clipboard(self, text: str, *, html: str | None = None) -> bool:
        application = QtWidgets.QApplication.instance()
        clipboard = application.clipboard() if application is not None else None
        if clipboard is not None:
            can_mime = (
                bool(html)
                and QtCore is not None
                and hasattr(QtCore, "QMimeData")
                and hasattr(clipboard, "setMimeData")
            )
            can_readback = callable(getattr(clipboard, "text", None))
            for attempt in range(3):
                try:
                    if can_mime:
                        mime = QtCore.QMimeData()
                        mime.setText(text)
                        mime.setHtml(html)
                        clipboard.setMimeData(mime)
                    else:
                        clipboard.setText(text)
                    if not can_readback or clipboard.text() == text:
                        return True
                except Exception:
                    pass
                if attempt < 2:
                    time.sleep(0.015)
        return _copy_to_win32_clipboard(text, html=html)

    def _copy(self, context_ref: dict[str, Any]) -> dict[str, Any]:
        cid = str(context_ref.get("id") or "")
        label = str(context_ref.get("label") or "")
        copy_text = format_copy_link(cid, label) if cid and label else str(context_ref["markdown"])
        copy_html = build_copy_html(copy_text)
        if self._copy_to_clipboard(copy_text, html=copy_html):
            if self._last_error is not None:
                self._last_error = None
                self._publish_status("ready")
            print(f"ADS Agent context copied: {copy_text}")
        else:
            self._last_error = "clipboard copy failed"
            self._publish_status("error")
            print(f"ADS Agent context captured ({copy_text}) but clipboard copy failed")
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

        experimental = getattr(self._de_app_module, "experimental", None)
        add_main_popup = getattr(self._de_app, "add_main_popup_callback", None)
        has_tree_selection = callable(getattr(experimental, "selected_workspace_items", None))
        workspace_tree_available = callable(add_main_popup) and has_tree_selection
        if workspace_tree_available:
            add_main_popup(self._guard(self._de_main_popup), DE_MAIN_POPUP_CALLBACK)

        self._register_de_design_callbacks()
        self._surfaces = {
            "design-window": "available",
            "workspace-tree": "available" if workspace_tree_available else "unavailable",
        }

    def _register_de_design_callbacks(self) -> None:
        if self._de_app_module is None:
            return
        reg_win = getattr(self._de_app_module, "register_design_window_callback", None)
        if callable(reg_win):
            with contextlib.suppress(Exception):
                token = reg_win(self._guard(self._on_de_design_window_change))
                self._de_design_callbacks.append(("unregister_design_window_callback", token))
                return
        reg_open = getattr(self._de_app_module, "register_design_opened_callback", None)
        if callable(reg_open):
            with contextlib.suppress(Exception):
                token = reg_open(self._guard(self._on_de_design_opened))
                self._de_design_callbacks.append(("unregister_design_opened_callback", token))

    def _remember_window_design(self, window: Any, design: Any) -> None:
        if window is None or design is None:
            return
        updated: list[tuple[Any, Any]] = []
        for win, dsn in self._de_window_designs:
            same = False
            with contextlib.suppress(Exception):
                same = win is window or win == window
            if not same:
                updated.append((win, dsn))
        updated.append((window, design))
        self._de_window_designs = updated[-32:]
        _safe_call(self.registry, "remember_design_window", window, design)

    def _forget_window_design(self, window: Any) -> None:
        if window is None:
            return
        remaining: list[tuple[Any, Any]] = []
        for win, dsn in self._de_window_designs:
            same = False
            with contextlib.suppress(Exception):
                same = win is window or win == window
            if not same:
                remaining.append((win, dsn))
        self._de_window_designs = remaining
        _safe_call(self.registry, "forget_design_window", window)

    def _resolve_tracked_window_design(self, window: Any) -> Any | None:
        if window is None:
            return None
        for win, dsn in reversed(self._de_window_designs):
            same = False
            with contextlib.suppress(Exception):
                same = win is window or win == window
            if same:
                return dsn
        return _safe_call(self.registry, "resolve_window_design", window)

    def _on_de_design_opened(self, design: Any, window: Any) -> None:
        self._remember_window_design(window, design)

    def _on_de_design_window_change(self, design: Any, window: Any, change: Any) -> None:
        change_enum = getattr(self._de_app_module, "DesignWindowChange", None)
        closed = getattr(change_enum, "CLOSED", None) if change_enum is not None else None
        change_name = str(getattr(change, "name", change) or "").upper()
        if (
            closed is not None and (change is closed or change == closed)
        ) or change_name == "CLOSED":
            self._forget_window_design(window)
            return
        self._remember_window_design(window, design)

    def _remove_de_callbacks(self) -> None:
        if self._de_app is not None:
            for method_name, callback_name in (
                ("remove_popup_callback", DE_POPUP_CALLBACK),
                ("remove_main_popup_callback", DE_MAIN_POPUP_CALLBACK),
            ):
                with contextlib.suppress(Exception):
                    _safe_call(self._de_app, method_name, callback_name)
        for unregister_name, token in reversed(self._de_design_callbacks):
            with contextlib.suppress(Exception):
                _safe_call(self._de_app_module, unregister_name, token)
        self._de_design_callbacks = []

    def _stop_de(self) -> None:
        self._remove_de_callbacks()
        for tools_menu, context_menu in reversed(self._de_menus):
            for name in _LEGACY_ACTION_NAMES:
                with contextlib.suppress(Exception):
                    existing = _safe_call(context_menu, "find_action", name)
                    if existing is not None:
                        _safe_call(context_menu, "remove_action", existing)
            with contextlib.suppress(Exception):
                if callable(getattr(tools_menu, "remove_menu", None)):
                    tools_menu.remove_menu(context_menu)
                else:
                    found = _safe_call(tools_menu, "find_action", MENU_NAME)
                    if found is not None:
                        _safe_call(tools_menu, "remove_action", found)
        self._de_menus = []
        self._de_window_designs = []
        self._de_app = None

    def _design_from_window(self, window: Any) -> Any:
        design = None
        getter = getattr(self._de_app_module, "get_design_in_uu_from_window", None)
        if callable(getter):
            with contextlib.suppress(Exception):
                design = getter(window)
        else:
            design = self._resolve_tracked_window_design(window)
            if design is None:
                design = getattr(window, "design", None)
            if design is None:
                design = self._fallback_design_from_ael(window)
        if design is None:
            raise RuntimeError("the selected ADS window has no editable design")
        self._remember_window_design(window, design)
        return design

    def _fallback_design_from_ael(self, window: Any) -> Any | None:
        """ADS 2025 U2 fallback when ``get_design_in_uu_from_window`` is absent."""
        current_fn = getattr(self._de_app_module, "current_window", None)
        if callable(current_fn):
            with contextlib.suppress(Exception):
                cur = current_fn()
                if cur is not None and window is not None and cur is not window and cur != window:
                    return None
        try:
            from keysight.ads import ael
            from keysight.ads.de import db_uu

            dc = ael.call.de_get_current_design_context()
            if dc is None:
                return None
            name = ael.call.db_get_design_name(dc)
            if not name:
                return None
            ro_mode = getattr(getattr(db_uu, "DesignMode", None), "READ_ONLY", None)
            if ro_mode is not None:
                return db_uu.open_design(str(name), ro_mode)
            return db_uu.open_design(str(name))
        except Exception:
            return None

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

    def _replace_native_action(self, menu: Any, *, apply_shortcut: bool = False) -> None:
        for name in _LEGACY_ACTION_NAMES:
            existing = _safe_call(menu, "find_action", name)
            if existing is not None:
                _safe_call(menu, "remove_action", existing)
        action = self._de_app_module.Action(ACTION_NAME, self._guard(self._de_action), None)
        if apply_shortcut:
            shortcut = _configured_shortcut()
            if shortcut:
                with contextlib.suppress(Exception):
                    action.shortcut = shortcut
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
        self._replace_native_action(context_menu, apply_shortcut=True)
        pair = (tools_menu, context_menu)
        if pair not in self._de_menus:
            self._de_menus.append(pair)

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
        if not _is_workspace_tree_widget(widget):
            return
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
        self._attach_existing_dds_windows()
        self._surfaces = {"dds-window": "available"}

    def _live_dds_windows(self) -> list[tuple[Any, Any]]:
        get_files = getattr(self._dds_module, "get_dds_files", None)
        if not callable(get_files):
            return []
        try:
            files = list(get_files() or ())
        except Exception:
            return []
        pairs: list[tuple[Any, Any]] = []
        for dds_file in files:
            try:
                windows = list(getattr(dds_file, "windows", ()) or ())
            except Exception:
                windows = []
            for win in windows:
                pairs.append((dds_file, win))
        return pairs

    def _attach_existing_dds_windows(self) -> None:
        pairs = self._live_dds_windows()
        direct_pairs: list[tuple[Any, Any]] = []
        fallback_pairs: list[tuple[Any, Any]] = []
        for dds_file, win in pairs:
            direct_qt = self._dds_window_qwidget(win)
            if direct_qt is not None and self._qwidget_is_unique(win, direct_qt, pairs):
                direct_pairs.append((dds_file, win))
            else:
                fallback_pairs.append((dds_file, win))
        for dds_file, win in direct_pairs:
            with contextlib.suppress(Exception):
                self._add_dds_window_menu(dds_file, win)
        for dds_file, win in fallback_pairs:
            with contextlib.suppress(Exception):
                self._add_dds_window_menu(dds_file, win)

    def _register_dds_callback(self, kind: str, callback: Any) -> None:
        register = getattr(self._dds_app, f"register_{kind}_callback")
        token = register(callback)
        self._dds_callbacks.append((kind, token, callback))

    def _stop_dds(self) -> None:
        for _main_win, menubar, menu_action, _dds_win in reversed(self._dds_menus):
            with contextlib.suppress(Exception):
                if menu_action is not None:
                    menubar.removeAction(menu_action)
        self._dds_menus = []
        self._dds_bound_window_ids.clear()
        self._dds_ambiguous_window_ids.clear()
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
        closed = getattr(self._dds_app.WindowChange, "CLOSED", None)
        if change is opened or change == opened:
            self._add_dds_window_menu(dds_file, window)
        elif closed is not None and (change is closed or change == closed):
            self._prune_dds_window_binding(window)

    def _prune_dds_window_binding(self, window: Any) -> None:
        live_top_level_ids: set[int] | None = None
        application = QtWidgets.QApplication.instance()
        top_level_fn = (
            getattr(application, "topLevelWidgets", None) if application is not None else None
        )
        if callable(top_level_fn):
            with contextlib.suppress(Exception):
                live_top_level_ids = {id(w) for w in list(top_level_fn() or ())}

        remaining: list[tuple[Any, Any, Any, Any]] = []
        for entry in self._dds_menus:
            main_win, menubar, menu_action, bound_win = entry
            remove = False
            if bound_win is not None:
                remove = self._same_dds_window(bound_win, window)
            elif live_top_level_ids is not None:
                remove = id(main_win) not in live_top_level_ids
            if remove:
                with contextlib.suppress(Exception):
                    if menu_action is not None:
                        menubar.removeAction(menu_action)
                self._dds_bound_window_ids.discard(id(main_win))
                self._dds_ambiguous_window_ids.discard(id(main_win))
            else:
                remaining.append(entry)
        self._dds_menus = remaining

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

    @staticmethod
    def _menubar_has_owned_menu(menubar: Any) -> bool:
        try:
            actions = list(menubar.actions())
        except Exception:
            return False
        for action in actions:
            with contextlib.suppress(Exception):
                if action.objectName() == QT_MENU_OBJECT_NAME:
                    return True
                submenu = action.menu()
                if submenu is not None and submenu.objectName() == QT_MENU_OBJECT_NAME:
                    return True
        return False

    @staticmethod
    def _dds_window_title(window: Any) -> str:
        for candidate in (
            getattr(window, "title", None),
            getattr(getattr(window, "_impl", None), "title", None),
        ):
            if isinstance(candidate, str) and candidate:
                return candidate
        return ""

    @staticmethod
    def _remove_owned_menubar_menus(menubar: Any) -> None:
        try:
            actions = list(menubar.actions())
        except Exception:
            return
        for action in actions:
            with contextlib.suppress(Exception):
                submenu = action.menu()
                if action.objectName() == QT_MENU_OBJECT_NAME or (
                    submenu is not None and submenu.objectName() == QT_MENU_OBJECT_NAME
                ):
                    menubar.removeAction(action)

    @staticmethod
    def _same_dds_window(left: Any, right: Any) -> bool:
        if left is None or right is None:
            return False
        if left is right:
            return True
        left_impl = getattr(left, "_impl", None)
        right_impl = getattr(right, "_impl", None)
        if left_impl is not None and right_impl is not None:
            with contextlib.suppress(Exception):
                return bool(left_impl == right_impl)
        left_uid = getattr(left, "uid", None)
        right_uid = getattr(right, "uid", None)
        if left_uid is not None and right_uid is not None:
            return left_uid == right_uid
        return False

    @staticmethod
    def _dds_window_qwidget(window: Any) -> Any | None:
        if window is None:
            return None
        for owner in (window, getattr(window, "_impl", None)):
            if owner is None:
                continue
            candidate = None
            with contextlib.suppress(Exception):
                candidate = getattr(owner, "qwidget", None)
            if candidate is None:
                continue
            if callable(getattr(candidate, "menuBar", None)):
                return candidate
            with contextlib.suppress(Exception):
                top = _safe_call(candidate, "window")
                if top is not None and callable(getattr(top, "menuBar", None)):
                    return top
        return None

    @classmethod
    def _dds_window_matches_qt(cls, window: Any, qt_window: Any) -> bool:
        if window is None or qt_window is None:
            return False
        direct = cls._dds_window_qwidget(window)
        if direct is qt_window:
            return True
        for owner in (window, getattr(window, "_impl", None)):
            if owner is None:
                continue
            with contextlib.suppress(Exception):
                if getattr(owner, "qwidget", None) is qt_window:
                    return True
        return False

    def _qwidget_is_unique(
        self, window: Any, direct_qt: Any, live_pairs: list[tuple[Any, Any]]
    ) -> bool:
        if direct_qt is None:
            return False
        for _file, other_win in live_pairs:
            if self._same_dds_window(other_win, window):
                continue
            if self._dds_window_qwidget(other_win) is direct_qt:
                return False
        return True

    def _dds_top_level_main_windows(self, title: str) -> list[Any]:
        if not title:
            return []
        application = QtWidgets.QApplication.instance()
        top_level_fn = (
            getattr(application, "topLevelWidgets", None) if application is not None else None
        )
        if not callable(top_level_fn):
            return []
        qmainwindow_cls = getattr(QtWidgets, "QMainWindow", None)
        matches: list[Any] = []
        with contextlib.suppress(Exception):
            for widget in list(top_level_fn() or ()):
                if qmainwindow_cls is not None and not isinstance(widget, qmainwindow_cls):
                    continue
                if not callable(getattr(widget, "menuBar", None)):
                    continue
                if _safe_call(widget, "windowTitle") == title:
                    matches.append(widget)
        return matches

    def _resolve_dds_main_window(self, window: Any) -> tuple[Any | None, bool]:
        live_pairs = self._live_dds_windows()

        # 1. Direct unique Qt widget identity always takes priority over title scan.
        direct_qt = self._dds_window_qwidget(window)
        if direct_qt is not None and self._qwidget_is_unique(window, direct_qt, live_pairs):
            return direct_qt, False

        title = self._dds_window_title(window)
        matches = self._dds_top_level_main_windows(title)

        # 2. Direct SDK helper when title is unique (avoid Keysight's duplicate-title bug).
        getter = getattr(self._dds_app, "get_pyside_main_window", None) or getattr(
            self._dds_app, "get_pyside2_main_window", None
        )
        if len(matches) <= 1 and callable(getter):
            with contextlib.suppress(Exception):
                sdk_main = getter(window)
                if (
                    sdk_main is not None
                    and callable(getattr(sdk_main, "menuBar", None))
                    and (not matches or sdk_main is matches[0])
                ):
                    return sdk_main, False

        # 3. topLevelWidgets() title scan fallback.
        if matches:
            claimed_by_other_qwidget: set[int] = set()
            for _file, other_win in live_pairs:
                if self._same_dds_window(other_win, window):
                    continue
                other_qt = self._dds_window_qwidget(other_win)
                if other_qt is not None and self._qwidget_is_unique(
                    other_win, other_qt, live_pairs
                ):
                    claimed_by_other_qwidget.add(id(other_qt))

            unbound = [
                w
                for w in matches
                if id(w) not in self._dds_bound_window_ids and id(w) not in claimed_by_other_qwidget
            ]
            if not unbound:
                return None, False

            candidate = next(
                (
                    w
                    for w in unbound
                    if (menubar := w.menuBar()) is not None
                    and not self._menubar_has_owned_menu(menubar)
                ),
                unbound[0],
            )
            if len(matches) == 1:
                return candidate, False

            # Multiple Qt QMainWindows share this title without 1-to-1 qwidget identity.
            # Only bind statically when every other matching QMainWindow was already bound
            # unambiguously and this is the sole remaining unbound window for this title.
            bound_dds_wins = [bw for _mw, _mb, _act, bw in self._dds_menus if bw is not None]
            unbound_same_title_dds = [
                win
                for _file, win in live_pairs
                if self._dds_window_title(win) == title
                and not any(self._same_dds_window(win, bw) for bw in bound_dds_wins)
            ]
            has_ambiguous_sibling = any(id(w) in self._dds_ambiguous_window_ids for w in matches)
            is_ambiguous = (
                len(unbound) > 1 or has_ambiguous_sibling or len(unbound_same_title_dds) > 1
            )
            return candidate, is_ambiguous

        return None, False

    def _find_dds_main_window(self, window: Any) -> Any | None:
        main_window, _ambiguous = self._resolve_dds_main_window(window)
        return main_window

    def _active_dds_window_from_sdk(self, pool: list[tuple[Any, Any]]) -> Any | None:
        for container in (self._dds_app, self._dds_module):
            if container is None:
                continue
            for attr in (
                "current_window",
                "active_window",
                "get_current_window",
                "get_active_window",
            ):
                member = getattr(container, attr, None)
                if member is None:
                    continue
                with contextlib.suppress(Exception):
                    cand = member() if callable(member) else member
                    if cand is not None:
                        return cand

        seen_files: list[Any] = []
        for dds_file, _win in pool:
            if not any(dds_file is existing for existing in seen_files):
                seen_files.append(dds_file)
        file_active_wins: list[Any] = []
        for dds_file in seen_files:
            for attr in (
                "current_window",
                "active_window",
                "get_current_window",
                "get_active_window",
            ):
                member = getattr(dds_file, attr, None)
                if member is None:
                    continue
                with contextlib.suppress(Exception):
                    cand = member() if callable(member) else member
                    if cand is not None:
                        file_active_wins.append(cand)
                        break
        if len(file_active_wins) == 1:
            return file_active_wins[0]

        flagged: list[Any] = []
        for _dds_file, win in pool:
            for attr in ("is_active", "has_focus", "isActiveWindow"):
                member = getattr(win, attr, None)
                if member is None:
                    continue
                with contextlib.suppress(Exception):
                    if bool(member() if callable(member) else member):
                        flagged.append(win)
                        break
        if len(flagged) == 1:
            return flagged[0]
        return None

    def _active_dds_file_from_sdk(self) -> Any | None:
        for container in (self._dds_app, self._dds_module):
            if container is None:
                continue
            for attr in (
                "current_dds_file",
                "active_dds_file",
                "get_current_dds_file",
                "get_active_dds_file",
            ):
                member = getattr(container, attr, None)
                if member is None:
                    continue
                with contextlib.suppress(Exception):
                    cand = member() if callable(member) else member
                    if cand is not None:
                        return cand
        return None

    def _resolve_live_dds_target(
        self, main_window: Any, *, fallback_file: Any = None, fallback_title: str = ""
    ) -> tuple[Any, Any | None]:
        live_pairs = self._live_dds_windows()

        # Pass 1: exact unique qwidget identity across all live DDS windows.
        qwidget_matches = [
            (dds_file, win)
            for dds_file, win in live_pairs
            if self._dds_window_matches_qt(win, main_window)
        ]
        if len(qwidget_matches) == 1:
            return qwidget_matches[0]

        title = _safe_call(main_window, "windowTitle")
        if not isinstance(title, str) or not title:
            title = fallback_title
        title_matches = [
            (dds_file, win)
            for dds_file, win in live_pairs
            if title and self._dds_window_title(win) == title
        ]
        pool = title_matches if title_matches else live_pairs
        if len(pool) == 1:
            return pool[0]

        if len(pool) > 1:
            filtered_pool = [
                (dds_file, win)
                for dds_file, win in pool
                if (qw := self._dds_window_qwidget(win)) is None
                or qw is main_window
                or not self._qwidget_is_unique(win, qw, live_pairs)
            ]
            if filtered_pool:
                pool = filtered_pool
            if len(pool) == 1:
                return pool[0]

        active_qt = None
        with contextlib.suppress(Exception):
            app = QtWidgets.QApplication.instance()
            active_qt = app.activeWindow() if app is not None else None

        active_dds_win = self._active_dds_window_from_sdk(pool)
        if active_dds_win is not None:
            active_matches = [
                pair for pair in pool if self._same_dds_window(pair[1], active_dds_win)
            ]
            if len(active_matches) == 1:
                if active_qt is None or active_qt is main_window:
                    return active_matches[0]
                others = [
                    pair
                    for pair in pool
                    if not self._same_dds_window(pair[1], active_matches[0][1])
                ]
                if len(others) == 1:
                    return others[0]

        active_dds_file = self._active_dds_file_from_sdk()
        if active_dds_file is not None:
            file_matches = [
                pair
                for pair in pool
                if pair[0] is active_dds_file
                or (
                    getattr(pair[0], "_impl", None) is not None
                    and getattr(pair[0], "_impl", None) == getattr(active_dds_file, "_impl", None)
                )
            ]
            if len(file_matches) == 1:
                if active_qt is None or active_qt is main_window:
                    return file_matches[0]
                others = [pair for pair in pool if pair[0] is not file_matches[0][0]]
                if len(others) == 1:
                    return others[0]

        if len(pool) > 1:
            raise RuntimeError(
                "multiple DDS windows share this title; right-click inside the target page and "
                "choose Copy for AI"
            )
        if fallback_file is not None:
            return fallback_file, None
        raise RuntimeError("no live DDS window matches this menu")

    def _capture_dds_for_main_window(
        self, main_window: Any, *, fallback_file: Any = None, fallback_title: str = ""
    ) -> dict[str, Any]:
        dds_file, window = self._resolve_live_dds_target(
            main_window, fallback_file=fallback_file, fallback_title=fallback_title
        )
        return self._capture_dds(dds_file, window)

    def _add_dds_window_menu(self, dds_file: Any, window: Any) -> None:
        main_window, is_ambiguous = self._resolve_dds_main_window(window)
        if main_window is None:
            return
        if id(main_window) in self._dds_bound_window_ids:
            return
        menubar = main_window.menuBar()
        if menubar is None:
            return
        self._remove_owned_menubar_menus(menubar)
        context_menu = menubar.addMenu(MENU_NAME)
        context_menu.setObjectName(QT_MENU_OBJECT_NAME)
        action = context_menu.addAction(ACTION_NAME)
        _safe_call(action, "setObjectName", QT_ACTION_OBJECT_NAME)
        shortcut = _configured_shortcut()
        if shortcut:
            _safe_call(action, "setShortcut", shortcut)
        if is_ambiguous:
            fallback_title = self._dds_window_title(window)
            action.triggered.connect(
                self._guard(
                    lambda *_ignored, mw=main_window, file=dds_file, title=fallback_title: (
                        self._capture_dds_for_main_window(
                            mw, fallback_file=file, fallback_title=title
                        )
                    )
                )
            )
        else:
            action.triggered.connect(
                self._guard(
                    lambda *_ignored, file=dds_file, win=window: self._capture_dds(file, win)
                )
            )
        menu_action = _safe_call(context_menu, "menuAction")
        self._dds_menus.append(
            (main_window, menubar, menu_action, None if is_ambiguous else window)
        )
        self._dds_bound_window_ids.add(id(main_window))
        if is_ambiguous:
            self._dds_ambiguous_window_ids.add(id(main_window))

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
