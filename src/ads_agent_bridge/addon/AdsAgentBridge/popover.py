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
        self.setWindowFlags(
            _window_flag("Dialog") | _window_flag("WindowStaysOnTopHint")
        )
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
            "输入批注… Enter 暂存本组 / Ctrl+Enter 提交全部 / Shift+Enter 换行 / Esc 取消"
        )
        self.note_edit.setFixedHeight(64)
        self.note_edit.stage_requested.connect(self._handle_stage)
        self.note_edit.dispatch_requested.connect(self._handle_dispatch)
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
        stage_btn = QtWidgets.QPushButton("ENTER 暂存本组")
        stage_btn.setObjectName("btn-stage")
        stage_btn.setProperty("class", "ak-btn")
        stage_btn.clicked.connect(self._handle_stage)
        self._dispatch_btn = QtWidgets.QPushButton("CTRL+ENTER 直接提交")
        self._dispatch_btn.setObjectName("btn-dispatch")
        self._dispatch_btn.setProperty("class", "ak-btn")
        self._dispatch_btn.setDefault(True)
        self._dispatch_btn.clicked.connect(self._handle_dispatch)

        buttons.addWidget(cancel_btn)
        buttons.addWidget(stage_btn)
        buttons.addWidget(self._dispatch_btn)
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
                xbtn.setFocusPolicy(_key_const("NoFocus") if hasattr(QtCore.Qt, "NoFocus") else QtCore.Qt.FocusPolicy.NoFocus)
                xbtn.clicked.connect(lambda _checked=False, _gid=gid: self._handle_remove(_gid))
                rh.addWidget(xbtn, 0)
            self._rows_layout.addWidget(row)

        next_label = initial_label or (
            f"{chr(ord('A') + staged_n)}组" if 0 <= staged_n < 26 else f"G{staged_n + 1}组"
        )
        self._grp_badge.setText(next_label)
        self.setWindowTitle(f"EDA BRIDGE // {next_label}")
        self._staged_tag.setText(f"{staged_n:02d} STAGED")
        self._staged_hd.setText(
            f"STAGED QUEUE // 已暂存 {staged_n:02d} 组（将随本组一同提交）"
        )
        self._staged_panel.setVisible(len(self._groups) > 0)
        self._clear_btn.setVisible(self._on_clear is not None and staged_n > 0)
        self._dispatch_btn.setText(
            f"CTRL+ENTER 提交全部 ({staged_n + 1}组)" if staged_n > 0 else "CTRL+ENTER 直接提交"
        )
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

    def _handle_stage(self) -> None:
        note = self.note_edit.toPlainText().strip()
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
