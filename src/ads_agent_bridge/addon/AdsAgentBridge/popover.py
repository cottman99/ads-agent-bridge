# ruff: noqa: E501
"""In-place Qt annotation popover for multi-group Batch Staging inside ADS DE/DDS.

Arknights light industrial form style:
- Shows a collapsible staged-groups list right above the active group input when >= 1 group
  is already staged (with per-row delete), making "暂存本组" vs "提交全部" self-explanatory.
- Auto-hides the staged list when 0 groups are staged so Group A stays ultra-compact.
Compatible with PySide6 (ADS 2026/2027 default), PySide2, and qtpy.
"""

from __future__ import annotations

try:
    from PySide6 import QtCore, QtGui, QtWidgets
except ImportError:
    try:
        from PySide2 import QtCore, QtGui, QtWidgets
    except ImportError:
        from qtpy import QtCore, QtGui, QtWidgets


def _key_const(name: str):
    key_enum = getattr(QtCore.Qt, "Key", QtCore.Qt)
    return getattr(key_enum, name)


def _mod_const(name: str):
    mod_enum = getattr(QtCore.Qt, "KeyboardModifier", QtCore.Qt)
    return getattr(mod_enum, name)


def _window_flag(name: str):
    flag_enum = getattr(QtCore.Qt, "WindowType", QtCore.Qt)
    return getattr(flag_enum, name)


def _format_group_row(group: dict) -> tuple[str, str]:
    label = str(group.get("label") or "组")
    sel = group.get("selection") or []
    names = [
        str(s.get("name") or s.get("id") or s.get("inst_name") or s.get("type") or "")
        for s in sel[:3]
    ]
    sel_str = ", ".join(n for n in names if n) or str(group.get("cellview") or "design")
    note = str(group.get("note") or "").strip()
    detail = f"[{sel_str}]  {note}" if note else f"[{sel_str}]"
    return label, detail


_ARKNIGHTS_QSS = """
QDialog#eda-popover {
    background: #111315;
}
QFrame#shell {
    background: #f3f4f6;
    border: none;
}
QFrame#stripe {
    background: #0098dc;
    min-width: 4px;
    max-width: 4px;
}
QFrame#staged-panel {
    background: #fafafa;
    border-bottom: 1px solid #111315;
}
QLabel#staged-hd {
    background: #eceef1;
    color: #4b5058;
    border-bottom: 1px solid #d4d8df;
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 10px;
    font-weight: 700;
    padding: 4px 10px;
}
QFrame.staged-row {
    background: #ffffff;
    border-bottom: 1px solid #d4d8df;
}
QLabel.staged-badge {
    border: 1px solid #b45309;
    color: #b45309;
    background: #ffffff;
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 10px;
    font-weight: 700;
    padding: 1px 5px;
}
QLabel.staged-detail {
    color: #111315;
    font-size: 11.5px;
}
QPushButton.staged-del {
    border: 1px solid #d4d8df;
    border-radius: 0px;
    background: #ffffff;
    color: #7c828c;
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 11px;
    font-weight: 700;
    min-width: 22px;
    max-width: 22px;
    min-height: 20px;
    max-height: 20px;
    padding: 0px;
}
QPushButton.staged-del:hover {
    border-color: #b91c1c;
    color: #b91c1c;
    background: #fef2f2;
}
QFrame#hdr-bar {
    background: #ffffff;
    border-bottom: 1px solid #d4d8df;
}
QLabel#grp-badge {
    background: #111315;
    color: #ffffff;
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 11px;
    font-weight: 700;
    padding: 2px 7px;
}
QLabel#sel-label {
    color: #111315;
    font-size: 12px;
    font-weight: 700;
}
QLabel#staged-tag {
    color: #0098dc;
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 11px;
    font-weight: 700;
}
QPlainTextEdit#note-edit {
    background: #ffffff;
    color: #111315;
    border: 1px solid #111315;
    border-radius: 0px;
    font-size: 12.5px;
    padding: 5px 8px;
}
QPlainTextEdit#note-edit:focus {
    border: 1px solid #0098dc;
}
QPushButton.ak-btn {
    border: 1px solid #111315;
    border-radius: 0px;
    background: #ffffff;
    color: #111315;
    font-family: "JetBrains Mono", Consolas, monospace;
    font-size: 11px;
    font-weight: 700;
    padding: 4px 10px;
    min-height: 24px;
}
QPushButton.ak-btn:hover {
    background: #eceef1;
}
QPushButton#btn-stage {
    background: #0098dc;
    border-color: #0098dc;
    color: #ffffff;
}
QPushButton#btn-stage:hover {
    background: #0082be;
}
QPushButton#btn-dispatch {
    background: #111315;
    border-color: #111315;
    color: #ffffff;
}
QPushButton#btn-dispatch:hover {
    background: #272b30;
}
QPushButton#btn-clear {
    border-color: #b91c1c;
    color: #b91c1c;
}
QPushButton#btn-clear:hover {
    background: #fef2f2;
}
"""


class _NoteInput(QtWidgets.QPlainTextEdit):
    """Multi-line note box: Enter stages, Ctrl+Enter dispatches, Shift+Enter newline."""

    stage_requested = QtCore.Signal()
    dispatch_requested = QtCore.Signal()
    cancel_requested = QtCore.Signal()

    def keyPressEvent(self, event):  # noqa: N802
        key = event.key()
        mods = event.modifiers()
        is_enter = key in (_key_const("Key_Return"), _key_const("Key_Enter"))
        if key == _key_const("Key_Escape"):
            self.cancel_requested.emit()
            return
        if is_enter:
            if mods & _mod_const("ControlModifier"):
                self.dispatch_requested.emit()
                return
            if mods & _mod_const("ShiftModifier"):
                super().keyPressEvent(event)
                return
            self.stage_requested.emit()
            return
        super().keyPressEvent(event)


class AnnotationPopover(QtWidgets.QDialog):
    """Arknights light industrial cursor popover with collapsible staged-groups list."""

    def __init__(
        self,
        *,
        group_label: str,
        summary_text: str,
        staged_count: int,
        on_stage,
        on_dispatch,
        on_clear=None,
        staged_groups=None,
        on_remove_group=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._on_stage = on_stage
        self._on_dispatch = on_dispatch
        self._on_clear = on_clear
        self._on_remove_group = on_remove_group
        self._summary_text = summary_text
        self._groups = list(staged_groups or [])

        self.setObjectName("eda-popover")
        self.setWindowTitle(f"EDA BRIDGE // {group_label}")
        self.setWindowFlags(_window_flag("Dialog") | _window_flag("WindowStaysOnTopHint"))
        self.setMinimumWidth(480)
        self.setMaximumWidth(560)
        self.setStyleSheet(_ARKNIGHTS_QSS)

        root_layout = QtWidgets.QHBoxLayout(self)
        root_layout.setContentsMargins(2, 2, 2, 2)
        root_layout.setSpacing(0)

        shell = QtWidgets.QFrame(self)
        shell.setObjectName("shell")
        shell_h = QtWidgets.QHBoxLayout(shell)
        shell_h.setContentsMargins(0, 0, 0, 0)
        shell_h.setSpacing(0)

        stripe = QtWidgets.QFrame(shell)
        stripe.setObjectName("stripe")
        shell_h.addWidget(stripe)

        col = QtWidgets.QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(0)

        # Collapsible staged-groups list (auto-hidden when 0 groups staged)
        self._staged_panel = QtWidgets.QFrame(shell)
        self._staged_panel.setObjectName("staged-panel")
        sp_v = QtWidgets.QVBoxLayout(self._staged_panel)
        sp_v.setContentsMargins(0, 0, 0, 0)
        sp_v.setSpacing(0)

        self._staged_hd = QtWidgets.QLabel(self._staged_panel)
        self._staged_hd.setObjectName("staged-hd")
        sp_v.addWidget(self._staged_hd)

        scroll = QtWidgets.QScrollArea(self._staged_panel)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setMaximumHeight(140)
        self._rows_container = QtWidgets.QWidget()
        self._rows_layout = QtWidgets.QVBoxLayout(self._rows_container)
        self._rows_layout.setContentsMargins(0, 0, 0, 0)
        self._rows_layout.setSpacing(0)
        scroll.setWidget(self._rows_container)
        sp_v.addWidget(scroll)
        col.addWidget(self._staged_panel)

        # Active group header
        hdr_frame = QtWidgets.QFrame(shell)
        hdr_frame.setObjectName("hdr-bar")
        hdr = QtWidgets.QHBoxLayout(hdr_frame)
        hdr.setContentsMargins(10, 7, 10, 7)
        hdr.setSpacing(8)
        self._grp_badge = QtWidgets.QLabel(group_label)
        self._grp_badge.setObjectName("grp-badge")
        self._sel_lbl = QtWidgets.QLabel(summary_text)
        self._sel_lbl.setObjectName("sel-label")
        self._sel_lbl.setWordWrap(True)
        self._staged_tag = QtWidgets.QLabel(f"{staged_count:02d} STAGED")
        self._staged_tag.setObjectName("staged-tag")
        hdr.addWidget(self._grp_badge, 0)
        hdr.addWidget(self._sel_lbl, 1)
        hdr.addWidget(self._staged_tag, 0)
        col.addWidget(hdr_frame)

        # Input + action buttons
        body = QtWidgets.QVBoxLayout()
        body.setContentsMargins(10, 9, 10, 9)
        body.setSpacing(8)

        self.note_edit = _NoteInput(self)
        self.note_edit.setObjectName("note-edit")
        self.note_edit.setPlaceholderText(
            "输入批注… 按 Enter 加入队列（即时同步 Agent）/ Shift+Enter 换行 / Esc 取消"
        )
        self.note_edit.setFixedHeight(64)
        self.note_edit.stage_requested.connect(self._handle_stage)
        self.note_edit.dispatch_requested.connect(self._handle_stage)
        self.note_edit.cancel_requested.connect(self.reject)
        body.addWidget(self.note_edit)

        buttons = QtWidgets.QHBoxLayout()
        buttons.setSpacing(6)
        self._clear_btn = QtWidgets.QPushButton("CLEAR")
        self._clear_btn.setObjectName("btn-clear")
        self._clear_btn.setProperty("class", "ak-btn")
        self._clear_btn.clicked.connect(self._handle_clear)
        buttons.addWidget(self._clear_btn)
        buttons.addStretch(1)

        cancel_btn = QtWidgets.QPushButton("ESC 取消")
        cancel_btn.setProperty("class", "ak-btn")
        cancel_btn.clicked.connect(self.reject)
        quiet_btn = QtWidgets.QPushButton("+ 暂存")
        quiet_btn.setProperty("class", "ak-btn")
        quiet_btn.clicked.connect(lambda: self._handle_stage(copy_intent="none"))
        batch_btn = QtWidgets.QPushButton("CTRL+ENTER 整批")
        batch_btn.setProperty("class", "ak-btn")
        batch_btn.clicked.connect(self._handle_dispatch)
        stage_btn = QtWidgets.QPushButton("ENTER 复制本条")
        stage_btn.setObjectName("btn-dispatch")
        stage_btn.setProperty("class", "ak-btn")
        stage_btn.setDefault(True)
        stage_btn.clicked.connect(lambda: self._handle_stage(copy_intent="single"))

        buttons.addWidget(cancel_btn)
        buttons.addWidget(quiet_btn)
        buttons.addWidget(batch_btn)
        buttons.addWidget(stage_btn)
        body.addLayout(buttons)

        col.addLayout(body)
        shell_h.addLayout(col, 1)
        root_layout.addWidget(shell, 1)

        self._rebuild_staged_ui(initial_label=group_label, initial_count=staged_count)
        self._position_near_cursor()
        self.note_edit.setFocus()

    def _rebuild_staged_ui(
        self, *, initial_label: str | None = None, initial_count: int | None = None
    ) -> None:
        while self._rows_layout.count():
            item = self._rows_layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

        staged_n = len(self._groups) if self._groups or initial_count is None else initial_count
        for grp in self._groups:
            gid = str(grp.get("group_id") or "")
            g_lbl, g_detail = _format_group_row(grp)
            row = QtWidgets.QFrame(self._rows_container)
            row.setProperty("class", "staged-row")
            rh = QtWidgets.QHBoxLayout(row)
            rh.setContentsMargins(10, 4, 10, 4)
            rh.setSpacing(8)
            b = QtWidgets.QLabel(g_lbl)
            b.setProperty("class", "staged-badge")
            d = QtWidgets.QLabel(g_detail)
            d.setProperty("class", "staged-detail")
            rh.addWidget(b, 0)
            rh.addWidget(d, 1)
            if self._on_remove_group is not None and gid:
                xbtn = QtWidgets.QPushButton("×")
                xbtn.setProperty("class", "staged-del")
                xbtn.setFocusPolicy(
                    _key_const("NoFocus")
                    if hasattr(QtCore.Qt, "NoFocus")
                    else QtCore.Qt.FocusPolicy.NoFocus
                )
                xbtn.clicked.connect(lambda _checked=False, _gid=gid: self._handle_remove(_gid))
                rh.addWidget(xbtn, 0)
            self._rows_layout.addWidget(row)

        next_label = initial_label or f"#{staged_n + 1}"
        self._grp_badge.setText(next_label)
        self.setWindowTitle(f"EDA BRIDGE // {next_label}")
        self._staged_tag.setText(f"{staged_n:02d} IN QUEUE")
        self._staged_hd.setText(f"QUEUE // 队列已有 {staged_n:02d} 条（直接对 Agent 说话即可读取）")
        self._staged_panel.setVisible(len(self._groups) > 0)
        self._clear_btn.setVisible(self._on_clear is not None and staged_n > 0)
        self.adjustSize()

    def _handle_remove(self, group_id: str) -> None:
        if self._on_remove_group is not None:
            updated = self._on_remove_group(group_id)
            if isinstance(updated, list):
                self._groups = list(updated)
            else:
                self._groups = [g for g in self._groups if g.get("group_id") != group_id]
        else:
            self._groups = [g for g in self._groups if g.get("group_id") != group_id]
        self._rebuild_staged_ui()

    def _position_near_cursor(self) -> None:
        try:
            pos = QtGui.QCursor.pos()
            self.adjustSize()
            x = pos.x() + 14
            y = pos.y() + 14
            screen = QtWidgets.QApplication.screenAt(pos) or QtWidgets.QApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                x = max(avail.left() + 8, min(x, avail.right() - self.width() - 8))
                y = max(avail.top() + 8, min(y, avail.bottom() - self.height() - 8))
            self.move(x, y)
        except Exception:
            pass

    def _handle_stage(self, copy_intent: str = "single") -> None:
        note = self.note_edit.toPlainText().strip()
        try:
            self._on_stage(note, copy_intent=copy_intent)
        except TypeError:
            self._on_stage(note)
        self.accept()

    def _handle_dispatch(self) -> None:
        note = self.note_edit.toPlainText().strip()
        self._on_dispatch(note)
        self.accept()

    def _handle_clear(self) -> None:
        if self._on_clear is not None:
            self._on_clear()
        self.reject()


def _discover_linux_desktop_ime_env(display: str) -> dict[str, str]:
    """Inherit DBUS/IBus/XIM env from a desktop session on the same DISPLAY.

    When ADS is launched via SSH/agent instead of from XFCE/GNOME, it often lacks
    DBUS_SESSION_BUS_ADDRESS and GTK_IM_MODULE. Copying those variables from the
    user's own desktop session on the same DISPLAY enables full Chinese IME inside
    the GTK3 popover helper.
    """
    import os
    from pathlib import Path

    env = dict(os.environ)
    env.setdefault("LANG", "en_US.UTF-8")
    if not display:
        return env
    needed = ("DBUS_SESSION_BUS_ADDRESS", "GTK_IM_MODULE", "XMODIFIERS", "LC_ALL")
    if all(env.get(k) for k in ("DBUS_SESSION_BUS_ADDRESS", "GTK_IM_MODULE")):
        return env
    uid = os.getuid() if hasattr(os, "getuid") else -1
    proc = Path("/proc")
    if not proc.is_dir():
        return env
    candidates = ("xfce4-session", "gnome-session", "ibus-daemon", "plasmashell", "mate-session")
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if uid >= 0 and entry.stat().st_uid != uid:
                continue
            comm = (entry / "comm").read_text(encoding="utf-8", errors="ignore").strip()
            if not any(c in comm for c in candidates):
                continue
            raw_env = (entry / "environ").read_bytes().split(b"\x00")
            parsed: dict[str, str] = {}
            for item in raw_env:
                if b"=" in item:
                    k, v = item.split(b"=", 1)
                    parsed[k.decode("utf-8", "ignore")] = v.decode("utf-8", "ignore")
            if parsed.get("DISPLAY") != display:
                continue
            for key in needed:
                if not env.get(key) and parsed.get(key):
                    env[key] = parsed[key]
            if env.get("DBUS_SESSION_BUS_ADDRESS") and env.get("GTK_IM_MODULE"):
                break
        except OSError:
            continue
    return env


_GTK_WORKER = None


def _get_linux_gtk_worker():
    """Return a pre-warmed `/usr/bin/python3` GTK3 popover worker on Linux, or None."""
    import json
    import os
    import shutil
    import subprocess
    import sys
    from pathlib import Path

    global _GTK_WORKER
    if not sys.platform.startswith("linux"):
        return None
    if os.environ.get("ADS_AGENT_FORCE_QT_POPOVER") == "1":
        return None
    if _GTK_WORKER is not None and _GTK_WORKER.poll() is None:
        return _GTK_WORKER

    helper = Path(__file__).resolve().with_name("linux_gtk_popover.py")
    if not helper.is_file():
        return None
    sys_py = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else shutil.which("python3")
    if not sys_py:
        return None

    env = _discover_linux_desktop_ime_env(os.environ.get("DISPLAY", ""))
    # Strip ADS's bundled LD_LIBRARY_PATH / PYTHONHOME so system GTK3 loads cleanly.
    for var in (
        "PYTHONHOME",
        "PYTHONPATH",
        "LD_LIBRARY_PATH",
        "QT_PLUGIN_PATH",
        "QT_QPA_PLATFORM_PLUGIN_PATH",
    ):
        env.pop(var, None)
    try:
        proc = subprocess.Popen(
            [sys_py, "-u", str(helper)],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            env=env,
            bufsize=1,
        )
        assert proc.stdout is not None
        ready_line = proc.stdout.readline()
        if not ready_line:
            proc.kill()
            return None
        ready = json.loads(ready_line)
        if not ready.get("ready"):
            proc.kill()
            return None
        _GTK_WORKER = proc
        return proc
    except Exception:
        return None


def _run_linux_gtk_popover(
    *,
    group_label: str,
    summary_text: str,
    staged_groups,
    on_stage,
    on_clear=None,
    on_remove_group=None,
) -> int | None:
    import json
    import threading
    import time

    proc = _get_linux_gtk_worker()
    if proc is None or proc.stdin is None or proc.stdout is None:
        return None

    cursor = None
    try:
        pos = QtGui.QCursor.pos()
        cursor = [int(pos.x()), int(pos.y())]
    except Exception:
        pass

    payload = {
        "group_label": group_label,
        "summary_text": summary_text,
        "staged_groups": list(staged_groups or []),
        "can_clear": on_clear is not None,
        "cursor": cursor,
    }
    try:
        proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        proc.stdin.flush()
    except Exception:
        global _GTK_WORKER
        _GTK_WORKER = None
        return None

    box: dict[str, object] = {}

    def _read() -> None:
        try:
            line = proc.stdout.readline()
            box["line"] = line
        except Exception as exc:
            box["error"] = exc

    t = threading.Thread(target=_read, daemon=True)
    t.start()
    app = QtWidgets.QApplication.instance()
    while t.is_alive():
        if app is not None:
            app.processEvents()
        time.sleep(0.015)

    line = box.get("line")
    if not isinstance(line, str) or not line.strip():
        _GTK_WORKER = None
        return None
    try:
        resp = json.loads(line)
    except Exception:
        return None

    for gid in resp.get("removed_ids") or []:
        if on_remove_group is not None and gid:
            on_remove_group(str(gid))

    action = resp.get("action")
    if action == "stage":
        on_stage(str(resp.get("note") or "").strip())
        return 1
    if action == "clear":
        if on_clear is not None:
            on_clear()
        return 0
    return 0


def show_annotation_popover(
    *,
    group_label: str,
    summary_text: str,
    staged_count: int,
    on_stage,
    on_dispatch,
    on_clear=None,
    staged_groups=None,
    on_remove_group=None,
    parent=None,
) -> int:
    gtk_result = _run_linux_gtk_popover(
        group_label=group_label,
        summary_text=summary_text,
        staged_groups=staged_groups,
        on_stage=on_stage,
        on_clear=on_clear,
        on_remove_group=on_remove_group,
    )
    if gtk_result is not None:
        return gtk_result

    dialog = AnnotationPopover(
        group_label=group_label,
        summary_text=summary_text,
        staged_count=staged_count,
        on_stage=on_stage,
        on_dispatch=on_dispatch,
        on_clear=on_clear,
        staged_groups=staged_groups,
        on_remove_group=on_remove_group,
        parent=parent,
    )
    return int(dialog.exec_() if hasattr(dialog, "exec_") else dialog.exec())
