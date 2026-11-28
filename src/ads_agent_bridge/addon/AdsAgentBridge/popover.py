"""In-place Qt annotation popover for multi-group Batch Staging inside ADS DE/DDS.

Compatible with PySide6 (ADS 2026 default), PySide2, and qtpy.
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
    """Lightweight frameless-ish cursor popover for staging Group A/B/C notes."""

    def __init__(
        self,
        *,
        group_label: str,
        summary_text: str,
        staged_count: int,
        on_stage,
        on_dispatch,
        on_clear=None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._on_stage = on_stage
        self._on_dispatch = on_dispatch
        self._on_clear = on_clear

        self.setWindowTitle(f"EDA vNext · {group_label}")
        self.setWindowFlags(
            _window_flag("Dialog") | _window_flag("WindowStaysOnTopHint")
        )
        self.setMinimumWidth(380)
        self.setMaximumWidth(520)

        layout = QtWidgets.QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)

        header = QtWidgets.QHBoxLayout()
        title = QtWidgets.QLabel(f"<b>{group_label}</b> · {summary_text}")
        title.setWordWrap(True)
        badge = QtWidgets.QLabel(f"已暂存 {staged_count} 组")
        badge.setStyleSheet(
            "background: #eef2ff; color: #3730a3; padding: 2px 8px; border-radius: 9px; font-size: 11px;"
        )
        header.addWidget(title, 1)
        header.addWidget(badge, 0)
        layout.addLayout(header)

        self.note_edit = _NoteInput(self)
        self.note_edit.setPlaceholderText(
            "输入批注… Enter 暂存本组继续选 | Ctrl+Enter 统一提交给 Agent | Shift+Enter 换行"
        )
        self.note_edit.setFixedHeight(78)
        self.note_edit.stage_requested.connect(self._handle_stage)
        self.note_edit.dispatch_requested.connect(self._handle_dispatch)
        self.note_edit.cancel_requested.connect(self.reject)
        layout.addWidget(self.note_edit)

        buttons = QtWidgets.QHBoxLayout()
        if on_clear is not None and staged_count > 0:
            clear_btn = QtWidgets.QPushButton("清空队列")
            clear_btn.clicked.connect(self._handle_clear)
            buttons.addWidget(clear_btn)
        buttons.addStretch(1)
        cancel_btn = QtWidgets.QPushButton("取消 (Esc)")
        cancel_btn.clicked.connect(self.reject)
        stage_btn = QtWidgets.QPushButton("暂存本组 (Enter)")
        stage_btn.clicked.connect(self._handle_stage)
        dispatch_btn = QtWidgets.QPushButton("提交全部 (Ctrl+Enter)")
        dispatch_btn.setDefault(True)
        dispatch_btn.clicked.connect(self._handle_dispatch)
        buttons.addWidget(cancel_btn)
        buttons.addWidget(stage_btn)
        buttons.addWidget(dispatch_btn)
        layout.addLayout(buttons)

        self._position_near_cursor()
        self.note_edit.setFocus()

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
    parent=None,
) -> int:
    dialog = AnnotationPopover(
        group_label=group_label,
        summary_text=summary_text,
        staged_count=staged_count,
        on_stage=on_stage,
        on_dispatch=on_dispatch,
        on_clear=on_clear,
        parent=parent,
    )
    return int(dialog.exec_() if hasattr(dialog, "exec_") else dialog.exec())
