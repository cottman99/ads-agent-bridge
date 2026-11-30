"""Native ADS Right-Sidebar Dock Widget for EDA Agent staging & execution cards.

Attaches as a standard QDockWidget into ADS Schematic/Layout QMainWindow right
dock area (stackable/tabifiable alongside ADS's native Info & Properties docks).
"""

from __future__ import annotations

import contextlib

try:
    from PySide6 import QtCore, QtWidgets
except ImportError:
    try:
        from PySide2 import QtCore, QtWidgets
    except ImportError:
        from qtpy import QtCore, QtWidgets


DOCK_OBJECT_NAME = "AdsAgentBridge.AgentDock"
DOCK_TITLE = "EDA Agent"


def _dock_area(name: str):
    enum_cls = getattr(QtCore.Qt, "DockWidgetArea", QtCore.Qt)
    return getattr(enum_cls, name)


def _alignment(name: str):
    enum_cls = getattr(QtCore.Qt, "AlignmentFlag", QtCore.Qt)
    return getattr(enum_cls, name)


def _scroll_policy(name: str):
    enum_cls = getattr(QtCore.Qt, "ScrollBarPolicy", QtCore.Qt)
    return getattr(enum_cls, name)


def _format_selection_targets(group: dict) -> str:
    sel = group.get("selection") or []
    names = []
    for item in sel[:5]:
        if isinstance(item, dict):
            n = str(item.get("id") or item.get("name") or item.get("type") or "").strip()
            if n:
                names.append(n)
        elif item:
            names.append(str(item))
    cellview = str(group.get("cellview") or "").strip()
    if names:
        suffix = f" +{len(sel) - len(names)}" if len(sel) > len(names) else ""
        sel_text = ", ".join(names) + suffix
        return f"{cellview} · {sel_text}" if cellview else sel_text
    return cellview or "active design"


def _status_badge_spec(status: str, elapsed_ms=None, revert_elapsed_ms=None) -> tuple[str, str]:
    st = str(status or "").lower()
    if st == "collecting":
        return "未提交", "background:#fef3c7; color:#92400e; border:1px solid #fcd34d;"
    if st == "dispatched":
        return "已提交", "background:#dbeafe; color:#1d4ed8; border:1px solid #93c5fd;"
    if st == "running":
        return "执行中…", "background:#e0f2fe; color:#0369a1; border:1px solid #7dd3fc;"
    if st == "succeeded":
        ms = f" · {elapsed_ms:.1f} ms" if isinstance(elapsed_ms, int | float) else ""
        return f"✓ 成功{ms}", "background:#dcfce7; color:#166534; border:1px solid #86efac;"
    if st == "failed":
        return "✕ 失败", "background:#fee2e2; color:#991b1b; border:1px solid #fca5a5;"
    if st == "reverted":
        ms = (
            f" · {revert_elapsed_ms:.2f} ms"
            if isinstance(revert_elapsed_ms, int | float)
            else ""
        )
        return f"↺ 已撤销{ms}", "background:#f1f5f9; color:#475569; border:1px solid #cbd5e1;"
    return st or "未知", "background:#f1f5f9; color:#475569; border:1px solid #cbd5e1;"


class _SnapshotRelay(QtCore.QObject):
    """Thread-safe signal bridge from RemoteStagingQueue listener to Qt GUI thread."""

    updated = QtCore.Signal(object)


class AgentDockWidget(QtWidgets.QDockWidget):
    """Stackable right-sidebar dock panel showing staged groups & execution status cards."""

    def __init__(
        self,
        *,
        staging,
        on_capture_selection=None,
        on_dispatch=None,
        on_clear=None,
        on_delete_group=None,
        on_rollback=None,
        parent=None,
    ) -> None:
        super().__init__(DOCK_TITLE, parent)
        self.setObjectName(DOCK_OBJECT_NAME)
        self.setAllowedAreas(_dock_area("RightDockWidgetArea") | _dock_area("LeftDockWidgetArea"))
        self.setMinimumWidth(260)

        self._staging = staging
        self._on_capture_selection = on_capture_selection
        self._on_dispatch = on_dispatch
        self._on_clear = on_clear
        self._on_delete_group = on_delete_group
        self._on_rollback = on_rollback

        self._relay = _SnapshotRelay(self)
        self._relay.updated.connect(self.render_snapshot)

        root = QtWidgets.QWidget(self)
        root.setStyleSheet(
            "QWidget#EdaAgentDockRoot { background: #f8fafc; }"
            "QFrame#EdaCard { background: #ffffff; border: 1px solid #dce3ec; border-radius: 6px; }"
            "QFrame#EdaCardFailed { background: #fffafb; border: 1px solid #f5b7c0; border-radius: 6px; }"
            "QFrame#EdaCardSuccess { background: #f9fefb; border: 1px solid #b6e3c6; border-radius: 6px; }"
            "QPushButton { padding: 3px 8px; border-radius: 4px; border: 1px solid #cbd5e1; background: #ffffff; color: #1e293b; font-size: 11px; }"
            "QPushButton:hover { background: #f1f5f9; }"
            "QPushButton#PrimaryBtn { background: #0071e3; color: #ffffff; border: 1px solid #0066cc; font-weight: bold; }"
            "QPushButton#PrimaryBtn:hover { background: #0066cc; }"
            "QPushButton#PrimaryBtn:disabled { background: #cbd5e1; color: #64748b; border-color: #cbd5e1; }"
        )
        root.setObjectName("EdaAgentDockRoot")
        outer = QtWidgets.QVBoxLayout(root)
        outer.setContentsMargins(8, 8, 8, 8)
        outer.setSpacing(8)

        # Header summary + action bar
        hdr = QtWidgets.QHBoxLayout()
        hdr.setSpacing(6)
        self._header_badge = QtWidgets.QLabel("队列空闲")
        self._header_badge.setStyleSheet(
            "font-size: 11px; font-weight: bold; padding: 2px 8px; border-radius: 9px; "
            "background: #e2e8f0; color: #334155;"
        )
        hdr.addWidget(self._header_badge, 0)
        hdr.addStretch(1)

        self._clear_btn = QtWidgets.QPushButton("清空")
        self._clear_btn.clicked.connect(self._handle_clear)
        hdr.addWidget(self._clear_btn, 0)

        self._dispatch_btn = QtWidgets.QPushButton("提交全部")
        self._dispatch_btn.setObjectName("PrimaryBtn")
        self._dispatch_btn.clicked.connect(self._handle_dispatch)
        hdr.addWidget(self._dispatch_btn, 0)
        outer.addLayout(hdr)

        # Quick capture row: 1-click capture of current ADS selection without needing any hotkey
        cap_btn = QtWidgets.QPushButton("+ 记入当前选中器件")
        cap_btn.setStyleSheet(
            "QPushButton { padding: 5px 10px; border-radius: 5px; border: 1px dashed #60a5fa; "
            "background: #eff6ff; color: #1d4ed8; font-size: 11.5px; font-weight: bold; }"
            "QPushButton:hover { background: #dbeafe; }"
        )
        cap_btn.clicked.connect(self._handle_capture)
        outer.addWidget(cap_btn)

        # Scrollable stacked card list
        scroll = QtWidgets.QScrollArea(root)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QtWidgets.QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(_scroll_policy("ScrollBarAlwaysOff"))

        self._cards_host = QtWidgets.QWidget(scroll)
        self._cards_host.setStyleSheet("background: transparent;")
        self._cards_layout = QtWidgets.QVBoxLayout(self._cards_host)
        self._cards_layout.setContentsMargins(0, 0, 0, 0)
        self._cards_layout.setSpacing(7)
        self._cards_layout.addStretch(1)
        scroll.setWidget(self._cards_host)
        outer.addWidget(scroll, 1)

        self.setWidget(root)

        self._listener = lambda snap: self._relay.updated.emit(snap)
        if self._staging is not None and hasattr(self._staging, "subscribe"):
            self._staging.subscribe(self._listener)
            self.render_snapshot(self._staging.snapshot())

    def closeEvent(self, event):  # noqa: N802
        super().closeEvent(event)

    def detach_listener(self) -> None:
        if self._staging is not None and hasattr(self._staging, "unsubscribe"):
            with contextlib.suppress(Exception):
                self._staging.unsubscribe(self._listener)

    def _clear_cards(self) -> None:
        while self._cards_layout.count() > 0:
            item = self._cards_layout.takeAt(0)
            widget = item.widget()
            if widget is not None:
                widget.deleteLater()

    def _add_section_label(self, text: str) -> None:
        lbl = QtWidgets.QLabel(text)
        lbl.setStyleSheet("font-size: 11px; font-weight: bold; color: #64748b; padding: 2px 2px 0 2px;")
        self._cards_layout.addWidget(lbl)

    def _make_badge(self, text: str, style_css: str) -> QtWidgets.QLabel:
        b = QtWidgets.QLabel(text)
        b.setStyleSheet(
            f"font-size: 10.5px; font-weight: bold; padding: 1px 7px; border-radius: 8px; {style_css}"
        )
        return b

    def _build_group_card(self, group: dict, batch_state: str) -> QtWidgets.QFrame:
        card = QtWidgets.QFrame(self._cards_host)
        card.setObjectName("EdaCard")
        v = QtWidgets.QVBoxLayout(card)
        v.setContentsMargins(9, 7, 9, 7)
        v.setSpacing(4)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        label_w = QtWidgets.QLabel(f"<b>{group.get('label') or '选区'}</b>")
        label_w.setStyleSheet("font-size: 12px; color: #0f172a;")
        top.addWidget(label_w, 0)

        badge_text, badge_css = _status_badge_spec(batch_state)
        top.addWidget(self._make_badge(badge_text, badge_css), 0)
        top.addStretch(1)

        if batch_state == "collecting" and self._on_delete_group is not None:
            gid = str(group.get("group_id") or "")
            del_btn = QtWidgets.QPushButton("×")
            del_btn.setFixedSize(20, 20)
            del_btn.setStyleSheet("padding: 0px; font-size: 12px; font-weight: bold;")
            del_btn.setToolTip("移除该组")
            del_btn.clicked.connect(lambda *_a, g=gid: self._handle_delete_group(g))
            top.addWidget(del_btn, 0)
        v.addLayout(top)

        target_w = QtWidgets.QLabel(_format_selection_targets(group))
        target_w.setWordWrap(True)
        target_w.setStyleSheet("font-size: 11px; color: #475569;")
        v.addWidget(target_w)

        note = str(group.get("note") or "").strip()
        if note:
            note_w = QtWidgets.QLabel(note)
            note_w.setWordWrap(True)
            note_w.setStyleSheet(
                "font-size: 11.5px; color: #1e293b; background: #f8fafc; "
                "padding: 4px 6px; border-radius: 4px;"
            )
            v.addWidget(note_w)
        return card

    def _build_history_card(self, item: dict) -> QtWidgets.QFrame:
        status = str(item.get("status") or "")
        card = QtWidgets.QFrame(self._cards_host)
        if status == "failed":
            card.setObjectName("EdaCardFailed")
        elif status == "succeeded":
            card.setObjectName("EdaCardSuccess")
        else:
            card.setObjectName("EdaCard")

        v = QtWidgets.QVBoxLayout(card)
        v.setContentsMargins(9, 7, 9, 7)
        v.setSpacing(4)

        top = QtWidgets.QHBoxLayout()
        top.setSpacing(6)
        summary_w = QtWidgets.QLabel(f"<b>{item.get('summary') or 'Live Patch'}</b>")
        summary_w.setWordWrap(True)
        summary_w.setStyleSheet("font-size: 11.5px; color: #0f172a;")
        top.addWidget(summary_w, 1)

        badge_text, badge_css = _status_badge_spec(
            status, item.get("elapsed_ms"), item.get("revert_elapsed_ms")
        )
        top.addWidget(self._make_badge(badge_text, badge_css), 0)
        v.addLayout(top)

        meta_parts = []
        if item.get("cellview"):
            meta_parts.append(str(item["cellview"]))
        labels = item.get("group_labels") or []
        if labels:
            meta_parts.append(" / ".join(labels))
        if meta_parts:
            meta_w = QtWidgets.QLabel(" · ".join(meta_parts))
            meta_w.setWordWrap(True)
            meta_w.setStyleSheet("font-size: 10.5px; color: #64748b;")
            v.addWidget(meta_w)

        err = str(item.get("error") or "").strip()
        if status == "failed" and err:
            err_w = QtWidgets.QLabel(err)
            err_w.setWordWrap(True)
            err_w.setStyleSheet(
                "font-size: 11px; color: #991b1b; background: #fef2f2; "
                "padding: 4px 6px; border-radius: 4px; border: 1px solid #fecaca;"
            )
            v.addWidget(err_w)

        if status == "succeeded" and item.get("rollback_ready") and self._on_rollback is not None:
            pid = str(item.get("patch_id") or "")
            row = QtWidgets.QHBoxLayout()
            row.addStretch(1)
            rb_btn = QtWidgets.QPushButton("↺ 撤销本次改动")
            rb_btn.clicked.connect(lambda *_a, p=pid: self._handle_rollback(p))
            row.addWidget(rb_btn)
            v.addLayout(row)

        return card

    def render_snapshot(self, snap: dict | None) -> None:
        snap = snap or {}
        groups = list(snap.get("groups") or [])
        history = list(snap.get("history") or [])
        batch_state = str(snap.get("state") or "collecting")

        if groups and batch_state == "collecting":
            self._header_badge.setText(f"未提交 · {len(groups)} 组")
            self._header_badge.setStyleSheet(
                "font-size: 11px; font-weight: bold; padding: 2px 8px; border-radius: 9px; "
                "background: #fef3c7; color: #92400e; border: 1px solid #fcd34d;"
            )
        elif groups and batch_state == "dispatched":
            self._header_badge.setText(f"已提交 · {len(groups)} 组")
            self._header_badge.setStyleSheet(
                "font-size: 11px; font-weight: bold; padding: 2px 8px; border-radius: 9px; "
                "background: #dbeafe; color: #1d4ed8; border: 1px solid #93c5fd;"
            )
        else:
            self._header_badge.setText("选区队列空闲")
            self._header_badge.setStyleSheet(
                "font-size: 11px; font-weight: bold; padding: 2px 8px; border-radius: 9px; "
                "background: #e2e8f0; color: #334155;"
            )

        self._dispatch_btn.setEnabled(bool(groups) and batch_state == "collecting")
        self._clear_btn.setEnabled(bool(groups))

        self._clear_cards()

        if groups:
            sec_title = (
                f"当前选区（未提交 · {len(groups)}）"
                if batch_state == "collecting"
                else f"当前选区（已提交 · {len(groups)}）"
            )
            self._add_section_label(sec_title)
            for grp in groups:
                self._cards_layout.addWidget(self._build_group_card(grp, batch_state))

        if history:
            self._add_section_label(f"执行记录（{len(history)}）")
            for item in history:
                self._cards_layout.addWidget(self._build_history_card(item))

        if not groups and not history:
            empty = QtWidgets.QLabel(
                "在画布中选中器件后，右键选择「Annotate Selection」\n或点击上方「+ 记入当前选中器件」即可建立卡片。"
            )
            empty.setWordWrap(True)
            empty.setAlignment(_alignment("AlignCenter"))
            empty.setStyleSheet("font-size: 11.5px; color: #94a3b8; padding: 24px 8px;")
            self._cards_layout.addWidget(empty)

        self._cards_layout.addStretch(1)

    def _handle_capture(self) -> None:
        if self._on_capture_selection is not None:
            self._on_capture_selection()

    def _handle_dispatch(self) -> None:
        if self._on_dispatch is not None:
            self._on_dispatch()

    def _handle_clear(self) -> None:
        if self._on_clear is not None:
            self._on_clear()

    def _handle_delete_group(self, group_id: str) -> None:
        if self._on_delete_group is not None and group_id:
            self._on_delete_group(group_id)

    def _handle_rollback(self, patch_id: str) -> None:
        if self._on_rollback is not None and patch_id:
            self._on_rollback(patch_id)


def attach_agent_dock(
    main_window,
    *,
    staging,
    on_capture_selection=None,
    on_dispatch=None,
    on_clear=None,
    on_delete_group=None,
    on_rollback=None,
) -> AgentDockWidget | None:
    """Attach (or reveal) our native QDockWidget inside an ADS QMainWindow right sidebar."""
    if main_window is None or not isinstance(main_window, QtWidgets.QMainWindow):
        return None
    existing = main_window.findChild(QtWidgets.QDockWidget, DOCK_OBJECT_NAME)
    if isinstance(existing, AgentDockWidget):
        existing.show()
        existing.raise_()
        return existing

    dock = AgentDockWidget(
        staging=staging,
        on_capture_selection=on_capture_selection,
        on_dispatch=on_dispatch,
        on_clear=on_clear,
        on_delete_group=on_delete_group,
        on_rollback=on_rollback,
        parent=main_window,
    )
    main_window.addDockWidget(_dock_area("RightDockWidgetArea"), dock)
    dock.show()
    dock.raise_()
    return dock
